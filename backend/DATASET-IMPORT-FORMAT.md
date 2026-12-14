# 数据集导入格式

本指南用于新增常用的红外-可见光测试数据集。导入工作按“选定官方评测范围 → 配对并校验 → 发布不可变清单 → 抽样 smoke”完成。完整指标评测只针对每种评价器/数据路径选择代表集合执行。

## 推荐暂存目录

整理时只把官方 `test`、`val` 或 benchmark 测试范围放入暂存目录。保留官方 split 名称。源目录结构可以不同，导入配置负责映射；推荐结构如下：

```text
staging/<dataset-source>/
└── test/
    ├── infrared/
    │   ├── 000001.png
    │   └── ...
    ├── visible/
    │   ├── 000001.png
    │   └── ...
    └── labels/                 # 可选；每个样本一个文件
        ├── 000001.txt          # YOLO 检测框
        └── 000001.png          # 单通道类别 ID 分割掩码
```

红外、可见光和标签根据文件名主干一一配对。若官方给出 `val` 作为评测 split，则目录和 manifest 保留 `val`，不要擅自改名成 `test`。只有在发布方明确规定且具有可复现映射时，才使用索引映射或合并不同子目录。不要把同一场景的近邻帧、不同退化条件或父集/子集重复计作独立测试集。

## 导入协议

数据集管理页需要登记稳定 ID、官方来源、版本/访问条款、母集或衍生关系、允许指标和每个评测范围的图像/标签目录。标签协议至少保存格式、类别顺序和 ignore ID。没有匹配的下游评价器时，可以保留并校验标签，但只开放融合/IQA 指标。

融合和 IQA 通常声明：

```json
{
  "protocol": {
    "allowed_metrics": ["fusion", "iqa"],
    "label_format": null,
    "classes": [],
    "ignore_ids": []
  },
  "default_scope": "test",
  "scopes": [{
    "scope": "test",
    "condition": null,
    "infrared_dir": "test/infrared",
    "visible_dir": "test/visible",
    "label_dir": null
  }]
}
```

如果需要保留 YOLO 标签，将 `label_format` 设为 `yolo`、填写有序 `classes`，并映射 `label_dir`。语义分割掩码使用 `mask`，类别 ID 与 ignore ID 必须来自发布方定义。`allowed_metrics` 代表当前可实际运行的评价器；它不由“有标签”自动推断。

## 发布后的统一结构

发布版不复制源目录结构，而是统一存储为：

```text
<data-root>/managed/<dataset-id>/<content-version>/
└── <scope>/
    ├── infrared/<sample-id>.<ext>
    ├── visible/<sample-id>.<ext>
    └── labels/<sample-id>.<txt-or-png>
```

存在退化条件时，条件目录位于 scope 和模态目录之间。manifest 的 `storage_layout` 为 `paired-modalities-v1`，逐项记录相对路径、原始样本键、尺寸和 SHA-256。普通文件名沿用样本键；过长、Windows 保留名或特殊字符会映射为确定性安全文件名，原始样本键仍保存在 manifest 中。只复制 manifest 引用的测试图像和标签；训练/验证文件、无关归档成员和临时下载包不会进入发布版。发布版本不可变；更正数据或协议时创建新版本，保留旧版本供历史运行读取。

## 清洗与验收

发布前对所选官方范围完整运行一次清洗：核对来源条款和 split、配对数量、缺图/重复键、图像可解码性与尺寸、标签可解码性和类别 ID、显式排除项、源/发布文件摘要及数据谱系。改变分母的排除项必须逐条附原因。发布成功后抽取有代表性的真实样本，经预检和 worker 做一次融合/IQA 或已声明任务的 smoke。

完整的 18 项融合/IQA、检测或分割数据级评测用于代表性数据集和新评价器/协议路径验收，不是每次数据集导入的条件。系统保存冻结清单和清洗报告，日常模型运行直接读取对应版本，不重复导入、解包或清洗。

只有可验证的官方测试范围才能下载。全量混合包在下载前评估大小、可用空间及 test 成员映射；几十 GB 或明显挤占空间时跳过并登记原因。体积可控且 split 可可靠筛选时，才短暂暂存并仅保留官方测试成员；立即删除原包、训练/验证文件和分段。来源条款不清、split 不明或谱系冲突时，保留为候选，不下载或发布。
