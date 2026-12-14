# 算法目录接入盘点

原始盘点日期：2026-12-09；生产发布复核：2026-12-15
原生代码位置：`评测系统/算法/`（不进入 Git 的论文与算法资产目录）。
目的：安排 AI 接入和评测验收批次，不把目录存在、发现权重或代码能导入等同于模型已通过评测。

## 2026-12-15 生产发布状态

- **生产模型目录：** 三节点选择器已同步 20 个模型包：16 个纯融合方法版本、DFPIR 可选前置预处理器、M3FD YOLO/FMB SegFormer/MSRS SegFormer 三个下游基准。来源未知的模型仍可评测。重复或失败的临时版本已退休并保留历史；AdaFusion3 不重复登记。
- **已发布基础算法：** AdaFusion、MTFusion、Pixel average、ControlFusion、DecompositionForFusion、SeAFusion-FMB/MSRS、SHIP-M3FD/FMB/MSRS、CDDFuse-M3FD/FMB/MSRS、MMIF-EMMA、ReCoNet、Text-IF。DFPIR 作为 DDL-12 预处理器单独发布。真实 smoke 证据及适用协议见[算法与数据集收尾验收](ALGORITHM-AND-DATASET-CLOSEOUT.md)。
- **唯一模型阻塞：** SegMiF 原始入口要求逐样本 `Mask2_*` 显著图；当前清单没有这一输入，也没有可核验的生成协议。未以 SAM 或真值代替，尚不发布为可运行版本。
- **训练来源：** AdaFusion—DDL-12；MTFusion—M3FD/FMB/RGBT-CC；MMIF-EMMA、ReCoNet—泛化性；Text-IF—EMS；CDDFuse、SeAFusion、SHIP 各 checkpoint 按对应数据集声明。未知来源字段只标记信息缺项，不作为选择/评测限制。
- **数据与节点：** 三节点 API readiness 均正常。共享目录摘要 `b48db2be1826be8004ed4c4ef3c1115bf179d5b7e9cf7dea353dadbf062ec2b9`；11 个部署数据集、12,846 个测试用途样本。逐节点范围与未发布数据集边界见[最终收尾记录](FINAL-CLOSEOUT.md)。

### 当前正式模型 ID

| 用途 | 模型 | model_id |
|---|---|---|
| 融合 | AdaFusion | `bf30f714164cc2dc8b19ccd0d3ed541bb478ff63eea5a428234cabcda691239a` |
| 融合、原生检测与分割 | MTFusion | `c6da1d970aa6abf7da4638fc7c0d7a781cdcf45ccf12afd66ef384289ff240a7` |
| 融合 | Pixel average | `73859e3552784d4d9ff452e44cab2533acda9b0b4592c3e8940cc044c00c9596` |
| M3FD 检测评价器 | YOLO | `ae21b6a9223fb33ae2e7172ed8ba5235107c45ce8eb901d6d141e2ed34cdb644` |
| FMB 分割评价器 | SegFormer | `0c5bb23eca93d4ea65c5d13cec261d673fbab23d1c8f56f1455990bf90f604dc` |
| MSRS 分割评价器 | SegFormer | `4e10df892a6ba94340b9d2c8ac56d861277dda4df17dd91eedfc45545d09fa12` |
| ControlFusion | 融合，来源未知 | `aff26f1924251614cd889e9f3546e27e1f65bcd56a5ad6b482f98e4f182693c1` |
| DecompositionForFusion | 融合，来源未知 | `0e941aa6f57456d2e8a514d85b1e27ee3c54fd053a2dc9a7343613573597d36f` |
| DFPIR | DDL-12 可选预处理，来源未知 | `ffdeb3919370c5ed267773844bb4bfb028926b99dbc0e38570870bc31a7a7985` |
| MMIF-EMMA | 融合，泛化性 | `627bbd7731b357ad33e49712287076419553f5db71d6a0b3f20dac7b661e7f10` |
| Text-IF | 融合，EMS | `a2f6de5fc629d92a6eab78536de4f6019329fd4ac99df52ec038fb0ec6917770` |
| SHIP-FMB | 融合，FMB | `025cee2bfe8bd0edeaf9f351223da8f26d3ecc5e9c90cf68ff7bfd6236104d68` |
| SHIP-MSRS | 融合，MSRS | `8ac2146301a8d01e74f4272c7c2e53d374ecdb19965180d9a9b9c70051ccb8da` |
| SHIP-M3FD | 融合，M3FD | `2af97b7e8428e61691cfaadf69b113d05208464d38e78fd895ebb64bc5d44614` |

