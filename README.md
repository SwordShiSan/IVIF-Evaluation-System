# IVIF-Evaluation-System

红外与可见光图像融合评测系统。后端登记 M3FD、LLVIP、FMB、MSRS 和 DDL-12，执行融合、IQA、原生及级联下游评测。网页工作台提供预检、运行查看、证据对比和离线报告。

- [backend](backend/README.md) 包含数据登记、模型评测 API、worker 和测试说明。
- [工作台使用说明](backend/USER-GUIDE.md) 记录模型登记、数据选择、设备、结果查阅和导出流程。
- [frontend](frontend/README.md) 包含工作台构建、历史目录设置与浏览器验收说明。
- [校园网部署](backend/STAGE7-OPERATIONS.md) 包含 SSH 访问、服务管理与备份恢复说明。
- [功能核查与完善计划](功能核查与完善计划.md) 记录五个数据集的全量口径、已部署范围、报告实测结果与后续验收条件。
- 完整测试资产包可由 `backend/scripts/package_full_assets.py` 生成。摘要验证入口为 `backend/scripts/verify_asset_release.py`。
- [openspec](openspec/) 保存规范和实施记录。

从仓库根目录生成样本清单。将数据根和输出目录替换为本机路径。

```powershell
cd backend
python -m pip install -r requirements.txt
python -m evaluation.datasets --data-root "<数据根>" --output "<输出目录>"
```
