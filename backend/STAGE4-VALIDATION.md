# 第四阶段验收

在 Windows 宿主与 Docker Desktop Linux 容器中执行 CPU 测试。容器使用 Python 3.11、PyTorch 2.7.1+cpu 和 torchvision 0.22.1+cpu。YOLO 使用 Ultralytics 8.3.40。SegFormer 使用 MMCV 1.3.0、配套的本地 MMSegmentation 和两份完整 SeAFusion MiT-B3 检查点。

| 数据集 | 下游权重最终文件 SHA-256 |
|---|---|
| M3FD | `85445603df409e04cd3aa4c99efd810de150a732c052e9d700cf759675b70d23` |
| FMB | `d83480499775322661ceb9615eb7e4c50c419fd935eb8e5e90647fd28d3e65c0` |
| MSRS | `3f02353df08eb031e63d47a0b919e4354f100a1684549c05d0cf132d8d44f10e` |

## 参考口径

- YOLO 采用 `Ours/test.py` 的 `val()`，使用冻结清单生成独立验证视图。生产容器只接收融合 PNG，参考复算再提供真实标签。CPU 使用 `imgsz=640`、`rect=True`、`batch=1`、置信度 `0.001`、NMS IoU `0.70` 和最多 300 框。
- 两套 SegFormer 使用各自配套配置，并沿用 `test_palette.py` 的单图推理与尺寸还原流程。保存着色前的类别 ID，通过参考 `mean_iou` 对照逐类结果。FMB 保留完整 15 类矩阵，mIoU 排除 Bicycle 并跳过空并集。MSRS 使用九类协议。
- CPU 复现命令、下游权重登记与 CUDA 构建配置见 [后端使用说明](README.md) 和 [运行环境](RUNTIME.md)。

## 真实 CPU 运行

下列三组使用像素平均模型生成原尺寸融合图。每组两张图，均完成 36 项逐图融合与 IQA 结果。每张图的级联输入摘要与发布的融合 PNG 一致。

| 数据集与 val 样本 | 运行 ID | 级联结果 |
|---|---|---|
| M3FD `00048`、`00736` | `f37ecd9e53584b8396558433b545733d` | mAP@0.50 = 0.995000，mAP@0.50:0.95 = 0.784750，11 TP、2 FP、0 FN |
| FMB `00043`、`00044` | `63e6a646a72e46deaf749577021d2297` | mIoU = 0.520678，960,000 个有效像素，10 类进入均值 |
| MSRS `00004N`、`00008N` | `1a08eb7a2280441e9f0247d12d4d67ea` | mIoU = 0.496626，614,400 个有效像素，4 类进入均值 |

M3FD 另用 AdaFusion 在原始 `1024 × 768` 分辨率单独执行全流程。运行 `4f20281ad9e041c28712c0685a9f891e` 完成 36 项逐图融合与 IQA 结果，默认 YOLO 得到 mAP@0.50 = 0.995000、mAP@0.50:0.95 = 0.785364，11 TP、2 FP、0 FN。参考框、类别与置信度一致，AP 最大绝对差约 `1.1e-16`。首轮并发运行的融合容器以状态码 137 退出，以上采用成功的单独复跑。

登记该次运行的两张冻结 PNG 并显式选择同一 YOLO 版本后，运行 `04bae4a924c445c1aa8c9c2adf37115e` 生成的两份检测 JSON 与默认运行逐文件摘要一致。证据位于本地 `运行产物/阶段4/adafusion-m3fd-reference.json` 和 `运行产物/阶段4/adafusion-default-user-identical.json`。

M3FD 默认绑定和显式选择同一权重的任务运行分别为 `2f32bd5993f240fe8e65620058469519` 和 `6713f1659a584743b127ceb919b5947a`。两次运行的两份融合 PNG 和两份检测 JSON 摘要逐文件一致。记录位于本地 `运行产物/阶段4/yolo-default-user-identical.json`。

FMB 参考推理的两份掩码均逐像素一致，混淆矩阵和 IoU 完全一致。该子集的预测与真值均未出现 Bicycle，参考脚本与系统都对 10 类取均值，修正系数为 1。回归测试额外验证 Bicycle 被误预测时分母的变化。

MSRS 参考推理同样逐像素一致，混淆矩阵、逐类 IoU 和 mIoU 的最大绝对差为 0。M3FD 参考 YOLO 验证与系统使用同一批已发布的融合图和 11 个真值框，框、类别、置信度及 TP、FP、FN 一致，AP 最大绝对差为约 `1.1e-16`。三组明细位于本地 `运行产物/阶段4/downstream-reference.json`。

MTFusion 使用同一完整检查点和真实 SAM 输入，额外验证 M3FD 的强制 YOLO 级联以及 FMB 的强制 SegFormer 级联。运行 `50a29f4d3aa648ac97eaf25be738940f` 和 `c353416f84ce4c78a688e53b35ac40a5` 使用的 4 张融合图，与第三阶段对应原生运行逐文件摘要一致。路径来源和摘要位于本地 `运行产物/阶段4/mtfusion-native-cascade.json`。

53 项后端测试通过，覆盖原生优先、自动级联、强制级联、显式权重选择、类序错误、LLVIP 缺省权重、级联失败时的融合保留及两种 Bicycle 分母。

CUDA 构建和复跑命令见运行环境说明。此次验收的实测设备为 CPU。LLVIP 的单类流程和缺省回退已通过测试，专用默认权重继续预留。
