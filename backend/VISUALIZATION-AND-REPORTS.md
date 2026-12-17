# 评测可视化与报告

## 使用方式

工作台首页展示节点和 GPU 状态。新建评测分为模型与数据、任务与设备、预检与提交三步。运行期间显示已有进度，完成后在运行详情查看结果。历史运行继续使用原有 CSV、图像和协议快照，无需重新评测。

运行详情提供指标概览、分布图、逐类指标、检测 PR 曲线和分割混淆矩阵。退化数据可选择总体或单个条件。分布统计包含有效样本数、最小值、四分位数和最大值。小提琴图使用已有的逐样本核密度与四分位数，常量或单样本仅显示统计标记。直方图和配对散点图可从图形选择器切换。散点图最多显示按样本键摘要确定的 2,000 个配对点，PR 曲线最多显示 1,500 点，完整原始数据仍可下载 CSV。

任务图像可查看红外、可见光、融合图、真值和预测叠加。图像对照支持并排、滑动、同步缩放。检测可下载预测 JSON 和叠框 PNG，分割可下载原尺寸类别 ID 掩码和叠加 PNG。原图与预测均来自运行记录的受校验资产。

结果比较支持 2 至 8 条运行。矩阵保留原始分数，颜色仅在相同指标和兼容评分协议组内表示相对表现。柱状图和小提琴图要求至少两条运行处于同一兼容组。Ours 由用户选择，差值为 Ours 分数减当前分数，越低越好的指标需按方向解读。训练来源仅用于说明。跨节点比较可用，现有 AI 分析仍要求运行位于同一节点。

## 导出

- 每张图表的“导出图”提供 SVG 和 300 DPI PNG。SVG 保留矢量文字并内嵌使用到的中文字体子集。
- 在样本表勾选证据，或在图像查看区点击“加入报告”。最多可选六份，随后打开“预览与导出报告”。选择章节和最多十二张图表，可预览实际 HTML 或 PDF 文件。下载当前报告使用该预览生成的文件。
- 离线 HTML 内嵌图表、图像和字体，可脱网打开。PDF 按 A4 分页，包含指标、实际分母、任务逐类结果与所选图像。可将已有且与本次运行匹配的 AI 分析加入报告。
- “下载结果包”包含 HTML、PDF、选中图表的 SVG、300 DPI PNG 和 Vega-Lite 规格，指标表、逐类表、分割矩阵、所选图像及 SHA-256 清单。单运行结果包还包含已有原始 CSV 和冻结配置。大型结果可直接下载原始 CSV。报告 HTML、PDF 和结果包未压缩内容分别限制为 24、32、128 MiB。
- 原来的完整结果 ZIP、单项 CSV 和历史报告接口继续保留。比较报告使用已加载的各节点汇总数据和所选缩略证据。比较结果包不包含远端运行的全部原始文件。

## 实现与接口

`evaluation/visualization.py` 根据已发布运行生成 Vega-Lite 规格，使用统一指标方向和已有评分协议摘要划分兼容组。前端通过按需加载的 Vega Embed 渲染交互图，服务端使用 vl-convert 从相同规格生成 SVG 和 PNG。报告由 Jinja 模板和 ReportLab 生成。中文字体使用附带 SIL OFL 许可的 Noto Sans SC，许可证位于 `evaluation/assets/fonts/OFL.txt`。

| 接口 | 用途 |
| --- | --- |
| `GET /api/runs/<id>/visualization?kind=overview` | 查询已发布指标和兼容组 |
| `GET /api/runs/<id>/visualization?kind=violin&metric=ssim` | 获取单运行图表规格 |
| `GET /api/runs/<id>/figure?kind=violin&metric=ssim&format=svg` | 下载 SVG 或 PNG |
| `POST /api/runs/<id>/visual-report` | 生成 HTML、PDF 或 ZIP |
| `POST /api/visualizations/comparison` | 生成比较图规格 |
| `POST /api/visualizations/figure` | 导出比较图 |
| `POST /api/visualizations/comparison-report` | 生成比较报告或结果包 |

报告请求中 `format` 为 `html`、`pdf` 或 `zip`，`sections` 控制章节，`charts` 为图表选项，`sample_keys` 为单运行样本键。沿用现有 `source` 查询参数读取历史运行。接口只读取已发布结果，不修改评测快照。

## 构建与发布

本机前端使用 Node 22，在 `frontend` 中运行 `npm ci`、`npm run build`。后端使用 `pip install -r requirements.txt`。测试可运行 `python -m pytest -q` 和 `npm run test:visual`。浏览器测试需要安装 Playwright Chromium，或通过 `IVIF_TEST_CHROMIUM` 指定 Chromium 可执行文件。真实节点验收使用现有的 `npm run test:e2e`，需要连接对应工作台及历史运行。

将同一版本的后端和 `frontend/dist` 放到 NAS 的新 `deployment/releases/<版本>` 目录。安装可视化依赖时设置 `IVIF_RELEASE` 为该目录，脚本将依赖安装到 NAS 中以依赖文件摘要命名的独立目录。已有运行环境不会被覆盖。

```bash
export IVIF_REMOTE_ROOT=/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6
export IVIF_RELEASE="$IVIF_REMOTE_ROOT/deployment/releases/<版本>"
bash "$IVIF_RELEASE/backend/scripts/install_visual_runtime.sh"
```

记录原 `deployment/current` 指向，核验新版本、字体和依赖后，按现有发布流程切换链接并逐节点重启服务。使用 `campus_service.sh status`、`logs web` 检查进程，验证实际报告、图表和历史数据。回退时将 `current` 恢复到原版本并重启各节点。数据和状态目录保持原位。运行脚本前需按 [集群运维说明](FLEET-OPERATIONS.md) 确认节点环境变量。

## 设计参考

运行与产物组织参考 [MLflow Tracking](https://mlflow.org/docs/latest/tracking/)。图形配色、标注和可编辑输出参考 [Nature 图形规范](https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/)。分布图参考 [Vega 小提琴图示例](https://vega.github.io/vega/examples/violin-plot/)，静态转换使用 [vl-convert-python](https://pypi.org/project/vl-convert-python/)。

## 验收与部署记录

2026-12-17 的后端回归通过 223 项测试。前端生产构建、节点令牌刷新测试和 4 项可视化浏览器测试通过。npm 安全审计未发现已知漏洞。模拟接口浏览器测试之外，使用真实历史检测、分割和三条 FMB 对比运行验证了报告生成。生成的 PDF 均可解析，三个 ZIP 的 CRC 校验通过。报告生成无需重新运行模型。

10358、10343、10354 已切换至 `visual-workbench-20261217-415a051`，发布代码提交为 `415a051b4fc681130f1b96af26303833a726909c`。发布包 SHA-256 为 `41d7bef7f11611e055444e7d591ea1f9e7ef23f2742cc3bddd89e4782696c4ef`。依赖安装于 NAS 的独立运行目录，原有状态、数据和权重保持原位。上一版本 `visual-workbench-20261217-fa9a5c7` 保留以供回退。

三节点 Web、CPU 和 GPU Worker 均为 RUNNING。通过本机 SSH 隧道验证了三节点登录、健康检查、历史列表和结果概览，未认证请求均返回 401。真实浏览器验证了首页 GPU 列表展开、检测 PR 曲线、任务图像和 HTML 报告预览。检测与分割历史结果的 SVG、HTML、PDF、ZIP 导出以及跨运行比较接口均通过检查。此次发布未重新执行 GPU 模型推理。
