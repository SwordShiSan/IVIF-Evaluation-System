# 评测系统当前范围与收尾验收

日期：2026-12-14（Asia/Shanghai）
范围：现有算法、数据集选择、三节点运行能力与当前未完成项。
生产数据和服务位置：授权 NAS 项目目录 `IVIF-Evaluation-System-Stage6`；本记录不包含新模型推理任务。
跨阶段进度、算法候选和保留工作汇总见[全阶段完成情况与收尾清单](PROJECT-STAGE-REVIEW.md)。

## 当前可用范围

### 正式算法目录

三台生产节点当前各有 6 个已发布模型包：3 个融合模型和 3 个数据集专用下游评价器。融合算法选择器只列出 AdaFusion、MTFusion、Pixel average；YOLO/SegFormer 作为检测或分割评价器单独登记，不会混入融合算法列表。旧登记版本已从发布选择器退休，历史运行仍可查看。

| 融合模型 | 可用路径 | 证据边界 |
|---|---|---|
| AdaFusion | 纯融合；M3FD + YOLO；FMB/MSRS + SegFormer | 既有 CPU/GPU 实际运行见[阶段4](STAGE4-VALIDATION.md)、[阶段6](STAGE6-VALIDATION.md)；本次三节点重新 CPU 预检通过 |
| MTFusion | 原生融合+M3FD 检测；原生融合+FMB 分割；兼容数据集可选外接下游级联 | SAM 输入、类别协议和真实运行见[阶段3](STAGE3-VALIDATION.md)、[阶段6](STAGE6-VALIDATION.md)；本次三节点原生检测/分割预检通过 |
| Pixel average | 纯融合；M3FD/FMB/MSRS + 默认 YOLO/SegFormer | 既有多节点真实 GPU 运行见[阶段7运维记录](STAGE7-OPERATIONS.md)；本次三节点纯融合预检通过 |

默认下游评价器为 M3FD YOLO、FMB SegFormer 和 MSRS SegFormer。用户可在运行时显式提供兼容的下游权重；未提供时按数据集选择默认包。LLVIP 没有开放检测指标，M3FD 六类检测协议不会被用于其他数据集；人群计数仍保留但不实现。

### 已发布数据集

三个节点通过共享 NAS 提供相同的 11 个数据集、15 个基础范围，共 12,846 个已部署样本。含 DDL-12 15 个退化条件及 TNO 4 个条件在内，逐节点核验了 34 个范围/条件选择端点；每个端点返回的总量均与部署清单一致，清单均标记 `deployment_complete=true`。

| 数据集 | 范围及样本数 | 开放评测 |
|---|---|---|
| AIRST-CS | test 368 | 融合、IQA |
| DDL-12 | test 1,500；15 个条件各 100 | IQA |
| FLC-Rural | test 4,173 | 融合、IQA |
| FMB | val 280；test 280 | 融合、IQA、分割 |
| LLVIP | val 3,463；test 100 | 融合、IQA |
| M3FD | val 385；test 385 | 融合、IQA、检测 |
| MSRS | val 361；test 361 | 融合、IQA、分割 |
| NII-CU MAPD | val 900 | 融合、IQA |
| RoadScene | test 221 | 融合、IQA |
| TNO | test 48；4 个条件组 | 融合、IQA |
| VIFB | test 21 | 融合、IQA |

列表数量来自 2026-12-14 三节点生产 API。范围端点检查使用分页上限 1 核对 `total` 和首条样本；完整文件摘要、数据清单、标签与部署完整性沿用[资产目录验收记录](ASSET-CATALOG-ACCEPTANCE.md)。

### 三节点和设备状态

每条评测任务固定在用户选定的一台服务器和一张 GPU 上；三节点分别运行 API 和 worker，数据与模型从共享 NAS 读取。服务器之间不拆分同一条评测任务。

2026-12-14 的认证设备 API 快照：

| 节点 | 健康 CUDA 设备 | 当前推荐空闲卡 | 其他状态 |
|---|---:|---:|---|
| 10358 | 9 | 4 | 5 张繁忙 |
| 10343 | 7 | 1 | 6 张繁忙 |
| 10354 | 9 | 5 | 3 张繁忙；另 1 张故障卡不可选 |

这只是验收时的瞬时占用情况，显存和利用率会变化。CPU 仍需用户明确选择；推荐 GPU 模式无空闲卡时排队。10354 故障卡继续按 UUID 隔离，worker 不启动该卡。

## 本次收尾操作和验收

1. 三节点 `/api/model-packages` 均返回同一组 6 个正式 model ID；旧包不在发布列表。
2. 三节点数据选择 API 均返回 11 个数据集、15 个基础范围、12,846 个清单样本；34 个基础/条件选择接口返回的 `total` 与清单一致。
3. 三节点对每种融合模型完成 CPU 预检，不提交推理：
   - AdaFusion 和 Pixel average 在 M3FD `val/00048` 计划默认 YOLO，在 FMB `val/00043` 和 MSRS `val/00004N` 计划对应的默认 SegFormer。
   - Pixel average 在 TNO `test/athena` 计划纯融合与 18 项融合/IQA。
   - MTFusion 在 M3FD `val/00048` 使用原生检测上下文，在 FMB `val/00043` 使用原生分割上下文；SAM 清单及兼容协议校验通过。
