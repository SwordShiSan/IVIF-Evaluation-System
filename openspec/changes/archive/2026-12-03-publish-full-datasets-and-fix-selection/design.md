# 技术设计

## 部署清单和资产发布

保留 `evaluation.deployed_catalog` 作为公开目录边界。清单继续包含 `manifest_sha256` 和兼容旧版本的 `sample_keys`。新版额外记录按 scope 和 condition 的键集合、预期/发布数、资产类别、完整性结果和资产发布标识。读取时根据清单实际键动态生成目录；旧清单无额外字段时沿用现有筛选。

增加以数据 manifest 和辅助 manifest 为输入的完整库存生成流程。按所有声明的 scope/condition 遍历样本，重新读取并校验源图、实际评测所需标签、声明的 SAM 图，输出逐文件相对路径与 SHA-256。归档只收录清单引用文件和所需目录索引，不包含训练数据、论文源码或权重。

本地生成确定性分片归档和发布校验摘要。远端传至新的不可变发布目录，完成归档、清单、逐文件摘要检查后，再切换部署目录引用。现用发布和服务清单不在上传途中修改。回退通过恢复旧目录引用完成。

验证规则由清单明确数据覆盖和任务资产。M3FD/FMB 原生任务要求对应全部样本有双模态 SAM。M3FD 检测和 FMB/MSRS 分割要求任务标签。LLVIP 只要求双源图。DDL-12 要求双源图并保留完整条件键。

## 选择契约

`/api/runs/preview` 接收 `selection_mode`，值为 `all` 或 `selected`。`all` 忽略旧手选缓存并选择当前范围与条件全部样本。`selected` 要求非空、无重复、属于当前范围的 `sample_ids`。既有未提供 `selection_mode` 的请求保留原 `sample_ids` 解释。提交时继续使用冻结预检，并重新验证当前发布清单。

样本浏览接口为 `GET /api/datasets/<dataset_id>/samples/<path:sample_key>/preview?scope=<scope>&modality=<visible|infrared>`。服务端只从当前 manifest 和部署清单中解析样本键，校验资产摘要后返回 PNG/JPEG 图像。不可用部署资产返回明确错误，不接收用户文件路径。

## LLVIP 策略

应用层数据集策略声明该数据集仅提供 `fusion` 和 `iqa`。视图目录和样本的 eligible metrics、预检可选指标以及 API 指标查询统一按应用策略过滤。底层原始数据集 manifest 保持不变，避免改变 dataset digest、SAM 绑定或历史快照。人群计数仍由现有拒绝逻辑处理。

## 前端选择

使用互斥的 `selectionMode` 状态而非从选择数推断。全部范围请求发送 `selection_mode=all`；自选请求发送 `selection_mode=selected` 和非空 ID。切回全部即清空手选状态。选择模式、数据集、范围、退化条件变化清除过期选择并废弃旧预检。

样本卡提供可见光和红外缩略图及编号，复用样本预览 API。跨页选择按样本键留存，显示选择计数。DDL-12 未指定退化条件时禁用单样本选择并说明条件范围。
