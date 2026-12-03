# 阶段六验收记录

验收日期：2026-12-03。CPU 运行状态库、CSV 和模型产物位于工作区外的 `运行产物/阶段6/cpu-acceptance`，不纳入 Git。

## 环境与软件回归

| 检查 | 结果 |
|---|---|
| 后端回归 | `pytest -q`：66 passed |
| Vue 生产构建 | `vue-tsc --noEmit && vite build` 通过 |
| Compose CPU/CUDA 配置 | `docker compose ... config --quiet` 通过 |
| Compose 启动与 HTTP 冒烟 | API、worker、web 均启动；API live/ready 返回正常，Nginx 首页可读取，`/api/health/live` 反向代理返回 `{"status":"live"}` |
| OpenSpec | `openspec validate recover-and-deploy-evaluation-runs --json` 通过 |
| 本机运行环境 | Windows、Python 3.13.6 CPU PyTorch 2.7.1、Docker Desktop Linux 引擎 28.5.1；本轮调用的 CPU 镜像包括 runtime、MTFusion、SegFormer |

## 运行恢复与备份

- SQLite lease/fencing、超时、重复提交、旧数据库迁移、失败重试和历史下载兼容通过回归。真实 DDL-12 运行 `66f92eeb441a49339462bb514f7d35ca` 中断后由第二个 attempt 接管，`attempt_count=2`，最终 12/12 IQA 行成功。
- 最终验收状态库包含 18 个运行：15 个成功、3 个失败诊断记录。失败记录保留且没有被后续成功运行覆盖：AdaFusion/LLVIP 的 Docker 容器退出 137；两次 MTFusion 初始尝试记录了 CLIP 依赖未被宿主/通用镜像提供。使用本地直执行复核前者、使用 MTFusion 专用镜像解决后者。
- SQLite online backup 与 restore 实际通过：139 个文件，归档 SHA-256 为 `db7ccb3e2533dc2eb31c8e958150b475c80ec08ff33eea007795edbc0dad73bd`；恢复目录与归档摘要一致，SQLite 完整性检查通过。备份暂存目录已放到归档同盘目录，避免 Windows 沙箱临时路径过长。
- 本机 Docker 预占用了 Compose 默认子网池，因此 Compose 增加可覆盖的 `IVIF_DOCKER_SUBNET`（默认 `10.241.0.0/24`）；web 容器只补充 Nginx 启动必需的 CHOWN/SETGID/SETUID 能力，API/worker 仍丢弃全部 Linux capabilities。

## 真实 CPU 样本

所有成功运行均保存配置快照、融合 PNG、逐样本 CSV 和汇总 CSV；任务运行还保存预测、逐类结果与混淆/匹配明细。完整指标分数可通过本地运行目录的 `summary.csv` 查询。

| 模型与用例 | 运行 ID | 结果 |
|---|---|---|
| AdaFusion：FMB `00043`,`00044` | `97ebb0dbc70140bba92c8251af43cb6d` | 36/36 融合与 IQA 成功 |
| AdaFusion：DDL-12 `llsn` | `4d6b9b0431324784a22574070cb5287a` | 12/12 IQA 成功 |
| AdaFusion：DDL-12 `rhrn` | `a9dd253ebc5b46258f1fbd847b96ad06` | 12/12 IQA 成功 |
| AdaFusion：LLVIP `190001`,`190002` | `d3b88b9bcfcc44bfb99c978003bed18d` | 36/36 成功；受控本地直执行。默认 Docker 模式的第一次尝试 `6f4867482687473fb5a11199e1e2f516` 因容器退出 137 失败，增加 Docker Desktop 可用内存或仅对自有可信包使用 `trusted-local` 后可复跑 |
| 像素平均：FMB `00043`,`00044` | `c9eb9f58c6484c2e9b11e85b0ffc6dbd` | 36/36 融合与 IQA 成功 |
| 像素平均：DDL-12 `llsn` | `9958a873c44f4afcb7541ed63596b451` | 12/12 IQA 成功 |
| 像素平均：DDL-12 `rhrn` | `738a7d5404e14fb39334f08082f3a0d2` | 12/12 IQA 成功 |
| 像素平均：LLVIP `190001`,`190002` | `775c79e72dec49e0bfa17ba923c84721` | 36/36 融合与 IQA 成功 |
| MTFusion 原生 M3FD 检测：`00048`,`00736` | `364206af0e5e460ebf7bcd2f252133bb` | 2 张融合图、11 个真值框；36 行融合/IQA、检测复核通过；mAP@0.50 `0.96975`，mAP@0.50:0.95 `0.76446` |
| MTFusion 原生 FMB 分割：`00043`,`00044` | `d842d9656cd543b7a2f7916ed9338d5c` | 2 张融合图与原尺寸掩码；960,000 有效像素；原脚本口径 mIoU `0.5349468003` |
| AdaFusion + 默认 YOLO：M3FD `00048`,`00736` | `e1210127cda346598873d6e652278801` | 40/40 成功；mAP@0.50 `0.99500`，mAP@0.50:0.95 `0.78536` |
| AdaFusion + 默认 SegFormer：FMB `00043`,`00044` | `aab2d643717b41e8aa87b4d432ea0917` | 38/38 成功；960,000 有效像素；mIoU `0.4761034621` |
| AdaFusion + 默认 SegFormer：MSRS `00004N`,`00008N` | `c4d0849098134e61ba22a020f547b07b` | 38/38 成功；默认 MSRS 权重；mIoU `0.5353867253` |

