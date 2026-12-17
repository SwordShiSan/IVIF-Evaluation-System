# 评测系统后端

结果图表、离线报告和部署说明见[评测可视化与报告](VISUALIZATION-AND-REPORTS.md)。

## 数据登记

在本目录使用 Python 3.10 或更新版本运行。依赖已安装时可直接生成清单。

```powershell
python -m pip install -r requirements.txt
python -m evaluation.datasets --data-root "../../数据集" --output "../../运行产物/阶段1"
python -m unittest discover -s tests -v
```

## 第四阶段级联检测与分割

在本文件前文的后端环境上，选择一个包含融合模型与下游包的本地 `IVIF_MODEL_ROOT`，以及独立的 `IVIF_STATE_ROOT`。从 `backend` 运行以下命令登记三份默认权重。M3FD 使用 Ours YOLOv8s，FMB 和 MSRS 分别使用 SeAFusion 的完整 MiT-B3 检查点。

```powershell
python -m evaluation.model_stage_downstream --references '../../参考资料'
```

脚本打印版本 ID 和权重摘要，并将默认绑定保存到 `IVIF_STATE_ROOT/downstream-defaults.json`。可用 `IVIF_DOWNSTREAM_DEFAULTS` 指定绑定文件。模型、配置、权重和参考实现的适配副本均保存在本地模型目录。可通过 `--dataset` 只登记指定默认版本。

如有 LLVIP 配套的单类 `Person` 检测权重，可使用下列命令登记用户版本。SegFormer 用户版本另需传入对应的 `--config`。

```powershell
python -m evaluation.model_stage_downstream --references '../../参考资料' --dataset llvip --checkpoint '<LLVIP权重.pt>'
```

运行预检可传 `task_mode`，值为 `auto`、`native` 或 `cascade`。自动模式优先查找兼容的原生输出。传入 `downstream_model_id` 时使用该版本进行级联。只选择级联模式时使用所选数据集的默认绑定。LLVIP 自动评测在缺默认权重时返回 `skipped_metrics`，显式请求检测则返回权重缺项及仍可选择的指标。

```json
{
  "model_id": "<融合模型版本>",
  "dataset_id": "fmb",
  "scope": "val",
  "sample_ids": ["00043", "00044"],
  "task_mode": "cascade",
  "device": "cpu"
}
```

`task_protocol`、结果 CSV 和 `artifacts.json` 记录预测来源、权重版本及实际级联输入的融合图摘要。分割计分读取类别 ID PNG。FMB 的 15 类矩阵保留 Bicycle，mIoU 固定排除该类。

```powershell
python -m evaluation.check_stage4 --device cpu
python -m evaluation.model_verify_downstream <运行ID> --report '<参考对照.json>'
```

默认验收命令期望本地模型目录存在第二阶段的 `adafusion` 包及 `adafusion-checkpoint.pth`。如需复核显式权重覆盖，传入 `--source user`。原生复跑可用第三阶段命令，或传入 `--source native`、MTFusion 包和权重，并用 `--dataset` 选择原生任务支持的数据集。

上面的路径适用于仓库放在论文的 `评测系统` 目录下时。独立克隆时，传入本机的数据根与输出目录。输出目录包含每个数据集的 JSON 和 `validation-report.json`。命令成功表示报告已生成。使用报告中的 `issues` 和 `eligible_counts` 判断哪些样本可进入相应评测。

## 读取清单

1. 按清单的 `default_scope` 选择评测范围，或显式选 `scopes` 中的范围。例如 LLVIP 的 `val` 为全测试范围，`test` 为 100 对图像子集。DDL-12 的 `test` 由样本 `condition` 筛选退化条件。
2. 以 `sample_key` 为关联键。资产路径由 `数据根 / relative_root / 资产.path` 拼接。读取时可用资产的 `sha256` 校验内容。
3. 用 `protocol.allowed_metrics` 判断范围支持的指标家族，用样本的 `eligible_metrics` 判断输入是否通过校验。检测的 `label.boxes` 使用原图像素 `xyxy`。有标签但无目标的样本返回空框列表。分割读取 `label.path` 对应的 ID 掩码，类别顺序与忽略值来自 `protocol`。
4. 汇报覆盖率时使用 `planned_count` 作分母。`paired_count` 记录通过配对与尺寸检查的样本数。`annotated_count` 记录有效标签数。`eligible_counts` 同时考虑配对、训练索引交叠以及任务所需标签。

报告和清单通过同一个 `manifest_sha256` 关联。校验摘要时移除清单的 `manifest_sha256`，将其余内容按 UTF-8 编码为键排序、非 ASCII 保留、无分隔空格的 JSON，再计算 SHA-256。范围差异单列共同样本中图像字节发生变化的键。

