# AI 接入与评测分析验收记录

## 2026-12-12：Text-IF DeepSeek/LangGraph 真实接入验收

- **真实链路通过：** 在 Stage6 的隔离验证根目录 `deployment/validation/stage2-ai-import-textif-20261212/`，经 DeepSeek `deepseek-flash` 与 LangGraph 一轮解析，生成适配器并在 `cuda:3` 对 TNO `test` 样本 `athena_images--2_men_in_front_of_hou-f92a49cbcd` 实际推理。EN 指标 `1/1 ok`，融合 PNG 为 625,851 字节、SHA-256 `81834f8a90273b451b53de36d62c99d1dde5eb0ed780e9d85ef73caa774469e2`。
- **模型登记：** 导入 ID `e2e324dc8f8e45fa821b8c4b53f1c397`；模型 ID `eb9d9cab29e81163a48f8983a3cf1beb2dd9da27a9367a5859db3f87789e95d9`；隔离目录算法 `text-if-simple-fusion`、版本 `eb9d9cab29e8`，状态 `PUBLISHED`，登记元数据为 `real-sample-accepted`。主权重 `pretrained_weights/simple_fusion.pth` SHA-256 `bb25aa4b09e3f83a1313091e96816cc9f31d39f3a940ff7a71d71fef71e9d29c`。源码未能证明训练数据，声明保留为 `unknown`；在测试协议兼容时可以比较，报告保留未知来源说明。
- **来源与复跑材料：** 原始算法包 642,704,264 字节，SHA-256 `310849d323a5cf02f712b2f52dac624ca867d3f72dfc72c733bef55daf2f635f`；将服务器已有 CLIP ViT-B/32 缓存以离线文件方式加入隔离包，缓存 SHA-256 `40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af`，最终包 SHA-256 `50f715deac6bcca7436ae372611511b2ffe09040bdf2ea8f759933fc5a9e6ac9`。自动报告、manifest、验证记录、逐图与汇总 CSV、融合 PNG 打包保存在本地 [Text-IF 验收证据](../运行产物/阶段8/local-validation/algorithm-intakes/text-if-simple-fusion-20261212/reports/text-if-acceptance-evidence.zip)，SHA-256 `25ca98735e555197c2cedfe28adc01701c7ef07d55959f959675054007c3b7eb`。
- **发现并修复通用缺陷：** 最初预检没有隔离 TNO 的发布记录；补充测试夹具后发现 AI 导入器建立临时试跑库时漏复制所选动态数据集的发布版本，造成 5 个候选都在真正推理前失败。`ai_import.py` 现按 smoke 所选数据集复制目录行和相关检测/分割模型登记；新增测试证明只复制被选中的数据集版本。服务器 Python 3.10 环境下 `test_ai_phase.py` 的 22 项测试全部通过，本机 `py_compile` 和 `git diff --check` 通过。本机全套测试仍因未安装 SQLAlchemy 无法导入。
- **有界失败记录：** 第一次执行因隔离测试数据库未带 TNO 发布行，在 API 预检时结束；第二次备注超出 512 字符限制，在 DeepSeek 调用前结束；第三次真实解析生成了 5 个候选，但同一 sandbox 数据集登记缺陷使其均在评测前失败。修复后新作业首轮通过，未再次消耗纠错轮次。临时 API key 文件在作业退出时由 `trap` 删除，结束后检查不存在；密钥内容未输出。
- 本记录只证明 Text-IF 的一张 TNO 样本和 EN 指标接入验收，不代表算法进入生产目录，也不代表其它数据集、全指标或全数据范围已完成。生产服务和生产 SQLite 未修改。

## 已通过

- DeepSeek `deepseek-flash` 实际返回合法 JSON。
- 独立原生像素混合程序通过真实 DeepSeek 生成适配器，在 Docker 中读取权重、评测 FMB `00043`、生成有效 EN 并登记到隔离模型库。验收导入 ID 为 `b1fb9d96e8db42ab92dac27472a6cd49`。
- 使用已有真实 FMB 运行生成一份 AdaFusion 单运行报告和两份交换 Ours 的 AdaFusion／MTFusion 对比报告。三份报告均通过事实引用校验，并可通过 Flask API 下载 JSON 和离线 HTML。历史快照仍按来源待核实展示。
- 本机全量回归 97 项通过，服务器隔离副本通过 95 项。新增的暂存包隔离标记回归已计入本机全量。前端生产构建通过，Chrome 选样和结果包回归 2 项通过。
- 校园服务器账号可以启动 Bubblewrap 并在隔离进程中使用 PyTorch CUDA。验证覆盖网络命名空间、凭据变量和项目环境文件不可见、真实 CUDA 张量计算。服务器的 Docker 守护进程拒绝该账号的访问。

