# 评测系统全阶段完成情况与收尾清单

核查日期：2026-12-14（Asia/Shanghai）  
范围：原始阶段 1–7、后续 AI/资产/多节点三条建设方向，以及本轮训练来源和节点登录修复。  
核查依据：当前 Git 工作区、已归档 OpenSpec、`STAGE3/4/6/7` 验收记录、资产目录与算法盘点文档、训练来源/认证记录。本轮不重复提交模型推理任务；已完成的整集结果以原运行记录为证。

## 总体结论

评测工作台的主干链路已经可用：算法登记、测试数据选择、预检、worker 执行、融合/IQA/下游评价、图像证据浏览、统计可视化、CSV/HTML/ZIP 导出及校园网访问均已接入。三台服务器分别运行服务和 worker，单条运行固定在一台服务器的一张设备上。已验证数据集目录当前有 **11 个数据集、15 个基础范围、12,846 个部署样本**。

系统仍有明确边界：11 个数据集可选不表示每个模型都对每个范围完成过整集推理；FLC-Rural 未完成生产整集运行；本地算法盘点中还有未进入普通生产模型目录的候选算法；三位首次使用者的无指导可用性观察尚未做。AI 对话评测、MTFusion 的 AI 自动生成适配、跨节点任务切片和人群计数按用户要求暂缓。

## 原始阶段 1–7

| 阶段 | 目标与现状 | 完成判断 | 证据与尚存边界 |
|---|---|---|---|
| 1 · 工作台基础 | Web/API、模型接口、数据清单、运行状态和 worker 队列已形成统一后端。 | 已完成 | 归档 `build-evaluation-workbench`；后续各阶段持续复用该接口。 |
| 2 · 融合与指标 | AdaFusion、Pixel average 等通过融合图生成、通用融合指标及 6 项 IQA；CPU/GPU 请求和设备记录均已实现。 | 已完成主流程 | 参考口径和真实运行见阶段 2、阶段 6 记录。历史分数不因本次训练来源补录而重算。 |
| 3 · MTFusion 原生任务 | 使用真实 SAM 输入运行 M3FD 原生检测和 FMB 原生分割；融合、IQA、原生预测、逐类分数和参考复算均有验收。 | 已完成 | [第三阶段验收](STAGE3-VALIDATION.md)；阶段 6 还记录了两条原生任务的整集运行。仅 MTFusion 的 **AI 生成适配器** 暂缓，预置原生适配仍可用。 |
| 4 · YOLO/SegFormer 级联 | M3FD YOLO、FMB SegFormer、MSRS SegFormer 按相应类别协议评测融合图，保留检测框、类别掩码和任务指标。 | 已完成主链路 | [第四阶段验收](STAGE4-VALIDATION.md)；`test_palette.py` 对齐了分割推理和类别 ID。LLVIP 不开放检测，DDL-12 不开放任务预测。 |
| 5 · 结果可视化与导出 | 指标表、逐类表、混淆矩阵、检测/分割样本图、直方图、小提琴图、PR 曲线、CSV、离线 HTML 和 ZIP 证据包已实现。 | 已完成主功能 | 代码和真实浏览器记录见 [阶段 7 运维记录](STAGE7-OPERATIONS.md)。本轮训练来源展示已部署；页面 GET 与前端回归通过。 |
| 6 · 全量运行与恢复 | M3FD、FMB、MSRS、LLVIP、DDL-12 的标准范围已有整集运行记录；SQLite/运行产物 NAS 备份和空目录恢复演练通过。 | 已完成已规划主范围，非完整笛卡尔积 | 历史实测见 [阶段六验收](STAGE6-VALIDATION.md) 和 [阶段七运维记录](STAGE7-OPERATIONS.md)。没有为每个算法 × 每个数据集重复整集推理；FLC-Rural 只有单样本生产 smoke，整集指标未完成。CPU 整集吞吐与同一冻结样本 CPU/GPU 数值差异未专项量化。 |
| 7 · 部署与校园访问 | Waitress/Supervisor 部署在三台服务器；共享 NAS 保存代码、数据、权重、缓存、运行库及备份；网页由 SSH 隧道访问。 | 已部署并完成本轮 API/端口复验 | 新版已发布到三节点共用的 NAS `deployment/current`。三端 readiness 均为 200，18080–18082 本机隧道端口可达；失效节点 token 不再返回 Basic challenge。真人 Edge/Chrome 目视检查仍未做。 |

## 三条后续建设方向

### 方向一：AI 算法接入与结果分析

