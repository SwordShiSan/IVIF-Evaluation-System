# 算法目录接入盘点

盘点日期：2026-12-09
原生代码位置：`评测系统/算法/`（不进入 Git 的论文与算法资产目录）。
目的：安排 AI 接入和评测验收批次，不把目录存在、发现权重或代码能导入等同于模型已通过评测。

## 2026-12-14 收尾状态

- **生产融合算法：** 三台评测节点的 `/api/model-packages` 均只公开 AdaFusion、MTFusion、Pixel average 三个融合模型；每台另公开 M3FD YOLO、FMB SegFormer、MSRS SegFormer 三个下游评价器。旧运行时登记版本已退休但保留历史记录。本轮按 checkpoint SHA 补录 AdaFusion 的 DDL-12 来源、MTFusion 的 M3FD/FMB/RGBT-CC 来源及三个下游基准的融合图训练域；数据集声明不包含用户未提供的 split。Pixel average 为无参数基线，标记 `untrained`。训练来源仅作解释，不阻止评测或测试协议兼容的比较。
- **MTFusion：** 生产包是预置原生适配，不依赖 DeepSeek 生成代码；M3FD 六类检测和 FMB 十五类分割都可使用真实 SAM 输入进行评测。MTFusion 的 AI 自动生成适配器仍暂缓。
- **下游默认权重：** AdaFusion 和 Pixel average 在 M3FD/FMB/MSRS 上可以级联到各自兼容评价器。三节点共用 NAS 上的默认绑定文件 `/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/state/downstream-defaults.json`；旧文件曾指向已退休 YOLO ID，已更新为当前正式包，并保留 `downstream-defaults.pre-closeout-20261214.json` 备份。三台服务器上的 CPU 预检均确认默认 YOLO/SegFormer ID、任务协议和指标计划一致。
- **节点与数据目录：** 三台服务器的正式模型 ID、11 个数据集及 15 个基础范围一致；含 DDL-12/TNO 条件项的 34 个范围选择端点逐节点检查成功。实际清单合计 12,846 个已部署样本。当前逐节点可评测性和已知边界详见[最终收尾与验收记录](FINAL-CLOSEOUT.md)。
- **范围结论：** 生产模型选择器中的 3 个融合模型和 3 个默认下游任务评价器都已接入。其他本地源码候选及只有隔离 AI 试验记录的模型没有全部发布；它们的权重用途/协议/来源缺项列在本盘点后文，不能写成已全部生产可评。

### 当前正式模型 ID

| 用途 | 模型 | model_id |
|---|---|---|
| 融合 | AdaFusion | `bf30f714164cc2dc8b19ccd0d3ed541bb478ff63eea5a428234cabcda691239a` |
| 融合、原生检测与分割 | MTFusion | `c6da1d970aa6abf7da4638fc7c0d7a781cdcf45ccf12afd66ef384289ff240a7` |
| 融合 | Pixel average | `73859e3552784d4d9ff452e44cab2533acda9b0b4592c3e8940cc044c00c9596` |
| M3FD 检测评价器 | YOLO | `ae21b6a9223fb33ae2e7172ed8ba5235107c45ce8eb901d6d141e2ed34cdb644` |
| FMB 分割评价器 | SegFormer | `0c5bb23eca93d4ea65c5d13cec261d673fbab23d1c8f56f1455990bf90f604dc` |
| MSRS 分割评价器 | SegFormer | `4e10df892a6ba94340b9d2c8ac56d861277dda4df17dd91eedfc45545d09fa12` |

## 2026-12-13 阶段状态历史记录

- 已完成本地算法/下游评价器目录盘点。当前有明确隔离 AI 单样本验收证据的新增融合包为 MMIF-CDDFuse、MMIF-EMMA 和 Text-IF；AdaFusion、MTFusion、M3FD YOLO 及 FMB/MSRS SegFormer 已有现成的系统接入或阶段验收记录。
- AI 验收通过不自动变成生产目录版本。MMIF-CDDFuse 声明 M3FD/train；MMIF-EMMA 与 Text-IF 的训练来源为 `unknown`，可在测试协议兼容时参与比较，报告应保留来源未知标记。MMIF-EMMA 的 FMB/MSRS 权重、Text-IF 的其他权重，以及 SegMiF 尚未逐权重完成输入/标签协议和来源验收。
- **当前生产融合算法目录（生产 DB 复核）：** 仅发布 AdaFusion `a58c25ac839b`、MTFusion `700926174640` 和 Pixel Average `746b876a7c11` 三个版本。AdaFusion 与 MTFusion 权重训练来源未知；Pixel Average 为无参数方法。三者都能按测试协议参与评测和比较，报告分别标注未知来源或无需训练。M3FD YOLO、FMB SegFormer、MSRS SegFormer 仍作为独立下游任务评价器保留，不计入融合模型列表。
- 其余 AI 导入包和算法源码仅保留在隔离验收或研究资产目录，没有发布到生产融合模型目录。此前对 `10343` 的 SSH 握手错误是早期连接记录；2026-12-13 已通过 `10358` 完成生产数据目录发布和校园隧道验收，详见 [资产目录生产验收](ASSET-CATALOG-ACCEPTANCE.md)。

