# 资产目录和数据接入阶段验收记录

2026-12-15 更新：官方 BTIFD v2 的 30 对 LWIR/VIS 测试图已发布并完成整集验收。当前状态见[算法与数据集收尾验收](ALGORITHM-AND-DATASET-CLOSEOUT.md)。

初始记录日期：2026-12-09；阶段二生产验收：2026-12-13
代码基线：`a4324278efdc014983fa9c6184ead4e4f4def797`，含本阶段未提交改动。
隔离验收数据库和候选数据位于 `评测系统/运行产物/阶段8/local-validation`；生产状态变更与核验记录见下文。

## 当前验收状态（2026-12-13）

- 数据获取遵循“优先官方 test-only；体积可控且测试成员可可靠映射时，才允许短暂暂存全量包并只保留测试集；几十 GB 或明显挤占容量的全量包跳过并记录”的规则。不把训练/验证文件传到服务器或保留在运行目录。
- NII-CU MAPD 的早期 900 样本单次运行确实因 1,800 秒超时失败；之后分批重跑已完成 900/900 样本、16,200/16,200 项融合/IQA 均成功，900 张融合图及汇总 CSV 均存在，详见下方“2026-12-13 NII-CU MAPD 全量完成核验”。早期失败与连接中断记录只描述当时观察，不代表当前运行状态。
- BTIFD 官方 V1 页面显示单个约 151 MB RAR，属于可控体量，但官方论文的 30 张 test 样本尚未映射到归档成员。2026-12-13 下载没有产生可验证本地文件；下载目录与常见临时目录也未发现归档或部分文件，因此未解包、未留存、未计入新增数据集。只有在官方 test 成员映射可核实后才继续。
- 按用户要求，数据扩展目标为约 6–8 个常用、非重复测试集。本阶段选择的 6 个新增数据集已于 2026-12-13 发布到生产目录；BTIFD 等仍待核实来源或测试划分的候选没有下载或发布。
- 新导入发布现在会把来源特有目录规范为 `paired-modalities-v1`：`<scope>[/<condition>]/{infrared,visible,labels}/<sample>.<ext>`。清单和内容版本哈希记录布局版本，发布只拷贝清单引用的评测样本。既有 manifest 与历史运行保持原样兼容。
- 数据导入的通过标准改为：对完整官方评测范围执行一次配对、尺寸、标签、摘要和来源清洗；发布后做真实样本 smoke；每种评价器/数据路径选代表数据集做完整指标评测，不对每个新增数据集重复全量推理。
- 本轮最终回归：后端 `unittest discover` 162/162 通过；前端 `npm run build` 通过；`openspec validate expand-algorithm-dataset-catalog --strict --no-interactive` 返回 valid。OpenSpec 埋点上报因网络 DNS 不可达出现警告，但验证命令退出码为 0。

## 2026-12-13 生产数据目录发布与校园网验收

- **部署位置：** 生产代码仍为 `deployment/releases/workbench-stage2-catalog-2026-12-13-r1`；`deployment/current-data` 已原子切换至 `deployment/data-releases/full-data-2026-12-13-stage2-catalog-r2`。旧数据 release r1 保留。新增五个规范化 manifest，既有五个内置数据清单和 FLC-Rural 版本未改写；候选图像通过 hardlink 复用，不重复复制既有图像。
- **新增生产清单：**

  | 数据集 | 范围 | 样本数 | 版本 SHA-256 | manifest SHA-256 | 开放指标 |
  |---|---:|---:|---|---|---|
  | FLC-Rural | test | 4,173 | `5873fac22253126c906c4c44e7c3f30ba9cf69f0d64f407065039ce01797cb59` | `84c0127d86a007932b2d4559010e31e4523ddc3dc4caab336d43a4beb7c47b82` | 融合、IQA |
  | RoadScene | test | 221 | `c6eb2dd1fcc31a899c4c9bcfd1c464a0380b9b9b80b58ebbf47d74447a98af72` | `f372aa2301d0c08bd1dee4a37a7fe96605fd102ccf04565f4d3c6583565f446e` | 融合、IQA |
  | TNO | test | 48 | `8f16955d1c7a44988784dbfe606da568514bb721997a1dd5a04e24af9412702f` | `d6f97e443a88a2714444dc6395f13e1777eea926e74bf00280b624e789758784` | 融合、IQA |
  | VIFB | test | 21 | `e46a192bc6f784029aeb22799d55684bdacd4502ddf832e72fedfe450daa6c1d` | `54fa2e2512022f4befe81939991a7ae8494ab6fe8d6f7942e14f580781e1cf13` | 融合、IQA |
  | AIRST-CS | test | 368 | `f59ebfb08a6d63f5591c46017213376e3e460877b5d79d9ecf3d17b4305b0d42` | `a5e06a5a7a0e20ea4eab7dee831579633306870a9ba716448089df2986b65ed8` | 融合、IQA |
  | NII-CU MAPD | val | 900 | `b46911f38124874f3ad8298aa1e063093c20fd805cace2829f5f87523d91beca` | `aeca4238167f29eef15e4b66f6a242301e3570e2db10adf8c365b7340a555f5a` | 融合、IQA |

- **全目录与任务协议：** 认证 API 返回 11 个数据集。新增六个范围及其配对、标签、SAM/源文件清单均通过服务器 inventory 校验；五个迁移候选共 3,484 个新增文件 hardlink，现有 release 文件共 32,579 个 hardlink。LLVIP 仍仅开放融合/IQA，DDL-12 仅开放 IQA；M3FD 保持融合/IQA/检测，FMB 和 MSRS 保持融合/IQA/分割。人群计数未实现。NII-CU、AIRST-CS 与 FLC-Rural 的检测标注保留供审计，但当前没有匹配的检测器/类别协议，不开放检测指标。
- **算法目录：** 正式融合算法版本仅保留 AdaFusion、MTFusion、Pixel Average 三项；AdaFusion 和 MTFusion 的训练来源为 `unknown`，Pixel Average 是无需训练的无参数基线。三者均可按兼容的测试协议比较，结果保留训练来源说明。M3FD YOLO 与 FMB/MSRS SegFormer 继续作为独立下游评价器。
- **备份与恢复：** 切换前 SQLite 在线备份位于 `deployment/state-backups/runs-before-dataset-catalog-r2-2026-12-13.sqlite3`，SHA-256 为 `6dc092368c17ce8c70ea79efbb02fd55e21352cc5bc906abbf94088202dda26a`。备份在临时空目录恢复副本中通过 `PRAGMA integrity_check=ok`；恢复副本保有 27 条既有运行、3 个已发布融合算法和切换前的 1 个版本化数据集行。生产库切换后含 6 个版本化数据集行；旧式内置五数据集清单仍按原有兼容路径提供。回退目标数据 release r1 仍保留。恢复演练未覆盖训练图像或重新推理。
- **生产服务：** Web 与 worker 均为 `RUNNING`；切换后历史仍为 25 成功、1 部分成功、1 失败，共 27 条，没有新增评测或改写历史。演示凭据认证后 readiness 为 HTTP 200、首页为 HTTP 200；匿名 readiness 为 HTTP 401。本机 SSH 隧道访问复核返回相同结果，并能读取全部 11 个数据集及其 API 样本分母。
- **指标验收边界：** TNO、VIFB、RoadScene、AIRST-CS、NII-CU MAPD 的 18 项逐图评测已在隔离环境全范围完成；FLC-Rural 在生产版本上完成真实 CPU 单样本 18 项验收。目录上线没有触发其余数据的全量重新推理；样本“可选且可预检”不代表已对该范围所有模型完成整集运行。
- **切换与回退：** 远端脚本 `deployment/validation/stage2-catalog-20261213/code/cutover_stage2_datasets_r2.sh` 在切换失败时会停止服务、恢复旧数据链接、只删除本次新增的五个目录行并重新启动服务。验收后如需手动回退，保持队列为空并停止服务，将 `current-data` 指回 `full-data-2026-12-13-stage2-catalog-r1`，用同目录的 `merge_stage2_datasets_r2.py` 的 rollback 模式移除这五行，再启动并验证 API。不要在产生新运行后直接用预切换数据库覆盖生产库；应保留新运行历史并按 release 行精确回退。

