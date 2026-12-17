# IVIF-Evaluation-System

红外与可见光图像融合评测系统。后端管理测试数据与模型版本，执行融合、IQA、原生及级联下游评测。网页工作台提供多节点预检、运行查看、任务图像、证据对比和离线报告。

- [backend](backend/README.md) 包含数据登记、模型评测 API、worker 和测试说明。
- [工作台使用说明](backend/USER-GUIDE.md) 记录模型登记、数据选择、设备、结果查阅和导出流程。
- [系统技术说明](backend/SYSTEM-TECHNICAL-DESCRIPTION.md) 说明需求、架构、技术栈、模块、评测流程、指标协议和验收边界。
- [系统开发与运行参考](backend/SYSTEM-DEVELOPER-REFERENCE.md) 展开接口契约、数据流、图表口径、报告限制、部署和排障。
- [评测可视化与报告](backend/VISUALIZATION-AND-REPORTS.md) 说明交互图、SVG/PNG、离线 HTML、PDF、ZIP 和三节点验收。
- 算法和数据集扩展入口、暂存目录约束及发布口径见 [目录管理说明](backend/USER-GUIDE.md#算法与数据集目录管理)。
- 新增数据候选、官方来源和许可/谱系核验项见 [数据集候选登记表](backend/DATASET-CANDIDATE-REGISTER.md)。
- [资产目录与数据导入验收记录](backend/ASSET-CATALOG-ACCEPTANCE.md) 记录目录管理实现、TNO/VIFB 本地真实评测、环境限制和未完成项。
- [AI 接入与分析验收](backend/AI-PHASE-VALIDATION.md) 记录 DeepSeek 导入、脚本自动修复、隔离试跑和原生模型验收状态。
- [frontend](frontend/README.md) 包含工作台构建、历史目录设置与浏览器验收说明。
- [校园网部署](backend/STAGE7-OPERATIONS.md) 包含 SSH 访问、服务管理与备份恢复说明。
- [功能核查与完善计划](功能核查与完善计划.md) 记录五个数据集的全量口径、已部署范围、报告实测结果与后续验收条件。
- [下一阶段完善方向](下一阶段完善方向.md) 规划 AI 算法接入与结果分析、训练来源与公平比较、测试数据扩充和多服务器 GPU 评测。
- 完整测试资产包可由 `backend/scripts/package_full_assets.py` 生成。摘要验证入口为 `backend/scripts/verify_asset_release.py`。
- [openspec](openspec/) 保存规范和实施记录。

从仓库根目录生成样本清单。将数据根和输出目录替换为本机路径。

```powershell
cd backend
python -m pip install -r requirements.txt
python -m evaluation.datasets --data-root "<数据根>" --output "<输出目录>"
```
