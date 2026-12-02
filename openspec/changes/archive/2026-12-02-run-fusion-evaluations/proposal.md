## Why

数据登记已经提供可复算的样本。第二阶段用登记的模型自动生成融合图和 18 项适用指标的结果，并通过冻结输入、权重和运行环境记录每次评测的数值口径，供后续比较和复现。

## What Changes

- 增加模型包登记、产物规划、运行预检、异步提交与 CSV 查询。
- 在独立容器中运行 AdaFusion 和像素平均融合模型，支持 CPU 与指定 CUDA 设备。
- 复用阶段一的样本协议，冻结输入、主权重、环境和随机种子。
- 实现 12 项参考融合指标和 6 项无参考 IQA，报告逐样本及分组覆盖。

## Capabilities

### New Capabilities

- `fusion-evaluation-runs` 提供从模型登记到评测交付的运行接口。

### Modified Capabilities

无。

## Impact

Flask API 和独立 worker 共用 SQLite 及运行目录。模型包、输入图、权重和 IQA 缓存由本机提供。仓库包含执行配置、验收工具和接口说明。