### 当前只读复核（2026-12-13）

- 经 SSH alias `10358` 连接 `cp-2`，只读检查确认 `deployment/current` 指向 `workbench-stage2-catalog-2026-12-13-r1`，`deployment/current-data` 指向 `full-data-2026-12-13-stage2-catalog-r2`；`campus_service.sh status` 返回 Web 和 worker 均 `RUNNING`。未重启服务或更改服务器文件。
- 实时 readiness：匿名请求 HTTP 401，使用演示账号认证后 HTTP 200。认证 `GET /api/datasets` 返回 11 个数据集、15 个范围；各数据集的分母和开放协议与本文发布表一致：M3FD 385/385（val/test，融合/IQA/检测）、FMB 280/280（val/test，融合/IQA/分割）、MSRS 361/361（val/test，融合/IQA/分割）、LLVIP 3,463/100（val/test，融合/IQA）、DDL-12 1,500（test，IQA）；FLC-Rural 4,173、RoadScene 221、TNO 48、VIFB 21、AIRST-CS 368（均为 test，融合/IQA）；NII-CU MAPD 900（val，融合/IQA）。未部署样本仍受冻结 inventory 限制。
- 认证 `GET /api/model-packages` 返回 6 个已发布可用包：3 个融合算法 AdaFusion、MTFusion、Pixel Average，加 M3FD YOLO、FMB SegFormer、MSRS SegFormer 三个独立下游评价器。API 名单没有将隔离 AI 导入候选混入普通评测选择。数据 release 的实际 `data` 树中未发现名为 `train` 的目录；该检查与 API 中仅含 `val`/`test` 范围相互印证。本次检查没有创建评测运行，也没有改动生产 SQLite、数据、算法或服务。

## 已实现的通用能力

- SQLite 增量增加算法版本、数据集版本和资产后台任务目录；旧模型记录、schema-v1 数据清单及历史运行读取路径保留。
- 数据集导入先校验配对、尺寸、标签、样本范围和显式排除项，产出清洗报告；发布时校验摘要并复制到不可变版本目录，支持下架和重新发布。
- `/api/admin/algorithms`、`/api/admin/datasets` 和数据集后台任务接口与前端管理页已接入。普通评测列表仅显示已发布且协议兼容的数据集/算法。
- 新增算法/数据集管理页和引导导入页；`npm run build` 已通过。
- Windows 下针对数据路径长度增加了短临时发布目录。TNO 适配脚本将样本键改为“来源场景目录 + 稳定哈希”，避免运行 worker 在长版本路径下丢失文件。
- 数据清洗报告改用扁平的完整摘要文件名，避免 Windows 深层临时目录触发路径长度限制；下载接口仍回退读取旧的分层报告路径。
- 像素平均参考包 CPU 推理改用 NumPy，严格保留逐像素整数平均向下取整；CUDA 路径继续使用 PyTorch。此改动允许在没有 PyTorch 的受控 CPU 环境中验收融合指标。

### 兼容基线

- 保留的工作台接口包括 `GET /api/metrics`、`GET /api/datasets`、`GET /api/datasets/<id>/samples`、`GET /api/model-packages`、`POST /api/model-packages`、`POST /api/runs/preview`、`POST /api/runs`、运行状态和 CSV 接口；另有历史运行、证据、报表和比较接口。
- 内置数据集协议仍为 `m3fd`、`llvip`、`fmb`、`msrs`、`ddl-12` 的 schema-v1 清单。版本化数据集发布写入 `versions/<dataset>/<sha256>.json`，仍维护 active manifest 供旧入口读取。
- 数据库采用增量建表；历史 worker `runs` 表字段通过 `ALTER TABLE` 补齐，不重建原有运行记录。`backend/tests/test_workbench.py::test_legacy_read_only_history_without_progress_column_remains_readable` 检查无新进度列的旧历史仍可读取。
- 本地验收使用隔离数据库，不复制或修改生产 SQLite。生产数据集、模型和运行历史的准确快照见下面的 2026-12-09 只读核对记录。

### 2026-12-09 生产兼容基线（只读 API 核对）

通过已认证工作台 API 只读记录当时的生产状态；本次核对没有更改服务器数据库、服务或数据链接。五个发布数据集及范围摘要如下：

| 数据集 ID | 清单 SHA-256 | 发布范围和可评任务 |
|---|---|---|
| `m3fd` | `d112b9a78624221dbd2ad2dfbe4a545a66ad55d1b59d934f0dc63ac9a1f2bc50` | `val`、`test` 各 385；融合、IQA、检测 |
| `llvip` | `68d253682d8715e6466c43d3025d8f51e15c8012d3b54e96bfc5a36d8f772227` | `val` 3,463、`test` 100；融合、IQA |
| `fmb` | `3018787b23dc12c4fc918adf31756af64da974d0c52bc948ee053aef8c0deb1c` | `val`、`test` 各 280；融合、IQA、分割 |
| `msrs` | `74f5a4d49721df57cbcb919e00bc79704ad9395a325e4e590bc377b4e13b5cb1` | `val`、`test` 各 361；融合、IQA、分割 |
| `ddl-12` | `82ac7c66d1141dbfb5a2b6eb511d8cab7bdeddce48edbb92b1a11282e9997ea1` | `test` 共 1,500，15 个退化条件各 100；仅 IQA |

当时已登记的模型版本（完整 model ID 为内容摘要）：