## 原生算法验收

验收使用原生工程精简副本、用户确认的主权重和现有数据清单。AdaFusion 绑定 DDL-12 训练声明，MTFusion 绑定 M3FD、FMB、RGBT-CC 联合训练声明。试验使用独立状态库。

早期实测先后发现源码阅读预算、工程体积、原始提示文件、生成 JSON、原生模块导入路径、Windows 结果路径长度及隔离库的默认下游登记问题。已加入有界工具读取与 JSON 收尾、给 MTFusion 验收包补入原始提示文件，修正原生模块路径和结果复制路径，并让试跑库加载相同的下游登记。

完成条件仍是两份原生模型分别自动登记，使用两条原生路径及三条 AdaFusion 路径完成真实评测，并用作者输出独立核对。校园网发布与浏览器验收由 OpenSpec 的最后一项跟踪。

AdaFusion 的一次失败来自检查点内嵌的 `argparse.Namespace` 与 PyTorch 默认加载规则。MTFusion 的两次失败分别是生成参数缺少 `backbone`，以及原生 CLIP 构造尝试联网下载。保存的失败 CSV 位于工作区运行产物的 AI 接入验收状态目录。后续试跑使用受限的 Namespace 加载、离线 CLIP 及作者源文件中的 SAM 分支作为校验依据。

服务器验收目录为 `/var/tmp/ivif-ai-gpu.LSpfHf`。使用配套校验过的正式主权重、`cuda:7` 和种子 12345。AI 生成的 AdaFusion 候选产出了以下真实结果。首次试跑的暂存模型没有保留隔离标记，以下结果仅记作 GPU 功能证据。修复后的隔离验收单独记录。

| 路径 | 成功指标记录 | 任务结果 |
|---|---:|---|
| M3FD `00048`、`00736`，EN 和默认 YOLO | 6 | 11 个真值框，mAP@0.50 为 0.995，mAP@0.50:0.95 为 0.78536 |
| FMB `00043`、`00044`，EN 和默认 SegFormer | 4 | 960,000 个有效像素，mIoU 为 0.47617 |
| DDL-12 `llsn` 的 `010167`、`010189` | 12 | 六项 IQA 每项两条 |

隔离库的上述路径以运行链路为验收重点。M3FD、FMB 的其余融合与 IQA 指标及作者输出对照仍需完成。

修复暂存标记后，AdaFusion 的 M3FD 路径在 Bubblewrap 内用 `cuda:7` 复跑通过。两张融合 PNG 和 `task-results.json` 的 SHA-256 与首次试跑逐份一致。FMB 和 DDL-12 仍需在修复后的隔离执行路径上复验。

MTFusion 本机导入 `1273d50dd93a447899a591cf3e6909a1` 在完成离线加载修正后，仍因生成的 SAM 分支与正式检查点的参数键无法严格匹配而失败。服务器上的较早候选在 Bubblewrap 中仍尝试联网加载 CLIP，两张 M3FD 样本均失败。原生 M3FD 和 FMB 的数值对照未通过验收。生产发布维持待验收状态。

## 2026-12-07：DeepSeek 脚本自动修复与验收门

导入流程已扩展为最多五轮候选测试。每轮保留 DeepSeek 候选、验证阶段、设备、失败诊断和真实样本指标状态；失败时把具体错误与上一候选回传，要求模型保留未出错行为并定向修正。前端在任务运行中和结束后均展示各轮进度与诊断。手动重试会沿用历史尝试记录。

候选必须通过 Python 语法检查、Docker/Bubblewrap 隔离的能力描述、每个冻结真实样本的全部请求指标、完整融合图产物，以及所有声明原生任务上下文的样本验证。若算法声明了检测或分割上下文，试跑会自动补入对应任务指标（检测 `map50`、分割 `miou`）。只有全部通过，模型包才写入模型登记表；失败候选会删除，保留测试报告供修复和审查。隔离环境、设备、指标资源或冻结输入不可用时停止自动修复，避免把环境故障误当成模型代码错误。

