# 阶段七校园网工作台

新版可视化依赖的独立安装和回滚步骤见[评测可视化与报告](VISUALIZATION-AND-REPORTS.md)。

Web 和 worker 在远端 Python 3.10 CUDA 环境运行。Waitress 提供同源的 Vue 页面和 Flask API。Supervisor 管理两个进程。工作台通过 SSH 转发供本人访问，浏览器账号由部署时的凭据文件指定。

DeepSeek 密钥单独保存为 `deployment/secrets/deepseek.key`，目录权限 0700、文件权限 0600。`campus_service.sh` 在启动时将其设置为 `IVIF_DEEPSEEK_KEY_FILE`，不会把密钥写入发布包、SQLite 或日志；显式的 `.stage6_env.sh` 配置优先。更换密钥后完整重启服务。

## 启动与访问

在开发机使用 Node 22 在 `frontend` 执行 `npm ci`、`npm run build`。将同一提交的后端和 `frontend/dist` 一起发布到项目内的 `deployment/releases/<commit>`，将 `deployment/current` 设为该版本。项目 venv 需安装 `waitress==3.0.2`、`supervisor==4.3.0`。

沿用阶段六项目的 `.stage6_env.sh`。首次部署使用 `evaluation.backup` 备份阶段六状态库，并恢复到本机盘的 `IVIF_CAMPUS_RUNTIME/state`。从发布版 `backend` 运行 `python -m evaluation.deployed_catalog <阶段六状态根目录> <项目>/deployment/samples.json`，核对并生成已部署样本清单。将 `用户名:密码文本的 SHA-256 摘要` 保存到 `deployment/auth.sha256`，权限设为 0600。旧版仅含摘要时，用户名为 `ivif`。密码原文由部署者保管。变更凭据后通过 Supervisor 重启 Web 进程。

服务器登录后执行以下命令。服务器重启后可用同样命令恢复进程。

```bash
export IVIF_REMOTE_ROOT='<已部署项目的绝对路径>'
export IVIF_CAMPUS_RUNTIME='<本机磁盘上的项目专用目录>'
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" start
```

