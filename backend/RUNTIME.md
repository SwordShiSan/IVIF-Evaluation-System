# 第二阶段运行环境

以下命令在仓库的 `backend` 目录运行。模型和 IQA 使用配套的 PyTorch 2.7.1 与 torchvision 0.22.1。推理镜像基于 Linux Python 3.11。宿主 Python 运行 Flask、worker 和指标计算，依赖固定在两个 requirements 文件中。

## CPU

以 Windows PowerShell 为例，先启动 Docker Desktop 的 Linux 引擎。

```powershell
docker build -f Dockerfile.runtime -t ivif-evaluation-runtime:cpu .
python -m venv '../../运行产物/阶段2/host-venv'
$runtimePython = '../../运行产物/阶段2/host-venv/Scripts/python.exe'
& $runtimePython -m pip install --index-url https://download.pytorch.org/whl/cpu -c requirements.txt 'torch==2.7.1' 'torchvision==0.22.1'
& $runtimePython -m pip install -r requirements-inference.txt
```

用一张真实的 RGB 图像准备 IQA 缓存，建议图像两边至少有 224 像素。将缓存目录配置到评测进程，并为生成的验收记录指定工作区路径。

```powershell
$iqaCache = (New-Item -ItemType Directory -Force -Path '../../运行产物/阶段2/iqa-cache').FullName
& $runtimePython prepare_iqa.py '<真实图像路径>' --device cpu --cache-root $iqaCache --report '../../运行产物/阶段2/iqa-cpu-smoke.json'
$env:TORCH_HOME = Join-Path $iqaCache 'torch'
$env:XDG_CACHE_HOME = $iqaCache
```

缓存预热记录包含六个指标的得分、设备和耗时。指标完成后可复用缓存，模型运行容器关闭网络。缓存和报告位于本地运行产物目录。需要在 Linux Python 3.11 容器中单独复算 IQA 时，可用同一 Dockerfile 的 `--target iqa` 构建带评测依赖的镜像。

本机 CPU 实测使用 FMB 的 `vis/00043.png`。模型容器使用 Python 3.11.18，宿主 IQA 虚拟环境使用 Python 3.13.6、PyTorch 2.7.1+cpu、torchvision 0.22.1+cpu 和 PyIQA 0.1.17。下表耗时包含模型载入和单图评分。

| 指标 | 分数 | 秒 |
|---|---:|---:|
| NIQE | 5.147894 | 2.321 |
| BRISQUE | 20.798523 | 0.258 |
| MUSIQ | 47.186527 | 3.063 |
| CLIPIQA+ | 0.354508 | 15.761 |
| TReS | 57.621845 | 123.053 |
| PIQE | 26.507891 | 0.463 |

## CUDA

在提供 NVIDIA 容器运行时和 CUDA 12.6 兼容驱动的机器上构建 GPU 镜像。在新虚拟环境中将宿主 PyTorch 安装源改为 CUDA 12.6，保留其余依赖版本。用同一份数据清单、模型权重和 IQA 缓存复跑。

```powershell
docker build -f Dockerfile.runtime --build-arg TORCH_CHANNEL=cu126 -t ivif-evaluation-runtime:cuda .
python -m venv '../../运行产物/阶段2/host-venv-cuda'
$runtimePython = '../../运行产物/阶段2/host-venv-cuda/Scripts/python.exe'
$iqaCache = '<已复制到本机的 IQA 缓存目录>'
& $runtimePython -m pip install --index-url https://download.pytorch.org/whl/cu126 -c requirements.txt 'torch==2.7.1' 'torchvision==0.22.1'
& $runtimePython -m pip install -r requirements-inference.txt
& $runtimePython prepare_iqa.py '<同一真实图像路径>' --device cuda:0 --cache-root $iqaCache --report '../../运行产物/阶段2/iqa-gpu-smoke.json'
$env:TORCH_HOME = Join-Path $iqaCache 'torch'
$env:XDG_CACHE_HOME = $iqaCache
```

