# IVIF-Evaluation-System

红外与可见光图像融合评测系统。第一阶段提供数据集登记和评测协议，覆盖 M3FD、LLVIP、FMB、MSRS 和 DDL-12。

- [backend](backend/README.md) 包含数据清单生成工具、运行说明和测试。
- [frontend](frontend/README.md) 是后续评测工作台的代码目录。
- [openspec](openspec/) 保存规范和实施记录。

从仓库根目录生成样本清单。将数据根和输出目录替换为本机路径。

```powershell
cd backend
python -m pip install -r requirements.txt
python -m evaluation.datasets --data-root "<数据根>" --output "<输出目录>"
```
