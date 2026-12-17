# 系统开发与运行参考

本文是[系统技术说明](SYSTEM-TECHNICAL-DESCRIPTION.md)的实现附录，供维护代码、排查运行问题和复现报告时使用。核对基线为 2026-12-17 的代码提交 `415a051`。实际运行以当时的冻结快照、发布链接和验收记录为准。

## 1. 系统边界与阅读顺序

系统面向已经训练完成的红外与可见光融合方法。它把测试数据、模型版本、设备选择、推理、指标、下游任务及报告串成可追溯的评测过程。训练过程在系统外完成，训练来源作为权重声明保存。系统也可运行不需要训练的像素平均基线。

| 关注点 | 主要入口 | 关键边界 |
|---|---|---|
| 网页操作 | `frontend/src/main.ts`、`App.vue`、`views/` | 路由、分步表单、结果详情和管理页面 |
| 节点选择 | `frontend/src/fleet.ts`、`evaluation/fleet.py` | 浏览器轮询设备、跨节点读取及目录同步 |
| 评测规划 | `evaluation/api.py`、`run_plan.py`、`run_inputs.py` | 发布状态、样本、模型能力、权重、设备和指标预检 |
| 执行与持久化 | `evaluation/worker.py`、`run_store.py`、`model_runner.py` | 队列认领、运行尝试、输出验证和结果发布 |
| 指标 | `evaluation/metrics.py`、`fusion_metrics.py`、`task_metrics.py` | 指标注册、逐图评分和数据集级任务统计 |
| 结果浏览 | `evaluation/workbench.py`、`review.py` | 读取已发布结果、图像证据、表格与历史兼容 |
| 图表与报告 | `evaluation/visualization.py`、`visual_api.py`、`visual_reports.py` | 图表规格、静态图、报告和结果包 |
| 扩展管理 | `evaluation/asset_catalog.py`、`dataset_import.py`、`ai_jobs.py` | 数据发布、算法导入、AI 验收与分析 |
| 运行运维 | `evaluation/campus_service.py`、`scripts/campus_service.sh` | 认证、跨域限制、服务进程和节点环境 |

前端通过 HTTP 调用节点 API。每个节点有自己的 SQLite 和任务队列，共享 NAS 保存模型、数据、缓存和产物。浏览器汇总节点状态，按运行所属节点读取结果。单条任务绑定一台服务器和一个设备，多个独立任务可分别排队执行。

```mermaid
flowchart TD
    U[浏览器工作台] --> F[节点配置与令牌]
    F --> A[所选节点 Flask API]
    A --> P[预检与冻结快照]
    P --> S[(节点 SQLite)]
    S --> W[CPU 或指定 GPU Worker]
    W --> M[模型执行与产物校验]
    M --> E[融合 IQA 与任务评价]
    E --> R[(NAS 已发布结果)]
    R --> V[结果读取与可视化]
    V --> U
    V --> X[SVG PNG HTML PDF ZIP]
    X --> U
```

图中服务和报告模块在各节点按相同代码运行。跨节点比较由浏览器收集各节点结果后组织请求。图表接口根据提交的数据生成规格。单运行的结果读取由对应节点完成。

## 2. 数据与资产

### 2.1 样本和协议

数据集清单包含数据集 ID、版本、范围、协议和样本。协议说明允许的指标族、类别顺序、忽略值等。样本由 `sample_key` 关联，保存 `sample_id`、范围内的退化条件、可用指标族及源图和标签的路径、尺寸和摘要。条件不同而编号相同的样本须使用各自的完整样本键。

路径以配置的根目录为起点。后端拒绝越界路径、路径穿越和不支持的链接。样本预检与执行阶段均核对实际文件内容，避免预览之后源图发生变化。模型所需的辅助输入按样本键绑定，并核对尺寸和 SHA-256。

| 数据 | 读取方 | 说明 |
|---|---|---|
| 红外、可见光 | 融合模型、双源指标 | 原始配对图像，保留各自摘要与尺寸 |
| 检测标签 | 检测评价器 | 将标注转换为原图坐标；无目标可为合法空列表 |
| 分割标签 | 分割评价器 | 类别 ID 掩码，忽略值与类别顺序来自协议 |
| `vis_sam`、`inf_sam` | 声明该输入的 MTFusion 上下文 | 真实辅助图随样本绑定，只向模型提供声明输入 |
| `segmif_mask` | 对应 SegMiF 适配器 | 使用与测试样本对应的 Mask2 辅助图 |
| 退化条件 | 数据选择、预处理和报告 | DDL-12 按条件选择或使用预处理器的条件映射 |

目录发布与数据物理拷贝分别记录。导入先整理测试图像和标签，产生清洗报告并校验，再显式发布。发布状态决定新运行可否选择该版本。下架后历史快照仍指向原有资产，维护人员应保留历史结果依赖的文件。

### 2.2 当前任务范围