Linux 下可用 `python3.11 -m venv "$runtimeRoot/host-venv-cuda"` 建立虚拟环境，`runtimeRoot` 指向仓库外的运行目录，Python 可执行文件为 `$runtimeRoot/host-venv-cuda/bin/python`。

容器与宿主均需检测到请求中的 CUDA 设备。`cpu` 和 `cuda:N` 为运行接口支持的设备值。传统融合指标沿用 NumPy、SciPy 和 OpenCV 的 CPU 计算口径。比较 CPU 和 CUDA 的 IQA 分数时，对同一融合 PNG 分别执行指标。

### MTFusion 原生任务

使用 `mtfusion` 构建目标，分别准备 CPU 和 CUDA 模型镜像。该目标包含 CLIP、timm、原生检测头的后处理依赖和独立参考推理所用的 COCO 工具。

```powershell
docker build -f Dockerfile.runtime --target mtfusion -t ivif-evaluation-mtfusion:cpu .
docker build -f Dockerfile.runtime --target mtfusion --build-arg TORCH_CHANNEL=cu126 -t ivif-evaluation-mtfusion:cuda .
$env:IVIF_CPU_IMAGE = 'ivif-evaluation-mtfusion:cpu'
$env:IVIF_CUDA_IMAGE = 'ivif-evaluation-mtfusion:cuda'
```

完成后端使用说明中的资源配置后，CUDA 复跑命令为 `python -m evaluation.check_stage3 --device cuda:0 --package mtfusion-sam-directory`。登记阶段使用 CPU 镜像解析上下文，执行阶段使用预检冻结的 CUDA 镜像。检测 AP、分割混淆矩阵与传统融合指标使用宿主 CPU，融合推理和 IQA 使用请求设备。

## 参考复算

`scripts/verify_reference.py` 读取已完成运行的快照与逐样本 CSV，使用原参考脚本在相同图像上核对得分。可一次传入多份运行目录以复用 IQA 模型。

```powershell
& $runtimePython scripts/verify_reference.py '<运行目录>' --data-root '../../数据集' --references '../../参考资料' --iqa-cache-root $iqaCache --report '../../运行产物/阶段2/reference-check.json' --device cpu
```

可对同一运行目录指定 `--device cuda:0`，按需要调整 `--absolute-tolerance` 和 `--relative-tolerance`。报告保留观测分数、参考分数和逐项绝对差值。

## 第四阶段级联镜像

从 `backend` 构建两个下游运行环境。YOLO 使用与 MTFusion 相同的 Ultralytics 8.3.40，SegFormer 使用配套的 MMCV 1.3.0 和本地参考 MMSegmentation。登记模型时使用 CPU 镜像读取检查点兼容信息。

```powershell
docker build --target mtfusion -f Dockerfile.runtime -t ivif-evaluation-mtfusion:cpu .
docker build --target segformer -f Dockerfile.runtime -t ivif-evaluation-segformer:cpu .
```

在 CUDA 12.6 兼容机器上按前文配置宿主 CUDA PyTorch，再构建使用同一模型定义的 CUDA 镜像并执行验收。

```powershell
docker build --target mtfusion --build-arg TORCH_CHANNEL=cu126 -f Dockerfile.runtime -t ivif-evaluation-mtfusion:cuda .
docker build --target segformer --build-arg TORCH_CHANNEL=cu126 -f Dockerfile.runtime -t ivif-evaluation-segformer:cuda .
python -m evaluation.check_stage4 --device cuda:0
```

下游镜像标签可分别通过 `IVIF_YOLO_CPU_IMAGE`、`IVIF_YOLO_CUDA_IMAGE`、`IVIF_SEGFORMER_CPU_IMAGE` 和 `IVIF_SEGFORMER_CUDA_IMAGE` 覆盖。正式分割推理在容器中独立加载完整骨干与任务头，沿用 `test_palette.py` 的测试管线。原参考源码与冻结适配包分开保存。