本轮新增回归验证：第一轮模拟样本返回 `PARTIAL` 后，失败信息进入第二轮提示；第二轮所有样本和指标通过后才生成模型登记记录；不完整样本数、部分指标失败和缺少融合图均不满足登记门槛。另用用户提供的 DeepSeek 密钥文件完成了一次真实修复提示请求，返回合法 JSON，生成的 Python 代码可编译；未输出或复制密钥。`tests.test_ai_phase` 8 项、后端全量 100 项通过，前端生产构建通过，OpenSpec 校验通过。该自动重试机制不能替代算法输出与作者参考结果的一致性验收。

### 通用提示词与可选用户说明

导入系统提示词只描述通用解析和适配规则，不绑定特定论文方法、辅助模型或数据集。用户消息单独携带可选的源码说明（例如测试入口、权重位置和推理流程）以及结构化训练数据集声明；自由文本说明仅作为线索，训练来源和公平性判断以结构化声明为准。提示词修订为 `import-12`，明确 `infer(request)` 接收 Python 字典并使用键访问，主检查点必须从挂载后的 `request["weight_path"]` 加载；checkpoint 内部状态字典再按源码证据提取。同时要求源码修订片段必须唯一命中，重复片段需添加类/函数上下文；从原测试代码复现模块状态、预处理、后处理和随机行为，并确保模型所有模块、参数、buffer 和输入均遵守请求设备。模型资源必须从模型包或已声明的本地路径读取，不得在运行时联网下载。任务上下文 ID 必须为小写字母、数字和短横线组成的唯一标识，避免把某个算法的实现特征写进系统提示词。

本地针对该消息组装的 smoke check 和 Python 编译通过，前端生产构建和 OpenSpec 严格校验通过。本机完整单测未能启动：默认 Python 环境缺少 `SQLAlchemy`；隔离服务端已通过 108 项测试，包含 `import-11`；本轮新增的唯一源码补丁契约后还需再跑一次。

### 本轮原生 MTFusion 自动修复尝试

DeepSeek 已经实际进入导入 worker 和隔离推理验证，不再只是单独的 API 提示请求。已确认的尝试中，模型构造和 CUDA 权重加载通过；早期候选依次暴露了上下文字段类型、从请求样本路径读取输入等可修复问题，并由自动修复轮次处理。第 37 次尝试已启动，但最终报告尚未确认，因此当前不能宣称 M3FD 与 FMB 真实验收通过。后续必须检查最终导入报告，并让同一登记模型完成 M3FD 检测和 FMB 分割全流程。

本机尝试读取该次隔离报告时，自动审批拒绝访问 `/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/`，理由是当前授权路径为 `/nas/lailihao103/projects/IVIF-Evaluation-System-All/`。没有对隔离目录或正式服务作进一步远端操作；待取得该隔离路径授权后再检查报告和续跑验收。


## 2026-12-07 补记：Stage6 定向重试最终状态