## 模型登记与评测

阶段二支持 12 项融合指标和 6 项无参考 IQA。DDL-12 运行使用 6 项 IQA。准备 Docker 镜像、Python 依赖和 IQA 权重缓存，并把模型包及主权重放在服务配置的模型根下。[CPU/CUDA 环境](RUNTIME.md) · [AdaFusion 与像素平均模型包](examples/model_packages/README.md)

API 和 worker 使用相同的环境变量。以下为论文工作区中的示例配置，执行位置为 `backend`。

```powershell
$env:IVIF_DATA_ROOT = (Resolve-Path '../../数据集').Path
$env:IVIF_CATALOG_ROOT = (Resolve-Path '../../运行产物/阶段1').Path
$env:IVIF_MODEL_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段2/model-packages')
$env:IVIF_STATE_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段2/state')
$env:IVIF_IQA_CACHE = [IO.Path]::GetFullPath('../../运行产物/阶段2/iqa-cache/torch')
python -m flask --app evaluation.api:create_app run --host 127.0.0.1
```

在另一个采用相同配置的终端运行 `python -m evaluation.worker`。默认镜像为 `ivif-evaluation-runtime:cpu` 和 `ivif-evaluation-runtime:cuda`，可分别用 `IVIF_CPU_IMAGE` 与 `IVIF_CUDA_IMAGE` 指定已构建的镜像。

| 接口 | JSON 或参数 | 返回 |
|---|---|---|
| `GET /api/metrics` | | 指标 ID、类别、依赖产物和比较方向 |
| `POST /api/model-packages` | `name`、模型根相对 `package`、包内 `entry`、模型根相对 `weight` 或 null | `model_id` 和能力声明 |
| `POST /api/runs/preview` | `model_id`、`dataset_id`，可选 `scope`、`condition`、`sample_ids`、`metrics`、`device`、`seed` | `preview_id`、冻结的执行计划和分母。资源缺失时返回 422 及详情 |
| `POST /api/runs` | `preview_id`，请求头 `Idempotency-Key` | HTTP 202、`run_id`、状态 |
| `GET /api/runs/<run_id>` | | 状态与结果索引 |
| `GET /api/runs/<run_id>/csv/<name>` | `samples`、`summary`，或原生任务的 `classes`、`detection-matches`、`confusion-matrix` | 已发布的 CSV |

未指定范围时使用清单的默认范围。未指定 `metrics` 时运行范围支持的融合指标和 IQA，并选择模型上下文可提供的原生任务指标。设备取 `cpu` 或 `cuda:N`，默认 CPU。传统指标和任务评价器使用 CPU，模型推理及 IQA 使用所选设备。每项指标单独记录实际设备。CSV 对未定义或无穷结果保留状态，汇总均值使用有限分数。

四组真实小样本验收使用独立 worker 进程。在已配置模型根和缓存的终端中运行：

```powershell
python -m evaluation.check_stage2 --device cpu --adafusion-weight adafusion-checkpoint.pth
python -m evaluation.check_stage2 --device cuda:0 --adafusion-weight adafusion-checkpoint.pth
```

验收命令处理 FMB `val` 和 DDL-12 `llsn` 各两个样本。启动前使用空的验收状态目录，确保独立 worker 处理此次提交的任务。结果保存在状态目录的 `runs/<run_id>`，包含配置快照、产物索引、融合 PNG 和两份 CSV。

给参考核对工具传入现有运行目录，即可在同一批融合 PNG 上复算指标。GPU 复跑时也可给它传入 CPU 运行目录，并把 `--device` 改为 `cuda:0`。这样可以从报告读取同图分数差异。

```powershell
python scripts/verify_reference.py "<运行目录>" --data-root "$env:IVIF_DATA_ROOT" --references "../../参考资料" --iqa-cache-root "../../运行产物/阶段2/iqa-cache" --device cpu --report "<比对报告.json>"
```

## MTFusion 原生检测与分割

MTFusion 在 M3FD 使用六类检测上下文，在 FMB 使用十五类分割上下文。一次原始分辨率推理同时产生融合 PNG 和相应预测。主检查点、CLIP 权重和提示随模型包固定，阈值和输入配置随运行冻结。两个上下文沿用原脚本中的模块状态和 batch size 1，种子和每张图实际使用的提示保存在快照和产物索引中。[真实样本 CPU 验收记录](STAGE3-VALIDATION.md)

