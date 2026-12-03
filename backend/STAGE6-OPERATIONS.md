# 阶段六：恢复、部署与验收

## 本地 CPU Compose

1. 复制仓库根目录 `.env.example` 为 `.env`，将数据集、阶段一清单、阶段四模型包、IQA 缓存、SAM 辅助清单和状态目录改为本机绝对路径。`IVIF_STATE_ROOT` 必须放在本机磁盘；SQLite WAL 不放到 NAS 或其他网络文件系统。
2. 在当前模型包均为你本人提供/审核过的可信代码时，运行单机 Compose 的 `trusted-local` profile。该 profile 在隔离的 API/worker 容器中直接启动已登记适配器子进程，不调用宿主 Docker daemon；它适合受控单用户研究环境。对未审查的第三方模型包，关闭该 profile，并依照 [RUNTIME.md](RUNTIME.md) 在宿主运行 API/worker，保持默认 Docker 模型容器隔离。
3. Compose 默认使用 `10.241.0.0/24` 项目网段，避开 Docker Desktop 常用的 `172.16.0.0/12` 池；若与本机路由冲突，在 `.env` 设置一个未占用的 `IVIF_DOCKER_SUBNET`。

```powershell
docker compose --profile trusted-direct up --build
```

浏览器访问 `http://127.0.0.1:8080`。GPU 主机配好 NVIDIA Container Toolkit 后，在相同命令追加 `-f compose.cuda.yaml`；CUDA 版本由该 overlay 的 `TORCH_CHANNEL=cu126` 提供。CUDA 服务使用 Compose 的 GPU device reservation，Docker 主机本身必须能访问 NVIDIA 设备。[Docker Compose GPU 配置](https://docs.docker.com/compose/how-tos/gpu-support/)

API 的 `GET /api/health/live` 表示 Flask 进程存活；`GET /api/health/ready` 会检查数据、清单、模型及状态目录是否存在并返回各项结果。

## 运行恢复

worker 每 10 秒左右续租一次（默认租约 30 秒），每次 claim 生成新的 fencing token 和 attempt 目录。默认最多两次尝试、单次最长两小时。进程被杀后，租约到期可由其他 worker 领取；旧 token 不能提交状态或覆盖新 attempt。可通过 `IVIF_WORKER_LEASE_SECONDS`、`IVIF_WORKER_MAX_ATTEMPTS` 和 `IVIF_WORKER_RUN_TIMEOUT_SECONDS` 调整。

常规部署中 API、worker 和 `state_root` 不要运行在 NFS 上。远端冻结验收因授权目录位于 NFS，脚本会设置 `IVIF_SQLITE_JOURNAL_MODE=DELETE`（关闭 WAL sidecar）并串行运行评测检查，不启动并发 API/worker 服务。重新启动 worker 会扫描过期 RUNNING 项；达到重试上限的项会转为 FAILED 并在运行详情中展示 `last_error`。

## 备份和恢复

备份前先停止 API 写入与 worker（等待活跃运行完成），再执行 SQLite online backup。只有引用目录已完整发布的终态运行会打包；进行中的/排队运行会阻止备份。

```powershell
python -m evaluation.backup backup "$env:IVIF_STATE_ROOT" "../../运行产物/阶段6/backup.zip"
python -m evaluation.backup restore "../../运行产物/阶段6/backup.zip" "../../运行产物/阶段6/restored-state"
```

压缩包内含一致性检查过的 SQLite 数据库、被引用的不可变运行产物目录和 SHA-256 清单。恢复要求目标为空，校验每个文件摘要及 `PRAGMA integrity_check`，不会覆盖现有内容。恢复后将 API/worker 的 `IVIF_STATE_ROOT` 指向恢复目录，再打开报告和 CSV 下载进行人工核对。

## 远端 GPU（Conda 优先）

若服务端 Docker daemon 不可访问，在远端登录后设置 `IVIF_REMOTE_ROOT` 为明确获准的项目子目录，然后运行：

```bash
export IVIF_REMOTE_ROOT=/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6
cd "$IVIF_REMOTE_ROOT"
bash backend/scripts/remote_gpu_prepare.sh check
```

脚本首先在获准根目录下创建并删除唯一临时写探针；失败会立即停止，不会尝试 sudo、换写路径或修改系统环境。若远端已有 Conda，则在 `.environment/ivif-gpu` 创建 Python 3.11 前缀环境；否则用远端现有 Python 在 `.environment/venv` 建项目内 venv。两种方式都将环境、包缓存、Torch/IQA 缓存及临时文件放在该项目目录，并安装 CUDA 12.6 PyTorch、CLIP、Ultralytics、仓库推理依赖及 SegFormer 的 MMCV 兼容依赖，最后检查依赖并核实 GPU。远程验收将模型描述预检超时设为 900 秒，以适应 NAS 冷读权重；可通过 `IVIF_DESCRIBE_TIMEOUT_SECONDS` 覆盖。[Conda 前缀环境](https://docs.conda.io/projects/conda/en/stable/user-guide/tasks/manage-environments.html) · [Conda 缓存位置](https://docs.conda.io/projects/conda/en/stable/user-guide/configuration/settings.html)

GPU 接收冻结验收命令：

```bash
bash backend/scripts/remote_gpu_prepare.sh acceptance
```

远端默认使用 `cuda:0`；共享 GPU 显存不足时，可将 `IVIF_ACCEPTANCE_DEVICE` 设为另一张可用卡（例如 `cuda:8`），脚本会将同一设备传给三组冻结样本检查。

远程执行需先在获准项目目录内提供代码、受 SHA-256 冻结的模型包/权重、最小样本以及相同数据集清单；设置 `IVIF_DATA_ROOT`、`IVIF_CATALOG_ROOT`、`IVIF_MODEL_ROOT`、`IVIF_STATE_ROOT`、`IVIF_IQA_CACHE`、`IVIF_AUX_ROOT` 和 `IVIF_DOWNSTREAM_DEFAULTS`。若还提供参考 YOLO/SegFormer 资产根目录，设置 `IVIF_REFERENCES`，验收脚本会在运行前登记对应默认权重。远端不启动公开监听。需要浏览时，API 绑定 loopback 并通过 SSH `-L` 端口转发。

如果模型包代码可信且该服务由单一研究者操作，可设置 `IVIF_RUNNER_MODE=trusted-local` 让适配器在 Conda 环境的子进程直接运行；默认保持 Docker runner。直接模式不具备容器隔离，禁止在其中运行未审查的第三方模型包。Conda 环境或项目写权限缺失时，应记录为环境阻塞并由目录管理员修正访问控制后重试；不得把数据、权重、缓存或结果写到获准根目录之外。

## 阶段六真实样本

在 `backend` 目录设置与上文一致的 `IVIF_*` 路径，然后依次运行既有真实样本检查。每次任务都会使用冻结清单和 sample key，输出在新的 `runs/<run_id>.attempt-1` 目录；后续运行可从 API 状态中的 `result.output_directory` 获取产物位置。

```powershell
python -m evaluation.check_stage2 --device cpu --adafusion-weight adafusion-checkpoint.pth
python -m evaluation.check_stage3 --device cpu --package mtfusion-sam-directory
python -m evaluation.check_stage4 --device cpu --source default
```

检查范围包括 AdaFusion/像素平均的 FMB 与 DDL-12、MTFusion 的 M3FD 与 FMB 原生任务，以及 M3FD/FMB/MSRS 的 YOLO/SegFormer 默认级联。LLVIP 仅做融合和 IQA；该数据集尚无默认 Person 权重，因此不虚报检测指标。GPU 复跑沿用同一组选择并将设备改为 `cuda:0`。

MTFusion 融合包依赖 OpenAI CLIP。仓库 Compose `trusted-direct` 使用的 API/worker 镜像包含该包；若在宿主运行 API/worker 并使用 Docker 模型隔离，注册 MTFusion 时应将 `IVIF_CPU_IMAGE` 指向 `ivif-evaluation-mtfusion:cpu`，不能使用仅含通用 IQA 依赖的 `ivif-evaluation-runtime:cpu`。检测和分割包分别在登记时使用 `IVIF_YOLO_CPU_IMAGE`、`IVIF_SEGFORMER_CPU_IMAGE`。若 Docker Desktop 在 LLVIP 高分辨率 AdaFusion 推理时退出码为 137，可增加 Docker 引擎可用内存；仅对自有可信代码，可按上文选择 `trusted-local` runner 做本机复核。
