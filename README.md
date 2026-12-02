# IVIF-Evaluation-System

红外与可见光图像融合评测系统。后端登记 M3FD、LLVIP、FMB、MSRS 和 DDL-12，执行注册的融合模型并导出融合与 IQA 指标。MTFusion 可在 M3FD 和 FMB 分别完成原生检测与分割评测。

- [backend](backend/README.md) 包含数据登记、模型评测 API、worker 和测试说明。
- [frontend](frontend/README.md) 是后续评测工作台的代码目录。
- [openspec](openspec/) 保存规范和实施记录。

从仓库根目录生成样本清单。将数据根和输出目录替换为本机路径。

```powershell
cd backend
python -m pip install -r requirements.txt
python -m evaluation.datasets --data-root "<数据根>" --output "<输出目录>"
```
