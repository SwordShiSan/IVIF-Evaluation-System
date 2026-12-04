# 简化工作台导航并前置结果导出

## Why

当前工作台顶栏重复提供“查看运行”，侧栏已有同一入口；侧栏还固定显示“本地评测环境”，在校园服务器部署时不准确。运行详情的 ZIP 主操作位于页面底部，完整结果入口难以发现。

## What Changes

- 删除重复的顶栏导航和不准确的本地环境标签。
- 将完整结果 ZIP 操作放在运行详情标题旁，显示已选证据样本数量并保留 6 张上限。
- 减少所有分区标题中的装饰性蓝色图标底块，统一为克制、清晰的层级样式。
- 保留现有导航路由、证据选择和报告/CSV 下载能力。

## Impact

- Affected spec: `evaluation-workbench`
- Affected code: `frontend/src/App.vue`, `frontend/src/views/RunDetail.vue`, `frontend/src/style.css`
