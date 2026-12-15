# 发布基础算法库并完成测试范围验收

## Why

生产评测工作台目前只发布 AdaFusion、MTFusion 和 Pixel average。用户要求把本地基础算法库中的常用融合方法发布为可选模型；训练来源只作为解释信息，未知来源或跨数据集来源不得阻断组合评测。DFPIR 是可选的退化图像预增强步骤，不是融合模型。FLC-Rural 已有测试集全量清单，但之前只完成单样本 smoke。

## What Changes

- 发布 ControlFusion、DecompositionForFusion、DFPIR、SeAFusion、SegMiF、SHIP，以及 MMIF-CDDFuse 的 M3FD/FMB/MSRS 权重版本、MMIF-EMMA、ReCoNet 和 Text-IF；AdaFusion3 复用现有 AdaFusion，不重复登记。
- 为 DFPIR 增加通用前置增强接口，支持 DDL-12 红外与可见光选择并标注近似提示；训练来源和模型兼容性以说明信息呈现。
- 使用授权的 SegMiF Mask2 测试输入发布 FMB/MSRS 版本，发布 BTIFD 官方 30 对测试图并验证整集结果。
- 分节点验证 AI 隔离执行能力及 DeepSeek 连通状态，记录系统限制和余额错误。
- 训练来源不做准入判断；为泛化方法提供显式标记，未知来源也保持可选。
- 对每个发布版本使用真实测试样本完成推理 smoke，更新算法目录、模型来源和失败项记录。
- 尝试 FLC-Rural test 全量评测并记录结果；用户已决定跳过长时间全量验收，保留小批次与同一冻结样本 CPU/GPU 指标差异。
- 保留聊天式评测、MTFusion AI 自动导入、跨节点拆分和人群计数为后续迭代项。

## 验收标准

- 生产目录中每个通过 smoke 的模型均可被新建运行页选择、预检并导出结果；失败的版本不能伪装成可用发布。
- 同一融合模型可以选择多个数据集评测；训练元信息仅记录来源关系，不参与请求拒绝。
- DFPIR 作为可选预处理器与融合模型组合运行，输出增强图、融合图及所选 IQA/融合指标。
- FLC-Rural 的全量验收按用户决定跳过。保留已通过的小批次、失败和取消审计，完整吞吐留待后续评估。
- 记录 CPU/GPU 设备差异、吞吐、未完成的真人可用性观察和明确暂缓项。
