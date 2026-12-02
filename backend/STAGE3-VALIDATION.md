# 第三阶段 CPU 验收记录

2026-12-02 在 Windows 宿主和 Docker Linux 容器完成 MTFusion 原生任务验证。生产运行通过 Flask 预检和提交，由独立 worker 认领，并在全部计算完成后发布结果。两次提交均复核了幂等行为。

| val 样本 | 运行 ID | 执行耗时 | 图像指标 | 任务分数 |
|---|---|---:|---:|---|
| M3FD `00048`、`00736` | `3d552a1a5a8b4675bbec8a63d3a700bf` | 333.26 秒 | 36/36 | mAP@0.50 = 0.969750，mAP@0.50:0.95 = 0.764462 |
| FMB `00043`、`00044` | `b4dccf4ad9444edeb68588b6152407e0` | 324.82 秒 | 36/36 | mIoU = 0.534947 |

- 两次运行均为 `SUCCEEDED`。4 张原尺寸融合 PNG 共得到 72 项有限的融合与 IQA 分数。任务分数对应各自的两张验收样本。
- 检测预测共 11 框，IoU 0.50 匹配得到 10 TP、1 FP、1 FN。分割预测保留原始类别 ID，15 类混淆矩阵包含全部 960,000 个有效像素，其中 740,388 个预测正确。Bicycle 的逐类结果保留，参考 mIoU 排除 ID 13。
- M3FD 和 FMB 的 SAM 辅助图分别覆盖 385 和 280 个 val 样本，摘要与第一阶段源图逐键绑定。模型容器读取 IR、VIS 和 SAM 图，真值由宿主评价器读取。
- 适配副本启用了原始源码中保留的 SAM 注入模块，与检查点的参数结构一致。检查点严格加载。复现使用全局种子 12345、原脚本模块状态和 batch size 1。
- 45 项后端测试通过，覆盖第二阶段回归、四种产物组合、SAM 变更、类别顺序、空预测和缺失预测、忽略像素及 Bicycle 排除规则。

## 参考复核

用两次已发布运行的预测和原始标签调用 MTFusion 的 `MeanAveragePrecison`、`hist_info` 和 `compute_score`。逐类及汇总 AP、IoU、mIoU、检测匹配索引和混淆矩阵共复核 47 项，全部一致，数值最大绝对差为 0。明细保存在 `运行产物/阶段3/native-metric-reference.json`。

在同一 CPU 镜像中运行原 `eval_detect_fusion` 和 `eval_seg_fusion`，四张图的提示和融合像素全部一致。检测类别、坐标和置信度逐框一致，分割类别 ID 逐像素一致。两份记录为 `mtfusion-m3fd-original-inference-reference.json` 和 `mtfusion-fmb-original-inference-reference.json`。

使用相同的四张融合 PNG 复算原参考脚本的 72 项融合与 IQA 分数，72 项均在 `1e-6` 容差内。最大绝对差为 `3.56×10⁻⁷`，出现在 SSIM。明细保存在 `运行产物/阶段3/fusion-iqa-reference.json`。

## 运行环境和复跑

推理容器使用 Python 3.11、PyTorch 2.7.1 CPU、TorchVision 0.22.1、OpenAI CLIP 1.0.1、timm 1.0.31 和 Ultralytics 8.3.40。指标环境使用宿主 Python 3.13.6、PyTorch 2.7.1 CPU 和 PyIQA 0.1.17。

- CPU 镜像摘要 `sha256:633587705164891a80f00a6a41ac8da6d7a6ebf44c25331831280b7189a4ffe7`
- 模型包 SHA-256 `5ba35546a92caeed9282b5c0470e732fed75c7caf4c3027c2d8713745ee6882d`
- 主权重 SHA-256 `0fd3db65ac8cd5c9ba1669a7e58c33996f900b036d2390293ad07971cc54abb7`

快照、样本预测和 CSV 位于论文工作区评测系统的 `运行产物/阶段3/acceptance-cpu/runs`，目录以运行 ID 命名。复跑命令及 CUDA 镜像配置见文档。CUDA 运行留待匹配设备验证。[后端使用说明](README.md) · [CPU/CUDA 运行环境](RUNTIME.md)

## 解压目录 SAM 复跑

从解压目录重新登记 M3FD 385 对、FMB 280 对 val SAM 图。两套清单覆盖 val 和 test，2,660 个辅助图条目的 SHA-256 与原 ZIP 登记结果一致。每个复跑样本都校验并解码新登记的两张 SAM 图，并确认这对张量进入编码器第 2、3、4 阶段。完整检查点沿用严格加载。

| val 样本 | CPU 运行 ID | 任务分数 |
|---|---|---|
| M3FD `00048`、`00736` | `4cabfc5f738b47bc83e8a97555add35f` | mAP@0.50 = 0.969750，mAP@0.50:0.95 = 0.764462 |
| FMB `00043`、`00044` | `42e61557732c40e8b9a4328b1930e7b1` | mIoU = 0.534947 |

两次均为 `SUCCEEDED`。融合图和原生预测逐文件摘要一致，72 项融合与 IQA 分数逐项一致。48 项回归测试通过。文件路径、运行时摘要和编码器阶段保存在 `运行产物/阶段3/sam-directory-rerun/sam-forward-evidence.json`。复跑产物位于同一目录下的 `state/runs`。