| 数据集或范围 | 融合 | IQA | 下游或附加能力 |
|---|---|---|---|
| M3FD val/test | 支持 | 支持 | 六类检测，可用兼容原生输出或默认 YOLO |
| FMB val/test | 支持 | 支持 | 十五类分割，可用兼容原生输出或默认 SegFormer |
| MSRS val/test | 支持 | 支持 | 九类分割，使用匹配的下游协议 |
| LLVIP val/test | 支持 | 支持 | 当前仅融合和 IQA |
| DDL-12 test | 生成融合图供评分 | 支持 | 仅 IQA，可选 DFPIR 单模态增强 |
| AIRST-CS、BTIFD、FLC-Rural、NII-CU-MAPD、RoadScene、TNO、VIFB | 支持 | 支持 | 当前未开放独立下游评价 |

2026-12-15 的发布记录包含 12 个数据集、12,876 条范围内样本。不同范围可能引用同一物理图像。具体可选数量和可用条件以节点的 `GET /api/datasets` 与样本接口为准。KAIST 全量包按既定范围跳过。FLC-Rural 的整集 CPU 验收已按决定停止，已验证的小样本结果见[收尾记录](ALGORITHM-AND-DATASET-CLOSEOUT.md)。

## 3. 模型接口和执行规划

### 3.1 能力声明

模型包入口提供 `describe()` 和 `infer(request)`。纯融合包可直接声明输入和输出。

~~~python
def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}
~~~

有多个任务上下文的模型可使用 `contexts`。每项包含 `id`、`dataset_id`、`classes`、`inputs`、`artifacts`。类别名称和顺序必须与数据集协议一致。下面是示意声明，完整实现见模型包。

~~~python
def describe():
    return {"contexts": [{
        "id": "m3fd-detection",
        "dataset_id": "m3fd",
        "classes": ["People", "Car", "Bus", "Lamp", "Motorcycle", "Truck"],
        "inputs": ["infrared", "visible", "vis_sam", "inf_sam"],
        "artifacts": ["fused_image", "detections"],
    }]}
~~~

模型输入种类包括红外、可见光、融合图及已支持的辅助输入。纯融合模型不必声明 SAM。级联下游模型以 `fused_image` 为输入并生成检测或分割产物。单模态预处理器读取一种源图并生成对应的 `enhanced_visible` 或 `enhanced_infrared`。

### 3.2 推理请求与响应

运行器把已声明的输入放到受控输入目录，将可写输出目录和可选权重路径传给适配器。请求中包含 `samples`、`inputs`、`artifacts`、`data_root`、`output_dir`、`weight_path`、`device` 和种子等信息。具体字段以 `model_runner.infer_model` 构造的请求为准。每个样本带有完整样本键、源图信息和派生种子。

响应中的产物路径相对于 `output_dir`，每个样本键最多出现一次。

~~~json
{
  "samples": [
    {
      "sample_key": "<请求中的完整样本键>",
      "artifacts": {"fused_image": "images/fused.png"}
    }
  ]
}
~~~

单样本无法处理时，可返回该样本的 `error` 字段。运行器拒绝未知或重复的样本键、未声明的产物、越界路径和不符合要求的图像。融合图应与源图同尺寸，分割掩码保存类别 ID。检测 JSON 中的框使用原图像素坐标 `xyxy`、整数 `class_id` 和 0 至 1 的 `score`。合法空检测列表表示没有预测，缺文件属于失败。

种子由全局种子和样本键生成。适配器需要显式使用传入的种子并处理模型内部随机操作。部分原生模型还依赖批次顺序或模块状态，复现时应同时核对冻结顺序、上下文和模型实现。

### 3.3 登记与权重来源

登记时指定模型根下的包目录、入口和可选权重。后端计算代码目录与权重摘要，在指定运行环境中调用 `describe()` 并检查声明。检测、分割基准必须声明与其任务对应的输入和输出。预处理器还需声明数据集与退化条件。AI 生成目录只能通过隔离试跑和验收流程登记。

每个模型版本绑定代码及权重摘要。权重的训练来源可声明为已知数据集、无需训练或未知。已知来源可附划分、版本和任务。评测时系统生成同数据集同划分、不同划分、跨数据集等说明。未知或不同来源不会阻断兼容测试。默认 YOLO 和 SegFormer 是以融合图为输入的下游基准，系统不推断训练融合图所用算法。

### 3.4 产物规划

指标注册表定义每个指标需要的输入。预检先匹配适用于当前数据集和类别协议的原生上下文，再按用户任务模式选择级联模型。计划器从所需产物反向解析提供者，将同一个模型调用所需的多个产物合并。融合图可由多个指标和下游模型复用。

| 选择 | 推理路径 | 评价器读取 |
|---|---|---|
| 纯融合 | 源图到融合模型 | 融合图、按需读取源图 |
| 融合加原生任务 | 同一模型上下文输出融合图与任务预测 | 同次推理的预测与任务真值 |
| 融合加级联任务 | 融合模型输出后，交给独立下游模型 | 下游预测与任务真值 |
| 退化增强加融合 | 指定模态经预处理器增强，再进入融合模型 | 记录增强来源，按冻结协议评分 |

