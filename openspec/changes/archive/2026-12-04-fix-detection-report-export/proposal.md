# 修复检测结果包中的离线报告渲染

## Why

真实 M3FD 检测运行在导出 ZIP 时返回 HTTP 500。逐样本检测匹配 CSV 将目标框和预测框索引作为字符串读取，而离线报告模板直接将字符串与整数比较，并据此索引数组。检测类运行因此无法导出结果包，阻断检测结果交付。

## What Changes

- 在离线报告模板中将检测匹配索引和类别编号安全转换为整数，并检查数组边界。
- 对空值、空字符串、负数和越界索引显示缺省值，不影响其他有效匹配行。
- 增加回归用例，覆盖 CSV 文本索引及 TP、FP、FN 行。
- 保持原检测匹配 CSV/API 字段类型和其他报告内容不变。

## Impact

- Affected spec: `evaluation-workbench`
- Affected code: `backend/evaluation/templates/run_report.html`, `backend/tests/test_workbench.py`
- No database, result schema, or runtime migration is required.