- 在用户明确授权的 Stage6 隔离目录中完成一次定向 DeepSeek 重试，设备为 `cuda:3`，种子 `12345`，使用 M3FD `00048/00736` 和 FMB `00043/00044`。DeepSeek API 多次正常返回候选；失败不属于 API 连通性问题。
- 本次 5 个候选（尝试 53–57）全部失败。53 的 `models/modules.py` 源码补丁不唯一；54 仍调用 CLIP 在线模型名；55–57 把 CLIP 权重解析为 `/ivif/model/ViT-B-32.pt`，但模型包内实际文件位于 `/ivif/model/source/ViT-B-32.pt`。候选 55 已声明并读取四类输入，且解析 `request["data_root"]` 下相对路径；检查其适配器源码又发现 SAM 资产仍使用 RGB 解码。由于 CLIP 路径失败，SAM 单通道前向尚未被真实运行验证。
- 最终导入状态为 `FAILED`，未创建 `model_id`，未登记 MTFusion AI 模型。评测 worker 在 M3FD smoke 阶段失败，FMB 完整 smoke 与 M3FD/FMB 正式运行均未通过；没有可宣称通过的 18 项逐图结果、融合图、检测框或分割掩码。隔离报告保存在 `deployment/ai-phase-validation-2026-12-07/logs/acceptance-retry-12-report.json`。
- 失败分析后将通用系统提示词更新为 `import-14`：要求调用文件列表工具核实包内资源位置、按 `__file__` 解析并验证本地文件存在；声明全部原生输入；按样本资产路径读取，相对路径拼接 `request["data_root"]`；保留各输入原始通道、色彩模式和归一化。提示词未加入 MTFusion、CLIP、SAM 或特定数据集专属规则。
- MTFusion 专属内容只放在独立验收脚本的用户说明中，现已改为 CLIP 文件相对 `source/` 根目录解析（`Path(__file__).resolve().parents[1] / "ViT-B-32.pt"`），SAM 使用 `L` 单通道并除以 255。该修正只更新了脚本，未再启动导入任务。
- 更新后的 Stage6 隔离代码通过后端全量 108 项测试，包含 `import-14` 通用提示词约束；本机 Python 编译和 `git diff --check` 通过。此回归结果不等于 MTFusion 模型验收通过。
- 自动修复的 5 候选上限已用满。遵照“不要循环打转”，本次记录之后没有再启动新的 DeepSeek 重试。生产服务和生产数据库未修改。

## 2026-12-08：AI 导入最终验收（MTFusion 暂停）

本节更新并替代同日早期的“尚未启动”状态。按用户要求没有执行 MTFusion。DeepSeek 密钥内容未输出或写入验收记录。

### DeepSeek 与适配器解析

- 服务器进程继承的 `HTTP_PROXY` 曾指向不可达的 `127.0.0.1:10801`，导致先前 DeepSeek 请求失败；清除隐式代理后，官方接口直连成功。`deepseek.py` 现默认不继承代理，只有设置 `IVIF_DEEPSEEK_PROXY` 才使用显式代理。
- ReCoNet 的 M3FD `00048` 与 DeFusion 的 M3FD `00048` 均通过真实 DeepSeek 导入和 CUDA 样本试跑，成功前者 1 条 EN，后者 1 条 EN；DeFusion 结果与独立原生测试参考逐像素一致。
- DeepSeek 解析暴露 AdaFusion 的适配缺陷：`Encoder`/`Decoder` 顶层没有随机算子，但可达的 `model/MoEBlock.py:471 RoutingFunction.forward` 在 `eval()` 下仍运行 `torch.randn_like(logits)`。提示词已要求沿自定义模块的前向调用链追踪随机算子，提供跨算法 few-shot 证据，并在适配器入口前做源码随机候选扫描。实际生成的 AdaFusion manifest 已记录调用链、训练增强与推理随机性的区分，以及逐样本 seed。
- DeepSeek agent 实际通过 function calling 执行 17 次源码读取工具操作（`list_files`、`list_symbols`、`read_file`），生成证据覆盖 `AdaFusion → MoE/AdapterLayer → RoutingFunction`。导入一轮通过。当前为受限的有界 ReAct 工具循环，没有增加 LangChain/LangGraph 依赖。

### AdaFusion 全数据范围与任务验收

验收配置为服务器 CUDA `cuda:7`、随机种子 `12345`，正式 AdaFusion 权重 SHA-256 为 `0d31fa0f1f3b7fa3a4c62a8f7bdc2235dd0758467c3ef25ba2bb4fcf6f50e994`；该历史导入快照的训练数据结构化声明为 DDL-12 `train`。用户于 2026-12-14 确认训练数据集为 DDL-12，但未确认划分；当前生产 SHA 绑定不声明 split。旧快照保留原状，不据此推断正式训练划分。全量验收导入 ID 为 `ef4ed08ecd6f4d2592663986127fbf4a`，模型 ID 为 `d4ae2994cb65da2bc30a10ee5f739c1fc1cdb82a61b3c6abe12d2da30f2d55de`，模型包为 `ai-generated/5f7e9fc073c0985812f734ea08613aecdb36e7a8e595b772d086c37696f94990`。

