# 红外-可见光评测数据集候选登记

本文档为第二阶段数据扩充的来源核查表。候选表不代表数据已经下载、清洗或进入评测系统；只有来源条款、官方评测范围、配对/标签清洗、版本化清单和真实样本 smoke 完成后，才计入“已接入数据集”。完整模型指标运行按评价器与数据路径选择代表集，不要求对每个新数据集重复全量推理。优先获取官方 test/benchmark 专用文件。若发布方只提供同时含 train/val/test 的总包，下载前先核实包体积和官方测试文件映射；几十 GB 或会明显挤占容量的总包直接跳过并记录原因，体积或 split 无法核实时暂不下载。只有体积可控且能可靠识别测试文件时，才可在本地临时暂存并筛出 test，随后立即删除总包、分段和所有非测试内容；训练/验证文件不得传到服务器或长期保留。Git 仓库不保存原始数据。下方“当前生产发布状态”是 2026-12-13 的现行状态，优先于后续行中记录的早期隔离验收状态。

## 当前生产发布状态（2026-12-13）

已将六个新增评测数据集发布到 Stage6 生产工作台，连同原有五个内置数据集共 11 个。新增版本均为 `paired-modalities-v1`，只含清单引用的评测范围；已有数据集历史 manifest 不重写。以下版本摘要和样本分母通过生产 API 核验：

| 数据集 | 已发布范围 | 样本数 | 版本 SHA-256 | manifest SHA-256 | 开放指标 |
|---|---|---:|---|---|---|
| FLC-Rural | test | 4,173 | `5873fac22253126c906c4c44e7c3f30ba9cf69f0d64f407065039ce01797cb59` | `84c0127d86a007932b2d4559010e31e4523ddc3dc4caab336d43a4beb7c47b82` | 融合、IQA |
| RoadScene | test | 221 | `c6eb2dd1fcc31a899c4c9bcfd1c464a0380b9b9b80b58ebbf47d74447a98af72` | `f372aa2301d0c08bd1dee4a37a7fe96605fd102ccf04565f4d3c6583565f446e` | 融合、IQA |
| TNO | test | 48 | `8f16955d1c7a44988784dbfe606da568514bb721997a1dd5a04e24af9412702f` | `d6f97e443a88a2714444dc6395f13e1777eea926e74bf00280b624e789758784` | 融合、IQA |
| VIFB | test | 21 | `e46a192bc6f784029aeb22799d55684bdacd4502ddf832e72fedfe450daa6c1d` | `54fa2e2512022f4befe81939991a7ae8494ab6fe8d6f7942e14f580781e1cf13` | 融合、IQA |
| AIRST-CS | test | 368 | `f59ebfb08a6d63f5591c46017213376e3e460877b5d79d9ecf3d17b4305b0d42` | `a5e06a5a7a0e20ea4eab7dee831579633306870a9ba716448089df2986b65ed8` | 融合、IQA |
| NII-CU MAPD | val | 900 | `b46911f38124874f3ad8298aa1e063093c20fd805cace2829f5f87523d91beca` | `aeca4238167f29eef15e4b66f6a242301e3570e2db10adf8c365b7340a555f5a` | 融合、IQA |

NII-CU、AIRST-CS、FLC-Rural 的检测标签保留供审计，但当前类别体系未绑定兼容的检测器，因此只开放融合/IQA。BTIFD 等仍在下方标记为待处理或跳过的数据集未进入生产目录。

## 候选清单

