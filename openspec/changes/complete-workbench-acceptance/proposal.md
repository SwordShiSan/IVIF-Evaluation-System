# 完成评测工作台可观测性与结果交付

## Why

五个数据集的全范围评测和服务器部署已有真实运行证据，但代码核查仍发现运行中只能看到状态、检测没有可导出的 PR 曲线、分割原始类别 ID 掩码不便下载、比较表不能导出，且历史列表混合验收与正式评测记录。长任务恢复也只覆盖租约与备份恢复的独立检查，尚缺少隔离环境下的整任务中断重试验收。需要把这些缺口补成可复核的产品功能和验收记录。

## What Changes

- 为运行记录保存租约隔离的执行阶段进度；对长时间模型调用只显示当前阶段，不伪造样本级百分比。设备 API 和运行页报告带时间戳的 GPU 显存、利用率信息。
- 为新运行增加用途标签并支持运行历史筛选，旧记录保持可读并归类为历史运行。
- 增加按指标展示的分数分布、分位数和异常样本入口；保留失败、未定义、正负无穷的独立状态。
- 在检测结果中导出可复算的逐类别 PR 曲线数据，显示图表与 IoU 阈值；增加预测 JSON 和原尺寸标注图下载。
- 支持语义分割原始类别 ID 掩码下载，并在页面显示忽略像素和均值排除口径。
- 允许下载当前兼容性比较结果 CSV。
- 增加隔离 SQLite 环境下模拟 worker 中断并验证自动重试、旧租约隔离与最终发布的集成验收。
- 补充模型包准备与登记、数据范围选择、设备选择、运行结果导出的正式操作说明，并更新功能核查文档和校园网发布记录。

## Impact

- Affected specs: `evaluation-workbench`, `fusion-evaluation-runs`
- Affected code: Flask API / SQLite run store / worker / review and reporting / Vue run history, run detail, comparison, and image evidence
- Database migration: additive nullable `progress` column; old rows and read-only historical databases remain supported.
- No dataset, model weight, prior run output, or credential is modified by this change.
- Live GPU utilization is host-wide telemetry and SHALL be labeled as shared-host status, not attributed to a single run.
- Human usability sessions require recruited participants; automated keyboard and viewport regression can be completed in this change, while external user feedback is recorded separately.