| 范围 | 真实样本 | 成功结果 |
|---|---|---|
| M3FD | val `00048`、`00736` | 全部 18 项融合/IQA 成功；另用默认 YOLO 得 mAP@0.50 `0.995`、mAP@0.50:0.95 `0.7853636`，11 个真值框、13 个预测 |
| FMB | val `00043`、`00044` | 全部 18 项融合/IQA 成功；默认 SegFormer mIoU `0.4760775` |
| MSRS | val `00004N`、`00008N` | 全部 18 项融合/IQA 成功；默认 SegFormer mIoU `0.5357068` |
| LLVIP | val `190001`、`190002` | 只运行融合和 IQA，36 条记录成功；没有下游任务 |
| DDL-12 | test `llsn` 与 `rhrn`，各 `010167`、`010189` | 每种退化各 12 条 IQA 记录成功；没有融合双源指标或下游任务 |

DeepSeek 导入 smoke 中 5 个范围共 156 条融合/IQA 指标全部为 `ok`；DDL-12 `rhrn` 另由公开运行接口补测。M3FD、FMB、MSRS、LLVIP 与 DDL-12 `rhrn` 的 5 个公开评测运行共 156 条逐图融合/IQA 记录全部成功。M3FD 检测、FMB/MSRS 分割的融合图和任务预测文件均生成并通过摘要、尺寸与结构检查。作者参考比较覆盖 10 张融合图，10/10 像素完全一致，最大绝对差为 0。

### 回归与剩余范围

- 使用服务器隔离 Python 3.10 CUDA 环境运行 `compileall` 和后端完整测试，115 项全部通过。当前本机默认 Python 缺少 SQLAlchemy，不能在本机执行同一套件；不以本机失败冒充服务器测试结果。
- 运行中 pyiqa 提示 `/nas/lailihao103/.cache/torch/kernels` 不可写、kernel cache 被关闭；全部指标实际完成，未影响验收结果。IQA 权重从项目缓存加载，未联网下载。
- 本节记录的验收 state 和模型包均为隔离测试用途，不写生产 SQLite。Campus AI 发布和真实浏览器页面验收由 OpenSpec 4.3.4 跟踪；MTFusion 项目保持暂停，不纳入完成结论。

### 校园部署与浏览器实测

- 2026-12-08 发布版本 `workbench-ai-import-2026-12-08-r1`，由 Waitress 与 Supervisor 提供网页和 worker。服务继续使用服务器本机状态库；原子切换前确认没有排队或运行中的评测。候选版本的 Python 编译与后端 115 项测试全部通过。
- Web 和 worker 均保持 `RUNNING`。Web 进程确认配置了 `IVIF_AI_SANDBOX=bwrap`，并从项目凭据文件路径加载 DeepSeek 密钥；验收没有读取或记录密钥内容。未认证 API 请求返回 `401`，通过校园 SSH 隧道访问 `/api/health/ready` 得到 `ready`，四项根目录检查均为真。
- 真实浏览器检查了新建评测、算法导入、运行列表、比较页和 FMB 运行详情。网页加载了现有 AdaFusion、MTFusion、Pixel average 模型以及默认 YOLO/SegFormer 包；FMB 样本列表、历史 20 条分页和结果详情可用。
- FMB AdaFusion 运行 `fbfa2a83ecde46e1a57595a4e9b22204` 显示 2/2 样本、38 条成功指标。分割可视化加载 `00043`、`00048` 两张 `800 × 600` 样本，显示红外、可见光、融合图和预测掩码叠加，并提供原始 ID 掩码、叠加图、CSV、HTML 与完整 ZIP 导出入口。
- 在该已有运行上调用生产 DeepSeek 单次分析成功，结构化呈现“结论、取舍、限制”和证据索引；分析任务状态为 `SUCCEEDED`。对比页选择 AdaFusion 与 Pixel average 的两个历史 FMB 运行时，系统识别数据版本/范围/样本集合不一致，不给出组内排名，也不绘制方法间小提琴图。
- 生产模型登记表保留 AdaFusion、MTFusion、Pixel average，以及级联评测所需的 M3FD YOLO 和 FMB/MSRS SegFormer 默认包。AI 导入测试包未登记到生产表。MTFusion 的新 DeepSeek 导入和原生验收按用户要求继续暂停。
- 部署前状态归档由备份工具完成：8,561 个状态文件，ZIP 共 8,562 个条目，大小 8,691,583,156 字节，SHA-256 `94be2c9de4293de61652087722b9759fd5d1840bc125ec43bad1bd7e120d7c39`。归档内 `runs.sqlite3` 的摘要与已做完整性检查的快照一致。快照与归档保存在 NAS `deployment/state-backups/` 下。
- 初次启动匹配样本对比时，浏览器曾停留在预检中；后续真实浏览器和 API 复测均成功，完整记录见下节。

