# 阶段七校园网工作台

Web 和 worker 在远端 Python 3.10 CUDA 环境运行。Waitress 提供同源的 Vue 页面和 Flask API。Supervisor 管理两个进程。工作台通过 SSH 转发供本人访问，使用浏览器认证账号 `ivif`。

## 启动与访问

在开发机使用 Node 22 在 `frontend` 执行 `npm ci`、`npm run build`。将同一提交的后端和 `frontend/dist` 一起发布到项目内的 `deployment/releases/<commit>`，将 `deployment/current` 设为该版本。项目 venv 需安装 `waitress==3.0.2`、`supervisor==4.3.0`。

沿用阶段六项目的 `.stage6_env.sh`。首次部署使用 `evaluation.backup` 备份阶段六状态库，并恢复到本机盘的 `IVIF_CAMPUS_RUNTIME/state`。从发布版 `backend` 运行 `python -m evaluation.deployed_catalog <阶段六状态根目录> <项目>/deployment/samples.json`，核对并生成已部署样本清单。使用随机 32 字节的密码（编码为 64 个十六进制字符），将密码文本的 SHA-256 摘要置于 `deployment/auth.sha256`，权限设为 0600。密码原文由部署者保管。

服务器登录后执行以下命令。服务器重启后可用同样命令恢复进程。

```bash
export IVIF_REMOTE_ROOT='<已部署项目的绝对路径>'
export IVIF_CAMPUS_RUNTIME='<本机磁盘上的项目专用目录>'
bash "$IVIF_REMOTE_ROOT/deployment/current/backend/scripts/campus_service.sh" start
```

脚本还支持 `status`、`stop`、`restart-worker`、`logs web` 和 `logs worker`。项目与运行根目录由账户独占，权限均为 0700。Web 监听服务器的 `127.0.0.1:18080`。在本机建立 SSH 隧道后，浏览器打开 `http://127.0.0.1:18080`。

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18080:127.0.0.1:18080 <SSH别名>
```

有旧的代理转发冲突时，用 `-F none` 并显式提供主机、SSH 端口和身份文件。关闭 SSH 客户端会断开浏览器访问，可以重新连接。

## 数据与备份

该部署开放与阶段六冻结运行对应的 12 个样本。M3FD、FMB、MSRS、LLVIP 各 2 个，DDL-12 的 `llsn` 和 `rhrn` 各 2 个。LLVIP 提供融合和 IQA。网页、预检和提交复用同一份清单，运行继续记录原始数据与 SAM 摘要。

备份前等待队列清空并停止服务，从发布版 `backend` 运行 `python -m evaluation.backup backup <本机状态根目录> <NAS备份文件.zip>`。将备份恢复到空目录并核对 SQLite 和文件摘要后可重新启动。更新发布版前保留上一版本与备份，回退时恢复 `deployment/current` 的原链接并启动服务。

## 2026-12-03 验收记录

- 已部署运行代码 `fbefd1d` 及该版本对应的 Vue 源码构建产物。SQLite 在服务器本机 ext4 磁盘上运行，实查 journal mode 为 WAL。
- 本机 Edge 经 SSH 访问。匿名请求返回 401，认证后首页、健康接口、13 个历史运行的 CSV 和 M3FD 检测证据可读取。验证五个数据集共 12 个已部署样本，API 拒绝缺失样本及 LLVIP 检测请求。
- 网页提交 FMB 运行 `3c571b96bc264a1499482b3e6d0f518a`。`cuda:8` 上产生两张可读取的 PNG 和 36 条成功的融合/IQA 记录，CSV 可下载。
- 关闭 SSH 隧道后 Web 进程保持原 PID。重连并重启 worker 后，EN 运行 `0eac2f9213374aee833a794dc010a918` 成功。验收备份含 124 个文件，SHA-256 为 `abbc8137af676b7a6dea428a1decedabf92f70bf08422df6a935b2a668e68384`。空目录恢复通过完整性验证，状态计数为 15 成功、1 部分成功，与在线库一致。重启后从本机复查健康接口及 GPU 结果。
- 已部署版本通过 66 项后端回归，另有 3 项样本清单回归通过。本机 Node 22 安装锁定依赖并构建通过。
