# 支持长时间完整数据集评测

## Why

完整数据集需要在单次模型进程中生成融合图并完成下游推理。固定 1,800 秒上限会使合法的大范围任务整体失败，且部署者无法按硬件吞吐量调整运行时间。

## What Changes

- 允许通过环境变量配置模型推理请求和 worker 单次评测的超时。
- 非法超时配置在进程启动或配置读取时给出明确错误，非正值按 1 秒处理。
- 记录长时间评测超时的部署操作说明和 LLVIP 全量范围。

## Impact

- Affected spec: `evaluation-workbench`
- Affected code: `backend/evaluation/model_runner.py`, `backend/evaluation/worker.py`, `backend/tests/test_model_runner.py`, `backend/STAGE7-OPERATIONS.md`
- Default timeout values and result formats remain backward compatible.
