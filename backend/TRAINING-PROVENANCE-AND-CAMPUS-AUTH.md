# 训练来源与校园网认证收尾

原始核验日期：2026-12-14；最终复验：2026-12-15

> 本文前半部分保留了 2026-12-14 训练声明补录前的历史查询；其中“六个模型包均未知”和“浏览器检查未完成”已由文末 2026-12-15 复验结果覆盖。当前训练声明以算法/数据集收尾记录和生产 API 为准。

## 训练来源如何解释

训练集来源是算法的描述信息，不是评测准入条件。系统只按测试数据版本、范围、样本集合、指标实现和任务评分协议决定运行是否能分组比较；来源未知或来自不同训练集，不会阻止评测或同一测试协议下的比较。

运行和比较报告区分以下关系：

| 标记 | 含义 |
|---|---|
| 同数据集同划分，可能重叠 | 声明训练划分与评测范围相同，报告提示潜在数据重叠；仍保留数值，供用户判断 |
| 同数据集不同划分 | 训练和评测使用同一数据集的不同划分 |
| 同一数据集，划分待确认 | 数据集相同但未声明训练 split，提示信息不完整 |
| 跨数据集泛化 | 声明的训练数据集与评测数据集不同 |
| 相关数据集泛化 | 训练数据集的来源关系指向当前评测数据集 |
| 无需训练 | 无参数的确定性基线 Pixel average |
| 训练来源未知 | 没有可核实的结构化来源声明；不根据模型名称或权重文件名猜测 |

### 2026-12-14 来源补录前的历史状态（已被下文更新覆盖）

2026-12-14 的历史查询曾对三台节点请求 `/api/model-packages`，当时六个包的训练声明为空。以下只保留当时的审计记录，不能作为当前标签使用：

| 当时查询的模型包 | 当时来源分类 | 当时依据 |
|---|---|---|
| AdaFusion | 未知 | 生产登记没有训练数据集/split 声明 |
| MTFusion | 未知 | 生产登记没有训练数据集/split 声明 |
| Pixel average | 无需训练 | 固定的无参数像素平均方法，没有权重文件 |
| M3FD YOLO | 未知 | 生产登记没有训练数据集/split 声明 |
| FMB SegFormer | 未知 | 生产登记没有训练数据集/split 声明 |
| MSRS SegFormer | 未知 | 生产登记没有训练数据集/split 声明 |

当时的结论是五个带检查点的包显示“训练来源未知”，Pixel average 显示“无需训练”。该结论已由 2026-12-15 的用户确认信息和线上配置替代。

## 认证弹窗检查与处理

用户报告在 Edge 输入演示账号密码后反复出现认证小窗。用相同演示凭据通过 SSH 隧道依次请求三台服务：`/api/health/ready` 均为 `200 ready`，主页面 `/new` 为 `200`，每个节点的 `/api/devices` 在带有短时 Bearer token 和工作台 Origin 时也均为 `200`。因此当前认证文件和跨节点密钥、节点 audience、来源限制在接口检查中匹配。

原服务在失效或错误的 Bearer token 路径上会退回带 `WWW-Authenticate: Basic` 的 `401`。浏览器可能将普通跨节点 `fetch` 错误显示为原生登录框；用户再输入正确 Basic 凭据后，下一次仍携带旧 Bearer token，因而会重复挑战。现在代码对失效 Bearer token 返回 `403` JSON，不带 Basic challenge；未认证 API 返回 JSON `401` 但不发起浏览器登录框，Basic challenge 只保留给网页和静态资源的首次访问。

本机检查时 SSH 隧道曾停止，导致本地评测页的数据目录请求超时。通过三条 SSH 管理连接复核后，三节点健康、浏览器令牌请求和主页面均成功。浏览器 UI 自动控制在本次复验中返回 `Debugger unattached`，因此没有把 API 检查冒充成 Edge 目视通过。用户本机如需重建隧道，执行 `backend/scripts/start-campus-tunnels.ps1 Start` 并用 `Status` 确认三个端口 Running。