| 项目 | 状态 |
|---|---|
| 通用源码解析 prompt、用户可选说明、LangGraph 工具代理、有限纠错与结构化模型包 | 已完成代表性真实样本链路；AdaFusion、ReCoNet 等已有隔离证据。 |
| 单次运行分析、多算法比较分析、Ours 选择、证据 ID 与结构化报告 | 已接入并有真实分析记录。训练数据来源为说明信息，不作为评测或同测试协议比较的硬门槛。 |
| ZIP 上传成功登记的独立完整链路、多候选权重选择、部署后常驻 AI worker 独立验收 | 保留的后续完善项；不作为已验收功能。 |
| MTFusion AI 自动生成适配器、聊天式对话评测 | 用户确认暂缓；MTFusion 预置适配的原生评测不受影响。 |

### 方向二：算法/数据集目录和管理

当前生产测试资产为 11 个数据集，统一为配对源图、可选任务标签及必要辅助输入。KAIST 官方全量包约 36 GB，按容量规则跳过；BTIFD 的 test 样本与官方归档成员尚未核实，未发布。新增数据遵循 test-only，不能为导入测试集把训练目录长期复制进项目。

算法和数据集的简易后台管理、版本发布、清洗、摘要和评测列表已实现。生产范围限制为各数据集真实具备的任务协议；LLVIP 只做融合/IQA，DDL-12 只做 IQA，人群计数不开放。

**生产融合算法选择器**当前有 AdaFusion、MTFusion、Pixel average；另有 M3FD YOLO、FMB SegFormer、MSRS SegFormer 三个独立下游评价器。算法盘点文档还列出尚未发布到普通生产列表的源码候选，包括 ControlFusion、DecompositionForFusion、DFPIR、SeAFusion、SegMiF、SHIP，以及 AdaFusion3 权重映射待核对项。MMIF-CDDFuse、MMIF-EMMA、Text-IF、ReCoNet 有隔离导入或单样本证据，但尚未作为普通生产融合模型发布。故“所有生产算法可选可评”已满足；“本地算法目录中的每个候选都已生产发布并覆盖任务协议”尚未满足。候选详见[算法目录接入盘点](ALGORITHM-CATALOG-INVENTORY.md)。

目前训练来源 `unknown` 或尚未核实的候选有：ControlFusion、DecompositionForFusion、DFPIR、SeAFusion、SegMiF、SHIP；AdaFusion3 还未确认本地 checkpoint 与生产 AdaFusion 权重是否相同，不能继承 AdaFusion 的 DDL-12 声明；MMIF-EMMA、Text-IF、ReCoNet 的隔离验收记录也是来源未知。MMIF-CDDFuse 的隔离 checkpoint 有 M3FD/train 声明，但未发布到生产目录。以上是候选包的训练来源/接入缺项，不是已发布的生产算法缺项。来源未知不会阻止评测；但这些包需先确认权重用途、输入协议和作者推理对照，再发布。

### 方向三：多服务器 GPU

10358、10343、10354 分别部署相同版本的 Web/API 和 worker，读取共享 NAS。前端展示节点及 GPU 可用性；用户可以选 CPU、推荐 GPU 或指定服务器/GPU。一个任务固定在一台服务器的一张卡，独立任务可并发；节点间不拆分单条任务，也不要求节点彼此 RPC。

## 本轮模型训练来源声明

声明按生产 checkpoint 的 SHA-256 匹配，保存在 `backend/deployment/training-declarations.json`。用户提供了训练数据集，但未指定 train/val 划分，因此不推断 split；比较页按测试协议决定是否可比，来源关系只用于说明公平性背景。

| 模型 | 定位/输入域 | 用户确认的训练集 | 报告解释 |
|---|---|---|---|
| AdaFusion | 融合算法；红外+可见光源图 | DDL-12 | DDL-12 测试时同数据集、划分待确认；其他集作为跨数据集评测。 |
| MTFusion | 融合算法；红外+可见光源图 | M3FD、FMB、RGBT-CC | 在 M3FD/FMB 上划分待确认；未声明的其他数据集为泛化评测。 |
| M3FD YOLO | 下游基准；输入融合图像 | M3FD 融合图像 | 检测训练链路，默认下游权重；训练融合图的具体算法不纳入来源推断。 |
| FMB SegFormer | 下游基准；输入融合图像 | FMB 融合图像 | 分割训练链路，默认下游权重；训练融合图的具体算法不纳入来源推断。 |
| MSRS SegFormer | 下游基准；输入融合图像 | MSRS 融合图像 | 分割训练链路，默认下游权重；训练融合图的具体算法不纳入来源推断。 |
| Pixel average | 无参数基线 | 无需训练 | 系统标记 `untrained`。 |

