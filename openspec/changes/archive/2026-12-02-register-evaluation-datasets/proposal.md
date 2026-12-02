## Why

评测需要可核对的样本身份、数据范围和标签来源。第一阶段统一登记五个本地数据集，供后续推理、指标计算和预检复用。

## What Changes

- 统一登记索引范围、测试目录和退化条件目录。
- 校验配对、图像和标签，保留计划分母与任务级可用性。
- 生成五份版本化清单及一份差异报告，记录数据集允许的指标。

## Capabilities

### New Capabilities

- `evaluation-dataset-registration` 管理评测范围、样本资产、标签和校验报告。

### Modified Capabilities

## Impact

新增后端 Python 模块、命令行入口和本地 JSON 产物。运行依赖 Pillow 读取图像和掩码。