## 实现和验收记录

- 比较服务忽略旧客户端传来的 `strict_training` 参数，保持兼容但只按测试协议分组；结果行同时返回融合模型和级联下游的训练来源分类。
- 比较页和 CSV 展示训练/测试关系。算法导入可不填写训练数据；未知来源仍正常运行，并在结果中标注。
- AI 指标分析 prompt 更新为允许来源未知或不同数据集的测试协议兼容对比，要求如实解释来源和潜在重叠。
- 针对未知来源/跨数据集/同划分重叠/Pixel average，以及失效令牌不触发浏览器 challenge 添加回归测试。
- 本地后端完整回归：190 项通过；前端 TypeScript 检查和 `npm run build` 通过。
- 代码 `2bcb50b` 已部署到 NAS 发布目录 `deployment/releases/workbench-training-auth-2bcb50b-2026-12-14-r1`，`deployment/current` 已切换到该版本，`current-data` 保持原数据发布。10358、10343、10354 的 Web/worker 重启后均为 RUNNING，认证健康接口和页面均返回 200。
- 部署后从 10358 取得的节点令牌在三台机器均能访问 `/api/devices`（200），三个 CORS 预检均为 204。失效 Bearer 请求返回 403 且没有 `WWW-Authenticate`；未认证 API 为 JSON 401 且无 challenge；只有网页 `/new` 的未认证响应带 Basic challenge（401），输入演示账号密码后该页为 200。
- 生产模型 API 在三台节点均返回相同分类：AdaFusion、MTFusion、M3FD YOLO、FMB SegFormer、MSRS SegFormer 为 `unknown`；Pixel average 为 `untrained`。来源未知不影响运行和同测试协议比较。
- Edge 页面自动化无法附着（`Debugger unattached`），所以真实浏览器刷新后的目视检查仍未完成；真实浏览器 UI 是唯一剩余的本轮认证验收项。

## 2026-12-15 同源节点 token 修复与浏览器复验

真实 Chrome 检查首次发现：网页登录和 `/api/fleet/config` 均成功，但同源 GET `/api/devices` 没有携带 `Origin` 请求头，后端却要求 Bearer token 必须匹配该头，因此主节点返回 `403 node_token_invalid`，页面无法加载模型、数据集和 GPU。此前 Playwright 只模拟了带 `Origin` 的 token 刷新路径，未覆盖浏览器的同源 GET 行为。

修复后，当请求具有 `Origin` 时仍按其校验；同源请求没有该头时，使用请求自身的 `host_url` 作为 token 来源，仍校验签名、节点 audience、到期时间和允许来源。发布版本为 NAS `deployment/releases/workbench-token-same-origin-20261215-r1`；仅重启三节点 Web，保留上一发布，未重启 10354 的活跃 CPU worker。

使用 `backend/scripts/start-campus-tunnels.ps1` 建立 18080/18081/18082 三条隧道，并在 headless Chrome 中以演示账号实际打开 `/new`：首页 HTTP 200，三个 `/api/devices` 均 HTTP 200，三节点目录摘要相同；生产页面加载 11 个数据集与 20 个模型包，无 401/403。三节点设备 API 返回可推荐 GPU 数分别为 5、2、6（不可用及忙碌状态仍按遥测显示）。浏览器没有再次出现登录挑战或 `Node access token expired or invalid`。Edge 人工目视与三名新用户易用性观察仍未做。

## 本轮修正：checkpoint 来源与过期节点令牌

用户明确 AdaFusion 训练于 DDL-12，MTFusion 联合训练于 M3FD、FMB、RGBT-CC；M3FD YOLO、FMB SegFormer、MSRS SegFormer 是分别在相应数据集融合图像上训练的默认下游基准。用户没有提供训练划分，因此当前 SHA-256 声明不填写 `split`，系统按“同一数据集，划分待确认”显示，不推断 train/val。下游基准角色和 `fused_image` 输入域随声明保存。实现见 `backend/deployment/training-declarations.json` 与[全阶段完成情况](PROJECT-STAGE-REVIEW.md)。

