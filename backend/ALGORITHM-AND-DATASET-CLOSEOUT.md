# 算法与数据集发布及收尾验收

检查日期：2026-12-15（Asia/Shanghai）
生产目录：授权 NAS `/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/`。本记录汇总本轮算法发布、测试数据范围、生产 smoke、FLC-Rural 全量任务和尚存边界；训练来源仅用于报告说明，不限制算法选择或评测。

## 评测协议与训练来源

训练来源、评测定位和执行准入分别记录。可同时选择同数据集训练、同数据集不同划分、跨数据集泛化、来源未知的模型；结果快照记录训练声明、权重 SHA-256、数据集版本和任务协议。系统不会因来源不同或未知而拒绝评测或比较。没有用户提供的划分信息时不推断 `train/val`。

本轮确认的标签：AdaFusion（源码目录也称 AdaFusion3）训练于 DDL-12；MTFusion 使用 M3FD、FMB、RGBT-CC 多数据集训练；ControlFusion 标记 DDL-12；DecompositionForFusion、MMIF-EMMA 和 ReCoNet 标记为泛化性方法；Text-IF 标记 EMS；CDDFuse 的 M3FD/FMB/MSRS checkpoint 分别声明对应数据集；SHIP 的三份 checkpoint 分别声明 M3FD/FMB/MSRS。M3FD YOLO、FMB SegFormer、MSRS SegFormer 属于下游基准权重，输入域是融合图像，不追溯训练融合图由哪种方法生成。DFPIR 的来源未知，仍可选择。

## 已发布算法和能力范围

正式目录按模型版本发布；同一算法不同训练权重是不同版本。AdaFusion3 复用 AdaFusion，不重复登记。失败版本在管理目录标记 `RETIRED`，运行历史保留；已发布模型仅在生产 smoke 通过后进入普通选择器。

| 算法 / 版本 | 能力与来源标签 | 当前状态及测试范围 |
|---|---|---|
| AdaFusion / AdaFusion3 | 纯融合；DDL-12 | 已发布。AdaFusion3 是同一方法别名，不建重复项。 |
| MTFusion | 原生融合、M3FD 检测、FMB 分割；M3FD/FMB/RGBT-CC | 已预置发布。两种任务均使用真实 `vis_sam` / `inf_sam`，不依赖 AI 导入。仅在已声明类别协议的数据集开放原生任务。 |
| Pixel average | 纯融合；无需训练 | 已发布，适用于任一含配对源图的融合范围。 |
| ControlFusion | 纯融合；DDL-12 | 已发布；M3FD test 生产运行成功，且默认 YOLO 级联成功。 |
| DecompositionForFusion | 纯融合；泛化性 | 已发布；此前真实样本 AI 导入 smoke 记录见[资产目录验收](ASSET-CATALOG-ACCEPTANCE.md)。 |
| DFPIR | DDL-12 可选源图增强；来源未知 | 独立预处理器，支持自动按退化条件选择红外或可见光，也可手动选择。红外条纹和低对比度使用近似提示，尚无原生红外训练效果证据。 |
| SeAFusion-FMB / SeAFusion-MSRS | 纯融合；分别声明 FMB / MSRS | 已发布；两种 checkpoint 均有既有生产真实样本 smoke。 |
| SHIP-M3FD / SHIP-FMB / SHIP-MSRS | 纯融合；分别声明 M3FD / FMB / MSRS | 已发布。三个正式版本均通过真实 test smoke；M3FD 生产运行见下表，FMB/MSRS 的官方 CDC 临时张量设备修复已纳入适配器。 |
| CDDFuse-M3FD / CDDFuse-FMB / CDDFuse-MSRS | 纯融合；各 checkpoint 绑定对应数据集 | 三种 checkpoint 均已发布且有此前真实 smoke。与正式包代码/权重摘要完全相同的 AI 导入重复版本已退役，避免选择器重复。 |
| MMIF-EMMA | 纯融合；泛化性 | 已发布；FMB test 真实 smoke 成功。 |
| ReCoNet | 纯融合；泛化性 | 已发布；FMB 真实样本 smoke 记录见[资产目录验收](ASSET-CATALOG-ACCEPTANCE.md)。 |
| Text-IF | 条件文本引导融合；EMS | 已发布；FMB val 真实 smoke 成功，实际提示随样本运行快照记录。 |
| SegMiF-FMB / SegMiF-MSRS | 纯融合输出；对应数据集 checkpoint | 已发布。使用作者提供的 `Mask2_fmb` / `Mask2_msrs`，按测试样本键绑定；FMB、MSRS 真实样本融合与 IQA 验收通过。内部语义编码用于融合，未声明原生分割评价输出。 |
| M3FD YOLO | 检测基准；M3FD 融合图训练 | 下游评价器独立发布；只在 M3FD 六类检测协议使用。 |
| FMB SegFormer | 分割基准；FMB 融合图训练 | 下游评价器独立发布；FMB 15 类协议。 |
| MSRS SegFormer | 分割基准；MSRS 融合图训练 | 下游评价器独立发布；MSRS 9 类协议。 |

