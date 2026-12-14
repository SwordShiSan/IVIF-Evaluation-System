# 多服务器评测节点

## 设计

三台服务器运行同一版本的 Flask/Waitress API 与独立 worker。浏览器通过三个 SSH 回环隧道分别调用节点 API；节点之间不互连，也不互相调度。每条任务由用户选定的节点本机 SQLite 队列执行，任务只绑定该机一张 GPU。推荐模式根据各节点 GPU 的探测健康、空闲显存、利用率和本地队列选择目标；没有空闲卡时可以选繁忙卡并排队。CPU 需要显式选择。

数据、模型包、权重、指标缓存、代码发布和各节点状态均保存在授权 NAS 路径 `IVIF-Evaluation-System-Stage6`。每节点仅写自己的 `deployment/runtime/nodes/<node-id>` 目录和 SQLite；不共享写入同一 SQLite。10358 目录为算法/数据集目录主节点，浏览器读取主目录摘要后，经短时、节点限定、HMAC Bearer token 同步登记元数据到在线节点。图像、权重和结果内容不在节点间传输，依赖共享 NAS 路径。

## 固定端口

| 节点 | SSH 别名 | 远端服务回环端口 | 本机浏览器端口 |
|---|---|---:|---:|
| 10358 | `10358` | 18080 | 18080 |
| 10343 | `10343` | 18080 | 18081 |
| 10354 | `10354` | 18081 | 18082 |

10354 上逻辑设备 `cuda:8`（UUID `GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125`）无法通过 NVIDIA 遥测查询，PyTorch 对该设备的显存/张量探测也会卡住。节点启动配置按 UUID 将它标记为不可用，不为它启动 worker；预检会在读取数据前返回明确的拒绝原因。GPU 遥测逐卡查询并行执行，单卡故障保留 UUID 和故障说明，不再拖慢整个节点的设备列表。其他 CUDA 设备继续按 UUID 与物理卡遥测匹配。手动下线设备可通过 `IVIF_GPU_EXCLUDED_UUIDS` 增加 UUID。不具备成功 bwrap 用户命名空间检查的节点会隐藏 AI 生成算法能力，普通可信模型仍可运行。

## 本机访问

Windows PowerShell 从仓库执行：

```powershell
./backend/scripts/start-campus-tunnels.ps1 Start
./backend/scripts/start-campus-tunnels.ps1 Status
./backend/scripts/start-campus-tunnels.ps1 Stop
```

打开 `http://127.0.0.1:18080`，使用已有工作台凭据登录。浏览器由 10358 页面取得短时访问 token，并直接访问 10343/10354 的本地转发端口；认证仍由 Basic 登录保护，token 不进入 query string。远端 Web 只监听回环地址。网页首次访问使用 Basic 登录框；API 的失效 token 返回 JSON 403，不再触发 Basic 登录框，避免跨节点请求错误时重复弹窗。

浏览器会省略同源 GET 的 `Origin` 请求头。节点收到有效 Bearer token 但没有该头时，服务端用当前请求自身的 `host_url` 作为 token 来源校验；带有 `Origin` 的跨端口请求仍严格匹配 token 绑定来源。若页面出现 `Node access token expired or invalid`，先确认三条隧道与三个 Web 服务状态，并检查浏览器访问的主机名/端口是否与允许来源一致。

## NAS 环境准备

所有脚本显式限制在 `/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6`。不要将项目、数据库、pip/uv 缓存、图像临时文件、日志或模型缓存写入系统盘。先在 glibc 最旧的 10354 上创建共享解释器：

```bash
export IVIF_REMOTE_ROOT=/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6
export IVIF_BACKEND_SOURCE="$IVIF_REMOTE_ROOT/deployment/releases/<candidate>/backend"
bash "$IVIF_BACKEND_SOURCE/scripts/build_shared_python.sh"
```

