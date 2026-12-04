# 设计：运行结果包与样本证据

结果打包位于工作台导出边界，读取 `Review` 已发布的运行结果。API 从冻结运行中取得 CSV、`config.json`、`artifacts.json` 和 `task-results.json`，不接受外部路径。请求最多带 6 个不重复 `sample_keys`；每个 key 必须属于该运行快照。对所选样本调用现有 `Review.asset`，在写入归档前逐项校验摘要。

ZIP 使用稳定的顶层目录：`csv/`、`evidence/<key-hash>/`，并包含 `run.json`、`config.json`、`artifacts.json`、`task-results.json`（适用时）、`report.html`、`evidence-index.json`、`manifest.json` 和 `README.md`。归档清单列出除自身外每个成员的 SHA-256 和字节数。源图和掩码保持原始编码；检测真值保留原始标签，并额外导出校验后的绝对坐标 JSON；检测预测保留原始 JSON。

归档采用有界内存生成并限制未压缩总量为 128 MiB，超过上限返回 413，用户可减少样本证据。报告最多 24 MiB。无图导出仍包含完整 CSV、冻结配置、任务结果与无图 HTML。

HTML 继续将图像以内嵌 PNG 输出以保证离线可读。每个所选样本增加该样本的指标状态表；检测样本增加与 IoU@0.50 协议一致的 TP/FP/FN 匹配行。混淆矩阵保持完整且类别含义来自冻结任务协议。