| 用途 | 模型包 | model ID |
|---|---|---|
| 融合 | AdaFusion (`adafusion`) | `a58c25ac839b90d5f8f1bf36004eec77a2fe0add26d6005bf6f3e826b6e66bdd` |
| 融合 | MTFusion (`mtfusion-sam-directory`) | `700926174640c261e3e7588ad3ca513326142e7f592c3af922feeaa24c08723a` |
| 融合 | Pixel average (`pixel_average`) | `746b876a7c11d74ebc3a0e349457715c53c655fc97a7dc7c4def759f4fbf5842` |
| 检测评测器 | M3FD YOLO | `2c5f2033e5d07902bc0c98bc8a72bd6442e2b9731839cf24590457ee11f10b4e` |
| 分割评测器 | FMB SegFormer | `f6a6efb191e254b4bc35da65cfc0edc8c246882d36acda7a1ae914a717b5fe99` |
| 分割评测器 | MSRS SegFormer | `08ae686905becaf8a31560201a7fd7568b76dfc768ace1dd12a6c817cb763723` |

生产运行历史 API 返回 26 条记录：24 成功、1 失败、1 部分成功；用途为 historical 24、evaluation 1、acceptance 1。路由基线见上方接口清单；历史兼容回归为 `backend/tests/test_workbench.py::test_legacy_read_only_history_without_progress_column_remains_readable`。以上快照用于迁移核对，不会把旧模型或历史评测改写成新增版本。

## 新数据集真实验收