默认下游链路固定为“融合图像 → 检测/分割”。不会把下游权重误写成融合算法，也不会因某个模型训练集与测试集不同而拒绝运行或排序。历史运行快照保留当时记录；上述补录应用于新的模型目录响应、预检与运行快照，避免改写历史证据。

## 当前范围与测试数据清单

生产目录可选数据及主协议如下（样本总数 12,846 按已发布范围累计，同一数据集 val/test 分开计数）：

| 数据集 | 已发布测试范围 | 开放任务 |
|---|---|---|
| AIRST-CS | test 368 | 融合、IQA |
| DDL-12 | test 1,500；15 个退化条件各 100 | IQA |
| FLC-Rural | test 4,173 | 融合、IQA |
| FMB | val/test 各 280 | 融合、IQA、分割 |
| LLVIP | val 3,463、test 100 | 融合、IQA |
| M3FD | val/test 各 385 | 融合、IQA、检测 |
| MSRS | val/test 各 361 | 融合、IQA、分割 |
| NII-CU MAPD | val 900 | 融合、IQA |
| RoadScene | test 221 | 融合、IQA |
| TNO | test 48；含条件视图 | 融合、IQA |
| VIFB | test 21 | 融合、IQA |

可选范围不代表每种算法都已经逐图运行。完整测试矩阵的状态应看运行记录中的模型、清单摘要、范围与成功分母。

## 暂缓内容与非阻断专项

| 内容 | 处理 |
|---|---|
| 聊天式 AI 评测 | 保留，暂不实现。 |
| MTFusion 的 AI 生成适配脚本 | 保留，暂不实现；预置原生 MTFusion 仍可评检测/分割。 |
| 同一评测拆分到多节点/多卡 | 保留，暂不实现；独立任务并发分发已支持。 |
| 人群计数 | 保留，暂不实现；前端和 API 不开放该指标。 |
| KAIST / BTIFD 数据 | KAIST 因仅有大型全量包跳过；BTIFD 因官方 test 成员映射未核实而暂不发布。 |
| 本地算法候选全部正式发布 | 尚未完成，逐个核对权重用途/训练来源/作者协议后再导入。 |
| 3 名新手无指导可用性观察 | 尚未做；需要真实参与者，代码测试不能替代。 |
| FLC-Rural 生产全量运行 | 尚未做；目前仅有单样本 smoke。 |
| CPU 全范围吞吐与 CPU/GPU 同样本指标差异 | 尚无完整量化记录；不是当前功能入口缺失。 |

## 本轮修复的验收结果

1. 后端完整回归 **194 项通过**；Vue/TypeScript 生产构建通过；Playwright 选择与结果包回归 **2 项通过**，包括模拟旧节点 token、刷新配置后重试成功。训练来源 SHA 绑定与字段、历史报告兼容也有回归覆盖。
2. `004b975` 已推送 GitHub `main`，发布包 SHA-256 为 `5bbaebbc10933ecbddc33c90e7954cd39f8888d5e14300a1c01b2651747677e4`；NAS 发布目录为 `deployment/releases/workbench-token-training-004b975-2026-12-14-r1`，`deployment/current` 已原子切换，旧发布与数据链接保留。
3. 切换前共享评测库的 `RUNNING` 和 `QUEUED` 列表均为空。三节点 Web、CPU worker 和健康 GPU workers 已恢复为 `RUNNING`；认证 `/api/health/ready` 均为 200/ready。未提交新的 GPU 推理任务。
4. 生产 `/api/model-packages` 返回六个包及预期来源：AdaFusion—DDL-12；MTFusion—M3FD/FMB/RGBT-CC；三种默认下游评价器分别绑定对应数据集并声明 `downstream_baseline`/`fused_image`；Pixel average—`untrained`。五份有权重声明均未臆造训练划分。
5. 三节点的失效 Bearer API 请求均返回 HTTP 403、`code=node_token_invalid`，没有 `WWW-Authenticate`。本地 SSH 隧道端口 18080、18081、18082 的认证 readiness 均为 200；登录后 `/new` 返回 200。前端刷新/重试已由 Playwright 回归覆盖。
6. 本轮没有提交新的推理任务。真实 Chromium headless 冒烟因本机未安装 Playwright 浏览器二进制而未启动；因此这里记录接口、端口和自动化回归结果，不声称已完成人工 Edge 目视检查。当前剩余项按“暂缓内容与非阻断专项”列出。