原生输出的类别顺序不匹配时不能直接用于该数据集。自动模式可尝试已发布的默认下游模型。显式请求不可用任务时会返回缺项。默认模式跳过的指标会出现在预检说明中。

## 4. 预检、队列与发布

### 4.1 预检冻结什么

预检读取发布清单，核对样本范围与条件、代码和权重摘要、辅助图、任务标签、指标依赖及设备。输出预览 ID、计划分母、指标、任务上下文、执行节点、跳过项等。快照中保存模型、数据清单摘要、样本列表、种子、设备与 GPU UUID、指标运行库和 IQA 权重摘要。

用户提交预览 ID 和幂等键后，后端再次核对发布状态、清单与模型文件。相同幂等键对应同一预览时返回原运行，绑定到不同预览会冲突。设备选择失效时应重新预检。

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant A as 所选节点 API
    participant S as 节点 SQLite
    participant W as 设备 Worker
    participant N as NAS 资产与结果
    B->>A: 选择模型、范围、样本、设备并预检
    A->>N: 核对清单、权重与辅助输入
    A->>S: 保存冻结预览
    A-->>B: preview_id 和执行计划
    B->>A: preview_id 与 Idempotency-Key
    A->>S: 创建或返回已有运行
    W->>S: 事务认领并续租
    W->>N: 验证输入并写入独立尝试目录
    W->>S: 以有效租约发布结果索引
    B->>A: 查询状态和结果
    A-->>B: 汇总与产物入口