脚本还支持 `status`、`stop`、`restart`、`restart-worker`、`logs web` 和 `logs worker`。完整 `restart` 会重启 Supervisor，使服务重新读取代码版本及当前数据发布链接；只重启 worker 不会刷新 Web 进程的环境变量。项目与运行根目录由账户独占，权限均为 0700。Web 监听服务器的 `127.0.0.1:18080`。在本机建立 SSH 隧道后，浏览器打开 `http://127.0.0.1:18080`。

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18080:127.0.0.1:18080 <SSH别名>
```

有旧的代理转发冲突时，用 `-F none` 并显式提供主机、SSH 端口和身份文件。关闭 SSH 客户端会断开浏览器访问，可以重新连接。

## 数据与备份

阶段七首次部署时只开放与阶段六冻结运行对应的 12 个验收样本。当前 `deployment/current-data` 已切换到完整数据发布；历史运行仍按原始清单摘要读取，不会被新清单改写。LLVIP 只开放融合和 IQA。运行会冻结数据清单与原生 SAM 摘要。

完整数据发布使用 `python -m scripts.package_full_assets` 生成五个逐数据集 ZIP、元数据 ZIP、完整样本清单和摘要文件。资产包括全部测试范围的红外/可见光图像、现有标签、MTFusion 需要的 SAM 输入和数据目录清单；不包含模型权重与 IQA 缓存。本次发布含 20,049 个图像/标签/SAM 资产和 8 个目录/索引文件。生成后先运行 `python -m scripts.verify_asset_release <包目录> <包目录>/release-manifest.json`，它会校验 ZIP 和清单内全部 20,057 个文件的摘要。

通过 SSH 将包中的每个 ZIP 和 `release-manifest.json` 上传到远端临时目录。服务器使用 `python -m scripts.install_asset_bundle <ZIP> <release-manifest.json> <候选目录>` 按数据集逐包校验并安全解压；单个 ZIP 完成后即可删除远端临时副本以控制磁盘峰值。元数据 ZIP 最后安装。随后执行 `python -m scripts.verify_asset_release <候选目录> <release-manifest.json>`，并在临时环境变量指向候选 `data`、`catalog`、`auxiliary` 的情况下重新构建完整部署清单，与包内 `deployment/samples.json` 做对象级比较。五份 catalog、所有标签和 SAM 尺寸均通过后，原子切换 `deployment/current-data` 到 `deployment/data-releases/<release-id>`。

代码发布放在独立的 `deployment/releases/<release-id>`，包含后端和同版 `frontend/dist`。先准备代码和数据候选版本，再连续更新 `deployment/current` 与 `deployment/current-data` 链接，最后运行 `campus_service.sh restart`。健康检查失败时将两个链接还原到旧目标并再次完整重启。不要覆盖旧数据目录或历史运行产物。

新建评测页按运行环境列出 CPU 和可用 GPU；没有可用 GPU 时仍可选 CPU。运行详情可查看逐样本指标、融合/源图、检测框与分割掩码；导出包括汇总和逐样本 CSV、逐类指标、检测匹配、分割混淆矩阵、配置快照及含样本图像证据的 HTML 报告。

### 长时间全量运行超时

`IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS` 控制一次已登记模型的完整推理请求上限，默认 1,800 秒；`IVIF_WORKER_RUN_TIMEOUT_SECONDS` 控制 worker 对一次评测的上限，默认 7,200 秒。全量数据集应按模型吞吐和指标耗时设置更长的值，并确保 worker 上限大于模型推理上限且为后续指标留出时间。修改服务器 `.stage6_env.sh` 后使用 `campus_service.sh restart` 让 Web 与 worker 重新读取配置。LLVIP val 共 3,463 张，融合与 6 项 IQA 共 62,334 条逐样本指标；它仅运行融合和 IQA。

本次全量运行在服务器 `.stage6_env.sh` 中将两个上限分别设为 21,600 秒和 28,800 秒（8 小时），随后完整重启服务。LLVIP AdaFusion 的 CUDA 推理用时约 7 小时 28 分钟，在新的上限内完成。生产部署应根据模型、指标、设备和数据规模配置上限；切换代码发布时不要覆盖运行环境文件。

备份前等待队列清空并停止服务，从发布版 `backend` 运行 `python -m evaluation.backup backup <本机状态根目录> <NAS备份文件.zip>`。将备份恢复到空目录并核对 SQLite 和文件摘要后可重新启动。更新发布版前保留上一版本与备份，回退时恢复 `deployment/current` 的原链接并启动服务。

## 2026-12-03 验收记录

- 已部署运行代码 `fbefd1d` 及该版本对应的 Vue 源码构建产物。SQLite 在服务器本机 ext4 磁盘上运行，实查 journal mode 为 WAL。
- 本机 Edge 经 SSH 访问。匿名请求返回 401，认证后首页、健康接口、13 个历史运行的 CSV 和 M3FD 检测证据可读取。验证五个数据集共 12 个已部署样本，API 拒绝缺失样本及 LLVIP 检测请求。
- 网页提交 FMB 运行 `3c571b96bc264a1499482b3e6d0f518a`。`cuda:8` 上产生两张可读取的 PNG 和 36 条成功的融合/IQA 记录，CSV 可下载。
- 关闭 SSH 隧道后 Web 进程保持原 PID。重连并重启 worker 后，EN 运行 `0eac2f9213374aee833a794dc010a918` 成功。验收备份含 124 个文件，SHA-256 为 `abbc8137af676b7a6dea428a1decedabf92f70bf08422df6a935b2a668e68384`。空目录恢复通过完整性验证，状态计数为 15 成功、1 部分成功，与在线库一致。重启后从本机复查健康接口及 GPU 结果。
- 已部署版本通过 66 项后端回归，另有 3 项样本清单回归通过。本机 Node 22 安装锁定依赖并构建通过。

## 2026-12-04 完整数据与功能修复记录

- 当前代码链接 `deployment/current -> releases/full-data-2026-12-04-r3`，数据链接 `deployment/current-data -> data-releases/full-data-2026-12-04-r1`。上一版 `releases/demo-auth` 仍保留回退。完整发布清单 SHA-256 为 `2C72DF53EF1AEF99571CCAE2196BBD62A3D7E3A222169B884CC6DF38061C1E70`。
- 服务器复核通过 20,057 个发布文件：M3FD 2,695、LLVIP 10,589、FMB 1,960、MSRS 1,805、DDL-12 3,000 个图像/标签/SAM 资产，另有 8 个目录或索引文件。部署 inventory 共 7,115 个带范围键的样本条目；标准评测按 M3FD/FMB/MSRS/LLVIP 的完整 val 与 DDL-12 完整 test 去重后为 5,989 个样本实例。服务器 inventory 和服务 API 的各范围计划数、已部署数、双源数及任务标注数相符，所有开放范围均报告完整。DDL-12 的 15 个退化条件各有 100 个样本。M3FD 与 FMB 原生协议需要的 SAM 辅助输入覆盖也经逐样本尺寸和摘要检查。
- 当前 API 可列出 M3FD val/test 各 385，LLVIP val 3,463、test 100，FMB val/test 各 280，MSRS val/test 各 361，以及 DDL-12 test 1,500。直接请求未部署样本仍被拒绝。LLVIP 在完整 inventory 下仍只支持融合/IQA；DDL-12 只支持 IQA。匿名 readiness 返回 401，使用部署凭据认证后返回 ready。服务发现 CPU 与 `cuda:0` 至 `cuda:8` 九张 GPU。
- 本轮实际 GPU 验收运行 `5667ef5435c14a8a975f35c1b19fd6c0`：FMB val 的 `00043`、`00044` 使用 MTFusion `cuda:8` 原生同时生成融合图和分割掩码，原尺寸均为 800 × 600。每张图得到 12 项融合指标、6 项 IQA 和分割 mIoU，共 38 条逐样本指标均成功；分割有效像素 960,000，mIoU 为 `0.5314411235540782`，738,570 个像素分类正确。融合图、预测掩码和真值掩码均能通过详情 API 读取。
- 该运行的 CSV 导出数据行数：逐样本指标 38、汇总指标 19、逐类结果 15、混淆矩阵 225。HTML 报告 HTTP 200，大小 2,587,188 字节，含 10 张内嵌图和分割混淆矩阵。历史接口共 18 条运行记录（17 成功、1 部分成功）；服务重启后历史摘要仍可读取。
- 代码 r3 中补齐了运行时依赖的 8 个 `backend/examples/model_packages` 示例模板。完整后端测试在服务器项目 Python 环境执行，74 项通过；本机 Node 22 的生产构建通过，Playwright 选择流程 1 项通过（跨页多选、清空、模式切换、全范围不带陈旧样本键、CPU/GPU选项及 390 px 窄屏）。服务脚本语法检查通过。未认证拒绝和认证后 ready 均已复核。
- 初始 3,773 文件候选目录逐文件字节核对确认与正式发布重复，已删除重复候选及上传临时文件；活动数据发布和历史运行未删除。服务端恢复备份仍沿用 2026-12-03 验收记录中的空目录恢复证据，本轮未再次执行备份恢复演练。
- **未完成项：** 尚未对 5,989 个样本实例执行全量推理。整集吞吐、排队进度、峰值显存与暂存空间、中断续跑、长任务超时策略、全数据集报告和恢复演练需单独安排验收。数据“完整可选且可预检”不代表已经完成全数据集模型推理。

## 2026-12-04 收尾跟踪

- **全量运行进度：** FMB val 的 MTFusion 原生分割整集运行 `07bb6fcc21794c32ad53dd9ffd67f688` 已成功，280/280 张、5,320/5,320 条融合与 IQA 指标成功；有效分割像素 134,400,000，mIoU `0.6359619537145332`，耗时约 13 分 28 秒。此前 20 张 FMB 吞吐运行 `14a967e630c74dac99f771abc8762611` 约 190 秒。
- **队列状态：** M3FD val 的 MTFusion 原生检测整集运行 `29b2886f75584d0595f66bad38e0cd9f` 正在服务器处理；MSRS val 的 AdaFusion + 默认 MSRS SegFormer 运行 `9ccdb99cbdf64f2184618fd088afc7cd` 已排队。此时 LLVIP val 和 DDL-12 test 全量运行还未提交。上述任务使用 CUDA 0 请求；处理期间不重启 worker。
- **运行资源：** 检查时服务器 `/var/tmp` 文件系统剩余约 29 GiB，磁盘占用 94%。其余 GPU 的占用由其他作业产生；全量结束后仍需记录本项目实际显存峰值、暂存空间和耗时。
- **结果包实现：** 工作区新增单一 ZIP 导出，含运行与配置快照、全部可用 CSV、任务结果、离线 HTML、证据索引及逐文件 SHA-256 清单；用户最多选择 6 个样本源图、融合图、标签和预测结果。该代码目前尚未发布到线上 r3 服务，需待发布后再以真实运行复核浏览器下载。
- **本轮回归：** 当时将后端源码和模型包示例复制到服务器临时目录，在项目 Python 3.10 环境运行 `unittest`，76 项通过；本机 Node 22 生产构建通过；Playwright 样本选择与结果包下载回归 2 项通过（约 21 秒）。回归本身未修改 SQLite 历史记录。此后的 r5 发布与真实检测/分割包验证见下方最终记录。
- **后续收尾：** 后续已提交 M3FD、FMB、MSRS、LLVIP 和 DDL-12 对应全量任务；M3FD 原生、FMB 原生和 MSRS 级联已完成，其他级联及 IQA 队列状态见下方最终记录。ZIP 导出已部署并以 M3FD/FMB 真实运行验证；中断续跑与恢复演练仍未完成。

## 2026-12-04 最终收尾实测

- **代码发布：** `deployment/current` 已原子切换到 `releases/full-data-2026-12-04-r5`，数据仍为 `full-data-2026-12-04-r1`。发布包 SHA-256 为 `7cae85232321ed65d555073926cab2f79b50f155fcb34652ee42cf9caea13a44`；后端报告模板和前端入口文件分别与本机 SHA-256 一致。匿名 `/api/health/ready` 返回 401，认证后返回 ready。Web PID 为 971476；worker PID 仍为 46063，未因代码切换而中断任务。
- **检测报告修复：** 逐样本 CSV 的 `target_index`、`prediction_index` 与 `class_id` 是字符串。r5 在 HTML 模板边界将其安全转换并检查索引范围，未改变 CSV/API 格式。服务器 Python 3.10 环境运行后端回归 **77 项通过**；Node 22 生产构建通过，样本选择和 ZIP 下载 Playwright 回归 2 项通过。
- **真实结果包：** M3FD MTFusion 整集运行 `29b2886f75584d0595f66bad38e0cd9f` 的 `00048` 导出成功，ZIP 4,494,738 字节、包含 17 个摘要校验成员；离线报告含检测匹配明细和 IoU，证据含融合图、IR/VIS、检测预测和真值框。FMB MTFusion 整集运行 `07bb6fcc21794c32ad53dd9ffd67f688` 的 `00043` 导出成功，ZIP 2,938,491 字节、包含 16 个摘要校验成员；离线报告含分割矩阵与有效像素说明，证据含融合图、IR/VIS、类别掩码和真值。两包所有 manifest 成员均通过长度和 SHA-256 复核。
- **运行历史：** 当前 26 条记录中有 24 条成功、1 条部分成功和 1 条失败；阶段验收记录仍保留，当前接口没有把用户评测与验收运行分开筛选。
- **已完成整集：** FMB val 的 MTFusion 原生分割 280/280，`samples.csv` 为 5,320 行，15 类、225 格混淆矩阵，134,400,000 有效像素，mIoU `0.6359619537145332`；AdaFusion+SegFormer 280/280，5,320/5,320 指标成功，同为 134,400,000 有效像素，mIoU `0.5628843054460566`。M3FD val 的 MTFusion 原生检测 385/385，7,700 行、2,958 个真值框，mAP@0.50 `0.9098425367515613`，mAP@0.50:0.95 `0.6272843667254938`；AdaFusion+YOLO 385/385，7,700/7,700 指标成功，2,958 个真值框，mAP@0.50 `0.882144178845722`，mAP@0.50:0.95 `0.6187967567783321`。MSRS val 的 AdaFusion+SegFormer 361/361，6,859 行，九类结果，110,899,200 有效像素，mIoU `0.7779261032934823`。
- **DDL-12 全量结果：** Pixel average IQA 运行 `96ffee146b574a3490c1bc37b04b3996` 成功处理 1,500 张，`samples.csv` 中 9,000/9,000 条记录为 `ok`，失败和未定义均为 0。15 个条件各 100 张，汇总 CSV 有 96 行（6 项指标的总体与按条件汇总）。总体 NIQE 5.601341、BRISQUE 28.724745、MUSIQ 40.568496、CLIPIQA+ 0.331653、TRES 40.921992、PIQE 35.310690；IQA 实际设备为 `cuda:0`。
- **LLVIP 全量运行：** 原运行 `1e801ec87d9b46a489459bdbefb2860b` 已失败，3,463 张样本的 62,334 项逐样本指标均失败。失败记录显示模型进程达到固定 1,800 秒推理上限；不能将该运行计为完成。当前队列空闲，等待部署可配置的长任务超时后重新提交。
- **队列与资源：** 当前没有正在运行或排队的任务，Web 与 worker 均在运行。worker 的单次运行超时配置尚未设定，默认 7,200 秒；模型推理超时默认 1,800 秒。远端 `/var/tmp` 最近核查约有 28 GiB 可用空间（约 94% 已用）。LLVIP 重跑后需记录耗时、实际显存与磁盘峰值、逐图状态和完整分母。

## 2026-12-04 长任务与最终恢复验收（r6）

- **代码与服务：** `deployment/current` 指向 `releases/full-data-2026-12-04-r6`，数据链接仍指向 `data-releases/full-data-2026-12-04-r1`。r6 发布包 SHA-256 为 `f79d7b439407b75c33eba2e182c9930dd63fdcae8ae39cd753b993bed59ffaa2`。Web 与 worker 使用服务器 Python 3.10 CUDA 环境及本机盘状态目录；运行期间未重启 worker。LLVIP 结束后运行队列为空。
- **全部标准范围：** M3FD、FMB、MSRS、LLVIP 各自完整 `val` 与 DDL-12 完整 `test` 的 5,989 个去重样本实例均完成全量评测。已有整集记录包括 M3FD 原生 MTFusion 与 AdaFusion+YOLO，FMB 原生 MTFusion 与 AdaFusion+SegFormer，MSRS AdaFusion+SegFormer，以及 DDL-12 IQA；LLVIP 仅执行融合和 IQA。人群计数没有接入。
- **LLVIP 全量实测：** 运行 `840723e7545143208a15cac55d3ccbc5`，AdaFusion 在 `cuda:0` 处理 LLVIP `val` 的 3,463/3,463 张，使用固定种子 12345。运行从北京时间 12:44:48 到 20:13:10，约 7 小时 28 分钟，状态 `SUCCEEDED`。`samples.csv` 有 62,334 个唯一的样本/指标组合，12 项融合指标与 6 项 IQA 各 3,463 条；全部为 `ok`，失败、未定义和无穷值均为 0。`summary.csv` 有 18 行，每项分母均为 3,463。共生成 3,463 张融合 PNG，合计 6,747,278,912 字节；没有检测、分割或计数结果，符合 LLVIP 策略。
- **指标执行设备：** 融合模型请求设备为 `cuda:0`；传统融合指标沿用 CPU 实现，共 41,556 条记录；六项深度 IQA 在 `cuda:0` 执行，共 20,778 条记录。单张真实 LLVIP 图的六项 IQA 均可完成。指标初始化/模型缓存告警未导致评测失败。
- **全量结果包：** 以 LLVIP 样本 `010001` 通过实际工作台 ZIP 接口导出，HTTP 200，压缩包 7,971,383 字节，12 个成员中 11 个受 manifest 校验；全部 11 个成员的长度和 SHA-256 均一致。包内有完整 62,334 行逐样本 CSV、18 行汇总、约 1.65 MB 离线 HTML，以及所选样本的 IR、VIS 和融合图。没有下游任务文件；这是 LLVIP 仅融合/IQA 的预期结果。结果包只携带用户选择的样本证据，不会把 3,463 张融合图重复打包。
- **资源采样：** GPU0 采样 2,479 次，观测到的全局峰值显存为 11,827 MiB、利用率峰值 100%；服务器 GPU 为共享设备，这些全局读数不等价于本次运行独占显存。`/var/tmp` 采样 295 次，最低剩余空间为 15,779,094,528 字节（约 14.7 GiB）。采样结束后临时空间恢复；所有融合图正式保留在运行目录。
- **回归：** 将最新工作区测试文件复制到服务器隔离目录，以 r6 后端和项目 Python 3.10 环境运行，79 项后端测试全部通过。此前已通过 Node 22 生产构建和 2 项 Playwright 选择/结果包测试。当前历史共 27 条：25 成功、1 部分成功、1 失败；失败项 `1e801ec87d9b46a489459bdbefb2860b` 是 1,800 秒旧上限下的 LLVIP 尝试，作为历史记录保留，不计入全量成功结论。
- **备份与恢复：** 队列清空后停止 Web 和 worker，备份 `/var/tmp/ivif-evaluation-lailihao103/state` 到 NAS `deployment/state-backups/workbench-state-2026-12-04-r6.zip`。归档 8,694,953,148 字节、8,583 个受摘要保护的文件，SHA-256 为 `705333579b3c7ebb468051228516ea91c569ed93222a4fb7b38d7ac545fca77f`，文件权限为 0600。恢复到此前不存在的独立目录时，工具逐项验证全部摘要并通过 SQLite `integrity_check`；恢复库含 27 条运行（25 成功、1 部分成功、1 失败），LLVIP 运行仍为 `SUCCEEDED`，`samples.csv` 62,334 行、融合 PNG 3,463 张，抽样融合图 SHA-256 与在线状态完全一致。演练目录已在路径与“目录为空”双重检查后清理；正式 NAS 备份保留。Web 和 worker 随后重新启动，均为 `RUNNING`，匿名 readiness 返回预期的 401。

本节 r6 实测为最新运行状态。上方 r5 记录保留为当时的发布与故障排查历史，其中“LLVIP 全量失败”和“等待长任务配置”等内容已被本节的新运行结果取代。2026-12-04 备份与空目录恢复演练已完成；服务已恢复运行。

## 2026-12-06 工作台完整性复核与部署（ec37ff9）

- **发布与回退：** `deployment/current` 已原子切换至 `releases/workbench-2026-12-06-ec37ff9`，其源码提交为 `ec37ff9`；原 `full-data-2026-12-04-r6` 发布及 `full-data-2026-12-04-r1` 数据目录继续保留。新版本采用服务器 Python 3.10 虚拟环境。SQLite 保持 WAL，启动时仅按兼容迁移新增 `runs.progress` 列；29 条运行历史、结果目录、数据、模型与 IQA 缓存均保留。部署前队列为空；部署后 Web、worker 均为 `RUNNING`。
- **完整清单：** 认证 API 返回五个数据集，所有发布范围均标为完整：M3FD val/test 各 385、LLVIP val 3,463 与 test 100、FMB val/test 各 280、MSRS val/test 各 361、DDL-12 test 1,500。LLVIP 仅开放融合/IQA，DDL-12 仅开放 IQA；DDL-12 15 个条件各 100 张。此处核对的是完整可选范围，不表示本轮重新运行模型。
- **认证与校园网：** 服务器本机 readiness 的匿名请求返回 401，演示账号认证后返回 200/ready。开发机通过 SSH 将 `127.0.0.1:18080` 转发到服务器同一回环端口；Playwright 用 Chrome 打开实际线上页面并完成认证流程。服务没有绑定校园网网卡，需保持 SSH 隧道后访问 `http://127.0.0.1:18080`。部署后 Web PID 为 4000125；worker 手动重启后 PID 为 4043919，两个进程均恢复 `RUNNING`。
- **回归：** 在服务器 Python 3.10 项目环境的隔离副本完整运行 **88 项后端测试，全部通过**，包括租约过期回收、真实子进程退出与重试发布。Node 22 下 Vue 类型检查和生产构建通过；Mock API 选择/ZIP 测试 2 项通过；真实服务器工作台浏览器测试 4 项通过，覆盖 CPU M3FD 两样本级联、LLVIP 任务限制、五图离线报告和比较/窄屏导航。OpenSpec 变更验证通过。
- **CPU 真实运行：** 认证浏览器评测生成 M3FD val 两样本 `38207f16a83a453ab511ccf6c5de9cc7` 与 `a85f6412837d44439c661175a6b954c8`，样本为 `00048`、`00736`，CPU Pixel average + 默认 YOLO 级联均成功产生 EN 与 mAP@0.50；最终完整浏览器套件使用运行 `a85f...` 并验证检测目标数 11。新建记录已被运行用途接口单独归入 evaluation；原 27 条旧记录仍显示为 historical，未改写其历史用途。
- **现存结果包：** 经本机校园网隧道从 FMB AdaFusion+SegFormer 运行 `308e9f01473f46cbb1164cd2d64abb3c` 下载 `00043` 结果包，2,503,504 字节；ZIP 有 16 个 manifest 成员，逐成员长度与 SHA-256 检查全部通过。真实浏览器的离线 HTML 下载后断网打开，摘要、逐类分割、有效像素和内嵌图检查通过。
- **全量评测边界：** 2026-12-04 的五数据集全量 GPU 结果仍保持有效，本轮未重跑 5,989 个去重样本实例，也未重复执行耗时约 7.5 小时的 LLVIP。此轮 CPU 仅以 M3FD 两样本证明 CPU 推理/下游/指标完整链路；整集 CPU 吞吐和同一冻结样本 CPU/GPU 数值对照尚未专项测试。
- **历史状态：** 当前 29 条运行中 27 条成功、1 条部分成功、1 条旧失败；27 条旧记录按 `historical` 筛选，新增的两个 CPU 浏览器验收运行按 `evaluation` 筛选。任务与完整数据发布未因本轮回归而重算。
- **待人工验证：** 尚未邀请 3 位首次使用者完成无指导上手任务；此项需参与者观察，自动化不能替代。除这项易用性研究和上述非必需的整集 CPU 对照外，当前代码、真实数据访问、线上结果读取/下载、worker 恢复与校园网隧道均有本轮或历史实测。

