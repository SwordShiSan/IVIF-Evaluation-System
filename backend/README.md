# 评测系统数据登记

在本目录使用 Python 3.10 或更新版本运行。依赖已安装时可直接生成清单。

```powershell
python -m pip install -r requirements.txt
python -m evaluation.datasets --data-root "../../数据集" --output "../../运行产物/阶段1"
python -m unittest discover -s tests -v
```

上面的路径适用于仓库放在论文的 `评测系统` 目录下时。独立克隆时，传入本机的数据根与输出目录。输出目录包含每个数据集的 JSON 和 `validation-report.json`。命令成功表示报告已生成。使用报告中的 `issues` 和 `eligible_counts` 判断哪些样本可进入相应评测。

## 读取清单

1. 按清单的 `default_scope` 选择评测范围，或显式选 `scopes` 中的范围。例如 LLVIP 的 `val` 为全测试范围，`test` 为 100 对图像子集。DDL-12 的 `test` 由样本 `condition` 筛选退化条件。
2. 以 `sample_key` 为关联键。资产路径由 `数据根 / relative_root / 资产.path` 拼接。读取时可用资产的 `sha256` 校验内容。
3. 用 `protocol.allowed_metrics` 判断范围支持的指标家族，用样本的 `eligible_metrics` 判断输入是否通过校验。检测的 `label.boxes` 使用原图像素 `xyxy`。有标签但无目标的样本返回空框列表。分割读取 `label.path` 对应的 ID 掩码，类别顺序与忽略值来自 `protocol`。
4. 汇报覆盖率时使用 `planned_count` 作分母。`paired_count` 记录通过配对与尺寸检查的样本数。`annotated_count` 记录有效标签数。`eligible_counts` 同时考虑配对、训练索引交叠以及任务所需标签。

报告和清单通过同一个 `manifest_sha256` 关联。校验摘要时移除清单的 `manifest_sha256`，将其余内容按 UTF-8 编码为键排序、非 ASCII 保留、无分隔空格的 JSON，再计算 SHA-256。范围差异单列共同样本中图像字节发生变化的键。