```

### 4.2 队列与尝试

| 状态 | 进入条件 | 排查重点 |
|---|---|---|
| QUEUED | 提交成功，尚未被设备 worker 认领 | 指定节点、设备和该卡当前运行任务 |
| RUNNING | worker 取得租约，启动本次尝试 | 心跳、阶段进度、GPU 探测与超时 |
| SUCCEEDED | 所有计划结果成功发布 | 文件索引、汇总分母和任务产物 |
| PARTIAL | 有有效结果，同时存在失败或不确定项 | 逐图状态、失败原因及缺失产物 |
| FAILED | 未获得可用结果或尝试耗尽 | 最后错误、日志和租约状态 |
| CANCELLED | 排队任务被取消 | 运行尚未开始时才可通过取消接口处理 |

SQLite 事务保证认领互斥。设备 worker 在有对应任务时探测 GPU，按设备队列工作。运行尝试使用独立目录，并通过租约续期和 token 检查防止过期 worker 发布覆盖结果。默认超时和重试参数由 `IVIF_WORKER_LEASE_SECONDS`、`IVIF_WORKER_MAX_ATTEMPTS`、`IVIF_WORKER_RUN_TIMEOUT_SECONDS` 配置。更改前应评估整集运行时间和 NAS 空间。

### 4.3 执行阶段

1. 校验并暂存本次源图和声明的辅助输入，任务标签由评价器单独读取。
2. 如启用增强器，按冻结条件和模态执行增强，并记录增强来源。
3. 调用融合模型，校验样本键、图像尺寸和任务产物。
4. 如选择级联，使用本次融合图调用下游模型。
5. 逐图计算融合指标和 IQA，任务评价器聚合检测匹配或分割混淆矩阵。
6. 写出 CSV、任务结果、配置和产物索引，检查文件后发布结果。

传统融合指标与任务计分在 CPU 上计算。融合模型和 PyIQA 采用所选设备。模型可按批处理，页面显示的阶段进度不等同于已完成图像比例。检测或分割产物缺失时应保留错误原因，合法空检测不视为缺文件。

### 4.4 结果目录与索引

每次尝试在节点状态根的 `runs` 下建立独立目录。以下为可能出现的文件，任务专属文件仅在选择相应任务后生成。

~~~text
<节点状态根>/runs/<运行ID>.attempt-<次数>/
  config.json
  artifacts.json
  samples.csv
  summary.csv
  fused/<样本键摘要>.png
  detections/<样本键摘要>.json
  segmentation/<样本键摘要>.png
  preprocessed/<样本键摘要>.png
  task-results.json
  classes.csv
  detection-matches.csv
  pr-curves.csv
  confusion-matrix.csv
~~~

`config.json` 保存运行时快照。`artifacts.json` 按样本键关联实际产物与摘要。`samples.csv` 保存逐样本指标状态和预测路径，`summary.csv` 保存汇总分数与分母。`task-results.json` 保存任务级结构化结果。检测和分割各自写出匹配或矩阵文件。

worker 在数据库结果索引中记录通过检查的尝试目录。维护时应从运行记录的输出目录追踪有效结果，不能只凭目录名判断。未发布的临时尝试和正在运行的目录具有不同清理规则。备份需要同时保留 SQLite、已发布尝试目录以及对应的模型和数据版本。

## 5. 评价协议和分母

### 5.1 融合与图像质量

| 指标 | 计算输入及口径 | 方向 |
|---|---|---|
| EN、SD、SF、AG | 融合图灰度值，分别衡量灰度熵、标准差、空间频率和平均梯度 | 通常越大越好 |
| MI | 融合图与红外、可见光的离散互信息之和 | 越大越好 |
| MSE、CC | 分别计算两路源图相对融合图的误差或相关性后取平均 | MSE 越小越好，CC 越大越好 |
| PSNR | 使用融合图最大灰度和双源平均 MSE 计算 | 越大越好 |
| SCD | 两路源图与融合差分图的相关项求和 | 越大越好 |
| VIFF、Qabf | 按参考实现汇集视觉信息保真度或边缘保留质量 | 越大越好 |
| SSIM | 融合图分别与两路源图计算 SSIM 后求和，显式使用 `data_range=255` | 越大越好 |
| NIQE、BRISQUE、PIQE | PyIQA 无参考指标，输入融合 RGB 图归一化张量 | 越小越好 |
| MUSIQ、CLIPIQA+、TRES | PyIQA 无参考指标，权重与运行库版本记录在快照中 | 越大越好 |

这些分数的量纲和范围不同。双源 SSIM 之和可以超过 1。常量图可能造成相关系数未定义，零误差可能造成 PSNR 无穷。系统记录对应状态和原因，汇总均值仅使用有限值，同时保留计划、成功、失败、未定义和无穷计数。查看图表时应先核对有效分母。

### 5.2 检测与分割

检测按类别和 IoU 匹配预测框与真值框，汇总 mAP@0.50 和 mAP@0.50:0.95。阈值从 0.50 至 0.95，间隔 0.05。逐类表保留真值数、预测数和 AP，匹配明细提供 IoU 0.50 的 TP、FP、FN。置信度筛选只改变页面显示，不改变已发布的 mAP。

分割按真值行、预测列累积混淆矩阵。逐类 IoU 为交集除以并集，忽略协议指定的真值像素。FMB 的背景参与均值，Bicycle 保留在矩阵和逐类结果中，计算 mIoU 时固定排除。并集为零的类别不参与均值。分割图的着色只用于显示，计分使用类别 ID。

报告中应同时说明数据集版本、范围、样本键、模型和权重摘要、任务预测来源、设备以及指标分母。单图融合指标不代表下游任务表现，任务级指标也不能直接当作逐图分布。

## 6. 结果浏览与图表

### 6.1 从结果文件到页面

`Review` 在指定运行所属节点上读取历史记录、冻结快照、结果目录和 CSV。运行处于 QUEUED 或 RUNNING 时，结果浏览接口返回尚未发布的状态。运行完成后，结果页按指标、退化条件和任务种类加载所需内容。

| 数据来源 | 使用位置 |
|---|---|
| `summary.csv` | 汇总分数、方向、设备、计划数、有效数和失败分母 |
| `samples.csv` | 逐图分数、状态、原因、分布和样本证据入口 |
| `task-results.json` | 逐类指标、混淆矩阵、任务样本状态 |
| `pr-curves.csv` | 按类别和 IoU 阈值读取检测 PR 点 |
| `artifacts.json`、冻结快照 | 关联融合图、预测、标签与来源摘要 |
| 已冻结的源图与标签 | 构造红外、可见光、真值与预测的图像对照 |

早期结果没有 PR 曲线 CSV 时，`Review.pr_curve` 可从已保存的检测预测和经摘要验证的真值重建匹配统计。源文件不可用或摘要变化时会返回错误。历史运行须保留其关联的结果和数据文件。

图像证据支持红外、可见光、增强图、融合图和任务结果。检测展示真值框、预测框及匹配状态，可按置信度筛选显示。分割展示类别着色掩码和叠加效果，可调透明度。并排与滑动对照支持同步缩放。下载单通道 ID 掩码可用于复核，彩色预览用于展示。

### 6.2 图表类型

| 图表 | 数据与约束 | 解读方法 |
|---|---|---|
| 小提琴图 | 融合或 IQA 的有限逐样本分数 | 轮廓为相对密度，线段与中点标示范围、四分位和中位数 |
| 直方图 | 同一指标、同一退化条件的有限分数 | 横轴为指标区间，纵轴为样本数 |
| 配对散点图 | 两个逐样本指标均有有效分数的样本 | 观察同一样本的两项分数关系，最多展示 2,000 个确定性选取的点 |
| 逐类柱状图 | 检测 AP 或分割 IoU 的类别汇总 | 没有有效数值的类别可能不显示 |
| PR 曲线 | 指定类别和 IoU 阈值的检测匹配 | 横轴召回率，纵轴精确率，最多展示 1,500 点 |
| 混淆矩阵 | 分割真值与预测像素计数 | 行为真值，列为预测，可查看原始计数或行比例 |
| 比较矩阵 | 多条运行的原始指标分数 | 颜色在同指标、同兼容组内表示相对表现 |
| 比较柱状图 | 同组至少两条运行的指定指标 | 按指标方向排序，显示原始分数 |
| 比较小提琴图 | 同组融合或 IQA 运行的逐样本分布 | 比较分布和中位数，样本级原始值仍在 CSV |

密度使用有界高斯核估计，默认 81 个网格点，按各序列最大密度归一化以便绘制。样本过少或分数恒定时不估计密度轮廓，仍显示有效统计标记。不同小提琴的宽度不能用于推断不同运行的样本数。直方图默认最多 10 个等宽区间，恒定值单独处理。

散点图先按样本键配对有效值。超过上限时按样本键 SHA-256 选择，保证同一输入下抽样稳定。PR 超过上限时沿排序后的点序列均匀取点。完整数据可由原始 CSV 下载。图中显示点数不替代完整评价分母。

### 6.3 规格与渲染

`visualization.py` 从已发布结果生成版本化 Vega-Lite 规格。图表响应包含 `version`、`kind`、`title`、`caption`、`spec`，分布图还可带有 `stats`。前端 `RunChart.vue` 获取规格，`VisualChart.vue` 按需加载 Vega Embed，并在组件销毁时释放图表实例。切换指标时取消过时请求，避免旧响应覆盖新选择。

服务端通过 vl-convert 使用同一份规格生成静态 SVG 和 PNG。SVG 内嵌使用到的 Noto Sans SC 字体子集，PNG 按 300 DPI 导出。前端交互与静态导出共享数据和图形定义。静态图片保留当前图形内容，交互缩放不会作为新的评价结果保存。

```mermaid
flowchart LR
    R[冻结配置与已发布 CSV] --> Q[Review 读取与核验]
    Q --> C[图表规格生成]
    C --> V[浏览器 Vega Embed]
    C --> S[服务端 vl-convert]
    S --> F[SVG 或 PNG]
    Q --> D[报告文档模型]
    C --> D
    F --> D
    D --> H[HTML 或 PDF]
    H --> Z[结果 ZIP]