## 2026-12-06 指标与任务图像可视化更新（a2cdde0）

- **发布：** `deployment/current` 原子切换至 `releases/workbench-2026-12-06-a2cdde0`，旧版 `workbench-2026-12-06-ec37ff9` 保留用于回退。后端包和 Vue `dist` 与提交 `a2cdde064c79aa607f0ebc7259858b4905a4a407` 一致；上传包 SHA-256 在服务器与本机匹配。数据链接、模型、缓存、状态库及历史运行目录未变更。
- **状态核对：** 切换前队列为空；切换后仍无排队或运行中的任务。SQLite 中 30 条记录保持为 28 成功、1 部分成功、1 失败。部署没有新建评测运行或修改历史结果。切换后 Web PID 为 `188270`、worker PID 为 `188271`，均为 `RUNNING`。
- **功能验证：** 指标分布详情显示直方图和小提琴图，兼容运行可比较并下载 SVG；运行详情页顶部直接提供检测/分割样本浏览，含原尺寸检测叠加图、预测/真值分割掩码、JSON/PNG 下载；结果 ZIP 和离线报告含所选样本的任务图像证据。
- **回归：** 当前代码版本在服务器隔离副本中通过 **92 项后端测试**；本机 Node 22 的 `npm run build` 通过。使用 Chrome 经本地 SSH 隧道针对实际服务器运行详情与比较页执行 Playwright **2 项，全部通过**，覆盖结果证据浏览/导出、小提琴图、跨运行排名和窄屏导航。未运行会登记模型并新建评测运行的 E2E 用例，以保持生产历史不变。
- **认证和访问：** 服务 readiness 经服务器认证检查为 HTTP 200，匿名请求为 HTTP 401；本机通过 `127.0.0.1:18080` 复核相同结果。当前隧道命令：`ssh -F "$env:USERPROFILE\.ssh\config" -N -L 127.0.0.1:18080:127.0.0.1:18080 10358`；保持该 SSH 进程运行后，在浏览器访问 `http://127.0.0.1:18080`。演示登录名和密码均为用户指定的 `lailihao`。

