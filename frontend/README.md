# 评测工作台

Vue 工作台支持模型登记、运行预检、评测提交、历史浏览、样本证据、同协议排名和离线报告。

## 构建与运行

从 `frontend` 构建浏览器资源。本机验收使用 Node.js 22.18 和 npm 10.9。

```powershell
npm ci
npm run build
```

在 `backend` 设置数据、模型和缓存路径，参考 [后端运行说明](../backend/README.md)。用一个新目录接收工作台提交的任务，并登记当前目录可用的下游默认权重。

```powershell
$env:IVIF_DATA_ROOT = [IO.Path]::GetFullPath('../../数据集')
$env:IVIF_CATALOG_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段1')
$env:IVIF_MODEL_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段4/model-packages')
$env:IVIF_IQA_CACHE = [IO.Path]::GetFullPath('../../运行产物/阶段2/iqa-cache/torch')
$env:IVIF_AUX_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段3/sam-directory-rerun/auxiliary')
$env:IVIF_STATE_ROOT = [IO.Path]::GetFullPath('../../运行产物/阶段5/state')
$env:IVIF_HISTORY_SOURCES = [IO.Path]::GetFullPath('../../运行产物/阶段5/history.json')
python -m evaluation.model_stage_downstream --references '../../参考资料'
python -m flask --app evaluation.api:create_app run --host 127.0.0.1 --port 5015
```

如果尚未创建历史配置，可先省略 `IVIF_HISTORY_SOURCES`，或按下一节创建后再启动。在采用相同环境配置的另一终端从 `backend` 启动 `python -m evaluation.worker`。本机访问 [评测工作台](http://127.0.0.1:5015)。前端开发时可运行 `npm run dev`，用 `IVIF_API_URL` 指定 Flask 地址，默认代理到 `127.0.0.1:5000`。

## 统一历史

历史文件将名称映射到含 `runs.sqlite3` 和 `runs/` 的状态目录。相对路径以历史配置文件所在目录解析。需要保留原数据根，以便按运行快照查找源图和标注。

```json
{
  "phase-2": "../阶段2/state",
  "phase-3": "../阶段3/sam-directory-rerun/state",
  "phase-4": "../阶段4/state"
}
```

历史目录按只读方式查询。新模型和任务写入主目录。可分享的详情地址为 `/runs/<source>/<run_id>`。已存在的状态和 CSV API 默认指向主目录，通过 `?source=<name>` 读取历史。

## 查看、对比与导出

在汇总表打开指标可筛选支撑样本。样本查看器将红外、可见光与融合图同步缩放和平移，可查看真值、预测框、匹配计数或分割叠加。选中样本后下载 HTML，可离线查看所选图像。每个报告最多内嵌 6 个样本。

在结果比较页选择 2 至 8 条运行，按指标与条件计算组内排名。分数、覆盖率和协议不一致的原因由后端返回。当前版本的历史适配覆盖前三个后端阶段，原生排名支持有固定参考后处理的 MTFusion 上下文。

## 浏览器验收

验收脚本使用第二至第四阶段真实验收目录和主目录中的默认下游权重。将页面绑定到本机并启动 worker 后，从 `frontend` 运行下列命令。可通过 `IVIF_EVIDENCE_DIR` 保存截图与离线报告。

```powershell
$env:IVIF_E2E_URL = 'http://127.0.0.1:5015'
$env:IVIF_TEST_CHROMIUM = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
npm run test:e2e
```
