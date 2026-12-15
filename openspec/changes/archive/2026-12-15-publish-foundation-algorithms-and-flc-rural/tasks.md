## 1. 目录和来源

- [x] 1.1 清点候选算法源码、入口、推理权重及必要本地资源；未复制训练数据或结果目录。
- [x] 1.2 实现非阻断训练来源与泛化定位元信息，保持既有模型包兼容。
- [x] 1.3 更新算法目录与全阶段完成情况，记录版本、权重来源和协议边界。
- [x] 1.4 兼容服务器 Python 3.10 的 SQLite 3.27，移除任务认领对 SQLite `RETURNING` 的依赖。

## 2. 算法导入和评测

- [x] 2.1 发布 ControlFusion、DecompositionForFusion、SeAFusion 和 SHIP 版本。
- [x] 2.1a 使用作者 `Mask2_fmb`、`Mask2_msrs` 按发布测试键绑定并校验摘要，分别发布 SegMiF 权重并通过真实样本验收。
- [x] 2.2 发布 MMIF-CDDFuse 的 M3FD/FMB/MSRS 权重版本；复用 SHA 相同的正式适配并退役重复 AI 导入版本。
- [x] 2.3 发布 MMIF-EMMA、ReCoNet、Text-IF；AdaFusion3 复用 AdaFusion。
- [x] 2.4 为已发布候选执行真实 test/val 样本推理及融合/IQA smoke；SegMiF 的真实 Mask2 输入验收见 `backend/ALGORITHM-AND-DATASET-CLOSEOUT.md`。

## 3. DFPIR 可选预处理

- [x] 3.1 增加预处理器能力协议及兼容性预检。
- [x] 3.2 接入 DFPIR 5D 红外与可见光退化恢复、自动模态及手动选择，记录近似提示边界。
- [x] 3.3 将增强图交给融合模型，保留增强与融合产物并导出来源快照。
- [x] 3.4 完成生产 worker 预处理到融合组合运行，验证源图不变及双产物保留。
- [x] 3.5 覆盖 DDL-12 可支持与不支持条件预检。

## 4. 全量测试集验收

- [x] 4.1 FLC-Rural 全量验收按用户决定跳过。先前部分结果缺少发布文件已作废；修复后 4 张测试图 CPU 72/72 成功，整集 run `f668d2b24f1c48bfa63ff82a3df27431` 已取消并清理临时输入。
- [x] 4.2 记录验收边界：未获得完整 CPU 全范围吞吐和总耗时，保留同图 CPU/GPU 对照及小批次结果。
- [x] 4.3 对同一冻结样本执行 CPU/GPU 对照：融合 PNG SHA 相同，18 项成功，最大绝对指标差 `0.00362396240234375`。
- [x] 4.4 完成收尾说明、后端回归、前端 token 回归与生产构建、OpenSpec 校验、三节点 readiness/catalog 摘要复核；headless Chrome 经三条真实 SSH 隧道完成此前页面验收，本轮三节点 Web API 复核 12 个数据集。Edge 人工目视和新用户易用性观察作为独立保留项。
- [x] 4.5 发布 BTIFD 官方 30 对测试图，完成生产整集 540 条指标和 CSV 下载验证；KAIST 按容量要求跳过。
- [x] 4.6 分节点验证 AI 生成包隔离执行，记录 10343 的限制及三节点 DeepSeek 402 余额错误。
- [x] 4.7 修复长任务临时目录清理与结果发布风险，核验 4 张 FLC-Rural 测试图的 72 条指标及导出。