### 同样本比较、Ours 分析与浏览器预检复测

- 生产浏览器重新执行了 Pixel average + FMB `val` + 自选 `00043/00048` + CPU 的预检。页面明确返回“预检通过”、级联评测、默认权重、19 项指标及清单摘要；本次只验证预检，没有从该页面再次提交。
- 通过同一冻结配置完成 Pixel average 运行 `f6c72856130b48eba9768a81855baa9e`。运行详情显示 2/2 样本、38 条成功评测项、CPU、级联分割结果；指标汇总各项成功数均为 2/2，无失败。样本集与 AdaFusion 运行 `fbfa2a83ecde46e1a57595a4e9b22204` 一致。
- 生产比较页同时选择上述 AdaFusion 与 Pixel average 运行，EN 表显示两者同一评测协议组、完整分母 2/2，并生成 FMB `val` 的方法间小提琴图。训练来源是结果说明字段，不要求所有方法训练集相同；页面保留未知来源提示，排名范围由相同测试协议和完整分母确定。
- 选择 AdaFusion 为 Ours 后，生产 DeepSeek 多运行分析成功并保存为 `9ffa69cd19ec838418c50397212026d8ea1c6bbed538fa2529c1a07689eac2fe`。报告包含“结论、取舍、限制”和逐条证据索引；明确指出训练来源未知、存在潜在重叠及样本量仅 2 的限制，不把差异称为统计显著或正式排名。页面提供该报告的 JSON 与离线 HTML 下载入口。
- 先前单次预检的浏览器加载停留问题已复测消除：相同选择现在由真实浏览器返回成功预检，另一次已认证 API 预检返回 HTTP 200（约 4.66 秒）。未观察到服务器服务异常；不再将其记录为待解决的接口故障。

### 2026-12-08：LangGraph 实装与真实跨算法验收

本节更新导入代理实现状态。算法源码解析已从手写 DeepSeek 工具循环迁移到 LangGraph；结果分析的现有 DeepSeek JSON 请求保留不变。提示词、ReCoNet/AdaFusion/DeFusion few-shot、可选用户描述、结构化训练来源、公平性约束以及真实样本验收和最多五轮候选纠错门均沿用原契约。MTFusion 导入和专项测试仍按用户要求暂停。