该脚本在 NAS 上从 Python.org 官方源码构建 CPython 3.10.22，并校验源码 SHA-256；构建只在 10354 执行，保证产物不要求高于 glibc 2.28。编译用到的头文件、解释器、运行库、临时文件、日志和缓存都留在 NAS，不安装系统包，也不使用 Conda。脚本同时从 SQLite 官方源码构建 3.55.0，使用官方 SHA3-256 校验，并只放入共享环境私有库目录，满足 `UPDATE ... RETURNING` 等运行时语法。PyTorch 与评测依赖复用当前 NAS `.environment/venv/lib/python3.10/site-packages`，通过新解释器的 `.pth` 文件只读加载；旧服务停止前不要修改或清理该目录。随后在每台机器分别校验 CPython、SQLite、torch、指标/下游包导入、CUDA 设备 UUID 与隔离能力：

```bash
export IVIF_REMOTE_ROOT=/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/bootstrap_shared_runtime.sh"
```

服务通过 PyTorch 查询 CUDA 逻辑设备 UUID，再与 `nvidia-smi` 的物理设备遥测按 UUID 关联。该轻量盘点不会逐卡创建 CUDA context；提交预检会对用户选中的具体设备做真实张量分配，worker 认领前再检查该 UUID 的显存。10354 的物理 GPU7 无法进入 CUDA 设备列表，因此显示为不可用；逻辑编号与物理编号不一致时仍按 UUID 显示正确物理卡。若某节点的共享二进制库或显卡驱动不兼容，则保留 CPU/API 能力并在节点状态中标注具体原因，不静默回退。

## 节点服务

每台服务器的用户环境变量应在执行脚本前设置；数据根目录指向同一份 `deployment/current-data`。10358 需要将旧工作台正在使用的状态库和有效结果迁入 NAS；10343/10354 在 NAS 创建空状态库。迁移期间先排空队列、停止旧服务，再按下面示例执行迁移。旧状态副本保留，验收前不删除。

```bash
export IVIF_REMOTE_ROOT=/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6
python "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/migrate_state_to_nas.py" \
  --source /var/tmp/ivif-evaluation-lailihao103/state \
  --destination "$IVIF_REMOTE_ROOT/deployment/runtime/nodes/10358/state" \
  --archive "$IVIF_REMOTE_ROOT/deployment/state-backups/fleet-cutover-10358.zip"
```

`migrate_state_to_nas.py` 拒绝仍有 QUEUED/RUNNING 任务的来源，并执行 SQLite 在线备份、归档摘要校验、空目录恢复演练、实际 NAS 恢复和 SQLite 完整性检查。它不会删除或修改旧状态目录。切换前后比较运行 ID、状态、产物目录和 SHA-256；NAS 数据库使用 SQLite DELETE journal mode。

三个节点使用同一个当前代码和共享 Python 环境。为每个节点配置自己的 `IVIF_NODE_ID`；标签和服务端口有默认映射，也可通过环境变量覆盖。节点清单随代码发布保存在 `backend/deployment/fleet-nodes.json`；认证摘要和至少 32 字节 token 密钥保存在 NAS `deployment` 目录。10358 的主 API 为 18080，10343 为 18080，10354 为 18081。服务管理命令：

```bash
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" start
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" status
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" logs worker-gpu-0
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" restart-worker
```

发布或完整重启前确认没有 QUEUED/RUNNING 任务。结果、历史和导出均保留节点来源；浏览器跨节点比较只在本机聚合，互相不暴露服务端口。单节点 AI 分析可用；当前跨节点 AI 文字分析要求同一节点。

## 验收清单

- [ ] 三台机器 Python、Torch/CUDA、指标、YOLO、SegFormer 和推理包版本相同；逐卡 CUDA 探测结果已记录。
- [ ] NAS 状态备份、空目录恢复、完整性和运行产物摘要一致；SQLite 采用 DELETE journal mode。
- [ ] 三个端口只监听 `127.0.0.1`，本机匿名请求未认证，SSH 隧道可打开工作台。
- [ ] 浏览器显示三节点逐卡健康、利用率、显存、队列、物理索引和设备错误；10354 物理 GPU7 不可选。
- [ ] 至少各在 10358、10343、10354 执行一条真实 GPU 评测；同一 GPU 不重叠认领，繁忙 GPU 任务可排队并取消。
- [ ] 三台服务结果详情、图像证据、CSV/HTML/ZIP 下载、运行比较与目录同步均通过浏览器验收。
- [ ] 10358 原服务与 NAS 状态切换可回退；三节点 worker 与服务重启后历史可读、队列可续跑。