## 本地原生算法

| 算法目录 | 本地测试入口 | 已发现权重 | 接入状态 / 下一步 |
|---|---|---|---|
| `AdaFusion3` | `test.py` | `checkpoint.pth`、`checkpoint_lastest.pth` | 生产已有 AdaFusion 登记，但与本地目录和各 checkpoint 的 SHA-256 对应关系还需逐权重核对；用结构化训练来源冻结本次选择。 |
| `ControlFusion-main` | `test.py` | `both.pth`、`final.pth`、`one.pth` | 未登记；检查权重/模式对应关系，再用 AI 试跑。 |
| `DecompositionForFusion-main` | `test.py` | `models.pth` | 未登记；确认配置和测试样本输入后再试跑。 |
| `DFPIR-main` | `test_3D_DFPIR.py`、`test_5D_DFPIR.py` | 存在 `.pth.tar` checkpoint | 未登记；需要确认模型所需模态/通道及公开测试协议，不能仅按扩展名筛选权重。 |
| `MMIF-CDDFuse-main` | `test_IVF.py`、`test_MIF.py` | M3FD、FMB、MSRS 各有候选 checkpoint，另有通用 IVF/MIF checkpoint | **隔离 AI 接入验收通过，并已登记在隔离版本目录**（algorithm ID `mmif-cddfuse-m3fd-train-acceptance`，version `c002a5901c6c`）；未进入生产目录。选择 M3FD checkpoint 并声明 M3FD `train` 来源；在独立服务器状态库中评测 M3FD `test/00002`。输出与作者脚本逐像素一致；见下方运行记录。 |
| `MMIF-EMMA` | `test.py` | `EMMA_FMB...`、`EMMA_M3FD...`、`EMMA_MSRS...` 及组件权重 | **M3FD 权重已完成隔离 DeepSeek/LangGraph 导入、常规 API/worker 运行和作者输出逐像素对照**：`model/EMMA.pth`，训练来源未知，M3FD `val/00048`、`cuda:3`，1024×768 全部 786,432 像素一致。未发布到普通算法目录；FMB/MSRS 权重与非 32 倍数尺寸分支未验收。 |
| `MTFusion` | `eval.py`、`eval_seg.py` 等 | 多个任务/分析权重和 CLIP 权重 | 生产已有原生 MTFusion 登记。其 SAM 输入和检测/分割上下文按既有专门协议处理，不作为纯融合模型导入。 |
| `Reconet` | `exp/test_register/test_register.py` | `archive/params.pth`、`m-register.ckpt`、`u-register.ckpt` 等 | AI 接入阶段已有独立 ReCoNet 真实样本验收记录；仍须将本地代码/权重摘要与已验收包对应后，才能纳入版本目录。 |
| `SeAFusion` | `SeAFusion-main/test.py` | FMB、MSRS 等数据集对应权重 | 未登记；按模型权重的数据来源分别声明并测试。 |
| `SegMiF` | `test_fusion.py`、`test_segmentation.py` | FMB、MSRS 各有融合与联合权重候选 | 未登记。当前脚本将数据、`Mask2_*` 辅助图、结果目录和 CUDA 设备写死；辅助图生成方式/来源未在 README 中说明，不能假设它就是 SAM 或用真值替代。FMB checkpoint 有约 4.17 MB 与 178.7 MB 两份，需核实各自用途、辅助输入协议和训练来源，再用 AI 适配器分别验收融合与分割能力。 |
| `SHIP` | `SHIP_FMB/test.py`、`SHIP_M3FD/test.py`、`SHIP_MSRS/test.py` | FMB、M3FD、MSRS 各有 `net_g_latest.pth` | 未登记；按数据集权重分别声明训练来源。 |
| `Text-IF` | `test_from_dataset.py` | `simple_fusion.pth`、`text_fusion.pth`、`text_fusion_power.pth` | 未登记；测试入口需提供文本条件时，AI 适配器必须明确默认条件及其冻结方式，不得静默为不同方法提供不同文本。 |

算法包还可能带有训练数据、测试图像、日志和多份 checkpoint。进入 AI 导入暂存包时只复制受支持的源码、必要配置和用户选择的权重；忽略训练数据与示例结果。若多个 checkpoint 未由用户指定，导入界面应让用户确认训练来源、权重文件和用途，AI 对 `best/latest` 的判断只能作为候选建议，不能替代训练记录。

## 下游任务评测器（与融合模型分开登记）