- **固定运行依赖：** 服务器 Python `3.10.15`、Torch `2.7.1+cu126`，`langgraph==1.2.25`、`langchain-openai==1.6.7`、`langchain-core==1.7.7`、`openai==3.65.0`、`httpx==0.29.0`。依赖先经过 pip dry-run，输出仅新增 agent 栈，没有替换 Torch/CUDA 包；随后安装到既有项目 venv。`requirements-core.txt` 与 `requirements-agent.lock.txt` 分开，`requirements-inference.txt` 只引入 core 和模型指标依赖，LangGraph 不进入 Docker 推理镜像。源码读取不启用 LangSmith tracing，DeepSeek 客户端从密钥文件构造、默认不继承环境代理，仅接受显式 `IVIF_DEEPSEEK_PROXY`。
- **图边界和诊断：** 图由源码检查、`ToolNode`、调用限额路由及 JSON 结构化收尾组成。工具仅能列文件、列符号、读文件和搜索源码；单次最多 8 轮、20 次工具调用、读取 260,000 字符。重复请求被去重，代码内容脱敏，finalizer 对格式错误最多重试一次。API/认证/网络异常原样冒泡，不被重标为 JSON 错误，也不消耗剩余适配器修复轮次。每次导入持久化图轮数、工具调用数、读取量和工具名 trace。
- **真实 AdaFusion 链路：** 隔离状态 `/var/tmp/ivif-ai-import-harness-20261208/state-langgraph-adafusion-2026-12-08`，模型目录 `/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/deployment/validation/model-roots/langgraph-adafusion-2026-12-08`，CUDA `cuda:3`，seed `12345`。该历史表单曾记录 DDL-12 `train`；本次用户确认只覆盖数据集，不包含划分。DeepSeek 真实导入 ID `032550eab564465d97330b0264be788d`，一轮通过，隔离模型 ID `bbbb9bb981dcd06cc6916fc2db808d6ec49fa2c539d3cebe3b602eb2cfe09fbd`。图共 8 轮、17 次只读工具调用、读取 52,041 字符。M3FD val `00048/00736` 的 36 条融合/IQA smoke 记录全部 `ok`；正式隔离评测 40/40 条记录成功，其中 36 条融合/IQA、检测任务的 `map50=0.995`、`map50_95=0.7853636364`，11 个真值框、13 个预测。两张生成融合图与原生 `test.py` 参考输出逐像素一致（2/2）。
- **真实 ReCoNet 泛化链路：** 独立状态 `/var/tmp/ivif-ai-import-harness-20261208/state-langgraph-reconet-2026-12-08-r2`、独立模型目录、同一 DeepSeek/LangGraph 工厂。M3FD val `00048`、`cuda:3`、单项 EN smoke，一轮通过；隔离模型 ID `4080ef588a064ab7eed2c5036929f49540c88fbfd53a9a5b50ec6653a5fe7752`。图共 8 轮、13 次工具调用、读取 14,678 字符；未声明训练来源，系统将其保留为 `unknown`，参与比较时按相同测试协议分组并在报告标记未知来源。
- **回归结果：** 候选服务器运行 `compileall` 及后端完整 `unittest`，123 项通过；新增 9 项 LangGraph 专项测试覆盖图路由、重复调用、工具上限、源读取预算、凭据脱敏、隐私追踪拒绝、JSON修复、provider错误分类和 DeepSeek 客户端代理/endpoint配置。本机 Node `v22.18.0`、npm `10.9.3` 执行 `npm ci --no-audit --no-fund` 后，Vue/TypeScript 生产构建通过。
- **隔离边界：** AdaFusion/ReCoNet 的测试模型登记、数据库、输出图像和报告均位于隔离目录；未登记入生产模型表，也未写生产运行数据库。首次 AdaFusion 预检因脚本进程未继承 `IVIF_AI_SANDBOX=bwrap` 而停止，没有发起模型推理；确认 `/usr/bin/bwrap` 可用后显式补齐 `IVIF_RUNNER_MODE=trusted-local` 和 `IVIF_AI_SANDBOX=bwrap`，仅重跑该环境缺项对应的验收，最终通过。生产部署验收在下一条更新中记录。

### LangGraph 发布后的校园网页复验

- **发布：** 2026-12-08 将不可变版本 `workbench-ai-import-langgraph-2026-12-08-r1` 切换为 `deployment/current`，只重启 Web 与 worker 服务；现有生产数据库、数据目录、模型登记及历史运行保持原位。Supervisor 中 Web、worker 均为 `RUNNING`。未认证 readiness 请求为 HTTP `401`，账号认证后 `/api/health/ready` 为 HTTP `200`，`catalog_root`、`data_root`、`model_root`、`state_root` 均检查通过。
- **前端导入页：** 经校园 SSH 隧道打开 `http://127.0.0.1:18080/algorithms/import`，页面显示 ZIP/服务器算法目录导入选项、结构化训练来源与“暂时未知”、M3FD/FMB/DDL-12 试跑范围和 CPU 设备选项。未提交新的生产导入，真实导入验收使用隔离 state。
- **评测与任务可视化：** 浏览器打开既有 AdaFusion FMB `val` 运行 `fbfa2a83ecde46e1a57595a4e9b22204`，显示 2/2 样本、38 条成功评测项和 CPU；分割详情可切换样本、对照 IR/VIS/融合图及预测掩码/真值掩码，提供 ID 掩码、叠加图、逐样本/汇总/逐类/混淆矩阵 CSV、HTML 和完整 ZIP 导出入口。新建评测页可加载 FMB 样本 `00043/00048`、Pixel average、CPU 与可用 CUDA 设备选项。
- **比较与 AI 分析：** 比较页读取历史运行并显示指标选择、兼容组分数与小提琴图导出。对 Pixel average 与 AdaFusion 的既有 FMB 运行，EN 比较显示各自 `2/2` 有效分数和分布图；选择 AdaFusion 为 Ours 后，AI 分析区域加载结构化结论、限制与证据锚点，并提供 JSON/离线 HTML 导出。以上使用现有评测与分析数据，不创建新的生产评测任务。
- **测试发布版：** 部署前候选在服务器 Python 3.10 运行 `compileall` 与后端测试 **123/123 通过**；本机 Node `v22.18.0` / npm `10.9.3` 的依赖安装与 Vite 生产构建通过。部署后 readiness 和实际浏览器页面复验通过。生产 AI 导入验收未添加候选模型，MTFusion 专项仍明确暂停。