`AdaFusion`、纯融合算法和融合图下游级联遵循统一接口；用户可以自由组合可兼容模型和数据集。任务指标只在具备真值和类别协议的范围开放：M3FD 检测、FMB/MSRS 分割；LLVIP 仅融合/IQA；DDL-12 仅 IQA，可选 DFPIR 增强红外或可见光。人群计数暂缓。

**节点选择限制：** AI 导入模型须通过 Bubblewrap 隔离检查。2026-12-15 在 10354 和 10358 实测隔离及 ReCoNet 导入包推理成功；10343 的用户命名空间受到系统限制，隔离执行未通过。可信预置模型仍按设备健康状态开放。余额恢复后的在线分析和导入复验已通过，见[AI 复验记录](AI-PHASE-VALIDATION.md)。

## 已部署测试数据

服务器当前公开 12 个仅评测用途的数据集，累计 12,876 个部署样本。测试目录按配对源图、可选任务标签和算法必需辅助输入整理；未下载训练集。实际请求由发布清单筛样，预检和提交会再次校验样本键与清单摘要。

| 数据集 | 已发布范围和数量 | 可计算指标 |
|---|---|---|
| AIRST-CS | test 368 | 融合、IQA |
| BTIFD | test 30 | 融合、IQA，使用 LWIR/VIS 配对 |
| DDL-12 | test 1,500，15 个退化条件各 100 | IQA；支持时可选 DFPIR 预增强 |
| FLC-Rural | test 4,173 | 融合、IQA |
| FMB | val 280、test 280 | 融合、IQA、15 类分割 |
| LLVIP | val 3,463、test 100 | 融合、IQA |
| M3FD | val 385、test 385 | 融合、IQA、6 类检测 |
| MSRS | val 361、test 361 | 融合、IQA、9 类分割 |
| NII-CU-MAPD | val 900 | 融合、IQA |
| RoadScene | test 221 | 融合、IQA |
| TNO | test 48，4 个条件组 | 融合、IQA |
| VIFB | test 21 | 融合、IQA |

KAIST 约 36 GB 的全量包按要求跳过。BTIFD 官方 v2 包中的 30 对公开测试图已核实并发布，NIR 和参考融合图未导入。当前 12 个数据集范围均由三节点生产 API 确认。数据集范围完整不代表每个算法已对每张图做过整集推理；除专项结果外，不宣称模型×数据集全笛卡尔积均已实跑。

## 本轮真实运行和导出证据

下表均为生产 API/worker 真实运行。源图和运行结果留在 NAS，仓库不包含权重、测试图和缓存。

| 用例 | 运行 ID / 节点设备 | 验收结果 |
|---|---|---|
| ControlFusion + M3FD test `00002` | `31b2b4492c5e4719a1f3d719a7355ce5`；10343 `cuda:0` | 20 项成功（18 融合/IQA + 2 检测）；13 个真值、27 个预测；mAP@0.50 `0.4638778409`，mAP@0.50:0.95 `0.3730959233`。 |
| Pixel average + DFPIR，DDL-12 `llsn/010167` | `ffc52d10119f430485938592be905e90`；10358 `cuda:1` | 6/6 IQA 成功；增强可见光与融合图产物均成功保留。 |
| SegMiF-FMB / SegMiF-MSRS | `b782a39051e14860b805209aa63018ec` / `8f9c20541d554aea9e1223d6e86c22af` | 使用真实 Mask2 输入完成生产 worker 样本融合与 EN、PIQE；对应清单覆盖 FMB 280、MSRS 361 个测试样本。 |
| DFPIR 红外 / 可见光 | `8e2c072c96bc4cb8bebe6df128663134` / `4dafa95e3a89495f89b9d2e5a71d4464` | 真实退化样本均完成增强、融合与 PIQE。红外条纹及低对比度采用近似提示，效果需另行研究。 |
| BTIFD test 全集 | `f3c34ddc604f43bbaaeff75bc0f6e9d5`；10358 `cuda:0` | Pixel average，30 张融合图、540/540 指标成功；逐图产物摘要及 CSV 下载已核对。 |
| Text-IF + FMB val `00043` | `8a1451334b774245b4228aa5fcc3cb36`；10358 `cuda:1` | 18/18 融合/IQA 成功；训练来源显示 EMS 跨数据集评测。 |
| MMIF-EMMA + FMB test `00043` | `e54e35f5074c4afea4851d75fcba6d7d`；10358 `cuda:1` | 18/18 融合/IQA 成功；训练定位为泛化。 |
| SHIP-FMB + FMB test `00043` | `cc06996176d149a59632c2475cb7aff0`；10358 `cuda:1` | 正式发布版本 18/18 成功。 |
| SHIP-MSRS + MSRS test `00004N` | `513afff9932b4a82a65b61a130790c73`；10358 `cuda:1` | 正式发布版本 18/18 成功。 |
| SHIP-M3FD + M3FD test `00048` | `c17992b7151f472a95b0d7fb833fa347`；10358 `cuda:0` | 正式发布版本成功；20/20 项（18 融合/IQA + 2 检测）成功，10 个真值框、14 个预测框；mAP@0.50 `0.995`，mAP@0.50:0.95 `0.8006049784`。 |
| Pixel average → 默认 FMB SegFormer，FMB test `00043` | `2dcacfd5cab247b5808eb6ed9cb8d42b`；10358 `cuda:1` | 18 项融合/IQA + mIoU 成功；480,000 有效像素，mIoU `0.4989954804`。 |