生产登记包的训练映射使用固定 checkpoint SHA-256；本地声明文件 SHA-256 为 `df3c87e7ea5abf35f7ad6ce14b5ba1c9df0845ecebbbe934948238df5fe97df7`，与 NAS 当前发布 `deployment/current/backend/deployment/training-declarations.json` 一致。该文件按 AdaFusion、MTFusion 和三个下游基准的权重摘要绑定用户确认的来源；MTFusion 记录 M3FD/FMB/RGBT-CC，下游权重记录对应数据集、`downstream_baseline` 角色和 `fused_image` 输入域。未提供的训练划分留空。EMMA/ReCoNet 的泛化定位和其他已登记模型的未知来源也只作描述，不限制评测。旧运行快照仍保存运行时实际使用的历史声明，不追溯改写；新的模型 API、预检、运行快照、比较、运行详情和离线 HTML 会包含最新声明。分数及融合/任务预测不需重新计算。

节点认证返回 `403` 时，现在附带稳定的 `node_token_invalid` code。浏览器端只对这个 code 刷新工作台节点配置，并在请求体可重放时使用新 token 重试一次；其他 403、错误来源和不可重放请求不会刷新重试。失效 Bearer 仍不带 `WWW-Authenticate`，因此不会触发 Basic 登录弹窗。Playwright 回归已模拟旧 token → 刷新配置 → 新 token 请求成功；生产发布和三节点现场 API 核验结果由本节后续补记。

运行详情启动时还会等待初次节点目录读取，避免页面首屏在节点映射尚未加载时误报“未知评测节点”。设备状态面板对初始化期间缺少 telemetry 的节点安全显示等待状态。

## 2026-12-14 最终生产验收（004b975）

- GitHub `main` 当前包含提交 `004b975`。部署包 SHA-256 为 `5bbaebbc10933ecbddc33c90e7954cd39f8888d5e14300a1c01b2651747677e4`；NAS `deployment/current` 指向 `workbench-token-training-004b975-2026-12-14-r1`。旧版保留，数据和状态目录未更动。
- 发布前共享队列的运行项和排队项均为空。发布后三台服务器的 Web、CPU worker 和健康 GPU worker 均为 `RUNNING`，认证 readiness 均为 HTTP 200/ready。
- 生产 `/api/model-packages` 返回 AdaFusion 训练数据集 `ddl-12`；MTFusion 为 `m3fd`、`fmb`、`rgbt-cc`；YOLO/SegFormer 三个默认下游包的训练数据集分别为 `m3fd`、`fmb`、`msrs`，并返回角色 `downstream_baseline`、输入域 `fused_image`。Pixel average 为 `untrained`。没有用户确认的 train/val 划分一律不推测。
- 分别向 10358、10343、10354 的 `/api/devices` 发送无效测试 Bearer，均返回 `403`、`node_token_invalid`，且没有 `WWW-Authenticate` header。该行为不会重新触发浏览器 Basic 登录框；前端 Playwright 回归已覆盖过期 token → 重新取配置 → 新 token 成功重试。
- 本机 18080、18081、18082 三个 SSH 转发端口均返回认证 readiness `200/ready`；主节点 `/new` 带演示凭据为 HTTP 200。登录凭据仍为 `lailihao` / `lailihao`。Headless 浏览器本机 smoke 因未安装 Playwright 浏览器二进制没有启动；本轮因此只声明 API、真实隧道端口和 UI 回归通过，不声明本次人工 Edge 目视验收。
- 本轮回归：后端 `unittest` **194 项通过**，前端 `npm run build` 通过，Playwright 页面选择及结果包回归 **2 项通过**。没有提交新的评测运行。
