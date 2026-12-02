# 评测系统后端

## 数据登记

在本目录使用 Python 3.10 或更新版本运行。依赖已安装时可直接生成清单。

```powershell
python -m pip install -r requirements.txt
python -m evaluation.datasets --data-root "../../数据集" --output "../../运行产物/阶段1"
python -m unittest discover -s tests -v
```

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
| `GET /api/runs/<run_id>/csv/<name>` | `samples` 或 `summary` | 可下载的 CSV |

未指定范围时使用清单的默认范围。未指定 `metrics` 时运行范围支持的全部指标。设备取 `cpu` 或 `cuda:N`，默认 CPU。传统指标使用 CPU，融合推理及 IQA 使用所选设备。每项指标单独记录实际设备。CSV 对未定义或无穷结果保留状态，汇总均值使用有限分数。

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