## 2026-12-13 数据目录 r2 发布与恢复记录

- **生产链接：** 代码继续使用 `deployment/releases/workbench-stage2-catalog-2026-12-13-r1`；数据链接 `deployment/current-data` 切换到 `deployment/data-releases/full-data-2026-12-13-stage2-catalog-r2`。原数据 r1 与代码 release 均保留，可供回退。
- **新增目录：** 生产 API 当前列出 11 个数据集。新增 test/val 范围为 FLC-Rural test 4,173、RoadScene test 221、TNO test 48、VIFB test 21、AIRST-CS test 368、NII-CU MAPD val 900。原有范围及指标限制不变：M3FD val/test 各 385、LLVIP val 3,463/test 100、FMB val/test 各 280、MSRS val/test 各 361、DDL-12 test 1,500。新增目录开放融合/IQA；LLVIP 仍仅融合/IQA，DDL-12 仍仅 IQA，计数不开放。
- **样本与协议：** 认证后的校园隧道 API 对 15 个数据范围均返回预期分母；M3FD 开放融合/IQA/检测，FMB/MSRS 开放融合/IQA/分割。NII-CU MAPD、AIRST-CS、FLC-Rural 保留检测标签但当前只开放融合/IQA。未经清单部署的样本仍由 API 拒绝。
- **数据库备份：** 切换前生成 SQLite 在线备份 `deployment/state-backups/runs-before-dataset-catalog-r2-2026-12-13.sqlite3`，SHA-256 `6dc092368c17ce8c70ea79efbb02fd55e21352cc5bc906abbf94088202dda26a`。副本恢复到临时空目录并通过 `PRAGMA integrity_check`；恢复副本有 27 条运行、3 个已发布融合算法和切换前的 1 个版本化数据集行，生产库在切换后有 6 个版本化数据集行。基础五数据集仍走旧版目录兼容路径。
- **服务状态：** 切换后 Web 与 worker 均为 `RUNNING`，运行历史 27 条（25 成功、1 部分成功、1 失败）未发生变化。经本机 SSH 隧道实测：匿名 `/api/health/ready` 为 401、认证 readiness 为 200/ready、首页为 200、数据集 API 返回 11 项。保持 SSH 进程运行后，在浏览器打开 `http://127.0.0.1:18080`，演示账号为 `lailihao`。
- **恢复说明：** 切换脚本 `deployment/validation/stage2-catalog-20261213/code/cutover_stage2_datasets_r2.sh` 在发布过程中失败时会自动切回 r1 并只撤销本次添加的数据目录行。发布后如需人工回退，先确认队列空闲，停止 `deployment/current/backend/scripts/campus_service.sh`，将 `current-data` 原子切回数据 r1，再用同目录 `merge_stage2_datasets_r2.py` 设置 `IVIF_CATALOG_PROMOTION_MODE=rollback` 精确移除本次添加的 5 行，最后启动并核验服务。**不要在新版本已经产生运行后直接覆盖生产 SQLite**；备份用于灾难恢复，日常回退应保留之后新增的运行历史。
- **运行范围：** 新目录发布复用了已做过的来源清洗、全量清单核对和隔离指标验收，没有为每个数据集重跑模型。TNO、VIFB、RoadScene、AIRST-CS、NII-CU MAPD 已有隔离 18 项全范围结果；FLC-Rural 完成了生产 API 和 Pixel Average 真实 CPU 单样本 18 项 smoke。样本可选范围不等于每个算法已完成整集评测。