MTFusion 登记时须将 `IVIF_CPU_IMAGE` 指向 `ivif-evaluation-mtfusion:cpu`（或等价专用 CUDA 镜像），该镜像包含 OpenAI CLIP。YOLO 与 SegFormer 分别使用 `IVIF_YOLO_CPU_IMAGE`、`IVIF_SEGFORMER_CPU_IMAGE`。AdaFusion LLVIP 在当前 Docker Desktop 的默认内存限额下发生过退出码 137；其余 Docker 隔离模式真实用例成功。

## 远端 GPU

本轮确认原目录不可写后，按用户授权新建了项目隔离目录 `/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6`。远端使用 Python 3.10.15 项目 venv、PyTorch 2.7.1+cu126、pyiqa 0.1.17 和 RTX 3090 `cuda:8`；`pip check` 与 CUDA 可用性检查通过。因该路径位于 NFS，验收禁用 SQLite WAL 并串行运行 worker。最小资产包共 189 个文件、5,843,415,040 字节，SHA-256 全量校验通过；数据仅包含冻结样本、标签与所需 SAM 图，未上传完整数据集。

远端真实 GPU 已完成的任务：

| 任务 | 运行 ID | 结果 |
|---|---|---|
| MTFusion 原生 M3FD 检测：`00048`,`00736` | `5a3d2cd51c394478b6dcdeceaad39dd0` | `SUCCEEDED`；11 个目标、11 个预测；36 条融合/IQA；mAP@0.50 `0.96975`，mAP@0.50:0.95 `0.7644619048` |
| MTFusion 原生 FMB 分割：`00043`,`00044` | `7cc96e7b9e5040e390cc0accc3620897` | `SUCCEEDED`；960,000 有效像素；36 条融合/IQA；mIoU `0.5303103932` |
| AdaFusion + 默认 YOLO：M3FD `00048`,`00736` | `b62ccd0d1a7245c8a0aeeadebe0ef0ee` | `SUCCEEDED`；40 条结果；mAP@0.50 `0.995`，mAP@0.50:0.95 `0.7853636364`；默认 YOLO 权重摘要核对通过 |
| AdaFusion + 默认 SegFormer：FMB `00043`,`00044` | `308e9f01473f46cbb1164cd2d64abb3c` | `SUCCEEDED`；38 条结果；960,000 有效像素；mIoU `0.4760774651`；FMB 权重摘要核对通过 |
| AdaFusion + 默认 SegFormer：MSRS `00004N`,`00008N` | `d56f840a7b704bb18083f6e1a1c0adcb` | `SUCCEEDED`；38 条结果；mIoU `0.5357067736`；MSRS 权重摘要核对通过 |

阶段二 AdaFusion 和像素平均模型的 GPU 运行也全部成功。每个常规数据集运行 36 条融合/IQA，DDL-12 每个退化条件运行 12 条 IQA：

| 模型 | 数据集与范围 | 运行 ID | 结果 |
|---|---|---|---|
| AdaFusion | FMB `val` | `23216aa0a7e9473cb9aca03c700e46ac` | 36/36 成功 |
| AdaFusion | DDL-12 `llsn` | `d76f139bdcd649e0b757d9bff0043595` | 12/12 成功 |
| AdaFusion | DDL-12 `rhrn` | `117534bd59c64a44b3071e67355d8e68` | 12/12 成功 |
| AdaFusion | LLVIP `val` | `95e56ef5161d487f9b6d6008e3a14a77` | 36/36 成功 |
| 像素平均 | FMB `val` | `c13dbe273f1d4d9da27a183f49395142` | 36/36 成功 |
| 像素平均 | DDL-12 `llsn` | `f46351446c134ef8b60aa2802922b50a` | 12/12 成功 |
| 像素平均 | DDL-12 `rhrn` | `4e0845a2b356422abe84c96138d4a7e2` | 12/12 成功 |
| 像素平均 | LLVIP `val` | `8bcd8052a0fa4996a78b644c26fce395` | 36/36 成功 |

### 同图 CPU/GPU 指标复核

对全部 13 个 GPU 运行保留的融合 PNG 执行了参考脚本 CPU 复算：372/372 项可比记录均有结果、无跳过项。216 项传统融合分数与参考实现一致（容差 `1e-6`）；SSIM 最大绝对差 `3.54e-7`。IQA 因 CPU/GPU 推理数值差异，有 138 项超过 `1e-6` 严格容差，绝对差最大值分别为 BRISQUE `0.06025`、CLIPIQA+ `0.000265`、MUSIQ `0.008864`、NIQE `0.001646`、PIQE `0.07387`、TReS `0.01156`。这份报告用于记录设备差异；它们不是融合/任务评测运行失败。逐项对照保存为本地 `运行产物/阶段6/gpu-acceptance/cpu-reference-check.json`。

13 个运行目录、融合图、预测、CSV 与参考对照报告已打包导入 `运行产物/阶段6/gpu-acceptance/`；归档 SHA-256：`b00b5c0ec660a12f9e2e7c72bd0fb78974037e1540cf1c52aeb9e0f50fef6277`。归档不纳入 Git。GPU 任务矩阵最终均为 `SUCCEEDED`，所有逐图指标行状态均为 `ok`。

完整性检查、CPU 环境的 66 项后端 unittest、全部 13 项 GPU 运行和同图参考复算均已完成。共享 GPU 的 cuda:0 曾因其他进程占用显存导致一次 MTFusion 运行部分失败；改用当时空闲的 cuda:8 后完整矩阵通过。远端资产、环境、SQLite 和运行产物均保存在用户授权的 Stage6 目录，不入 Git。