### 第一阶段归档范围与后续项目

用户确认按当前验收范围将第一阶段标记完成并归档：AI 算法导入、隔离候选验收与纠错、结构化训练来源、单/多模型分析、Ours 选择、few-shot 示例以及代表性真实样本验收均纳入本阶段。MTFusion 专项和聊天式评测不纳入本阶段完成结论。

以下内容保留为后续验收/开发事项，不影响本阶段归档，也不标记为已经完成：浏览器 ZIP 上传到成功登记的独立端到端试验；多个候选权重时 best/latest 选择规则的独立测试；部署后新队列作业由常驻 worker 处理的实测；聊天式自然语言编排；MTFusion 的 SAM/检测/分割专项验收。2026-12-14 起，比较不再按训练集是否相同过滤；训练来源未知的历史运行可参与测试协议兼容的比较，并继续标记为未知。

### 2026-12-14 范围澄清

本节所称“MTFusion 的 SAM/检测/分割专项验收”指 **AI 自动生成 MTFusion 适配器**，仍按用户要求暂缓。MTFusion 作为预置原生模型的真实 SAM 检测与分割评测已在后续第三阶段完成，三节点当前 CPU 预检也通过；证据见[第三阶段验收](STAGE3-VALIDATION.md)及[最终收尾记录](FINAL-CLOSEOUT.md)。这不改变第一阶段的聊天式评测、AI 生成 MTFusion 适配器和其他未验收项目的保留状态。
### 2026-12-15：余额恢复后的在线复验

- 10343、10354 的 DeepSeek `deepseek-flash` 请求返回有效 JSON。10358 通过生产工作台对已有 AdaFusion 和 Pixel average 的 FMB 运行发起对比分析，任务 `aae4eb2c47e152e6fa59cf150edf617510209cf565f19b773693f43e10830585` 成功，包含 61 条证据，JSON 和 HTML 导出均通过。
- 10358 在独立验收库通过 DeepSeek/LangGraph 重新导入 ReCoNet，任务 `7ef9e6c9827b4102a35924ff0dcdfea1` 首轮成功，M3FD val `00048` 的 EN 试跑成功。模型只登记在验收库，未加入生产算法列表。报告保存在 NAS `deployment/validation/deepseek-recheck-20261215-305ee928/report.json`。
- 首次验收启动误用了用户目录的旧 NumPy。禁用用户包后，下一次候选暴露 Kornia 缺失。已将 `kornia==0.6.12` 安装到项目 NAS 的 `.environment/ai-runtime/kornia-0.6.12`，通过 `IVIF_AI_RUNTIME_PATHS` 只读提供给隔离进程，随后验收成功。部署脚本在该目录存在且未指定自定义路径时自动启用它。安装时使用项目 Python，执行 `python -m pip install --no-deps --no-cache-dir --target <该目录> -r backend/requirements-ai-runtime.txt`，并将 `TMPDIR` 指向项目 NAS 临时目录。
- 10343 没有可用的 Bubblewrap，`unshare -Ur` 的 uid 映射被系统拒绝，Docker socket 也无访问权限。该节点继续支持可信预置算法；AI 生成代码隔离运行仍需管理员开放用户命名空间并安装 Bubblewrap，或提供受支持的 Docker 权限。10354、10358 的隔离检查通过。
- 首次发布时三节点 SSH 均在密钥交换前被关闭。连接恢复后，已切换到 `deepseek-recheck-20261215-48d7d7b` 并逐台重启服务。三节点 readiness 均为 200，匿名请求均为 401；worker 均加载运行路径。10354、10358 在 Bubblewrap 内成功导入 Kornia 0.6.12，10343 仍受隔离权限限制。