## 2026-12-14 训练来源与过期节点 token 修复（004b975）

- **版本与数据安全：** 代码 `004b975` 已推送 `main`，发布包 SHA-256 为 `5bbaebbc10933ecbddc33c90e7954cd39f8888d5e14300a1c01b2651747677e4`。通过 SSH 上传至 NAS `deployment/releases/workbench-token-training-004b975-2026-12-14-r1`，服务器摘要匹配后解包，并原子切换 `deployment/current`。数据链接、模型、权重、状态库、历史运行目录和缓存未改动；旧代码发布仍保留。
- **切换安全：** 发布前通过 `/api/runs?status=RUNNING` 与 `QUEUED` 确认共享队列为空。切换后 10358、10343、10354 上 Web、CPU worker 与健康 GPU workers 均为 `RUNNING`；三节点认证 readiness 返回 HTTP 200/ready。
- **训练声明：** 生产目录返回 AdaFusion—DDL-12、MTFusion—M3FD/FMB/RGBT-CC；M3FD YOLO、FMB SegFormer、MSRS SegFormer 分别绑定对应训练数据，角色标记 `downstream_baseline`、输入域 `fused_image`。没有提供训练划分的包保持 `split=null`；Pixel average 继续标记 `untrained`。
- **令牌回归：** 对三节点分别发送已失效测试 Bearer，均收到 HTTP 403、JSON code `node_token_invalid`，响应没有 `WWW-Authenticate`。前端只对该错误码刷新节点配置并重试一次；Playwright 的旧 token → 新 token 重试回归通过。常规未认证网页保留 Basic 首次访问挑战，带演示凭据访问 `/new` 返回 HTTP 200。
- **校园隧道：** 本机 18080、18081、18082 分别转发到 10358、10343、10354；三端 readiness 均返回 HTTP 200/ready。部署页 HTTP GET 成功。无头浏览器本地 smoke 未能启动，因本机没有 Playwright Chromium 二进制；不把端口检查说成人工浏览器目视检查。
- **无推理改动：** 队列确认为空后未提交新评测；此次只执行健康、认证、目录与模型声明 API 检查。

