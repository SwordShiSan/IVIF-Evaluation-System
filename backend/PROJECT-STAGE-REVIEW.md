# 评测系统全阶段完成情况与收尾清单

更新日期：2026-12-15（Asia/Shanghai）
本报告区分已实现、真实验收、受外部输入阻塞、以及用户明确暂缓的工作。详细算法、数据集与生产运行证据见[算法与数据集收尾验收](ALGORITHM-AND-DATASET-CLOSEOUT.md)。

## 总体结论

系统主链路已从算法登记、数据清单选择、预检、worker 推理、融合/IQA/检测/分割，延伸到图像可视化和 CSV/HTML/ZIP 导出；算法训练来源仅作说明，不阻止评测。三台服务器均部署服务和 worker，共用 NAS 数据、模型和运行资产。当前生产目录包含 20 个模型包、11 个测试用途数据集和 12,846 个部署样本。

本轮确认并处理了 SHIP 在非默认 GPU 编号上的临时张量设备错误、重复/失败的模型版本、节点目录同步和同源 node token 认证错误。SegMiF 因缺逐样本 Mask2 输入未发布；FLC-Rural 全量 CPU 运行尚在指标计算；三名新用户可用性观察和 Edge 人工目视未做。headless Chrome 经三条校园 SSH 隧道复验已通过。

## 三条后续建设方向

| 大阶段 | 目标 | 完成情况 | 未完成或边界 |
|---|---|---|---|
| 一、AI 接入和结果分析 | 算法包 AI 解析、通用结构化适配、纠错验收；单算法/多算法分析和 Ours 对比 | LangGraph 接入、通用系统提示词与可选用户描述、工具调用/测试纠错、分析与 Ours 选择已实现并有阶段验收；AdaFusion 等可作为接入示例。 | MTFusion 的 AI 自动导入按用户要求暂缓；通用聊天式评测暂缓。ZIP 上传自动发布、多 checkpoint 人工确认和常驻 AI worker 独立全链路验收仍作为后续增强。 |
| 二、算法/数据集目录与管理界面 | 统一持久化源码/权重和测试数据；简易算法/数据集管理；覆盖常用算法与测试集 | 管理界面和版本化目录已实现。生产发布 11 个 test-only 数据集、20 个模型包；训练来源未知仍可评测。候选中除 SegMiF 外已发布或保留为独立下游基准/预处理器；见本报告后文状态表。 | SegMiF 缺作者要求的 `Mask2_*` 显著图及生成协议；KAIST 大型全量包约 36 GB 已跳过；BTIFD 测试成员映射未核实。 |
| 三、多服务器 GPU 调度 | 展示不同服务器 GPU 状态、推荐空闲卡、支持独立任务并发执行 | 三节点 API/worker 和设备遥测已部署，目录摘要统一；用户选择 CPU 时明确指定，GPU 任务绑定单节点单卡，空闲状态可供选择；无合格空闲卡可排队并取消。 | 不做单条任务跨节点切片，作为用户确认的保留项。GPU 显存/利用率为实时采样信息，提交时仍需后端复核。 |

## 原始阶段 1–7

| 阶段 | 完成判断 | 验收范围与边界 |
|---|---|---|
| 1 · 工作台基础 | 已完成 | Web/API、模型包接口、数据清单、任务状态、worker 和结果索引已形成统一主链路。 |
| 2 · 融合与指标 | 已完成 | 18 项通用融合/IQA、设备显式选择、结果快照和 CSV。指标参考口径与历史运行见阶段2/6文档。 |
| 3 · MTFusion 原生任务 | 已完成 | M3FD 原生检测、FMB 原生分割使用真实 SAM 输入并与参考实现核对；AI 自动导入本身暂缓。 |
| 4 · YOLO/SegFormer 级联 | 已完成 | M3FD YOLO、FMB/MSRS SegFormer 作为融合图下游基准；类别协议固定。LLVIP 不启用检测，人群计数不实现。 |
| 5 · 可视化和导出 | 主功能已完成 | 指标与逐类表、混淆矩阵、分布/小提琴图、检测/分割叠加图、CSV、HTML 和证据 ZIP 已实现。本轮实查检测包含检测 JSON/框叠加，分割包含 ID 掩码/彩色预测与真值/分割叠加。 |
| 6 · 全量运行与恢复 | 部分完成，等待 FLC-Rural 终态 | M3FD、FMB、MSRS、LLVIP、DDL-12 既有标准范围和恢复演练有记录；同一 FLC 样本 CPU/GPU 对照已量化（18/18，最大绝对差 0.0036239624）。FLC-Rural 4,173 张 CPU 运行的融合图全部生成；2026-12-15 06:15 处于 MUSIQ，临时 CSV 已刷出 57,982 行 `ok`。终态未确认前不标记完成。 |
| 7 · 部署与校园访问 | Chrome 认证和目录 smoke 已完成；Edge 人工检查保留 | Waitress/Supervisor 在 10343、10354、10358 部署，三条 SSH 隧道和 headless Chrome 真实访问通过；首页、三节点设备 API、11 个数据集、20 个模型包均正常，未再出现登录弹窗或 node token 错误。Edge 人工目视与新用户易用性观察尚未做。 |

## 当前算法、训练来源和协议边界