## 2026-12-14 部署验收补充

- r14 部署后，三节点 Web、CPU worker 和健康 GPU worker 均为 RUNNING，健康探针返回 200；所有代码、运行时、临时目录和状态库仍位于授权 NAS 项目目录。
- 在本机 18080/18081/18082 隧道上检查未认证请求返回 401、认证健康接口返回 200。三台 GPU 实测各完成同一 FMB `val/00043` 像素平均运行；EN 均为 `6.3586530278809645`，三张 PNG 均为 800×600、453296 字节，逐样本 CSV 与融合图证据接口均可读取。
- 10354 的两条 `cuda:8` 预先生成队列任务在 r14 worker 重启后顺序完成；这验证了队列续跑，但暴露该卡预检会卡住。随后实测确认其 UUID 为 `GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125`，故 r15 将按 UUID 隔离；之后 10354 的 GPU 验收应使用其他推荐设备（例如 `cuda:7`），不能把 `cuda:8` 作为可用卡。
- 10358 `cuda:0` 实测首条任务成功、同卡第二条进入 QUEUED 并由取消接口转为 CANCELLED。r15 加入 CUDA 探测超时、显存门控的 PyTorch 回退和故障卡预检早拒绝，以及 NVIDIA 遥测并行逐卡回退。r17 将冷启动 CUDA 探测上限设为 45 秒；r18 将 NVML 失败后的 PyTorch 显存探测上限设为 45 秒（可由 `IVIF_GPU_MEMORY_PROBE_TIMEOUT_SECONDS` 配置，硬上限 120 秒）。真实复测又发现空闲 worker 会持续初始化 GPU 上下文，与预检争用驱动，r19 调整为先查本机队列、只有存在该卡的待处理任务时才执行显存探测；这样空闲 worker 不再反复创建 CUDA 上下文。
- 隧道脚本现从 SSH 别名生成临时配置，只删除不需要的远程转发，保留本机转发；失败子进程会被清理。`Start`/`Status` 验收显示三个隧道均已监听。
- 10354 首次 `cuda:0` 张量上下文探测耗时 26.79 秒，证明该节点是冷启动慢而非整体不可用；r17 将受限子进程探测上限设为 45 秒。`cuda:8` 仍因驱动/NVML 错误按 UUID 隔离。
- r16/r17 的回归及重启证据见阶段任务记录；完整浏览器页面的历史详情、报告包和跨节点比较仍以实际浏览器验收为准。

### 2026-12-14 r19 收尾验收

