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

只读检查确认远端 RTX 3090 主机能访问 CUDA，但该主机缺少本项目依赖和 Conda。对话已授权的根目录 `/nas/lailihao103/projects/IVIF-Evaluation-System-All/` 内唯一写入探针返回 `write_probe=denied`，所以没有上传仓库/数据/权重、创建环境或启动服务。待该目录授权可写后，按 [远端 Conda 流程](STAGE6-OPERATIONS.md#远端-gpu-conda-优先)继续 GPU 验收；连接信息保存在本地私有文件，不进仓库。