| 资产位置 | 测试入口 / 权重 | 协议范围 | 当前状态 |
|---|---|---|---|
| `评测系统/算法/FMB` | `eval.py`、`engine/dist_test.py`；`checkpoints/log_FMB_mit_b4/weights/epoch-MRFS.pth` | FMB 分割 | 生产已有 FMB SegFormer 评测器；版本化绑定待随本 OpenSpec 部署。 |
| `评测系统/算法/MSRS` | `MFNet/eval.py`、`MFNet/engine/dist_test.py`；`checkpoints/log_MSRS_mit_b4/weights_best/epoch-MRFS.pth` | MSRS 分割 | 生产已有 MSRS SegFormer 评测器；版本化绑定待随本 OpenSpec 部署。 |
| Stage6 生产模型目录 | 已登记 M3FD YOLO checkpoint | M3FD 六类检测 | 生产已有评测器；当前不把其类别协议泛化到 LLVIP、FMB、MSRS 或新数据集。 |

## 当前批次实测跟踪

`MMIF-CDDFuse-main` 的 DeepSeek + LangGraph 导入运行使用 Stage6 专用隔离目录 `deployment/validation/stage2-ai-import-20261209-mmif-cddfuse`，状态数据库位于服务器本机 `/var/tmp/ivif-evaluation-lailihao103/phase2-ai-import-mmif-cddfuse-20261209-r2`。生产 SQLite、生产模型列表、正式数据清单和常驻服务未修改。

| 项目 | 验收记录 |
|---|---|
| 来源与公平性 | 原生入口 `test_IVF.py`；权重 `models/CDDFuse_01-31-12-57_m3fd.pth`，SHA-256 `9d9195d553ed3135a157c722173c78019ef022733be94053c9f49809b0898139`；结构化来源绑定为 `M3FD/train`，验收样本为未参与该声明训练的 `M3FD/test/00002`。 |
| 隔离导入 | DeepSeek prompt `import-17-langgraph`；导入 ID `3d7639fbdd634249ab6afc68ad7e6abb`；最终隔离模型 ID `c002a5901c6c92117f9c5791cdeace92efbf4da4925e0c3533fcba37414463d3`；适配器 SHA-256 `a0b5e25d633af94a5043eda6c3a81dbfe95847c514fd683ccf317fdc6c97b46e`。LangGraph 共 8 轮、14 次工具调用，分析 38,902 个源码字符。 |
| 纠错结果 | 共 3 次隔离尝试。前两次分别暴露 `DataParallel` 固定落到 `cuda:0`、checkpoint 键前缀不匹配；第三次适配显式设备映射和严格键加载后 smoke 通过。 |
| 真实推理 | 在 `cuda:6` 对 M3FD 测试样本 `00002` 推理成功；输出 RGB PNG 为 1024×768，文件 1,057,927 字节，SHA-256 `d8d9d21575f558e5d3dd75953b137a207b02ed80846d0b1baa45271a26023678`。EN 指标为 `6.910433852292368`（传统 EN 按参考实现运行于 CPU）。 |
| 作者脚本复核 | 使用同一设备、权重、源图和作者 `test_IVF.py` 参考输出。两张 PNG 的压缩字节摘要不同，但解码后数组均为 `768×1024×3` 且逐像素完全相同：差异通道数 0、差异像素数 0、PSNR 为正无穷。适配器 PNG 在本地资产目录 `评测系统/运行产物/阶段8/algorithm-intakes/MMIF-CDDFuse-comparison/adapter.png`；作者参考 PNG 为同目录 `reference.png`。 |
| 结论边界 | **真实 AI 导入、执行和作者实现一致性验收通过；正式生产发布、其它 checkpoint/数据集和完整指标范围仍未验收。** 隔离报告位于服务器验证目录 `deployment/validation/stage2-ai-import-20261209-mmif-cddfuse/acceptance-report-r2.json`。 |

## 接入验收顺序

1. 固定一个 checkpoint 的 SHA-256，并允许用户声明训练集和 split；未知来源保持 `unknown`。来源信息用于区分训练/测试同源、同数据集不同划分或跨数据集泛化，不作为评测和比较的硬门槛。
2. AI 解析入口、模型构造、输入通道、归一化、权重键、输出后处理和随机行为，生成统一 `describe()` / `infer(request)` 适配器。
3. 在隔离容器或服务器 Bubblewrap 中，对冻结的真实测试样本执行完整的已选指标；MMIF-CDDFuse 的首个 M3FD checkpoint 已通过单样本 smoke 与参考实现逐像素核对，但尚未完成全范围复跑或正式发布。
4. 对原生脚本和适配器使用相同的源图、设备、权重与随机种子做输出核对。仅 smoke 指标成功不足以证明复现忠实。
5. 评测完成后执行版本发布；失败候选不得进入普通评测模型下拉框。

MMIF-EMMA 的真实导入与作者实现对照见[资产验收记录](ASSET-CATALOG-ACCEPTANCE.md#2026-12-12-mmif-emma-ai-导入与作者输出对照)。它作为动态 few-shot 示例提供通用的灰度红外、可见光 Y 通道、YCbCr 色度恢复和 32 倍数尺寸处理经验，不包含模型权重，也不应被写成面向该算法的系统提示词。