~~~
```

## 7. 对比与 AI 分析

### 7.1 兼容分组

比较页支持选择 2 至 8 条运行。浏览器向各运行所属节点读取指标概览，必要时读取分布，再向图表接口提交比较数据。原始运行及冻结快照仍由所属节点保存。

后端依据数据集 ID、版本、清单摘要、范围、样本集合、退化条件和指标协议生成兼容签名。融合和 IQA 还考虑指标设备字符串、相关库版本与 IQA 权重摘要。任务指标考虑类别顺序、忽略规则、统计分母、预测来源及相应配置。原生任务的顺序和种子会影响兼容性。级联任务还需核对下游权重、配置、运行环境和设备。

覆盖不完整、存在非有限分数或缺失协议证据的指标不进入可排名组。不同组可以查看原始分数，不能据此生成组内排名。训练来源作为说明，允许跨数据集泛化和未知来源。设备字符串相同并不能证明两次运行使用同一块物理 GPU，进一步研究设备差异时应查看快照中的 UUID 和实际环境。

矩阵颜色按同一指标、同一兼容组内的数值范围和指标方向计算。Ours 由用户选定，展示差值采用 Ours 减当前分数。对于越低越好的指标，负差值可能代表 Ours 更优。差值描述本次运行，统计显著性需要单独设计实验。

### 7.2 AI 分析

单运行和多运行分析均从已发布结果构造事实集。事实包括协议、训练声明、指标行、逐类结果、混淆矩阵，以及适用时的分布和 Ours 对比。每条事实分配证据 ID。

DeepSeek 接收结构化事实摘要，返回结论、取舍和限制。后端检查字段、长度和证据引用，并限制模型在文字中写入具体数字。格式校验失败时进行有限重试。报告中的具体数值来自结果表，AI 文本辅助解释，仍需研究者核对原始数据。

分析作业 ID 与事实、提示版本和模型配置关联。相同事实可复用已有成功结果。当前网页只允许同一节点运行的 AI 分析。跨节点图表比较可用，跨节点 AI 分析暂不开放。AI 分析支持 JSON、HTML 导出。匹配本次运行引用的既有分析可加入可视化报告。

### 7.3 AI 算法导入

导入可选择服务器上的算法目录或上传源码归档，并声明主权重、训练数据集和试跑样本。用户可补充推理入口、权重位置等说明。系统将通用提示、结构化声明和可选说明组装后交给 DeepSeek。

LangGraph 代理通过有界源码读取与搜索工具定位模型入口和权重，生成适配器和必要改动。候选先经过接口检查，再在隔离环境对真实样本试跑。失败时将错误和候选交给模型有限纠错。环境故障或隔离不可用应先处理环境。只有通过验收的候选才进入正式目录。MTFusion 采用预置适配器，自动生成适配器仍暂缓。

## 8. 报告与结果包

### 8.1 用户操作

1. 打开已完成的运行详情，选择需要查看的指标、条件和任务图。
2. 在样本或图像区域加入最多 6 份证据。若需比较，可先到结果比较页选择运行与 Ours。
3. 打开“预览与导出报告”，选择 HTML 或 PDF、章节和最多 12 张图。
4. 等待预览更新后下载当前报告，或下载包含图表与表格的 ZIP 结果包。

预览由服务端根据当前配置生成真实文件。前端对设置变化做短暂延迟并取消旧请求，避免频繁生成大文件。报告预览失败时先检查提示，再减少图表或样本数量。

### 8.2 文件内容和限制

| 格式 | 内容 | 限制 |
|---|---|---|
| HTML | 离线页面、嵌入图表和图像、中文字体、所选章节 | 单文件最大 24 MiB |
| PDF | A4 分页、指标和逐类表、图表、所选图像及可选分析 | 单文件最大 32 MiB |
| SVG | 矢量图形与字体子集 | 适合论文排版和后续编辑 |
| PNG | 300 DPI 图形 | 适合文档和演示 |
| ZIP | HTML、PDF、选中图表的 SVG/PNG/规格、表格、证据和摘要清单 | 未压缩内容最大 128 MiB |

单运行 ZIP 在可用时附加原始 CSV 和冻结配置。比较 ZIP 由浏览器提交的比较数据和选中缩略证据组成，不会复制远端完整结果。大量逐图数据应使用原始 CSV 下载。报告中每张证据图为展示用缩略图，原尺寸图像可从任务证据入口单独下载。

`manifest.json` 记录包内文件长度和 SHA-256。校验时逐一读取文件并计算摘要。清单本身不列入该清单的文件映射。报告生成只读已发布产物，不重新执行模型。导出表格对以公式前缀开头的字符串进行转义。

### 8.3 数据边界

单运行报告由所属节点读取冻结记录。跨节点比较报告使用浏览器收集并提交的行和缩略图，适合工作台展示和导出。若需要作为正式实验归档，应同时保留原节点运行 ID、原始 CSV、配置和权重摘要，并核对来源。跨节点比较请求中的数据不能替代原始发布记录的完整性证明。

## 9. HTTP 接口参考

### 9.1 常用接口

| 方法与路径 | 用途 |
|---|---|
| `GET /api/health/live`、`GET /api/health/ready` | 存活与配置目录就绪检查 |
| `GET /api/fleet/config` | 节点列表和短时令牌 |
| `GET /api/devices` | 节点设备、显存、健康状态和运行队列 |
| `GET /api/datasets` | 已发布数据集、范围和能力协议 |
| `GET /api/datasets/<id>/samples` | 按范围、条件、关键词分页查询样本 |
| `GET /api/datasets/<id>/samples/<key>/preview` | 读取经校验的源图预览 |
| `GET /api/model-packages`、`POST /api/model-packages` | 查询和登记模型包 |
| `GET /api/metrics` | 指标元数据、输入要求和方向 |
| `POST /api/runs/preview` | 预检并生成冻结预览 |
| `POST /api/runs` | 使用预览 ID 和幂等键提交任务 |
| `GET /api/runs`、`GET /api/runs/<id>` | 运行列表和状态 |
| `POST /api/runs/<id>/cancel` | 取消尚未开始的任务 |
| `GET /api/runs/<id>/summary` | 指标和任务汇总 |
| `GET /api/runs/<id>/samples` | 分页查询逐图指标，支持指标、条件和状态筛选 |
| `GET /api/runs/<id>/task-samples` | 按任务族分页查询样本 |
| `GET /api/runs/<id>/evidence` | 按样本键读取任务证据描述 |
| `GET /api/runs/<id>/assets/<kind>` | 读取样本图像或预测，使用 `sample_key` |
| `GET /api/runs/<id>/assets/overlay` | 下载任务叠加图 |
| `GET /api/runs/<id>/snapshot` | 读取冻结配置 |
| `GET /api/runs/<id>/csv/<name>` | 下载已发布 CSV |

历史运行可带 `source` 查询参数，默认为 `main`。路径中的运行 ID 必须发送至运行所属节点。分页接口的 `limit` 范围为 1 至 100，`offset` 从 0 开始。准备样本列表时优先使用完整 `sample_key`。

### 9.2 预检与提交示例

以下 JSON 使用占位符表示实际模型 ID。数据集和样本以接口返回值为准。若选整范围，使用 `selection_mode` 为 `all` 并省略样本列表。

~~~json
{
  "model_id": "<已发布融合模型 ID>",
  "dataset_id": "fmb",
  "scope": "val",
  "selection_mode": "selected",
  "sample_ids": ["00043", "00044"],
  "task_mode": "cascade",
  "device": "cpu",
  "seed": 12345
}
~~~

预检成功后读取 `preview_id`、计划指标、任务上下文和跳过项。将预览 ID 作为提交请求体，并为这次提交生成唯一的 `Idempotency-Key`。网络重试沿用同一键和同一预览。不同实验使用不同键。

~~~json
{"preview_id": "<预检返回的 ID>"}
~~~

预检可能返回 422 及缺项说明，设备不可用或被排除时可能返回 409。提交前若模型或清单发生变化，应重新预检。查询状态得到运行 ID 后，可按节点、来源和 ID 打开详情。

### 9.3 可视化接口

| 方法与路径 | 参数或请求内容 |
|---|---|
| `GET /api/runs/<id>/visualization` | `kind=overview` 返回指标行和兼容签名 |
| `GET /api/runs/<id>/visualization` | `kind=violin` 或 `histogram`，传 `metric`、可选 `condition` |
| `GET /api/runs/<id>/visualization` | `kind=scatter`，传 `metric`、`y_metric` 和可选条件 |
| `GET /api/runs/<id>/visualization` | `kind=classes`，传 `family` 和 `field` |
| `GET /api/runs/<id>/visualization` | `kind=pr`，传 `class_id`、`iou` |
| `GET /api/runs/<id>/visualization` | `kind=confusion`，可传 `normalized=true` |
| `GET /api/runs/<id>/figure` | 使用图表参数及 `format=svg` 或 `png` |
| `POST /api/runs/<id>/visual-report` | 生成单运行 HTML、PDF 或 ZIP |
| `POST /api/visualizations/comparison` | 生成比较矩阵、柱状图或小提琴图规格 |
| `POST /api/visualizations/figure` | 从比较数据导出 SVG 或 PNG |
| `POST /api/visualizations/comparison-report` | 生成比较报告或结果包 |

逐类图的检测字段为 `ap50` 或 `ap50_95`，分割字段为 `iou`。比较图请求包含 2 至 8 个 `entries`，每项包含唯一 `label`、指标 `rows` 及运行信息。柱状图和小提琴图还需要 `metric` 与兼容 `group`，小提琴图需要各运行的分布。前端类型定义见 `frontend/src/visuals.ts`。

单运行报告示例如下。此处的样本键须从该运行实际记录中获取。

~~~json
{
  "format": "html",
  "sections": ["metrics", "charts", "tasks", "evidence"],
  "charts": [
    {"kind": "violin", "metric": "ssim"},
    {"kind": "classes", "family": "segmentation", "field": "iou"}
  ],
  "sample_keys": ["<该运行中的样本键>"]
}
~~~

若运行没有分割结果，应移除分割图请求。可通过 `analysis_id` 指定与所选运行匹配的已完成 AI 分析。请求 `inline=true` 时返回可预览的文件。图表选项和报告大小超过限制时应减少内容后重试。

### 9.4 管理和 AI 接口

| 方法与路径 | 用途 |
|---|---|
| `GET /api/admin/algorithms` | 查询算法版本和发布状态 |
| `POST /api/admin/algorithms/<id>/publish`、`retire` | 发布或下架算法版本 |
| `GET /api/admin/datasets` | 查询数据集版本和清洗信息 |
| `POST /api/admin/dataset-imports` | 创建测试数据导入作业 |
| `GET /api/admin/dataset-imports/<id>/report` | 查看导入清洗报告 |
| `POST /api/admin/dataset-imports/<id>/publish` | 发布验收通过的数据版本 |
| `POST /api/algorithm-imports` | 上传归档或提交算法目录并创建导入作业 |
| `GET /api/algorithm-imports/<id>`、`POST /api/algorithm-imports/<id>/retry` | 查询或重试失败、需要补充信息的导入 |
| `POST /api/analyses`、`GET /api/analyses/<id>` | 创建与查询 AI 分析 |
| `GET /api/analyses/<id>/export/<format>` | 导出已完成分析的 JSON 或 HTML |

管理页面也提供版本详情、暂存目录和发布入口。导入作业可能处于排队、运行、成功、失败或需要补充信息的状态。查看实际作业返回的错误与验收记录后再重试，避免重复提交。

## 10. 运行环境与运维

### 10.1 存储归属

| 位置 | 内容与注意事项 |
|---|---|
| `deployment/releases/<版本>` | 只读发布代码和前端构建产物 |
| `deployment/current` | 当前发布版本的符号链接 |
| `deployment/current-data` | 当前已部署测试资产链接 |
| `deployment/runtime/nodes/<节点>` | 节点 SQLite、日志、临时文件和进程配置 |
| `deployment/runtime/visual-python/<摘要>` | 按依赖摘要隔离的可视化 Python 依赖 |
| `.environment/portable-py310` | 共享 Python 运行环境 |
| `.environment/cache/pyiqa` | IQA 权重缓存 |
| `deployment/secrets` 和认证文件 | 服务凭据，只允许服务账号读取 |

算法、权重、数据集和运行结果都位于授权 NAS 项目树中。不要将训练数据、密钥、临时图片和数据库提交到 Git。生产节点的 SQLite 使用 DELETE journal 模式，节点各自写入自己的状态目录。不要将同一数据库作为跨节点共享写入队列。

### 10.2 访问和设备

10358、10343、10354 各自运行 Web 和 CPU/GPU Worker。服务绑定远端回环地址，本机通过 SSH 隧道访问。运行本机脚本可启动三个转发。

~~~powershell
./backend/scripts/start-campus-tunnels.ps1 -Action Start
./backend/scripts/start-campus-tunnels.ps1 -Action Status
~~~

从本机打开 `http://127.0.0.1:18080`。跨节点页面请求由浏览器使用短时节点令牌。令牌失效时前端刷新配置并对可安全重试的请求重新发起。服务端检查来源，未认证请求返回 401，无效节点令牌返回结构化错误。SSH 断开不会停止服务器上的 Supervisor 服务。