在 `backend` 运行以下命令，从解压后的 `vis_sam`、`inf_sam` 目录登记 SAM 输入。清单保存数据根下的原始路径、源图摘要、SAM 摘要和尺寸。M3FD 的 `test` 优先使用其独立 SAM 目录。FMB 的 `test` 在核对源图与根目录字节一致后使用根目录 SAM。只有 ZIP 时可以把 `--data-root` 替换为 `--archive <数据集 ZIP>`。用已有阶段二环境执行本节命令，或按 [CPU/CUDA 环境](RUNTIME.md) 配置依赖及 IQA 缓存。

```powershell
python -m evaluation.auxiliary_assets --data-root '../../数据集' --manifest '../../运行产物/阶段1/m3fd.json' --output '../../运行产物/阶段3/sam-directory-rerun/auxiliary'
python -m evaluation.auxiliary_assets --data-root '../../数据集' --manifest '../../运行产物/阶段1/fmb.json' --output '../../运行产物/阶段3/sam-directory-rerun/auxiliary'
python -m evaluation.model_stage_mtfusion --source '../../算法/MTFusion' --output '../../运行产物/阶段3/model-packages/mtfusion-sam-directory'
Copy-Item -LiteralPath '../../算法/MTFusion/checkpoints/experiment/fdsc_TA_TR_epoch-46.pth' -Destination '../../运行产物/阶段3/model-packages/'
docker build --target mtfusion -f Dockerfile.runtime -t ivif-evaluation-mtfusion:cpu .
```

沿用前文的 `IVIF_DATA_ROOT`、`IVIF_CATALOG_ROOT` 和 `IVIF_IQA_CACHE`，再设置以下变量。

```powershell
$env:IVIF_MODEL_ROOT = (Resolve-Path '../../运行产物/阶段3/model-packages').Path
$env:IVIF_AUX_ROOT = (Resolve-Path '../../运行产物/阶段3/sam-directory-rerun/auxiliary').Path
$env:IVIF_STATE_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段3/sam-directory-rerun/state')
$env:IVIF_CPU_IMAGE = 'ivif-evaluation-mtfusion:cpu'
$env:IVIF_CUDA_IMAGE = 'ivif-evaluation-mtfusion:cuda'
python -m evaluation.check_stage3 --device cpu --package mtfusion-sam-directory
```

验收命令使用 Flask 登记接口和独立 worker，依次运行 M3FD `00048`、`00736` 和 FMB `00043`、`00044`。在空队列中运行，以便每次 worker 认领刚提交的任务。可用 `--dataset m3fd` 或 `--dataset fmb` 选择单项，`--submit-only` 仅入队，`--verify-run <run_id>` 检查已发布的运行。服务模式使用上文相同的 Flask 和 worker 启动命令。模型登记填写 `package: "mtfusion-sam-directory"`、`entry: "adapter.py"` 和 `weight: "fdsc_TA_TR_epoch-46.pth"`。在 `config.json` 可回查 SAM 原始路径，在 `artifacts.json` 的 `metadata.sam` 可核对容器实际解码的两个摘要和接收这对张量的编码器阶段。

每个运行目录包含 `config.json`、`artifacts.json`、融合 PNG、原生预测和 CSV。M3FD 汇总报告 `map50`、`map50_95`，并导出 IoU 0.50 的检测匹配。FMB 汇总报告原脚本口径的 `miou`，计算时忽略真值 255 和均值中的 Bicycle（ID 13）。仍可在 `classes.csv` 及 `confusion-matrix.csv` 查看 Bicycle。任务行在 `samples.csv` 中关联每张图的预测及状态，分数在 `summary.csv` 按整个样本集计算。任一所选样本的任务预测缺失时，保留已处理明细，汇总分数留空。

在兼容 CUDA 容器及宿主 Python 环境中可重跑相同的样本、清单和参考种子。模型登记阶段仍需 CPU 镜像。

```powershell
docker build --target mtfusion -f Dockerfile.runtime --build-arg TORCH_CHANNEL=cu126 -t ivif-evaluation-mtfusion:cuda .
$env:IVIF_STATE_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段3/acceptance-cuda')
python -m evaluation.check_stage3 --device cuda:0 --package mtfusion-sam-directory
```

给原生参考评分工具传入两条运行目录。上文的 `verify_reference.py` 也支持同一组运行目录，独立复算 72 项融合和 IQA 分数。

```powershell
python scripts/verify_native_metrics.py "<M3FD 运行目录>" "<FMB 运行目录>" --data-root "$env:IVIF_DATA_ROOT" --mtfusion-source '../../算法/MTFusion' --report "<任务比对报告.json>"
```