## 2026-12-13 阶段状态历史记录

- 已完成本地算法/下游评价器目录盘点。当前有明确隔离 AI 单样本验收证据的新增融合包为 MMIF-CDDFuse、MMIF-EMMA 和 Text-IF；AdaFusion、MTFusion、M3FD YOLO 及 FMB/MSRS SegFormer 已有现成的系统接入或阶段验收记录。
- AI 验收通过不自动变成生产目录版本。MMIF-CDDFuse 声明 M3FD/train；MMIF-EMMA 与 Text-IF 的训练来源为 `unknown`，可在测试协议兼容时参与比较，报告应保留来源未知标记。MMIF-EMMA 的 FMB/MSRS 权重、Text-IF 的其他权重，以及 SegMiF 尚未逐权重完成输入/标签协议和来源验收。
- **当前生产融合算法目录（生产 DB 复核）：** 仅发布 AdaFusion `a58c25ac839b`、MTFusion `700926174640` 和 Pixel Average `746b876a7c11` 三个版本。AdaFusion 与 MTFusion 权重训练来源未知；Pixel Average 为无参数方法。三者都能按测试协议参与评测和比较，报告分别标注未知来源或无需训练。M3FD YOLO、FMB SegFormer、MSRS SegFormer 仍作为独立下游任务评价器保留，不计入融合模型列表。
- 其余 AI 导入包和算法源码仅保留在隔离验收或研究资产目录，没有发布到生产融合模型目录。此前对 `10343` 的 SSH 握手错误是早期连接记录；2026-12-13 已通过 `10358` 完成生产数据目录发布和校园隧道验收，详见 [资产目录生产验收](ASSET-CATALOG-ACCEPTANCE.md)。

## 本地原生算法

| 算法目录 | 本地测试入口 | 已发现权重 | 接入状态 / 下一步 |
|---|---|---|---|
| `AdaFusion3` | `test.py` | `checkpoint.pth`、`checkpoint_lastest.pth` | 目录别名复用生产 AdaFusion；训练来源声明为 DDL-12，不创建重复模型。 |
| `ControlFusion-main` | `test.py` | `both.pth`、`final.pth`、`one.pth` | 预置适配已发布，M3FD test `00002` 生产融合+YOLO smoke 成功；修正非联合条件统一加载 `one.pth`。来源未知可评测。 |
| `DecompositionForFusion-main` | `test.py` | `models.pth` | 已发布为来源未知版本；AI 接入真实样本 smoke 已通过，未知来源不阻止评测。 |
| `DFPIR-main` | `test_3D_DFPIR.py`、`test_5D_DFPIR.py` | 5D `.pth.tar` checkpoint | 已发布为 DDL-12 可选可见光预处理器；与 Pixel average 的 llsn 真实运行和 IR 不支持条件预检回归通过。 |
| `MMIF-CDDFuse-main` | `test_IVF.py`、`test_MIF.py` | M3FD、FMB、MSRS checkpoint | 三种 checkpoint 均在生产发布；M3FD/FMB 正式版与原 AI 包的代码及权重 SHA 相同，重复 AI 登记退役；MSRS 保留通过 smoke 的已发布包。来源分别标记 M3FD/FMB/MSRS。 |
| `MMIF-EMMA` | `test.py` | `model/EMMA.pth` | 已发布为泛化性模型；FMB test `00043` 生产 worker 18 项 smoke 成功。此前 AI 导入与作者输出对照见[资产验收记录](ASSET-CATALOG-ACCEPTANCE.md)。 |
| `MTFusion` | `eval.py`、`eval_seg.py` 等 | 多个任务/分析权重和 CLIP 权重 | 生产已有原生 MTFusion 登记。其 SAM 输入和检测/分割上下文按既有专门协议处理，不作为纯融合模型导入。 |
| `Reconet` | `exp/test_register/test_register.py` | `archive/params.pth`、`m-register.ckpt`、`u-register.ckpt` 等 | 已发布泛化性模型，既有 FMB 真实样本验收记录；训练来源标签不限制其他数据集泛化评测。 |
| `SeAFusion` | `SeAFusion-main/test.py` | FMB、MSRS 等数据集对应权重 | FMB、MSRS 两种权重均已发布并有真实 smoke；重复 AI 导入的 MSRS 版本已退役。 |
| `SegMiF` | `test_fusion.py`、`test_segmentation.py` | FMB、MSRS 各有融合与联合权重候选 | 暂未发布。测试入口需要逐样本 `Mask2_*` 显著图；当前生产数据集没有对应输入映射，源码也未提供可核验的生成程序/参数协议。不能以 MTFusion SAM 或语义真值替换。 |
| `SHIP` | `SHIP_FMB/test.py`、`SHIP_M3FD/test.py`、`SHIP_MSRS/test.py` | FMB、M3FD、MSRS 各有 `net_g_latest.pth` | 三种权重分别发布；FMB/MSRS 在 test 实样通过 18 项融合/IQA，官方 CDC `.cuda()` 已通过 `cuda:1` 适配。 |
| `Text-IF` | `test_from_dataset.py` | `text_fusion_power.pth` 等 | 已发布并声明 EMS 训练；FMB val 实样 18 项 smoke 通过，文本提示与条件映射冻结到运行快照。 |