GPU 推荐结合 CUDA 健康检查、排除名单、空闲显存、利用率和本节点队列。显存数据是采样时刻的读数，预检和执行仍需核对设备。一个运行绑定一台服务器上的一张卡。用户可明确选择 CPU，或将任务排入兼容 GPU 队列。异常 GPU 应按节点配置排除。

### 10.3 服务和发布

登录相应服务器后设置授权项目根与节点 ID，再使用服务脚本。以下命令中的节点 ID 需与当前机器一致。

~~~bash
export IVIF_REMOTE_ROOT=/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6
export IVIF_NODE_ID=10358
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" status
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" logs web
~~~

脚本支持 start、stop、status、restart、restart-worker 和 logs。重启前检查队列状态。完整重启会重新加载当前版本和环境。发布时先将代码与同提交构建的 `frontend/dist` 解压到新发布目录，再安装并验证可视化依赖。确认队列空闲后切换 `current` 并逐节点重启。发布失败时保留原版本并按运维说明回退。

依赖安装脚本和更完整步骤见[可视化与报告](VISUALIZATION-AND-REPORTS.md)。备份恢复和节点配置见[多节点运维](FLEET-OPERATIONS.md)。恢复前验证备份摘要与 SQLite 完整性，并在空目录验证恢复结果。