- r19 发布包 SHA-256：`F8FE4A6777DD8A2DEAB4D69E7ACA534CAAAD6C27DBE23A6E80D85DF77743E864`。三台服务器的 `deployment/current` 均指向 `deployment/releases/fleet-stage3-2026-12-14-r19`；Web、CPU worker、健康 GPU worker 均为 `RUNNING`，认证后的 `/api/health/ready` 三节点均返回 `200 ready`。状态库、发布包、缓存、运行临时文件和日志仍在 NAS 项目目录。
- r18 排查发现 10354 空闲 GPU worker 会在无任务时持续启动 PyTorch 显存探测子进程，和预检争用 GPU 初始化；r19 改为先检查本地设备队列，仅存在待处理任务时才探测显存。r18 曾出现 CUDA 预检达到 45 秒上限；部署 r19 后，10354 `cuda:0` 预检、队列认领和完整评测均成功，运行 ID `613e7bd6ec82432cb8b8ffd4b8343dbd`，状态 `SUCCEEDED`，EN `6.3586530278809645`，融合图证据和 CSV 均可读取。该验收模型是 Pixel average，覆盖的是节点/GPU 队列绑定和产物链路；像素平均本身不使用 CUDA 内核。独立 CUDA 张量探测成功，冷初始化约 18.55 秒；r18 显存门控探测约 7.45 秒。
- 三节点设备清单 API 响应时间为约 0.25–1.92 秒。10354 `cuda:8`/UUID `GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125` 仍标记 `unavailable` 且不可推荐；对应 worker 未启动。三台本机 SSH 隧道端口 `18080/18081/18082` 均显示 Running。
- 通过隧道重查三条跨节点历史运行，状态均为 `SUCCEEDED`；FMB 00043 的融合 PNG 均为 `800 × 600`、453296 字节，EN 均为 `6.3586530278809645`，逐样本 CSV、图像证据接口与未认证 `401` 均通过。当前 r19 运行另行核验成功。
- 算法/数据集目录同步完成：10343 和 10354 均确认主节点摘要 `d527d251851757d021a2ce40d8f61fc98fadecd3b1fe84f1c7e3b21de4f4de2d`，含 6 个模型和 6 个数据集发布。
- 本地后端回归为 `187 passed, 39 subtests passed`；前端 `npm run build` 成功。OpenSpec strict 校验通过，变更已归档至 `openspec/changes/archive/2026-12-13-select-evaluation-node-and-gpu`。自动化浏览器页面验收未完成：IAB 浏览器无法完成该站 Basic Auth（`ERR_INVALID_AUTH_CREDENTIALS`），而带 userinfo 的地址触发浏览器 History API 限制；相同凭据下三节点认证 API、页面静态资源和隧道检查均正常。因此真实用户浏览器的登录提示、页面布局和交互仍应在校园网 Chrome/Edge 做一次人工目视确认。

### 2026-12-14 默认级联配置与三节点收尾

- 三节点生产 API 当前都只公开 6 个模型包：AdaFusion、MTFusion、Pixel average，以及 M3FD YOLO、FMB SegFormer、MSRS SegFormer。旧运行时版本已退休；历史运行记录保留。三节点公开模型 ID 一致。
- 收尾时发现服务进程的 `IVIF_DOWNSTREAM_DEFAULTS` 指向共享 NAS 文件 `/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/state/downstream-defaults.json`，而该文件的 M3FD YOLO 绑定仍是已退休 ID `cfb2db28...`。更新后的文件摘要为 `c5280943b41eba357a9c7bd9eaf0520411ea164abb2c3a34513eb40c24a59143`，权限 `0600`；旧内容保存在 `state/downstream-defaults.pre-closeout-20261214.json`，SHA-256 `7f207670050a370b52390ea88c77f805e650a14ac75404dab3edbb57edf86934`。当前绑定统一指向 M3FD YOLO `ae21b6a9223f`、FMB SegFormer `0c5bb23eca93`、MSRS SegFormer `4e10df892a6b`。此路径位于授权 NAS，不占系统盘。
- 修正后，10358、10343、10354 均对 AdaFusion 和 Pixel average+默认 YOLO/SegFormer、MTFusion 原生检测/分割及 Pixel average 纯融合完成 CPU `preview`。全部返回 HTTP 200，任务来源、数据集类别协议、样本、指标计划及默认下游 ID 符合预期；没有提交推理任务。
- 三节点数据 API 均返回 11 个已部署数据集、15 个基础范围，清单合计 12,846 个样本。基础范围及 DDL-12/TNO 条件组合共 34 个选择端点逐一核对总量成功。三节点设备 API 均为 `ready`；10358 当时 4 张卡可推荐，10343 为 1 张，10354 为 5 张；10354 的 UUID `GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125` 仍不可选。
- 完整收尾范围、算法 ID、数据集样本数和未完成边界见[最终收尾与验收记录](FINAL-CLOSEOUT.md)。本次只做 API 目录、设备和任务预检；既有真实推理验收未重复运行。
