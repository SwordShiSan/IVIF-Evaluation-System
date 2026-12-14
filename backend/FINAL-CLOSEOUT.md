# 评测系统当前范围与收尾验收

更新日期：2026-12-15（Asia/Shanghai）
部署与运行数据位于授权 NAS 项目目录 `IVIF-Evaluation-System-Stage6`。算法/数据集明细见[算法与数据集收尾验收](ALGORITHM-AND-DATASET-CLOSEOUT.md)，全阶段进度见[PROJECT-STAGE-REVIEW.md](PROJECT-STAGE-REVIEW.md)。

## 当前结论

工作台支持模型登记和版本管理、测试集选择、CPU/GPU 预检与运行、融合/IQA/检测/分割、图像证据、汇总与逐类可视化、CSV/HTML/ZIP 结果导出。训练来源标签不会阻断评测。三台服务器服务与 worker 共用 NAS 资产；每条任务固定一台机器的一个设备，独立任务可并发。

当前已发布 11 个数据集、12,846 个测试用途样本。融合算法库已发布 AdaFusion、MTFusion、Pixel average、ControlFusion、DecompositionForFusion、DFPIR 预处理器、SeAFusion、SHIP、CDDFuse、MMIF-EMMA、ReCoNet 和 Text-IF。M3FD YOLO、FMB SegFormer、MSRS SegFormer 作为独立下游基准。SegMiF 尚未发布为可运行包，原因是缺作者测试入口指定的逐样本 `Mask2_*` 显著图及其生成协议。

## 真实运行验收

本轮已完成的新增生产证据：

- ControlFusion 在 M3FD test `00002` 的融合和默认 YOLO 检测：run `31b2b4492c5e4719a1f3d719a7355ce5`，20 项指标成功，mAP@0.50 `0.4638778409`，mAP@0.50:0.95 `0.3730959233`。
- DFPIR → Pixel average 在 DDL-12 `llsn/010167`：run `ffc52d10119f430485938592be905e90`，6 项 IQA 成功，增强可见光及融合图均有产物。
- Text-IF FMB val `00043`：run `8a1451334b774245b4228aa5fcc3cb36`，18/18 成功；MMIF-EMMA FMB test `00043`：run `e54e35f5074c4afea4851d75fcba6d7d`，18/18 成功。
- SHIP-FMB、SHIP-MSRS 正式模型版本分别在 test 样本运行：`cc06996176d149a59632c2475cb7aff0`、`513afff9932b4a82a65b61a130790c73`，均 18/18 成功。
- SHIP-M3FD 正式模型版本在 M3FD test `00048`：run `c17992b7151f472a95b0d7fb833fa347`，10358 `cuda:0`，20/20 成功（含默认 YOLO 检测），10 个真值框、14 个预测框。
- 默认 SegFormer 的 FMB test `00043`：run `2dcacfd5cab247b5808eb6ed9cb8d42b`，18 项融合/IQA 和分割 mIoU 成功，480,000 个有效像素。M3FD 检测和 FMB 分割 ZIP 导出已实查，含任务 CSV、预测文件、彩色掩码/叠加图、离线报告和摘要清单。
- FLC-Rural 同一样本 CPU/GPU 对照：runs `0739325c951748e7a3eb0e0496191aff` / `8339302a201d46128efcc7ffdadf17fc`，两者融合 PNG SHA-256 相同，18 项均成功，最大绝对差 `0.00362396240234375`。

### FLC-Rural test 全量进度

全量 run `acbdf5ed694a4664b339948a01220916` 在 10354 CPU 上运行，计划 4,173 个测试样本、18 项融合/IQA（75,114 条逐图结果）。2026-12-15 06:15（Asia/Shanghai）观察时 4,173 张融合图已生成，NIQE、BRISQUE 计算阶段已结束，正在第 17/21 阶段 MUSIQ；状态 `RUNNING`、无错误，临时 CSV 已刷出 57,982 行 `ok`。融合阶段吞吐约 3.1 张/秒。各指标最终成功/失败数、全流程耗时和汇总分数尚未确认。待 worker 到达终态后，应更新[算法与数据集收尾验收](ALGORITHM-AND-DATASET-CLOSEOUT.md)和本节；不得提前称为全量完成。

## 三节点与登录修复

三节点运行同一代码发布和目录摘要 `b48db2be1826be8004ed4c4ef3c1115bf179d5b7e9cf7dea353dadbf062ec2b9`。真实 Chrome 经三个 SSH 隧道验证首页、三节点 `/api/devices`、11 个数据集和 20 个模型包均正常，无 401/403。浏览器首次验证发现同源 GET 未带 `Origin` 导致主节点误拒 Bearer token；2026-12-15 在 `workbench-token-same-origin-20261215-r1` 修正为缺失 `Origin` 时使用请求自身 origin 校验，三节点 Web 已更新，worker 未重启。Edge 人工目视仍保留。

## 测试与已知边界

本轮执行记录：后端 205 项测试通过；前端 fleet token 回归和 Vite build 已通过。OpenSpec 变更有效；FLC-Rural 整集指标任务尚未到终态。

尚未完成或受外部输入限制的项目：

- SegMiF：缺 `Mask2_*` 数据和生成协议。
- FLC-Rural 全量 CPU 指标：worker 仍在运行。
- AI 导入型模型需要 Bubblewrap 隔离；本次节点能力检查只有 10358 支持 `ai_sandbox`，所以这类模型目前只可选 10358 的兼容 GPU，系统不会绕过隔离策略。
- 三名新用户无指导易用性观察：需要真实参与者。
- Edge 人工校园网目视：headless Chrome 已通过，但没有独立 Edge 人工检查。
- KAIST 约 36 GB 全量包按用户容量要求跳过；BTIFD test 映射未核实。

按用户要求保留但暂不实现：聊天式 AI 评测、MTFusion 的 AI 自动导入、人群计数、单条任务跨服务器切片。训练集来源未知仍可评测；可选数据集和模型兼容性由输入/任务协议决定。