## 2026-12-06 测试模型登记与记录清理

- **融合模型：** 工作台可选融合模型现为 AdaFusion、MTFusion、Pixel average，共 3 项。注销了重复小写登记 `adafusion` 和一次性登记“像素平均 · 工作台验收”。这两条登记与保留模型共用 `adafusion`、`pixel_average` 包，因此没有删除 NAS 上的共享代码和权重文件。
- **下游模型：** 继续保留 M3FD YOLO、FMB SegFormer、MSRS SegFormer 三项默认任务评测器；它们属于检测/分割模型，不出现在融合模型选项中。
- **历史记录：** 删除上述两条重复融合登记关联的 5 条小样本验收运行、5 条预检快照及其 5 个运行产物目录。其余 25 条运行保留，状态为 23 成功、1 部分成功、1 失败；保留模型关联的历史记录、评测结果、数据、权重和指标缓存未改动。清理用的临时 SQLite 副本和隔离目录在验收后移除。
- **清理后验收：** Web 与 worker 重启后均为 `RUNNING`；认证 readiness HTTP 200、匿名请求 HTTP 401。通过 `GET /api/model-packages` 和前端融合模型筛选核对，融合选项恰好为 AdaFusion、MTFusion、Pixel average；被删运行的详情接口返回 HTTP 404。
