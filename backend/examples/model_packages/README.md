# 融合模型包

把模型包放在服务配置的模型根目录下，注册包目录、Python 入口和所需主权重。每个模型包通过两个函数提供能力声明和运行结果。

```python
def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}

def infer(request):
    # 用 request["samples"] 获取样本，以及每个输入相对 data_root 的路径。
    # 在 output_dir 下保存融合 PNG，按同一个 sample_key 返回。
    return {"samples": [
        {"sample_key": sample_key, "artifacts": {"fused_image": "fused/result.png"}}
    ]}
```

每个样本包括 `sample_key`、`condition`、`infrared`、`visible` 和确定性 `seed`。请求包括 `data_root`、`output_dir`、`weight_path`、`device` 和计划需要的 `artifacts`。无权重包的 `weight_path` 为 null。按样本返回 `error` 可以保留同一批次中其他样本的结果。

推理容器只接收冻结的模型输入、模型包、权重和本次工作目录。融合图片采用与源图一致的分辨率。服务校验产物后用样本键建立索引。

## 原生任务上下文

多任务模型可通过 `describe()` 返回 `contexts`。每个上下文声明唯一 `id`、`dataset_id`、按 ID 排序的 `classes`、`inputs` 和 `artifacts`。预检按当前数据集、类别顺序和所需产物选择一个兼容上下文。入参 `request["context"]` 包含冻结的声明。需要 `vis_sam` 或 `inf_sam` 时，样本包含对应的路径、尺寸及摘要。原生推理可以在样本结果的 `metadata` 对象中记录实际使用的提示与顺序。

- `detections` 是 JSON 数组，元素包含原图绝对像素坐标 `xyxy`、整数 `class_id` 和 `score`。空预测用空数组表示。
- `segmentation_mask` 是原图尺寸的 `L` 或 `P` 模式 PNG，像素保存原生类别 ID。

MTFusion 实例在 `mtfusion/adapter.py`。其 M3FD 与 FMB 上下文共享主权重，分别输出同次前向的融合图与对应预测。准备命令在副本中启用与主权重一致的 SAM 模块，并显式设置运行设备。

MTFusion 在容器中校验并解码冻结的 SAM 文件。样本的 `metadata.sam` 记录实际读取的 VIS、IR 语义图摘要和接收张量的编码器阶段。旧运行如需独立重放，可向 `evaluation.model_verify_mtfusion` 传入 `--model-package <当时登记的包目录>`，工具会验证该包的冻结摘要。

参考对照命令读取冻结运行，调用论文代码的检测或分割入口，逐样本核对提示、融合像素和原生预测。

```powershell
python -m evaluation.model_verify_mtfusion --actual-run "<运行目录>" --source "../../算法/MTFusion" --data-root "../../数据集" --auxiliary-root "<SAM资产根>" --weight "<fdsc_TA_TR_epoch-46.pth>"
```

## AdaFusion

在 `backend` 目录用原 AdaFusion3 源代码生成用于注册的本地包。下面的路径适用于论文工作区。

```powershell
python -m evaluation.model_stage_adafusion --source "../../算法/AdaFusion3" --output "<模型根>/adafusion"
```

使用包中的 `adapter.py`，并注册原实验的 `checkpoint.pth`。准备命令要求新目录，复制所需模型文件，并让临时标量跟随输入张量设备。推理保持原分辨率、VIS/IR 顺序和 PNG 量化，输入的宽高须为 8 的倍数。MoE 噪声使用运行种子和样本键派生的独立种子。

可按下列命令调用原 `test.py` 的读取和保存流程，并比较解码后的 RGB 像素。已有服务产物时可传入 `--actual-run <运行目录>`，按运行快照中的种子复算参考图。使用 DDL-12 时指定 `--condition`，GPU 复跑时同时指定已构建的 CUDA 镜像和 `--device cuda:0`。

验证默认要求 RGB 像素完全一致，并保留观测到的最大通道差值。允许一个 8 位量化级时，显式传入 `--max-pixel-difference 1`。

```powershell
python -m evaluation.model_verify_adafusion --manifest "../../运行产物/阶段1/fmb.json" --data-root "../../数据集" --source "../../算法/AdaFusion3" --weight "<checkpoint.pth>" --scope val --sample 00043 --sample 00044
```

## 像素平均融合

将 `pixel_average` 复制到模型根目录，注册其中的 `adapter.py`，主权重设为空。CPU 使用 NumPy，CUDA 使用 PyTorch；两种实现都将两张 RGB 图逐通道相加后整除 2，向下取整。CPU 路径不依赖 PyTorch，便于在无 Docker 的受控本机环境中验收传统融合指标。

## AI 导入 few-shot 示例

AI 导入会根据新算法源码中检测到的输入模态、颜色变换、权重格式和推理行为，动态选取最多两个示例；示例提供可核对的实现事实，不替代对新算法源码和权重的分析。

当前示例包括 AdaFusion、DeFusion、ReCoNet 和 [MMIF-EMMA](emma/README.md)。EMMA 示例记录了灰度红外、可见光 RGB/Y 通道、YCbCr 色度恢复、32 倍数分块处理和设备选择等可复用模式。其单样本隔离导入与作者输出对照结果见[资产验收记录](../../ASSET-CATALOG-ACCEPTANCE.md#2026-12-12-mmif-emma-ai-导入与作者输出对照)；示例包不含论文源码权重，也不是针对某个算法定制的系统提示词。