训练来源不作为准入或比较分组限制。用户可将不同来源模型放在同一次比较中，系统在运行和报告中标记关系、模型版本与 checkpoint SHA-256。

| 资产 | 当前声明 | 可用协议 |
|---|---|---|
| AdaFusion / AdaFusion3 | DDL-12 | 纯融合，可结合默认下游任务评价器 |
| MTFusion | M3FD、FMB、RGBT-CC | 原生融合+M3FD 六类检测；原生融合+FMB 15 类分割；使用原生 SAM 输入 |
| ControlFusion、DecompositionForFusion、DFPIR | 未知来源，不阻断评测 | 前两者为融合；DFPIR 是 DDL-12 条件可选预增强器 |
| MMIF-EMMA、ReCoNet | 泛化性 | 纯融合，训练来源不限制跨数据集评测 |
| Text-IF | EMS | 纯融合，记录样本条件提示 |
| CDDFuse | M3FD/FMB/MSRS 权重分别绑定对应来源 | 纯融合 |
| SeAFusion、SHIP | SeAFusion 为 FMB/MSRS 权重；SHIP 为 M3FD/FMB/MSRS 权重 | 纯融合。数据选择由输入协议与预检决定，训练来源只作说明；smoke 通过不代表每个算法×数据集组合均已整集运行 |
| SegMiF | 候选权重存在；Mask2 输入缺失 | 暂不发布为可运行版本 |
| M3FD YOLO / FMB SegFormer / MSRS SegFormer | 以融合图为输入的下游基准 | 分别只用于各自固定数据集和类别协议 |

## 数据范围

| 数据集 | 已发布样本与范围 | 开放任务 |
|---|---:|---|
| AIRST-CS | test 368 | 融合、IQA |
| DDL-12 | 15 个条件 × 100 = 1,500 | IQA |
| FLC-Rural | test 4,173 | 融合、IQA |
| FMB | val/test 各 280 | 融合、IQA、分割 |
| LLVIP | val 3,463、test 100 | 融合、IQA |
| M3FD | val/test 各 385 | 融合、IQA、检测 |
| MSRS | val/test 各 361 | 融合、IQA、分割 |
| NII-CU-MAPD | val 900 | 融合、IQA |
| RoadScene | test 221 | 融合、IQA |
| TNO | test 48，分 4 个条件组 | 融合、IQA |
| VIFB | test 21 | 融合、IQA |

发布样本合计 12,846。KAIST 因仅有约 36 GB 全量包而跳过；BTIFD 的 test 样本归档映射待核。数据集可选择不代表每个算法×每个范围都已整集实跑。

## 本轮新增真实验收

- ControlFusion：M3FD test `00002`，run `31b2b4492c5e4719a1f3d719a7355ce5`，10343 `cuda:0`，20 项成功；mAP@0.50 `0.4638778409`，13 个真值、27 个预测。
- DFPIR → Pixel average：DDL-12 `llsn/010167`，run `ffc52d10119f430485938592be905e90`，10358 `cuda:1`，6 项 IQA 成功且保留增强图。
- Text-IF FMB val：run `8a1451334b774245b4228aa5fcc3cb36`，18/18；MMIF-EMMA FMB test：run `e54e35f5074c4afea4851d75fcba6d7d`，18/18。
- SHIP-FMB/MSRS test：runs `cc06996176d149a59632c2475cb7aff0` / `513afff9932b4a82a65b61a130790c73`，分别 18/18；SHIP-M3FD test `00048` run `c17992b7151f472a95b0d7fb833fa347`，20/20（含默认 YOLO）。设备修复使官方 CDC 的临时张量跟随选择的 GPU 编号。
- FMB SegFormer test `00043`：run `2dcacfd5cab247b5808eb6ed9cb8d42b`，19 项状态成功、48 万有效像素、mIoU `0.4989954804`；任务结果 ZIP 已检查实际成员。
- FLC-Rural CPU/GPU 同图比较：runs `0739325c951748e7a3eb0e0496191aff` / `8339302a201d46128efcc7ffdadf17fc`，融合 PNG SHA 一致，18 项成功，最大绝对分差 `0.00362396240234375`。

## 尚未完成与暂缓范围

**阻塞或待验收：**

- SegMiF 需要逐样本 `Mask2_*` 显著图和可复现生成协议；不可用真值或 SAM 替代。
- FLC-Rural 全量 CPU run `acbdf5ed694a4664b339948a01220916` 已生成全部融合图；2026-12-15 06:15 仍在 MUSIQ 阶段，临时 CSV 已刷出 57,982 行 `ok`。待终态后记录 75,114 行实际成功/失败数及总耗时。
- 三位新用户无指导易用性观察尚未做。
- headless Chrome 已经通过真实校园 SSH 隧道验收；仍未做 Edge 人工目视检查和三名新用户无指导观察。

**用户确认保留但当前不实现：**聊天式 AI 评测、MTFusion AI 自动导入、人群计数、单条任务跨服务器切片。每次评测仍由用户选择算法和数据集；独立运行任务可并发调度。

**测试记录：**本轮后端全量回归 205 项通过；前端 `fleet-token-refresh` 回归和 Vite 构建通过；OpenSpec 变更校验通过；三节点 ready 和 catalog 摘要一致。Git diff 检查和仓库临时部署文件清理已完成，FLC-Rural 整集任务仍在后台计算。