4. 发现并修正了一个会阻断新级联任务的状态配置：服务实际读取共享 NAS 文件 `state/downstream-defaults.json`，其 YOLO 绑定仍指向已退休模型 ID。更新后 M3FD、FMB、MSRS 三个绑定均指向当前正式评价器；文件模式为 `0600`，旧文件摘要留存于 NAS 备份 `state/downstream-defaults.pre-closeout-20261214.json`。修正后所有上述级联预检返回 HTTP 200。
5. 三节点 `/api/health/ready` 均为 `ready`；设备 API 的可推荐/繁忙/不可用状态符合当前节点配置。

本次仅调用 `preview` 与只读目录/设备 API，没有提交 worker 任务或重复运行已有模型推理。已完成的真实运行和复现对照保留在阶段3、阶段4、阶段6、阶段7验收记录中；不把本次预检写成新的一次实际推理验收。

## 三个后续方向状态

| 方向 | 当前状态 | 已明确保留的工作 |
|---|---|---|
| AI 接入与指标分析 | 按用户确认的范围标记完成；LangGraph 导入、通用 prompt、纠错验收、单/多算法分析与 Ours 已有记录，见[AI 阶段验收](AI-PHASE-VALIDATION.md) | 暂缓 MTFusion AI 自动生成适配器和聊天式评测；ZIP 上传成功登记、多候选权重选择、部署后常驻 worker 的独立端到端验收仍未完成 |
| 算法/数据集目录 | 简易目录管理、统一测试集格式与管理界面已接入；当前 11 个生产数据集全部可选 | KAIST 因官方全量包约 36 GB 跳过；BTIFD 因 test 样本到归档成员映射未核实而未发布。新增候选继续遵守 test-only 和容量规则；训练来源只用于解释结果，未知不阻止评测或按相同测试协议对比 |
| 多服务器 GPU | 三台服务器独立运行相同服务，网页能逐节点查询 GPU 并将单任务固定到节点+卡 | 不做跨服务器任务切片或节点间任务 RPC；独立任务分发不拆开单条评测 |

## 尚需注意的验收边界

- 训练与测试来源用于说明同数据集、跨数据集泛化、下游基准的输入域或来源未知，不作为评测准入和排名分组条件。排名仍要求测试数据版本、范围、样本集合和计分协议兼容。当前五份有权重生产模型已有 checkpoint SHA 绑定的来源声明且未推测 split；Pixel average 是无参数基线，不需要训练。详见[全阶段完成情况](PROJECT-STAGE-REVIEW.md#本轮模型训练来源声明)。
- 数据集能够选择和预检不等于每个模型都已对全部样本完成整集推理。FLC-Rural 生产全量指标运行未完成；其他整集状态应以已有报告逐项为准。
- 本次验证的是服务器 API、队列入口之前的预检和 GPU 遥测。用户曾报告 Edge 在登录后重复弹窗及节点 token 错误；当前处理结果和浏览器验收边界见[认证与训练来源收尾记录](TRAINING-PROVENANCE-AND-CAMPUS-AUTH.md)。
- AI 对话式评测、MTFusion AI 生成适配、跨节点拆分任务、人群计数均未实现，属于用户明确暂缓的范围。

## 2026-12-14 训练来源与登录弹窗收尾

第一次修复发布 `2bcb50b` 后，用户仍报告页面出现 “Node access token expired or invalid”。本轮补上稳定错误码以及前端刷新节点配置、仅重试一次的处理，最终修复提交 `004b975` 已推送 GitHub `main` 并部署到 NAS `deployment/releases/workbench-token-training-004b975-2026-12-14-r1`。部署包 SHA-256：`5bbaebbc10933ecbddc33c90e7954cd39f8888d5e14300a1c01b2651747677e4`；`deployment/current` 已切换，上一发布和数据链接保留。

生产六个模型包中五个带权重包按用户确认的训练集和融合/下游角色，以 checkpoint SHA-256 绑定训练声明；三种默认下游模型标记为以融合图像为输入的基准权重。训练来源不限制评测或相同测试协议下的比较，未声明划分时如实显示“划分待确认”。Pixel average 显示为“无需训练”。训练来源也进入运行详情和离线 HTML 报告。

部署前共享评测队列为空。三节点 Web、CPU worker 和健康 GPU worker 均为 `RUNNING`，认证后的 `/api/health/ready` 均为 HTTP 200/ready。生产 API 返回的训练映射为 AdaFusion—DDL-12，MTFusion—M3FD/FMB/RGBT-CC，M3FD YOLO/FMB SegFormer/MSRS SegFormer 分别绑定对应数据集，角色为下游基准且输入域为融合图像；没有填写用户未确认的 train/val split。

复测时三节点上的失效 Bearer 均返回 HTTP 403 JSON `node_token_invalid`，没有 `WWW-Authenticate`；本地 SSH 转发端口 18080、18081、18082 均可请求到 readiness，`/new` 在演示凭据下返回 HTTP 200。前端 Playwright 回归覆盖“旧 token → 刷新配置 → 新 token 重试”，两项前端回归通过。真实 Chromium headless 冒烟没有启动，因为本机 Playwright 浏览器二进制未安装；本轮不声称完成人工 Edge 目视验收。详细证据见[训练来源与校园网认证收尾记录](TRAINING-PROVENANCE-AND-CAMPUS-AUTH.md)和[全阶段检查](PROJECT-STAGE-REVIEW.md)。
