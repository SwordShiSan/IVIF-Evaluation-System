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

推理容器只接收冻结的源图、模型包、权重和本次工作目录。融合图片采用与源图一致的分辨率。服务校验 PNG 后用样本键建立产物索引。规划器也识别供后续阶段使用的 `detections` 和 `segmentation_mask`。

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

将 `pixel_average` 复制到模型根目录，注册其中的 `adapter.py`，主权重设为空。该模型在所选设备上对两张 RGB 图逐通道取整数平均值，向下取整。