算法包还可能带有训练数据、测试图像、日志和多份 checkpoint。进入 AI 导入暂存包时只复制受支持的源码、必要配置和用户选择的权重；忽略训练数据与示例结果。若多个 checkpoint 未由用户指定，导入界面应让用户确认训练来源、权重文件和用途，AI 对 `best/latest` 的判断只能作为候选建议，不能替代训练记录。

## 下游任务评测器（与融合模型分开登记）

| 资产位置 | 测试入口 / 权重 | 协议范围 | 当前状态 |
|---|---|---|---|
| `评测系统/算法/FMB` | `eval.py`、`engine/dist_test.py`；`checkpoints/log_FMB_mit_b4/weights/epoch-MRFS.pth` | FMB 分割 | 生产已有 FMB SegFormer 评测器；版本化绑定待随本 OpenSpec 部署。 |
| `评测系统/算法/MSRS` | `MFNet/eval.py`、`MFNet/engine/dist_test.py`；`checkpoints/log_MSRS_mit_b4/weights_best/epoch-MRFS.pth` | MSRS 分割 | 生产已有 MSRS SegFormer 评测器；版本化绑定待随本 OpenSpec 部署。 |
| Stage6 生产模型目录 | 已登记 M3FD YOLO checkpoint | M3FD 六类检测 | 生产已有评测器；当前不把其类别协议泛化到 LLVIP、FMB、MSRS 或新数据集。 |

## 2026-12-09 初期隔离导入历史记录

以下隔离试验记录用于保留 AI import 的纠错与作者输出对照证据。其“未进入生产目录”结论是当时状态；截至 2026-12-15，CDDFuse、EMMA 等已经按[当前发布状态](#2026-12-15-生产发布状态)完成普通模型登记。

## 初期批次实测跟踪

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
3. 在隔离环境对冻结的真实测试样本执行完整的已选指标；AI 导入通过后再登记生产模型。CDDFuse 的正式发布及本轮更多真实运行见[算法与数据集收尾验收](ALGORITHM-AND-DATASET-CLOSEOUT.md)。
4. 对原生脚本和适配器使用相同的源图、设备、权重与随机种子做输出核对。仅 smoke 指标成功不足以证明复现忠实。
5. 评测完成后执行版本发布；失败候选不得进入普通评测模型下拉框。

MMIF-EMMA 的真实导入与作者实现对照见[资产验收记录](ASSET-CATALOG-ACCEPTANCE.md#2026-12-12-mmif-emma-ai-导入与作者输出对照)。它作为动态 few-shot 示例提供通用的灰度红外、可见光 Y 通道、YCbCr 色度恢复和 32 倍数尺寸处理经验，不包含模型权重，也不应被写成面向该算法的系统提示词。