| 候选 | 适用范围 | 官方/作者来源 | 当前核查状态与接入注意事项 |
|---|---|---|---|
| RoadScene | 融合 + IQA | [作者仓库](https://github.com/hanna-xu/RoadScene) | 已按作者仓库提交 `ab71420f8fc96396eeb97eecf3694909b3feb656` 导入 221 对。使用 `cropinfrared` + `crop_LR_visible`（同尺寸）；`crop_HR_visible` 为放大版本，不能直接逐像素配对。全量 12 项传统融合指标 CPU worker 实测通过；2026-12-12 隔离服务器 18 项 GPU 分批复跑全量完成：221/221 张、3,978/3,978 条 `ok`，生成 221 张融合 PNG；逐图 CSV 按冻结 manifest 独立核验样本×指标覆盖和状态通过。许可未单独声明，副本限本地研究评测；它来源于 FLIR 视频，谱系不独立。 |
| TNO | 融合 + IQA | [Figshare v2](https://figshare.com/articles/dataset/TNO_Image_Fusion_Dataset/1008029) | 已下载并隔离接入 48 对同场景、同尺寸静态图，9 个不完整或尺寸不匹配候选明确排除；12 项传统融合指标 CPU 全量通过。2026-12-12 服务器隔离副本 18 项指标全量分批复跑完成：48/48 张、864/864 条 `ok`，每张均生成融合 PNG；逐图和按条件汇总 CSV 已生成。官方页为 CC BY 4.0，署名并引用；正式生产版本和清单摘要见上方“当前生产发布状态”表。 |
| VIFB | 融合 + IQA | [作者基准仓库](https://github.com/xingchenzhang/VIFB) | 已从作者仓库提交 `22b2ea9d91499cc5962d9bdcae9c290270f0fade` 接入 21 对测试集，并完成 12 项传统融合指标全量 CPU worker 实测。作者声明可用于研究并要求引用；图像由互联网和融合/跟踪数据集收集，仓库没有独立图像许可。服务器隔离副本 18 项 GPU 分批全量复跑完成：21/21 张、378/378 条 `ok`；使用本地冻结 manifest 独立核验 CSV 的 21 个 sample ID、18 项指标覆盖及状态均通过。正式生产版本和清单摘要见上方“当前生产发布状态”表。 |
| BTIFD | 多波段纯融合 + IQA | [Mendeley Data V2 官方记录](https://data.mendeley.com/datasets/btnws5tbcm/2)，[数据论文](https://reference-global.com/article/10.2478/jee-2025-0002) | V2 元数据标记 CC BY 4.0，列出单个 `BTIFD_Database.rar`，158,729,584 字节，SHA-256=`ef41ec6a90d89d854a87ae90814cb2db09ba888fee471acd7a0c07301729748e`。论文称 192 组三模态样本中 162 组训练、30 组测试，但未核实该划分对应的归档成员，也未确认测试样本可组成同尺寸 LWIR/VIS 对。体积可控，但 2026-12-13 下载请求遇到 Mendeley 网页验证挑战，没有得到可验证的本地文件；已检查下载和常见临时目录，没有归档或中断残留。取得可验证归档并核实官方 test 成员映射前保持待处理，不计入接入数量。
| Thermal and visible aerial imagery | 航拍融合 + IQA | [Mendeley Data 官方记录](https://data.mendeley.com/datasets/ffgxxzx298/1) | 官方记录标记 CC BY 4.0，约 150 MB；提供热红外、可见光航空图像及影像间单应性/地理配准文件。没有官方模型评测划分，且不一定逐图同尺寸配对；待下载后验证可用的同场景对应关系、变换方向、成像谱系及统一配准流程，再决定作为单独航拍域的测试清单；当前不计入接入数量。 |
| KAIST | 检测 + 融合 + IQA | [官方多光谱行人基准](https://soonminhwang.github.io/rgbt-ped-detection/data/) | 作者 README 记载 95k 对 `640×480`、20Hz RGB-T 序列和时序对应框标注。官方当前只提供一个 36.3GB 的全量 `kaist-cvpr15.tar`，没有单独 test 文件下载入口；按用户提出的“大体积全量包跳过”规则标记跳过，不下载。README 同时展示 CC BY-NC-SA 4.0 和 BSD-2-Clause 徽标并指向单独 LICENSE，需先确认归档图像/标注适用的具体条款。即使日后取得 test-only 文件，仍需冻结 benchmark 清洗标注与检测设置，不能把相邻帧当独立泛化样本。 |
| CVC-14 | 检测 + 融合 + IQA | [官方 CVC-14 页面](http://adas.cvc.uab.es/elektra/enigma-portfolio/cvc-14-visible-fir-day-night-pedestrian-sequence-dataset/) | 公开论文/作者引用资料记载 8,518 对灰度可见光-FIR 序列图像，官方 test 约 1,433 帧；白天和夜间分别组织。此轮未能读取官方页面中的实际文件、归档拆分或数据许可，因此不下载、不计入接入数量。取得 test-only 入口并核对标注版本、成对样本、相邻帧分组和使用条款后再评估接入。 |
| NII-CU MAPD | 检测标注 + 融合 + IQA | [作者/机构数据页](https://www.nii-cu-multispectral.org/) | 官方页列出 5,880 对 RGB/FIR 图像和逐图框标注；页面说明源图经过配准，原始空间网格尺寸不同，且标注 CC BY-NC-SA 3.0。官方标注归档 SHA-256 `922bdb8f48b41f016496d0a1b406c5ddc26f3582c441eac14ccdad036d11d265` 已核验；只准备官方 `rgb-t/val` 900 对，将热红外按 VIS 分辨率双三次重采样并保留摘要、尺寸和变换谱系。隔离发布校验通过，793 张有框图像共 2,298 条标注；Pixel Average `cuda:0` smoke 36/36 成功。首次不分批运行因 1,800 秒超时失败；之后采用 90 个 10 样本批次重新完成：900/900 样本、16,200/16,200 融合/IQA 指标均为 `ok`，批报告中 900 张融合图齐全，逐样本 CSV 有 16,200 行，汇总 CSV 已生成。标签保留审计但未启用检测，目前无兼容的航拍检测器协议。隔离全量运行报告仍在服务器验证目录；正式生产版本和开放指标见上方“当前生产发布状态”表。 |
| FLC-Rural v1.2 metadata / v1.1 test images | 融合 + IQA；保留 YOLO 标注，暂不开放检测 | [Zenodo DOI 10.5281/zenodo.22744783](https://doi.org/10.5281/zenodo.22744783)；[NLM Dataset Catalog 元数据](https://datasetcatalog.nlm.nih.gov/dataset?q=0003348111) | 许可为 CC BY 4.0。官方 RGB / IR test 归档 SHA-256 均与 `SHA256SUMS.txt` 匹配，RGB ZIP 4,174 项 CRC 检查通过。只导入官方 site-disjoint test 的 4,173 对 `680×480` 图像，不取训练图；热图按官方 0–65535 量化映射为 8 位。元数据有 4,173 份 YOLO 标签、7,913 个框（human 5,504、animal 2,409），没有空标签；图像近似对齐而非严格配准。隔离系统发布版本 `06b0ed086e8eb5606840027c079478a01469c1c06fbed04c8d5b6d132dd6993d`，清单摘要 `44d5954ced80b494750e82f1a66aef3b4ba250e490bdf9ae593cda3ad5bf9bbe`，4,173/4,173 通过校验、0 未解决问题。当前只开放 fusion/IQA，直到有人/动物类别及坐标协议的检测器完成登记。Pixel Average CPU 单样本 `s15_000001` 的 12 项传统融合指标全部成功；全量 4,173 样本评测及 6 项 IQA 尚未完成，本机缺少 PyTorch、torchvision、PyIQA。该版本号为早期隔离版本，现行规范化生产版本和完整范围见上方“当前生产发布状态”表。 |
| INO Video Analytics | 融合 + IQA（待核实） | [INO 官方数据页](https://www.ino.ca/en/technologies/video-analytics-dataset/) | 官方页说明共享同步的 LWIR/彩色视频及其标注，像素级配准，并要求发表结果时致谢 INO；目前页面只公开“示例视频”下载入口，未给出完整 benchmark 的许可证或可再用条款。论文对可用帧/图像对数有 223、2,100 等不同口径，必须逐项核对实际归档、连续帧分组、划分及使用条款后再接入，当前不下载、不计数。 |
| OSU Color-Thermal | 融合 + IQA；可能保留人员轨迹标注 | [OTCBVS 官方基准页](https://vcipl-okstate.org/pbvs/bench/index.html) | OTCBVS 官方页说明 6 段 RGB/热红外序列、共 17,089 帧、320×240，并提供下载和要求的引用信息；相机用单应变换注册。尚未核实数据包内实际测试/序列分割和图像许可，且连续视频帧不可当作独立泛化样本。评测时需按序列保留分组，当前不下载、不计数。 |
| EPFL RGB-NIR Scene | NIR 融合 + IQA（单独模态域） | [EPFL IVRL 官方数据页](https://www.epfl.ch/labs/ivrl/research/downloads/rgb-nir-scene-dataset/) | 官方页说明 477 组 1024×768 RGB/NIR 图像、9 类场景，图像由分别曝光的改装相机采集并通过 SIFT/RANSAC 配准；公开 36 MB 浏览包和 1 GB TIFF 包。它属于近红外而非热红外，评测与 LWIR 热红外数据分域展示。页面未显示图像归档许可证，需核实学术使用/存储条款，当前不下载、不计数。 |
| MultiPoint | 航拍融合 + IQA（光学灰度与 LWIR） | [ETHZ ASL 官方项目页](https://projects.asl.ethz.ch/datasets/corl2020-multipoint/)，[ETH Zurich Research Collection 权利记录](https://www.research-collection.ethz.ch/items/792c8a08-f4ec-4930-97c3-3f0602d38366) | 官方页提供按航班隔离的 test-only HDF5，4,391 对 640×512 已配准图；optical 为归一化灰度图，thermal 为逐图 1–99 百分位归一化，另带 `thermal_raw`。test-only 包本身约 12 GB，另有 24 GB training 包；此处暂缓原因是仅测试包仍会占用显著空间，且解包/融合输出需要额外余量，并非误把训练包当成测试包。待确认服务器隔离目录可用容量和处理余量后再决定是否获取；目前未下载、清洗或计数。权利标注为 In Copyright — Non-Commercial Use Permitted，接入前仍须遵守非商业研究限制。 |
| CEVI Typical Ground Features | 条件/天气融合 + IQA | [Scientific Data 数据论文](https://doi.org/10.1038/s41597-026-06847-7)，[Science Data Bank 数据记录](https://doi.org/10.57760/sciencedb.34269) | 数据论文报告 22,435 对、17 个采集片段、5 类天气和 8 类地物，大小 9.18 GB；原文称可为研究使用和分享，采集条件包含天气、温湿度等。无官方 train/test split；导入前要按完整采集片段设计冻结的测试划分，核验图像对和元数据关联，并遵守研究用途限制。不公开重分发数据，不重复计数其派生版本。 |
| AIRST-CS | 融合 + IQA；保留 car/ship YOLO 标签，暂不开放检测 | [Mendeley Data 官方记录](https://data.mendeley.com/datasets/xv8t5byb5y/1) | 官方记录标注 CC BY 4.0，2,463 对 640×512 图像，官方 scene-level split 为 train 1,724 / val 369 / test 370。来源只提供混合总 ZIP；测试子包 SHA-256 `378d1cc3fadaa36bf797ede2fb18baf958d06dc77a8f0a7bb3ea7856d17f41c2`，562,844,918 字节，仅含官方 test 370 对图像与标签；原总包、分段、子包及远端旧部分文件均已删除，没有 train/val 内容长期留存或传到服务器。图像和归一化 YOLO 框通过格式/边界检查；重复对 `(001513,001735)`、`(001530,001752)` 的标签坐标略有差异，清单显式排除 `001735`、`001752`，评测分母 368。ID 0=car、1=ship 经可见光框人工核对；由于没有兼容检测器，仅开放 fusion/IQA。隔离发布版本 `c7294e4941f3292e96780c1eb6aecde4e05ddd205ccace4d73fc39d493fe2727`、manifest SHA-256 `71899c23af98e19835bd47195ce3f331185ee4be2c743d58108893688911fcbb`。`cuda:3` 两样本 smoke 36/36 成功；随后全量 37 批完成，368/368 张、6,624/6,624 项均为 `ok`，生成 368 张融合 PNG，逐图 CSV/summary 与所有 PNG 尺寸和 SHA-256 经独立脚本核对通过。 |
| Counter-UAS UAV aligned images | 反无人机检测 + 融合 + IQA | [Mendeley Data 官方记录](https://data.mendeley.com/datasets/sn9vy5c8sm/1) | CC BY 4.0；作者称可见光/红外图像空间和时间对齐、带 YOLO 框，划分为 train/test/validation=80/10/10，但按文件夹随机抽样，可能存在航次或无人机实例泄漏。需先检查样本/类别数、分组和完整包摘要，再确认 test split 是否适用于公平评测，当前未下载、未计数。 |
| AVIID | 航拍可见光到热红外；融合 + IQA | [论文与作者页面](https://spj.science.org/doi/10.34133/remotesensing.0096)，[作者下载仓库](https://github.com/silver-hzh/Averial-visible-to-infrared-image-translation) | 作者页面列 AVIID-1/2/3 三个子集共 3,363 对，分辨率 434×434 或 512×512；公开入口为百度网盘。资料未明确数据许可证，论文/近期实现对 AVIID-1/3 的样本数与测试划分口径不同；要核验完整归档和视角/序列分组，当前不下载、不计数。 |
| WiSARD | 搜救航拍检测 + 融合 + IQA | [University of Washington 官方项目页](https://sites.google.com/uw.edu/wisard/) | 官方页说明多模态子集为 15,453 对同步可见光/LWIR 图像；全包 40.54 GB，另有单航班样包。页面要求查询数据论文并未显示图像许可证，需先确认条款和公开测试/航班划分；连续航拍数据按航班隔离，当前不下载、不计数。 |
| RGBT-3M | 林火检测 + 融合 + IQA | [作者数据下载页](https://complex.ustc.edu.cn/sjwwdataset/list.htm) | 近期论文报告 11,220 对 640×480 RGB/热图，含 fire/smoke/person；公开资料常见 split 为 train 7,854、val 3,366，没有独立 test。需核对作者原始归档条款、原始视频/采集组划分及标注后再从 train 按序列冻结 held-out 测试范围，当前不下载、不计数。 |
| FireMan-UAV-RGBT | 林火视频检测 + 融合 + IQA | [Zenodo 官方记录](https://doi.org/10.5281/zenodo.13732947)，[University of Oulu 论文库](https://oulurepo.oulu.fi/handle/10024/52595) | 官方记录提供 20 段 RGB-T 配对视频及 YOLO 标注，压缩归档约 6.4 GB（Binary）或 33 GB（Multiclass）。Zenodo Rights 未列图像许可；必须核验视频级 split、配准/抽帧策略与条款。当前不下载、不计数。 |
| BlueFlame-RGBT | 近距离火焰融合 + IQA；可评 RGB-T 检测 | [Zenodo DOI](https://doi.org/10.5281/zenodo.22932202)，[NLM Dataset Catalog 记录](https://datasetcatalog.nlm.nih.gov/dataset?q=0003334976) | NLM 目录标记 CC BY 4.0，称有 6,660 次多模态采集和泄漏控制的 modality-specific manifests；但对论文审稿意见的记录提及原研究评估曾只有 121 张且 test 仅 4 张。需直接核验 Zenodo 归档版本、清单与评测范围，不能仅按名义总量计数。 |
| ThermalMix | 物体近距离多视角融合 + IQA | [FAU 团队 Zenodo 记录](https://zenodo.org/records/11065834) | Zenodo 描述 6 类物体场景、RGB/热图跨模态校准，压缩文件约 153.4 MB、名义约 360 张图像。多视角样本是否形成独立配对、实际 pair 数和使用许可尚待归档核对；场景/视角必须分组，当前不下载、不计数。 |
| ThermoScenes | 多视角 RGB/热图融合 + IQA（待确认适用性） | [Zenodo 官方记录](https://zenodo.org/records/15609062)，[作者实现](https://github.com/Schindler-EPFL-Lab/thermo-nerf) | Zenodo 提供约 5.4 GB 多视角热成像/RGB 数据，用于 NeRF 新视角合成。需要查看真实场景/相机位姿配对、图像对齐程度及数据许可证；不能把同一场景不同视角误认为像素配准对，当前不下载、不计数。 |
| MSIV | 融合 + 检测/分割 + IQA | [作者数据仓库](https://github.com/Yzhijia/Multi-Scenary-Infrared-and-Visible-images-dataset) | 作者仓库宣称 7,000 对和可选检测/分割标签，列出 IR 640×512 与可见图 1280×720，文档同时建议缩放/裁剪，导入前必须核验原始一一配对和标签坐标变换。仓库声明 “All rights reserved”，不因代码公开推定数据可复用；待获得明确数据许可，当前不下载、不计数。 |
| DroneVehicle | 检测 + 融合 + IQA | [作者仓库](https://github.com/VisDrone/DroneVehicle) | 作者页面说明数据含 RGB/红外图像和旋转框。针对图像与标注归档许可的 [issue #58](https://github.com/VisDrone/DroneVehicle/issues/58) 仍未解决；不能用代码仓库许可证推定数据许可，先列待授权候选，不下载或发布。 |
| FLIR ADAS | 检测 + 融合 + IQA | [Teledyne FLIR 申请页](https://oem.flir.com/solutions/automotive/adas-dataset-form/) | 官方提供数据集申请表，含可见光和热图标注。需要按表单和数据许可取得访问权限，并确认可见光/热图对齐及标注坐标系后再接入。 |
| MFNet | 分割 + 融合 + IQA | [东京大学作者页面](https://www.mi.t.u-tokyo.ac.jp/projects/mil_multispectral/index.html) | 作者页分别提供多光谱检测数据与 RGB-T 语义分割数据的 Google Drive 入口；研究论文通常按 50%/25%/25% 划分 train/val/test。网页没有显示图像归档适用的许可，也未核实官方下载包大小和测试文件清单映射。接入前需核验像素标签 ID/忽略值、类别顺序、RGB-T 配对和与 MSRS/EMS 的样本谱系；核验前不下载。 |
| PST900 | 分割 + 融合 + IQA | [作者仓库与数据说明](https://github.com/ShreyasSkandanS/pst900_thermal_rgb)，[近期论文测试协议](https://iopscience.iop.org/article/10.1088/1361-6501/aea885) | 作者 README 记载 894 对 RGB-T、约 1.4GB Google Drive 包、像素标签 ID 0–4、8 位 AGC/16 位 thermal-raw，但把 `test/` 标为 606 train、`train/` 标为 288 test。近期论文报告官方评测使用 597 train、288 test、另 9 对未分配且排除；后续仍须从作者归档确认映射。仓库代码许可证为 GPL-3.0，不能据此推定图像归档许可；图像条款和测试文件位置未核实时不下载。 |
| DDL-12 | 退化 + IQA | [ControlFusion 官方仓库](https://github.com/Linfeng-Tang/ControlFusion) | 官方仓库提供数据下载入口；论文描述约 48,000 对训练和 4,800 对测试样本，属于合成复合退化。系统只接入可核验的测试范围，记录退化类型/强度；继承源数据的使用条款。 |
| EMS-Lite / EMS-Full | 退化 + 融合 + IQA | [EMS 作者仓库](https://github.com/XunpengYi/EMS) | EMS-Lite 提供高低质量多光谱图像和文本；EMS-Full 页面标注最终核验后发布。数据基于 MFNet、RoadScene、FLIR_aligned、LLVIP 等，必须拆清子集、父集与授权；不将 Lite/Full 或退化条件重复计为多个独立数据集。 |
| DeMMI-RF | 多退化融合 + IQA | [TG-ECNet 官方仓库](https://github.com/LeeX54946/TG-ECNet) | 作者 README 提供仅测试下载入口，并区分 9,895 个测试样本和 510 个多任务复合退化测试样本；覆盖可见光雾、噪声、模糊及红外条纹噪声。仓库未声明图像数据许可，必须先核实来源继承条款、完整测试结构和单样本谱系；当前不下载、不计数。 |
| DA-IVIF | 多退化/跨设备泛化 + IQA | [SGDAFusion 官方仓库](https://github.com/yaozhirong1129/SGDAFusion) | 作者提供数据下载入口，README 区分 `train/`、`eval/` 以及 `train.csv`、`test.csv`；论文记录域内测试 1,212 对、域外测试 1,480 对及文本退化描述。仓库未声明数据许可；待核对数据包实际 split、来源谱系、域内/域外定义、文本与样本映射及使用条款后再决定是否准备测试清单；当前不下载、不计数。 |
| AWMM-100K | 退化/天气 + 融合，部分带检测标签 | [作者项目页](https://ixilai.github.io/AWMM-100K/) | 项目页说明数据由 RoadScene、MSRS、M3FD、LLVIP 等已有集合扩展，并含真实采集和退化合成。体量大且重叠明显；先取得其下载权限并验证谱系，不把它整体计作独立来源。 |
| TF-1770 | 森林火灾融合 + 下游检测 + IQA | [FF-Fusion 作者数据说明](https://github.com/yuqian-hn/FF-Fusion/blob/main/docs/datasets.md)；[论文 DOI](https://doi.org/10.1016/j.ecoinf.2026.103952)；作者列出的 [Zenodo DOI](https://doi.org/10.5281/zenodo.18926765) | 作者资料称有 1,770 对对齐的可见光/长波热红外图像，640×480，并提供 flame/smoke/firefighter 多边形标注；另列 1,116 对独立部署测试集。该数据可补充森林火灾场景，但训练/测试清单、数据归档许可和独立测试集对应关系尚未独立确认；作者下载示例中的 Zenodo record ID 与 DOI 数字不同，需先验证解析结果及文件摘要。当前不下载、不计入已接入数量。 |

## 2026-12-13 候选集复核补记

本次针对可补充语义分割评测的 MFNet，以及 RGB-T 场景分割候选 PST900，按“仅测试文件入库”规则复核了作者发布入口。复核未导致任何新增数据下载、暂存或生产发布；当前生产目录仍是上方列出的 11 个数据集（其中 6 个为本阶段新增）。MFNet 和 PST900 均不得计入接入数量。

| 候选 | 本次证据与结论 | 后续准入条件 |
|---|---|---|
| MFNet | [东京大学作者页](https://www.mi.t.u-tokyo.ac.jp/projects/mil_multispectral/index.html)提供官方 RGB-T 分割数据入口。只读取作者 `test.txt`、`black_list.txt` 与 Google Drive 文件夹目录元数据，得到 393 个唯一官方 test ID，和黑名单交集为 0；公开文件夹目录当前列出 1,319 个图像项和 1,352 个标签项，393 个官方 test ID 中有 262 个无法在图像或标签目录中同时找到。样例 `01402D` 也未出现在已读取目录元数据中。因此没有请求任何图像/标签字节，也未保留 train/val 文件。当前的文件夹目录快照可能不完整，不能据此认定作者源数据本身永久缺失，但现有入口不足以形成可复现的完整 test 集。检查脚本为 [`prepare_mfnet_dataset.py`](scripts/prepare_mfnet_dataset.py)，其 `--validate-only` 模式只读取索引和目录元数据并报告缺项，不下载样本。脚本内关于 RGBA 通道映射、掩码 ID 和入库配置仍未用真实样本验证，不得视为已验收导入器。 | 取得可读的作者官方 test 图像和标签清单后，先核对完整 393 对、真实 PNG 通道含义、掩码类别 ID/忽略值、与 MSRS/FMB 的样本重叠及适用条款；随后只暂存并发布官方 test 范围，运行融合/IQA/分割 smoke 和范围摘要核验。 |
| PST900 | [作者仓库](https://github.com/ShreyasSkandanS/pst900_thermal_rgb)的 README 将约 1.4 GB 混合归档说明为 894 对，并对 `train/`、`test/` 目录的 train/test 含义作出与近期论文报告不同的描述；近期论文报告 597 train、288 test、9 个未分配样本。复核时 Dropbox 下载入口返回网页而非数据，直接下载域名返回 404，Google Drive 入口要求登录；未取得归档，也未下载任何 train/val 内容。原仓库 GPL-3.0 代码许可证不能证明图像数据许可。 | 取得可校验归档及图像数据使用条款后，核实论文所指 288 张 test 的精确文件清单与标签/配对关系；临时提取时只保留 test 子集，删除全量混合归档和非测试文件，再执行尺寸、类别和掩码评测验收。 |

另外核对的 [M3SVD](https://github.com/Linfeng-Tang/M3SVD) 是视频序列基准，作者当前发布描述包含 220 个视频对、153,797 帧，但归档体积、许可和适配当前逐图样本协议尚未确认，暂不下载；[MMVI](https://github.com/XinqiangHe10086/MMVI-Fusion-Dataset) 作者仓库当前没有可用测试数据入口；[RIVIR](https://github.com/ZengxiZhang/URMIF) 的错位图像对缺少已核验的官方 test split，与当前对齐融合协议不匹配；[TF-1770](https://github.com/yuqian-hn/FF-Fusion/blob/main/docs/datasets.md) 的独立部署测试归档无法在本次核查中验证下载、许可及文件清单。上述候选均保持未下载状态，不作为补足数量的依据。此前已记录为约 150 MB 的 Thermal and visible aerial imagery 候选，以及其他受网页验证或许可限制的候选，继续依照表中条件处理，不重复尝试已确认失败的下载入口。

## 接入和计数规则

1. 首选作者/机构正式渠道。网页可访问不等于可以下载、评测或再分发；条款不清时保留候选状态，先请求作者/发布方授权。
2. 保存来源 URL、版本/提交号、访问日期、许可原文或授权记录、下载摘要、原始目录结构、划分文件与类别映射。
3. 优先只获取官方 `test`/benchmark 范围文件。若只有混合总包，必须先核实包体积、测试划分及文件映射；几十 GB 或明显挤占容量的包标记跳过，体积或测试划分无法确认时不下载。只有体积可控且测试文件可可靠识别时，才临时暂存并筛选官方测试文件，之后删除全量包、训练/验证文件及分段，不把非测试文件传到服务器。确认 VIS/IR 对齐、文件名映射、框坐标或掩码 ID 后，再按数据集管理页的清单生成器入库；不重编码原标签、不覆盖原始文件。
4. 使用 SHA-256 及样本键与现有 M3FD、LLVIP、FMB、MSRS、DDL-12 和其他候选逐图比较。派生集、子集、重复图、同一数据集不同退化条件分别记录谱系，按约 6–8 个新增数据集目标计数。
5. 检测标签可读不等于当前有可用评价器。只有存在同数据集 ID、同类别顺序和同坐标协议的已登记检测器时，才宣称检测指标可评；分割同理。否则先开放融合与 IQA，或留作候选。

## 本轮实现状态

本轮完成了版本化目录、服务端暂存目录验证、通用配对与标签校验、清洗报告、发布/下架/重新发布接口和管理页。

阶段目标按“常用覆盖、可扩展”确定为约 6–8 个新增数据集，不再以凑够 10 个为导入目标。当前六个候选分别覆盖常规融合、带检测标注场景，以及已有系统内的分割（FMB/MSRS）和退化（DDL-12）。完整评测只对代表数据路径执行；每个新数据集重点验收官方范围、清洗清单、标签和少量真实样本。截至 2026-12-13，RoadScene、TNO、VIFB、NII-CU MAPD、AIRST-CS 已发布标准化版本，且均完成 18 项指标隔离全范围运行；FLC-Rural 已发布并完成真实 CPU 单样本 18 项 smoke。生产清单、版本摘要和当前 API 范围见本文开头的“当前生产发布状态”。导入发布现统一规范新版本目录，既有版本保持兼容。原始数据和运行产物不进入 Git。完整记录见[资产目录验收记录](ASSET-CATALOG-ACCEPTANCE.md)。
