<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowRight, Plus, RefreshCw, Server } from 'lucide-vue-next'
import { fleetNodes, pollFleet } from '../fleet'
import type { FleetNode } from '../fleet'
import { datasetsName, date, errorText, fleetRuns, runPath, statusName } from '../lib'
import type { Run } from '../lib'

const recent = ref<Run[]>([])
const busy = ref(false)
const error = ref('')
const expanded = ref<Record<string, boolean>>({})
async function load() {
  busy.value = true
  error.value = ''
  try {
    await pollFleet()
    recent.value = (await fleetRuns({}, 6, 0)).runs
  } catch (cause) { error.value = errorText(cause) }
  finally { busy.value = false }
}
onMounted(load)
const usage = (used: number | null, total: number | null) => total && used != null ? Math.min(100, used / total * 100) : 0
function devices(node: FleetNode) {
  return [...(node.devices?.gpu_telemetry?.devices || [])].sort((a, b) =>
    Number(b.recommendable) - Number(a.recommendable) || (b.memory_free_mb ?? -1) - (a.memory_free_mb ?? -1))
}
function visibleDevices(node: FleetNode) {
  const list = devices(node)
  return expanded.value[node.id] ? list : list.slice(0, 3)
}
</script>

<template>
  <div class="page-heading">
    <div><span class="eyebrow">WORKBENCH</span><h1>工作台概览</h1><p>查看评测运行和执行节点，开始新的实验。</p></div>
    <RouterLink class="button solid" to="/new"><Plus :size="17"/> 新建评测</RouterLink>
  </div>
  <section class="visual-section">
    <div class="visual-section-title"><div><h2>执行节点</h2><p>设备状态由各节点实时上报。</p></div>
      <button class="button outline" :disabled="busy" @click="load"><RefreshCw :size="16"/> 刷新</button></div>
    <div class="node-cards">
      <article v-for="node in fleetNodes" :key="node.id" class="node-card">
        <div class="node-card-heading"><Server :size="19"/><strong>{{ node.label }}</strong>
          <span class="pill" :data-state="node.online ? 'SUCCEEDED' : 'FAILED'">{{ node.online ? '在线' : '离线' }}</span></div>
        <p v-if="devices(node).length" class="muted small gpu-summary">
          {{ devices(node).filter(item => item.recommendable).length }} / {{ devices(node).length }} 张可推荐
        </p>
        <div v-for="gpu in visibleDevices(node)" :key="gpu.device" class="gpu-row">
          <div><strong>{{ gpu.name }}</strong><small>{{ gpu.device }} · {{ gpu.running_runs }} 运行 · {{ gpu.queued_runs }} 排队</small></div>
          <div class="memory-track" role="progressbar" :aria-valuenow="Math.round(usage(gpu.memory_used_mb, gpu.memory_total_mb))"
            aria-valuemin="0" aria-valuemax="100" :aria-label="gpu.name + ' 显存使用率'">
            <span :style="{ width: usage(gpu.memory_used_mb, gpu.memory_total_mb) + '%' }"></span></div>
          <small>{{ gpu.memory_free_mb == null ? '显存状态未知' : gpu.memory_free_mb.toLocaleString() + ' MiB 空闲' }}</small>
        </div>
        <button v-if="devices(node).length > 3" class="button text-button gpu-expand"
          :aria-expanded="!!expanded[node.id]" @click="expanded[node.id] = !expanded[node.id]">
          {{ expanded[node.id] ? '收起 GPU 列表' : '查看全部 ' + devices(node).length + ' 张 GPU' }}
        </button>
        <p v-if="!node.devices?.gpu_telemetry?.devices.length" class="muted small">{{ node.error || '暂无 GPU 状态' }}</p>
      </article>
    </div>
  </section>
  <section class="visual-section">
    <div class="visual-section-title"><div><h2>最近运行</h2><p>最近提交的评测任务。</p></div>
      <RouterLink class="button text-button" to="/runs">全部记录 <ArrowRight :size="16"/></RouterLink></div>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-else-if="busy" class="empty-state">正在载入运行记录…</p>
    <p v-else-if="!recent.length" class="empty-state">暂无运行记录。</p>
    <div v-else class="table-scroll"><table><thead><tr><th>模型</th><th>数据集</th><th>节点</th><th>状态</th><th>提交时间</th></tr></thead>
      <tbody><tr v-for="run in recent" :key="run.node_id + run.id">
        <th><RouterLink class="table-title" :to="runPath(run)">{{ run.model_name }}</RouterLink></th>
        <td>{{ datasetsName[run.dataset_id] || run.dataset_id }} · {{ run.scope }}</td><td>{{ run.node_label }}</td>
        <td><span class="pill" :data-state="run.status">{{ statusName[run.status] }}</span></td><td>{{ date(run.created_at) }}</td>
      </tr></tbody></table></div>
  </section>
</template>
