# 评测系统当前范围与收尾验收

更新日期为 2026-12-15（Asia/Shanghai）。生产部署位于授权 NAS 项目 `IVIF-Evaluation-System-Stage6`。详细运行证据见[算法与数据集收尾验收](ALGORITHM-AND-DATASET-CLOSEOUT.md)和[算法目录盘点](ALGORITHM-CATALOG-INVENTORY.md)。

## 当前范围

工作台支持模型登记、测试范围及样本选择、CPU/GPU 预检与排队、融合/IQA/检测/分割、图像证据、比较分析以及 CSV/HTML/ZIP 导出。训练来源用于标注比较条件，未知或跨数据集来源不阻止评测。三台服务器共享 NAS 资产，各自运行 Web 和 worker，每条任务绑定一个节点和一个设备。

12 个数据集共 12,876 个测试用途样本。LLVIP 仅开放融合和 IQA，DDL-12 仅开放 IQA，BTIFD 使用官方 30 对 LWIR/VIS 测试图。KAIST 的约 36 GB 全量包已按要求跳过。SegMiF 使用 FMB/MSRS 的真实 Mask2 输入及对应权重。DFPIR 作为 DDL-12 可选前置增强器，可按退化条件或手动选择红外、可见光。红外条纹和低对比度采用近似提示，相关效果尚需独立验证。

## 验收与边界

- BTIFD 全集 run `f3c34ddc604f43bbaaeff75bc0f6e9d5` 在 10358 `cuda:0` 完成 30 张融合图和 540/540 条指标。已核对产物摘要和 Web CSV 下载。
- SegMiF-FMB、SegMiF-MSRS 及 DFPIR 红外、可见光均有真实样本 worker 验收。三个节点的网页、数据列表和 SegMiF/DFPIR 预检均已通过。
- FLC-Rural 整集 CPU 验收在多次未完成后按用户决定跳过，run `f668d2b24f1c48bfa63ff82a3df27431` 已取消并清理临时输入。修复后的 4 张测试图 72/72 成功，数据集继续保留供选择。整集吞吐和成功率尚未验收，见[详细记录](ALGORITHM-AND-DATASET-CLOSEOUT.md)。
- 2026-12-15 余额恢复后，三节点在线请求及 10358 生产对比分析成功。10358 的 ReCoNet 真实 AI 导入和样本试跑通过，10354 的隔离检查通过。10343 仍无法执行 AI 生成包，受 Bubblewrap、用户命名空间和 Docker 权限限制。详见[AI 复验记录](AI-PHASE-VALIDATION.md)。
- 已有 FLC-Rural 同图 CPU/GPU 对照的 18 项均成功，深度 IQA 最大绝对差为 `0.00362396240234375`。该结果仅代表所测样本和设备。
- 用户将自行进行最终人工验收。三名新用户无指导易用性观察尚未开展。

按要求保留聊天式 AI 评测、MTFusion 的 AI 自动导入、人群计数和单条任务跨服务器切片，当前暂不实现。