检测与分割导出包已保存于 NAS `deployment/runtime/closeout-audit/`。M3FD 检测包包含逐图 CSV、类别/AP/匹配表、真值和预测框 JSON、检测叠加图、HTML 报告及证据索引。FMB 分割包包含逐图/逐类 CSV、混淆矩阵、类别 ID 掩码、彩色预测和真值图、分割叠加图、HTML 报告及证据索引。对应 API 导出内容逐项实查通过。

## FLC-Rural 全量 CPU 与设备差异

FLC-Rural 全量任务最初 run `acbdf5ed694a4664b339948a01220916` 达到 8 小时 worker 超时。延长上限后的 `13f9079c41214b3bab9808dcb5c6cc08` 得到 52,112 条成功、23,002 条失败，但发布目录为空，结果已作废并保留原计数。清理逻辑存在将过期租约视为可删除运行目录的风险，现改为保护所有 RUNNING/QUEUED 目录，增加孤立目录保留期，且将结果写到独立于临时输入的目录并核验文件。无法从已丢失的 CSV 确认每条失败的具体原因。

修复后 4 张真实测试图 CPU 全指标 run `cdc91af5ac434e86b6393705daacdd79` 得到 72/72 成功且产物可读。相同冻结数据、Pixel average 和 18 项指标的整集 run `f668d2b24f1c48bfa63ff82a3df27431` 按用户最新决定取消，状态为 `CANCELLED`，停止了该任务专属子进程。范围为 10354 CPU 上 test 4,173 张，理论 75,114 行，清单 SHA-256 `84c0127d86a007932b2d4559010e31e4523ddc3dc4caab336d43a4beb7c47b82`。FLC-Rural 整集成功率和吞吐尚未验收，保留数据集与样本选择功能。跳过依据和原始计数见 NAS `deployment/acceptance/flc-rural-20261215/skip-decision.json`、`invalidated-run.json`。

同一冻结样本 `flc-rural/.../test/s15_000001` 在 10343 分别用 `cuda:0` 与 CPU 实跑 18 项：GPU run `0739325c951748e7a3eb0e0496191aff`，CPU run `8339302a201d46128efcc7ffdadf17fc`。两份 RGB 融合 PNG SHA-256 均为 `b9662da78bdc9850a4a2cf634e448dbe9f2dee20d159312ebd6a2d675b686c62`；18 项均成功，传统融合指标差值为 0，深度 IQA 最大绝对差 `0.00362396240234375`（MUSIQ）。这是单样本同图设备比较，不代表所有硬件型号差异上界。

## 仍未完成、阻塞和保留项

- SegMiF 已使用授权的作者 `Mask2_fmb`、`Mask2_msrs` 输入完成发布，清单记录样本绑定与 SHA-256。
- FLC-Rural 全量 CPU 验收已按用户决定跳过，75,114 行未通过整集验收。4 张样本的 72 条成功结果已保留。
- 三名新用户无指导易用性观察尚未执行；需要真实参与者，自动化代码测试不能替代。
- headless Chrome 已通过三条真实 SSH 隧道检查首页、三节点 API 和目录加载，且没有认证错误；Edge 人工目视与三名新用户无指导易用性观察仍未执行。`Node access token expired or invalid` 的同源请求根因已修复并在生产复验。
- 不要求每个算法×每个数据集做整集笛卡尔积推理。所有已发布数据集和兼容协议可在 API/前端选择；实际适用范围由输入/产物/标签协议确定。
- 按用户要求保留但暂不实现：聊天式 AI 评测、MTFusion 的 AI 自动导入、人群计数、单条任务跨服务器切片。当前多服务器只并发调度独立任务，每条任务固定一台机器和一个设备。

下一次更新应在 FLC-Rural worker 到达终态后填写运行成功/失败分母、全量 CPU 总耗时、融合图/指标 CSV 摘要，并据此更新[全阶段完成情况](PROJECT-STAGE-REVIEW.md)与 OpenSpec 任务状态。