| 数据集 | 来源、清洗和范围 | 系统导入/运行结果 |
|---|---|---|
| TNO v2（静态场景配对子集） | [Figshare 官方条目](https://figshare.com/articles/dataset/TNO_Image_Fusion_Dataset/1008029)，源归档 SHA-256 `7aa2ae534a36d71698a0c88f2cce17fc4b595521959fa4bf053469d817f32190`。57 个候选中保留同场景、同尺寸的 48 对：Athena 19、DHV 3、tank 1、Triclobs 25；7 个缺模态配对和 2 个尺寸不一致的样本逐项排除。 | 数据版本 `8ee220c2583d2109bdc96e574528d3134c841a4b61d017f1cabd2c3b22725fc1`，清单摘要 `3d877a844322c3eac05e28feb6ba459a80a5c3b0c3f7c46d3f738dd135ec59d7`。真实 API 校验和发布成功；像素平均 CPU 运行 `95090b0981d245fba07dfc3d18846aec` 成功，48 张融合图、12 项传统融合指标 × 48 张，共 576 条有限成功记录。 |
| VIFB 21 对测试集 | 作者仓库提交 `22b2ea9d91499cc5962d9bdcae9c290270f0fade`。输入目录 IR/VIS 按文件名一一配对，21 对全部通过解码与尺寸检查。作者说明图像来源混合于互联网和融合跟踪数据，并可用于研究，要求引用 VIFB、被引用的数据来源及 INO 页面；仓库未提供独立的图像数据许可声明，因此保留为本地研究评测副本，不进入 Git 或公开下载包。 | 数据版本 `cf2ac7055cfccc4859a9538027262f31e086c301c237b163da95fd0597ca8642`，清单摘要 `036e15b0fc690379402a5238362545e3e58a4617a0676bedc7d9309b66cfd331`。真实 API 校验和发布成功；运行 `a92d5d1ad1f54be6976f01ce27e6a8db` 成功，21 张融合图、12 项传统融合指标 × 21 张，共 252 条成功记录。 |
| RoadScene | 作者仓库提交 `ab71420f8fc96396eeb97eecf3694909b3feb656`。核对后使用 `cropinfrared` 与 `crop_LR_visible`：两侧均有 221 个图像键，全部尺寸一致。额外的 `thumbs.db` 被图像扩展名白名单忽略。`crop_HR_visible` 每张均为放大尺寸，不用于融合输入。 | 数据版本 `302452fea97fc99804b2e3a25bd1118326136ab80e3331b485b976b3a6327e62`，清单摘要 `a17fb2ef38ed8aaa41fcf7ef1566c91fdf006154975b62a777239a2c0536c4ca`。API 校验、发布成功；CPU 运行 `a6d8a7c3438949e4b4500824a232da1e` 成功，221 张、2,652 条传统融合指标记录全部 `ok`。图像来源于 FLIR 视频，不能视作独立 FLIR 域样本。 |
| NII-CU MAPD `rgb-t/val` | [NII-CU 官方数据页](https://www.nii-cu-multispectral.org/)，下载的带标签归档 SHA-256 `922bdb8f48b41f016496d0a1b406c5ddc26f3582c441eac14ccdad036d11d265`，CRC32 与 ZIP64 数据描述符一致，`unzip -t` 全部通过。仅提取官方验证划分；按 VIS 原始分辨率处理热红外图，900 对因采样网格不同按双三次插值调整尺寸（长宽比误差均不超过 1%），并保留原图/准备图摘要及变换谱系。 | 准备对摘要 `61cd192996b85baa526ca576a6335181475366fd56f9dedb60f20de6bf25ea3b`；900/900 对、0 排除、0 校验问题，保留 793 张有框图像、2,298 条标注。隔离发布版本 `0cec1d339be6fa33dc003895223e5364d6149313a7a319f20e61c1a703846c7a`，清单摘要 `89a30a2d06e6797ea5b734fd53a6d7a133f9b1b2b7999cb9eccad2870a9c8adf`。Pixel average `cuda:0` 烟测 `flight3_frame17271`、`flight3_frame17281` 成功生成 2 张融合图和 36/36 条融合/IQA 结果，耗时 158.382 秒。后续审计确认全量运行 `n691052a6` 的 16,200 条逐图指标全部因 1,800 秒推理进程超时失败，未产生融合图；这次失败不计为全量验收。航拍检测标签暂保留但不开放检测指标，因为当前检测评价器类别/坐标协议不兼容。 |

三次成功运行均使用 `device=cpu`、可信的内置像素平均模型和 worker。12 项传统融合指标共处理 290 个样本，生成 3,480 条成功逐样本记录；VIFB 和 TNO CSV 下载 API 已回读核验（576 / 252 行），RoadScene 运行文件中的 2,652 条记录全部成功。按 SHA-256 对三组导入图像做跨集精确重复检查，发现 0 个相同字节文件；这不能排除经过裁剪、缩放或重新编码的视觉重叠。运行融合图、CSV、清洗报告和源映射未进入 Git，保存在阶段八运行产物目录。数据源说明见 [VIFB 官方仓库](https://github.com/xingchenzhang/VIFB)、[RoadScene 作者仓库](https://github.com/hanna-xu/RoadScene) 和 [Figshare TNO](https://figshare.com/articles/dataset/TNO_Image_Fusion_Dataset/1008029)。

NII-CU 的测试数据、导入副本、SQLite 状态和图像结果保存在服务器隔离目录 `deployment/validation/phase2-datasets/nii-cu-mapd-20261209/`，未同步生产清单或服务；2 样本烟测报告保留在 `work-smoke-20261209-v3/smoke-acceptance-report.json`。2026-12-12 的只读审计确认全量运行 `n691052a6` 已终止失败：900 个样本的 18 项指标全部失败，原因一致为模型子进程超过 1,800 秒，900 项融合图产物均为空。官方说明的授权为 CC BY-NC-SA 3.0，数据页也说明 RGB 与热红外由作者配准；由于源分辨率不同，本次为评测清单增加了显式尺寸重采样步骤，不能将准备图表述为未经变换的源图。

## AI 算法接入真实样本验收：MMIF-CDDFuse

2026-12-09 在服务器隔离验证目录中完成 DeepSeek + LangGraph 算法导入、适配脚本自纠错和真实 GPU 推理，未改生产服务、数据库、模型列表或清单。算法源自本地原生 `MMIF-CDDFuse-main`，入口 `test_IVF.py`，权重 `CDDFuse_01-31-12-57_m3fd.pth`，用户声明训练来源 `M3FD/train`；冻结验收使用 M3FD `test/00002`，避免把同一训练范围当成泛化测试。

| 核验项 | 结果 |
|---|---|
| AI 结构化导入 | `import-17-langgraph`；共 8 轮 agent 运行、14 次工具调用、38,902 个源码字符。隔离导入 ID `3d7639fbdd634249ab6afc68ad7e6abb`，最终候选模型 ID `c002a5901c6c92117f9c5791cdeace92efbf4da4925e0c3533fcba37414463d3`。 |
| 自纠错链路 | 前两次试跑分别发现 DataParallel 设备落到 `cuda:0` 和 checkpoint 前缀不一致；agent 修改生成适配器后第三次通过。主权重 SHA-256：`9d9195d553ed3135a157c722173c78019ef022733be94053c9f49809b0898139`；最终适配器 SHA-256：`a0b5e25d633af94a5043eda6c3a81dbfe95847c514fd683ccf317fdc6c97b46e`。 |
| 实际推理 | `cuda:6` 对 M3FD `test/00002` 成功生成 1024×768 RGB 融合图。EN=`6.910433852292368`；传统融合 EN 按指标实现使用 CPU。 |
| 独立对照 | 同设备、同权重、同源图调用作者 `test_IVF.py`，将结果与适配器输出解码为数组对照：尺寸均为 `768×1024×3`，差异通道/像素均为 0，PSNR 为正无穷。PNG 压缩字节不同不影响像素一致性。 |
| 目录与版本 | 已验证并登记为隔离目录版本 `mmif-cddfuse-m3fd-train-acceptance@c002a5901c6c`，状态 `PUBLISHED`；model ID `c002a5901c6c92117f9c5791cdeace92efbf4da4925e0c3533fcba37414463d3`。服务器隔离包 `code_sha256=09a371a354d9a327813cc2b58cd952a29f5c0fcf18cdd15a479735e29e7e2b3e`、权重 SHA-256 `9d9195d553ed3135a157c722173c78019ef022733be94053c9f49809b0898139`；适配器已复制到本地只读验收资产并重新计算出相同源码目录摘要、权重摘要和适配器摘要。 |
| 边界 | 这证明 AI 适配执行与作者输出一致，且已在独立验证目录登记版本；不代表其它 checkpoint/数据集、完整 M3FD 测试范围或生产工作台发布已通过。对照图保存在 `评测系统/运行产物/阶段8/algorithm-intakes/MMIF-CDDFuse-comparison/`；服务器隔离报告在 `deployment/validation/stage2-ai-import-20261209-mmif-cddfuse/acceptance-report-r2.json`。 |

算法本地目录盘点和其余接入顺序见 [算法目录接入盘点](ALGORITHM-CATALOG-INVENTORY.md)。

复现入口：

```powershell
cd backend
python scripts/prepare_tno_dataset.py `
  --archive "<资产目录>/downloads/TNO_Image_Fusion_Dataset_v2.zip" `
  --staging-root "<资产目录>/staging" `
  --output-name tno-v2-compact
python scripts/prepare_vifb_dataset.py `
  --source-root "<资产目录>/downloads/VIFB-source" `
  --staging-root "<资产目录>/staging" `
  --output-name vifb-prepared
python scripts/prepare_roadscene_dataset.py `
  --source-root "<资产目录>/downloads/RoadScene-source" `
  --staging-root "<资产目录>/staging" `
  --output-name roadscene-prepared
```

复制好的 `dataset-import.json` 可在数据集管理 API 中提交验证和发布。评测命令须在已登记数据目录和模型目录的隔离状态库中执行；当前记录中的库不是服务器 Stage 6 数据库。

## 本轮验证状态

- 数据导入 API、后台 worker、版本清单、活动目录和 CSV 下载均有实际运行证据。
- 本地环境是 Python 3.13；可用依赖包括 Flask、SQLAlchemy、NumPy、SciPy、OpenCV、Pillow 和 scikit-image。**没有 PyTorch、torchvision、PyIQA 或 IQA 权重缓存**，因此本轮仅完成 12 项传统融合指标，未运行 NIQE、BRISQUE、MUSIQ、CLIPIQA+、TRES、PIQE。
- Docker Desktop Linux 引擎在检查时返回 `dockerDesktopLinuxEngine ... Access is denied`。像素平均验收显式使用已有 `trusted-local` 模式；不得将此环境描述为容器隔离或服务器部署验收。
- TNO 首次验收发现临时 worker 路径过长，35 张图片无法准备；修短样本键后发布了新数据版本并全量复跑成功。旧失败/部分运行留在隔离验收数据库中，用于问题追溯，不计入通过结果。

## 2026-12-11 后续验收续记

- OpenSpec `expand-algorithm-dataset-catalog` 严格校验通过（1/1）；本轮验证后 OpenSpec 的 PostHog 遥测因 DNS 不可用而失败，未影响规格校验结果。`git diff --check` 无空白错误，前端 `npm run build` 通过（Vue TypeScript 检查及 Vite 生产构建）。
- 当前本机 Python 3.13 未安装 `pytest`，且本地 pip 缓存中没有 pytest 相关 wheel，因此无法在此环境重跑全部后端 pytest 套件；资产目录、AI 和 LangGraph 测试模块也因 Flask、SQLAlchemy、`langchain-core` 未安装而无法导入。通过 Python `unittest` 对数据清洗器执行了 11 项回归：FLC-Rural 2、NII-CU MAPD 3、TNO 4、VIFB 2，全部通过。此结果不替代全量后端回归或真实图像全量运行。
- FLC-Rural 的官方 `test_ir` 压缩包 SHA-256 与官方 `SHA256SUMS.txt` 一致；`test_rgb` 文件仍只有 1,282,478,664 字节，少于 Zenodo API 记录的 1,519,383,989 字节。断点续传遇到 TLS 主机名校验错误（Schannel `SEC_E_WRONG_PRINCIPAL`）；未关闭证书校验，也未将不完整压缩包交给清洗器。因此 FLC-Rural 仍是待接入候选，未发布、未计入新增数据集数量。
- 历史观察：NII-CU MAPD 的 900 样本运行曾显示约 370/900 张正在生成；随后一轮只读 SSH 检查连接中断，无法当时确认最终报告。该历史观察已被后续分批运行和全量报告核验取代，不能用来描述当前状态。
- 本轮没有修改服务器生产服务、生产数据库、活动数据集清单或模型绑定；服务器验收被 SSH 可达性阻塞。任务 5.1（更多算法包发布）、5.2（至少 10 个新增数据集）、5.4（服务器部署）仍未完成；因此不归档本 OpenSpec 变更。

## 2026-12-12 NII-CU MAPD 分批续跑进度

- 该节记录本轮较早的一次观察：Stage6 隔离进度当时累计完成 31 个 10 样本批次，310/900 个样本、5,580/5,580 条逐样本指标成功；不是当前进度。
- 本轮通过只读 SSH 检查确认进程命令使用 `cuda:0`、`--include-iqa --resume`，读取进度文件位于 Stage6 NII-CU 隔离目录。该分批运行仍不计为完整数据集验收，且此前 900 样本超时运行继续保留为失败审计记录。

## 2026-12-12 TNO、VIFB、RoadScene 深度 IQA 全量复跑

- 为避免一次请求把数百张图交给单个模型子进程造成 1,800 秒超时，在仓库增加了 `backend/scripts/run_dataset_metric_batches.py`：通过现有预检/API/worker 每次提交 10 张、固定模型与设备；逐批记录运行 ID、指标状态、融合 PNG 摘要和日志，支持校验配置后断点续跑，并合并逐图与汇总 CSV。脚本 3 项定向单元测试和 `py_compile` 通过。
- 通过隔离包同步 TNO（48 张）、VIFB（21 张）、RoadScene（221 张）清单、数据、像素平均模型和筛选后的 SQLite 到 Stage6 的 `deployment/validation/phase2-dataset-iqa-20261212/`。压缩包 SHA-256 `0591d3da2122ede0a12f63c91a952fb78b0844c5202ca9ecc82258acb0cb7791`，服务器重算一致。任务读取 Stage6 IQA 缓存，只在隔离副本写运行状态与图像，不变更生产数据库或部署清单。
- 2026-12-12 首个观察点：TNO `test` 已完成 2/5 批，共 20/48 张；360/360 项 EN、SD、SF、AG、MI、MSE、CC、PSNR、SCD、VIFF、Qabf、SSIM、NIQE、BRISQUE、MUSIQ、CLIPIQA+、TRES、PIQE 全部 `ok`，生成 20 张融合 PNG。两个批次耗时 65.502 秒与 63.340 秒。分批任务进程 `3538013` 仍在运行；后续将继续完成 TNO、VIFB、RoadScene，当前不计为三个数据集的全量 IQA 验收。
- 后续读取确认 TNO `test` 全量完成：48/48 张、864/864 条指标成功，CSV 为 864 个逐图指标行（加表头共 865 行），18 项指标全部覆盖，生成 48 张融合 PNG；按来源条件汇总的 CSV 也已生成。下载逐图/汇总 CSV 后，用本地冻结 manifest 与 `validate_metric_coverage` 独立复核，得到 48 张、18 项、864 行，状态为 `ok=864`。VIFB 随后全量完成：21/21 张、378/378 条 `ok`；其 CSV 也通过冻结 manifest 的独立 coverage/status 核验。RoadScene 随后全量完成：221/221 张、3,978/3,978 条 `ok`，生成 221 张融合 PNG；逐图 CSV 使用冻结 manifest 独立核验 221 个样本×18 项指标，全部覆盖且状态吻合。三份数据集的汇总及逐图 CSV 保存在本地 `运行产物/阶段8/local-validation/dataset-iqa-gpu-20261212/reports/`。
- RoadScene 验收报告确认请求设备 `cuda:3`、种子 `12345`、23 个批次全部成功。远端与本地副本 SHA-256 一致：逐图 CSV `9d48ae78d362aa6de6276a87baff1cf0a27f0e5eb71c3e52d596326d147b53f6`，汇总 CSV `5265bad0727b4215df57b4eff1fd208938c1a9f2f364c6e24e97921cfaa9bd15`，三数据集总报告 `e7e93b340c6115db4a2567e8d370d5564f0d307c26a3ce8cf9798716082b754b`。

## 2026-12-12 NII-CU MAPD 最新续跑观察

- 再次读取隔离进度 JSON，已确认 48 个批次成功、失败批次为 0；最后一个完整批次从样本偏移 470 开始，10 张图的 180 项融合与 IQA 指标状态均为 `ok`。截至此观察点，已完成 480/900 张、8,640/8,640 项指标，任务进程 `3167929` 仍在运行，余 420 张。完成批次不等于整份数据集验收通过。
- Text-IF 的 `simple_fusion.pth` 作者源码包正在同步到新的隔离验收目录。模型包含 609 MB 主权重；当前传输尚未完成，因此还没有 DeepSeek 调用、生成脚本试跑或模型登记结果。服务器端临时 API key 仅供该隔离流程读取，并在运行脚本退出时清理。

## 2026-12-12 MMIF-EMMA AI 导入与作者输出对照

本次在 Stage6 的隔离验证目录中真实执行了 DeepSeek + LangGraph 导入、纠错重试、常规 API/worker 提交和作者推理路径对照。服务器生产服务、生产数据库和正式算法目录未修改。

| 核验项 | 结果 |
|---|---|
| 源码与权重 | 本地源包 `mmif-emma-m3fd.zip` SHA-256=`1efb766537884701901aba4457055241a006fc8c49ad38a259921990a2cc46dd`；选择作者 M3FD 测试入口使用的 `model/EMMA.pth`，权重 SHA-256=`04e8f2cbc5cab7ae7c5c84303109b7c8ac3bf031d861a6b2d4819eee7ed94e1f`。训练数据和 split 未由源码/README 证明，声明为 `unknown`；系统可按兼容测试协议比较，并在分析中保留未知来源标记。 |
| AI 导入与自纠错 | DeepSeek `deepseek-flash`、prompt `import-17-langgraph`。首轮真实样本试跑把可见光 RGB 送入单通道编码器而失败；agent 根据 traceback 和 `Ufuser` 输入结构将模型输入改为可见光 Y 通道，第二轮通过。导入 ID `245b157955a44a4caa2ca55809b4ff16`，隔离模型 ID `c35fbcc5950068c83812c2fdad91c41136698b79d4c9829f7237f9ae86d3f456`。 |
| 系统运行 | M3FD `val/00048`，模型设备 `cuda:3`，标准 API/worker 运行 ID `5475dd3792154ae98c8b2b774083e1c8`。生成 1024×768 融合 PNG，EN=`6.648374275149335`；EN 是传统 CPU 指标，因此运行记录中的指标设备为 CPU 不代表模型在 CPU 推理。 |
| 作者输出对照 | 在可被作者脚本直接处理的 32 倍数尺寸分支上，用相同输入和权重复算。融合图解码尺寸均为 1024×768，786,432 个像素全部一致，最大通道差 0。系统图 SHA-256=`be7f42ceb14d4c5b9f0be5040cdb18e23c857a5a93a199f48583797593f0c8db`；作者参考图 SHA-256=`3a83ec01473293af15a6acaaea4e2fd6b454b78face316ce6421d2a146559260`。 |
| 结论边界 | **隔离 AI 导入、自纠错、常规运行与此样本作者输出一致性通过；未发布为普通用户可选算法。** 仅验收 M3FD `val/00048` 和 32 倍数尺寸路径；其它尺寸分块、FMB/MSRS checkpoint、完整数据范围和训练来源尚未验证。few-shot 示例不含权重。 |

验收文件、逐样本/汇总 CSV、源码适配器、输入 ZIP 与 PNG 保存在本地 `评测系统/运行产物/阶段8/local-validation/algorithm-intakes/emma-20261212/`；服务器副本位于 Stage6 `deployment/validation/stage2-ai-import-20261212-emma/`。其中 `acceptance-report.json`、`standard-run-report.json` 和 `author-comparison.json` 是本节的机器可读证据。

## 2026-12-12 继续核查

- Zenodo 官方记录页与官方 API 的 HTTPS 主机名校验均通过；记录/API 返回完整文件长度 1,519,383,989 字节，单字节探测返回 `206 Partial Content`。1 MiB API 范围测试成功，实测约 98 KB/s。主 RGB 文件续传到 1,291,450,564 字节后，对端在约 3 分钟传输后关闭 TLS 连接；另有按官方 `Content-Range` 保存的临时分段，未拼接、未视为已核验归档。必须在完整长度、ZIP 完整性和官方 SHA-256 全部通过后才能清洗。
- 之后验证并顺序追加了 4 个 3 MiB 官方记录页范围，HTTP 状态均为 `206`，每段 `Content-Range` 和 3,145,728 字节长度相符且连续覆盖 `1291450564–1304033475`；RGB 文件现为 1,304,033,476 / 1,519,383,989 字节（剩余 215,350,513 字节）。文件仍为不完整下载，未校验归档级 SHA-256/ZIP，也未交给清洗器或发布。
- 新增作者来源复核写入[候选登记表](DATASET-CANDIDATE-REGISTER.md)：KAIST 作者 README 同时列出 1.44 GB preview、36.32 GB full tar 与 MD5，但其 CC BY-NC-SA 4.0 / BSD-2-Clause 徽标不能单独确定图像归档适用条款；MFNet 作者页提供检测和分割数据下载入口，未列数据许可；PST900 作者 README 的 606/288 train/test 目录说明相互矛盾且未明确数据归档许可；DroneVehicle 图像/标注许可问题仍待作者答复。以上仍为候选，未下载或计数。
- 本次仅从候选来源确认元数据与获取入口，没有新增任何已接入数据集。服务器 SSH 仍不可达，NII-CU 900 样本最终报告无法读取，状态继续标为未知。
- 后续 SSH 调试读到服务器 OpenSSH 8.9 banner，但在等待 `SSH2_MSG_ECDH_REPLY` 时超时，尚未到用户密钥认证；本轮因此没有执行远端命令。
- 为 FLC-Rural 修正数据协议边界：保留并验证 `human/animal` YOLO 标签，但清单只开放 fusion/IQA，直到有匹配检测器注册。导入器现允许标签格式与可评测任务指标分开声明，同时仍拒绝“声明检测指标却没有 YOLO 标签”这类不完整协议。
- FLC 清洗器 2 项单元测试通过，相关 Python 文件 `py_compile` 通过。通过临时屏蔽仅用于该纯配置函数之外的 SQLAlchemy `run_store` 导入，在真实 `normalize_import_config` 上复核了“标签保留但只开放 fusion/IQA”与“无 YOLO 标签时拒绝 detection”两种分支。集成回归用例已加入资产目录测试，但当前本地环境缺 Flask/SQLAlchemy，无法在此环境运行该测试模块。OpenSpec 严格校验本轮仍为 1/1 通过。
- 随后恢复并完成 RGB 官方归档下载（本节较早的“文件不完整”描述是续传完成前的状态，现已被下一节的核验结果取代）。

## 2026-12-12 FLC-Rural 完整归档与系统导入验收

- 官方 Zenodo 文件 RGB `FLC-Rural_v1.1_test_rgb.zip` 共 1,519,383,989 字节，SHA-256=`97861d3d5e3be20b553440fc54e6fa531160bd40c00a88b5df33b515b79f4605`，与官方 `SHA256SUMS.txt` 完全一致；ZIP 有 4,174 项，`zipfile.testzip()` 返回无 CRC 错误。IR 归档 SHA-256=`51138420b6690d7b4aee647809ef75bc9e40056fcac48e824f1e9270c7be430f`，同样匹配官方值。所有下载均使用正常 TLS 证书验证，未绕过证书检查。
- 准备脚本生成 4,173 对官方 test 图像和标签，准备摘要 `d8445490ac6489439d59c68d5ee7f87260c1aba9bc714f285c7881c7674b3f48`；图像尺寸均为 `680×480`，4,173 张 16 位红外图按已声明量化映射生成 8 位图。共 7,913 个框（human 5,504、animal 2,409），4,173 对都有框。对齐标记 1,277 对；4,163 条残差有测量值，10 条缺测保留在样本分母，均值仅按有值的 4,163 条计算，为 7.7233 px。为支持缺测，清洗器现会单独输出测量数、缺失数并忽略空值计算均值；FLC 准备器 2 项测试和 `py_compile` 通过。
- 在隔离的本地 Stage 8 验收库中通过数据集管理 API 完成校验和发布：test `4173`、未解决问题 `0`、版本 `06b0ed086e8eb5606840027c079478a01469c1c06fbed04c8d5b6d132dd6993d`、manifest SHA-256=`44d5954ced80b494750e82f1a66aef3b4ba250e490bdf9ae593cda3ad5bf9bbe`。样本列表及图像预览 API 正常；发布协议为 `allowed_metrics=[fusion,iqa]`、YOLO 类别顺序 `[human, animal]`。请求 `map50` 被正确拒绝，标签保留没有意外开放检测。
- 用已登记 Pixel Average、CPU 和样本 `s15_000001` 经 API 预检、提交和 worker 完成一次真实运行，运行 ID `71ef5ecb88944340adbd48dae97be83d`；EN、SD、SF、AG、MI、MSE、CC、PSNR、SCD、VIFF、Qabf、SSIM 共 12 条逐样本结果全部 `ok`。图像预览为 480×339 的缩略 JPEG。
- 本机 venv 的 6 项 IQA 预检因缺少 `torch`、`torchvision`、`pyiqa` 失败；全套 fusion+IQA 预检明确返回这 6 项不可用。**本次只跑了一个样本的 12 项传统融合指标，不代表 4,173 样本全量运行，也不代表 IQA 完成。** 完整来源、图像、数据版本和运行仍仅在本地隔离验收目录，未同步校园网服务器。

## 2026-12-12 NII-CU MAPD 超时复核

- 通过只读 SSH 重新读取 Stage6 隔离目录 `phase2-datasets/nii-cu-mapd-20261209/work-smoke-20261209-v3`。此前 `n691052a6` 的 `samples.csv` 有 16,200 行，覆盖 900 样本 × 18 指标；所有行状态均为 `failed`，原因均为 `Trusted local model process timed out after 1800 seconds.`。`artifacts.json` 中 900 个样本的 `artifacts` 为空，确认没有生成融合图。旧记录中“约 370/900 正在进行”仅为当时观察到的中间状态，不能当作成功结果。
- 在 `accept_nii_cu_mapd.py` 中新增零起始样本偏移，并新增 `run_nii_cu_mapd_batches.py`，支持固定大小分批、成功批次跳过/失败批次重跑、配置冻结、逐批原子进度文件及最终逐样本 CSV/加权汇总 CSV。4 项定向单元测试与 Python 编译检查通过。
- 已将上述脚本同步到 Stage6 下 NII-CU 专用隔离验证代码目录。在空闲的 `cuda:0` 连续完成前 2 个 10 样本批次：20/900 张、360/360 项融合与 IQA 指标均成功，分别耗时 296.022 秒和 279.984 秒。余下 880 张由同一冻结配置、同一断点续跑任务继续执行；当时确认任务进程仍在运行。后续 140/900 进度见“分批续跑进度”记录。本次未改生产数据库、服务或正式部署清单。

## 2026-12-12 最新续跑与 Text-IF 接入验收

- NII-CU MAPD 分批任务在较早的只读 SSH 复核时有 56 个成功批次、0 个非成功批次，即 560/900 张图、10,080/10,080 项融合/IQA 指标成功；更晚的观察见本节续记。旧的一次性运行失败和历史 480/900 观察仍保留在上文，不作为当前结果。
- Text-IF 真实 DeepSeek/LangGraph 单样本导入通过，具体模型、权重、训练来源、EN、融合 PNG 和通用 sandbox 修复记录见 [AI 接入验收](AI-PHASE-VALIDATION.md)。可审阅产物位于本地 `运行产物/阶段8/local-validation/algorithm-intakes/text-if-simple-fusion-20261212/reports/`；模型与测试数据库仅保存在服务器的 `deployment/validation/stage2-ai-import-textif-20261212/`。
- AIRST-CS 的较早远端部分归档已删除；test-only 子包和清洗记录见本节 AIRST-CS 续记。上传完成前仍不计入已接入数据集。

## 2026-12-13 闭环状态（替代早期未完成记录）

本节之前的“尚未完成”状态记录了 2026-12-12 当时的 SSH 阻塞；次日生产服务器恢复连接后已完成下列闭环。按“约 6–8 个新增测试集”的修订目标，本轮六个新增集均已上线。早期状态只作为时间线保留，不再代表当前生产状态。

1. **数据选择：** 新增 FLC-Rural、RoadScene、TNO、VIFB、AIRST-CS、NII-CU MAPD 六个评测范围；KAIST 36.3 GB 全量包按用户要求跳过，BTIFD 因官方 test 成员映射待核实而未导入。范围和来源见[候选登记表](DATASET-CANDIDATE-REGISTER.md)。
2. **真实指标验收：** TNO、VIFB、RoadScene、NII-CU MAPD、AIRST-CS 的隔离 GPU 全范围 18 项指标运行完成；FLC-Rural 完成生产 API/worker 真实 CPU 单样本 18 项验收。无需为了目录导入重复执行全部模型推理。
3. **生产发布与校园访问：** 2026-12-13 切换至 `full-data-2026-12-13-stage2-catalog-r2`，认证 API 返回 11 个可用数据集和全部开放样本分母；经本机 SSH 隧道验证首页 200、匿名 readiness 401、认证 readiness 200。详细部署记录见上方“生产数据目录发布与校园网验收”。
4. **目录与算法：** 新数据版本使用 `paired-modalities-v1`；历史清单、模型和运行兼容保留。生产融合算法只发布 AdaFusion、MTFusion、Pixel Average 三项；前两者来源未知，Pixel Average 无需训练，均可按测试协议比较；其它 AI 验收模型不因此自动发布。
5. **后续范围：** 多服务器/GPU 调度、更多数据集和更多算法权重验证留在后续阶段，不阻塞本变更归档。

## 2026-12-12 AIRST-CS test-only 获取与清洗续记

- Mendeley 官方记录确认 AIRST-CS 为 CC BY 4.0，2,463 对 `640×512` 注册 RGB-IR 图像，scene-level 划分为 train 1,724 / val 369 / test 370，类别为 car、ship；官方建议按原 split 复现，见[官方记录](https://data.mendeley.com/datasets/xv8t5byb5y/1)。官方只提供包含所有 split 的总 ZIP；该总 ZIP 在用户提出测试集优先要求前已下载。之后仅筛选官方 test 成员。遵从后续的数据空间规则，今后几十 GB 或明显挤占容量的混合总包跳过并标记；体积、split 或测试文件映射无法核实时不下载；只有体积可控且测试文件可可靠识别时才临时筛选，并立即删除总包和所有非测试内容。
- 该记录只提供包含全部 split 的总 ZIP。总包曾在本地临时目录完整下载；只抽取官方 test 370 对和标签，生成 CRC 通过的 test-only 子包后，删除了 1,785,616,153 字节的总 ZIP、16 个范围分段，以及服务器上的 265 MB 旧部分文件。test-only 子包 SHA-256=`378d1cc3fadaa36bf797ede2fb18baf958d06dc77a8f0a7bb3ea7856d17f41c2`，562,844,918 字节，未含 train/val 成员。服务器隔离导入与摘要核对通过后，本地和服务器上的重复压缩包均已删除；当时隔离 workspace 留存筛选后的 368 个有效测试样本和评测产物；2026-12-13 随后另行发布规范化生产版本。没有训练/验证图像留存或传到服务器。
- 新增 `backend/scripts/prepare_airst_cs_dataset.py`，只将 test 范围写入子包；清洗器测试在本地与 Stage6 Python 3.10 均 4/4 通过，资产目录回归 8/8 通过（包括有效样本显式排除），导入/全量运行脚本 `py_compile` 和 CLI 启动检查通过。370 个图像对和 370 份标签均一一配对；标签在 IR/VIS 两目录逐文件字节相同，YOLO 类别/框范围有效；RGB 图像均可解码为 `640×512`。类别 ID 0=car、1=ship 经可见光框人工目视核对；官方页只列类别名，没有给出数值 ID 顺序。
- 两组 test 图像对为 IR 和 VIS 同时逐字节相同，但同一图像的标注框坐标略有不同：`001513/001735`、`001530/001752`。配置保留全部官方 test 源文件便于追溯，按确定性规则保留字典序较小 ID `001513`、`001530`，显式排除 `001735`、`001752`，故导入 manifest 预期为 368 个可评测样本。保留的标签源统计为 car 1,338 框、ship 785 框；排除理由、哈希与样本映射写入清洗报告。
- 数据集协议只开放 fusion/IQA，YOLO 标签保留用于审计；在登记 AIRST-CS 类别兼容的下游检测器前不开放检测指标。当前 test-only 子包正上传至 Stage6 `deployment/validation/phase2-datasets/airst-cs-20261212/` 隔离目录；尚未运行服务器清洗/发布、指标 smoke 或全量评测，因此仍不计入已接入数量。

## 2026-12-12 AIRST-CS 服务器隔离导入与 GPU smoke

- test-only 子包完整传入 Stage6 隔离目录并通过 SHA-256 核对：`378d1cc3fadaa36bf797ede2fb18baf958d06dc77a8f0a7bb3ea7856d17f41c2`，562,844,918 字节。远端子包 CRC 检查通过，1,113 个 ZIP 成员中没有 train/val 文件。导入后删除了本地与远端重复 ZIP，仅在隔离 workspace 保留测试图像和必要结果。
- 服务器通用数据集清洗与版本发布通过：官方 test 输入 370 对、清单有效 368 对、两组重复对显式排除，未解决问题 0；版本 `c7294e4941f3292e96780c1eb6aecde4e05ddd205ccace4d73fc39d493fe2727`，manifest SHA-256 `71899c23af98e19835bd47195ce3f331185ee4be2c743d58108893688911fcbb`。检测标签保留但因没有兼容检测器不启用检测指标。
- 使用隔离 Pixel Average（未训练模型）在 `cuda:3`、seed `12345` 对 test 样本 `000003`、`000009` 通过预检与真实推理；EN、SD、SF、AG、MI、MSE、CC、PSNR、SCD、VIFF、Qabf、SSIM、NIQE、BRISQUE、MUSIQ、CLIPIQA+、TReS、PIQE 共 36/36 行全部 `ok`，生成两张融合 PNG，耗时 31.45 秒。运行 ID `aacf1d3be`，模型 ID `bc0f60e5aaf1eed626d9263591d9ba952745094acf2bb742d6e9e73a87129394`。共享 IQA 缓存可读，PyTorch kernel cache 因目录不可写而停用缓存；不影响本次 36 项成功结果。
- 368 样本、18 项指标的全量分批 GPU 评测当时已启动，计划 6,624 行和 368 张融合 PNG；该历史记录的结束状态见下方全量验收续记。

## 2026-12-12 AIRST-CS 全量融合与 IQA 验收

- 在隔离 Stage6 workspace 使用已发布的 AIRST-CS test manifest、Pixel Average、固定 seed `12345`、`cuda:3`、batch size 10，运行官方 test 清洗后 368 个样本。37/37 批完成，生成 368 张融合 PNG；EN、SD、SF、AG、MI、MSE、CC、PSNR、SCD、VIFF、Qabf、SSIM、NIQE、BRISQUE、MUSIQ、CLIPIQA+、TReS、PIQE 共 6,624/6,624 行均为 `ok`，无失败批次。结果状态 `SUCCEEDED`。
- 汇总报告为 `reports/airst-cs-full-scope.json`；逐样本 CSV 为 `reports/airst-cs-full-scope-samples.csv`，SHA-256 `6f9a6cc4f9d62a2a58e0ef30ee887d93a25a8db63d548ea32e94030f60adecc6`；指标汇总 CSV 为 `reports/airst-cs-full-scope-summary.csv`，含 18 项指标。
- 新增 [独立产物核验脚本](scripts/verify_airst_cs_full_scope.py)，按冻结 manifest 重新核对 368 个样本顺序、37 个批次、样本×指标全覆盖、CSV 状态分布和 18 行指标汇总；并逐张读取 368 个 PNG 头，验证尺寸与报告尺寸一致、文件 SHA-256 与批报告一致。服务器运行结果 `VERIFIED`：368 samples、6,624 metric rows (`ok=6624`)、368 个融合 PNG、37 batches、18 个汇总指标；机器可读核验记录保存在隔离工作区 `reports/airst-cs-independent-verification.json`。此核验不只依赖批次数或任务的成功状态。
- 服务器和本地的重复 test-only ZIP 已删除；服务器隔离 workspace 只保留官方测试范围准备出的图像、清洗/版本清单、融合结果和 CSV/报告，没有训练/验证图或混合全量压缩包。AIRST-CS 标签仍只供审计，未启用检测指标。此结果计为一个已完成的隔离测试集评测验收，不代表已部署到生产数据集清单。

## 2026-12-13 NII-CU MAPD 全量完成核验

- 后续只读复核确认，分批重跑的最终报告状态为 `SUCCEEDED`：官方 `val` 900/900 样本、90 个批次、16,200/16,200 逐图融合/IQA 行全部 `ok`，GPU 为 `cuda:0`；批次产物记录 900 张融合图，逐图 CSV 和汇总 CSV 均存在。此结果取代早期单次运行超时和“仍在运行/状态未知”的历史观察。
- 保留原始失败记录用于审计，但当前验收结论按成功的分批运行报告计算。该指标运行是在隔离验证目录完成；随后于 2026-12-13 发布规范化生产版本，见上方当前生产验收。

## 2026-12-13 数据导入标准布局与轻量验收口径

- 用户明确数据集导入以官方评测范围为边界；源图像通常是红外/可见光配对，部分数据另有检测框或语义掩码。无需每次为每个数据集重复跑完整模型评测。验收口径已调整为：完整范围清洗一次、生成不可变清单、抽查真实推理；完整指标评测按不同评价器/数据路径选代表集合执行。
- `dataset_import.py` 现把任意映射源目录复制为 `managed/<dataset>/<version>/<scope>[/<condition>]/{infrared,visible,labels}/<sample>.<ext>`。manifest 写入 `storage_layout=paired-modalities-v1`，数据内容版本摘要包含该布局版本，以便后续可安全迁移旧布局。仅复制清单里的 IR、VIS、label 文件；源归档中的训练/验证文件及未引用文件不会进入发布目录。
- 新增目录规范测试覆盖源目录 `test/inf`、`test/vis` 和 `test/labels` 到发布目录 `test/infrared`、`test/visible`、`test/labels` 的转换，并检查 manifest 路径与磁盘文件一致。
- FLC-Rural 使用隔离 CPU 环境完成：PyIQA 0.1.17 的六项单图 smoke；Pixel Average API/worker 单图 18/18；全量流程首批 25 张共 450 项 `ok`。按更新后的口径，后续 CPU 批次已停止，进度文件标记为 `STOPPED_AFTER_FIRST_BATCH`（25/4,173），保留首批 CSV、25 张融合图及首批报告；不声称 4,173 张全量指标完成。
- D 盘本机仍约有 28.8 GB 可用空间，KAIST 36.3 GB 全量数据包继续跳过。BTIFD V2 官方单包约 159 MB，但 30 张 test 到 archive member 的映射未确认，且本次下载受 Mendeley 网页验证挑战阻止，没有保留任何数据文件。
- 截至本节记录时仍待服务器生产部署；随后于 2026-12-13 完成数据目录生产发布和校园访问验收，见文档前部的 r2 记录。