## 11. 验证与排障

### 11.1 本地回归

在仓库根目录的 `backend` 与 `frontend` 分别执行。后端测试需安装项目依赖，模型真实推理另需对应环境和资产。

~~~powershell
Set-Location backend
python -m pytest -q
Set-Location ../frontend
npm ci
npm run build
npm run test:fleet
npm run test:visual
~~~

浏览器测试需安装 Playwright Chromium，或通过 `IVIF_TEST_CHROMIUM` 指定兼容的浏览器。模拟接口测试主要验证交互与错误处理。真实节点验收还应检查登录、健康接口、历史记录、图像、报告内容和文件摘要。

2026-12-17 的回归结果为后端 223 项通过，前端构建、令牌刷新和 4 项可视化浏览器测试通过。三节点真实历史检测与分割运行的报告、图表和浏览器预览通过复核。该次部署验收没有重新执行 GPU 模型推理。具体发布摘要见[验收记录](VISUALIZATION-AND-REPORTS.md)。

### 11.2 常见现象

| 现象 | 检查方法 |
|---|---|
| 登录反复弹窗 | 检查本机隧道、Basic 凭据、节点令牌和来源设置。无效 Bearer 应返回结构化 403 |
| 节点离线 | 检查对应 SSH 隧道、端口映射、远端 Web 和令牌配置 |
| GPU 没有被推荐 | 核对设备健康、排除 UUID、剩余显存、队列和遥测采集时间 |
| 预检无法选择任务 | 核对数据集标签、类别顺序、模型上下文和默认下游权重 |
| 源图或 SAM 校验失败 | 按样本键检查文件路径、尺寸和 SHA-256，重新发布变更后的资产 |
| 结果图缺失 | 核对运行终态、产物索引、原始文件与任务预测状态 |
| PR 图没有点 | 检查所选类别、IoU 和检测预测，切换有数据的类别 |
| 比较没有排名 | 核对数据版本、样本集合、指标环境和任务协议的兼容组 |
| 报告生成失败 | 检查图表参数、样本证据、分析引用与大小限制 |
| AI 导入失败 | 检查 API 配置、隔离能力、依赖、权重和真实样本验收日志 |

## 12. 已知边界

聊天式 AI 评测、人群计数、MTFusion 的 AI 自动导入及单任务跨服务器切片暂缓。可信预置的 MTFusion 原生评测仍可使用。不同算法与数据集的全部组合没有逐一执行整集推理，现有验收覆盖范围见专项记录。

10343 的 AI 生成代码隔离能力受服务器系统限制，预置可信模型可按健康设备运行。FLC-Rural 整集 CPU 未完成验收，已通过小样本检查。三名新用户的无指导易用性观察仍待开展。KAIST 全量包已跳过。所有状态均应随新版本和新验收记录更新。
