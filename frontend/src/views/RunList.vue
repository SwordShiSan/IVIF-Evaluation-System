<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { ArrowRight, Filter, GitCompareArrows, Plus, RefreshCw } from 'lucide-vue-next'
import { api, datasetsName, date, errorText, fleetRuns, rememberDatasetNames, runPath, statusName, taskName } from '../lib'
import type { RunPage, Status } from '../lib'
import { fleetNodes, nodeLabel } from '../fleet'

const rows = ref<RunPage['runs']>([])
const modelOptions = ref<Record<string, string>>({})
const statusValues: Status[] = ['QUEUED', 'RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED', 'CANCELLED']
const dataset = ref('')
const nodeId = ref('')
const model = ref('')
const status = ref('')
const purpose = ref('')
const offset = ref(0)
const refresh = ref(0)
const more = ref(false)
const loading = ref(true)
const error = ref('')
const limit = 20
onMounted(() => { void api<{ datasets: { dataset_id: string; dataset_name?: string }[] }>('/api/datasets')
  .then(result => rememberDatasetNames(result.datasets)).catch(() => undefined) })
watch([dataset, nodeId, model, status, purpose], () => { offset.value = 0 }, { flush: 'sync' })
watch([dataset, nodeId, model, status, purpose, offset, refresh], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  error.value = ''
  loading.value = true
  try {
    const result = await fleetRuns({ dataset_id: dataset.value || undefined, model_id: model.value || undefined,
      status: status.value || undefined, purpose: purpose.value || undefined }, limit, offset.value, nodeId.value || undefined)
    if (controller.signal.aborted) return
    rows.value = result.runs
    for (const row of result.runs) modelOptions.value[row.model_id] = row.model_name
    more.value = result.has_more
  } catch (cause) { if (!controller.signal.aborted) error.value = errorText(cause) }
  finally { if (!controller.signal.aborted) loading.value = false }
}, { immediate: true })
</script>

<template>
  <div class="page-heading">
    <div><h1>运行记录</h1><p>按数据集、模型和服务器查阅当前与历史评测。</p></div>
    <div class="toolbar"><RouterLink class="button outline" to="/compare"><GitCompareArrows :size="17"/> 比较结果</RouterLink><RouterLink class="button solid" to="/new"><Plus :size="17"/> 新建评测</RouterLink></div>
  </div>
  <section class="card">
    <div class="section-heading"><div class="section-icon"><Filter :size="18"/></div><div><h2>筛选运行</h2></div>
      <button class="button icon-button push" aria-label="刷新运行" @click="refresh++"><RefreshCw :size="17"/></button></div>
    <div class="fields filters">
      <label>数据集<select v-model="dataset"><option value="">全部数据集</option><option v-for="(name, key) in datasetsName" :key="key" :value="key">{{ name }}</option></select></label>
      <label>模型<select v-model="model"><option value="">全部模型</option><option v-for="(name, key) in modelOptions" :key="key" :value="key">{{ name }} · {{ key.slice(0, 7) }}</option></select></label>
      <label>服务器<select v-model="nodeId"><option value="">全部服务器</option><option v-for="item in fleetNodes" :key="item.id" :value="item.id">{{ item.label }}{{ item.online ? '' : '（离线）' }}</option></select></label>
      <label>状态<select v-model="status"><option value="">全部状态</option><option v-for="item in statusValues" :key="item" :value="item">{{ statusName[item] }}</option></select></label>
      <label>用途<select v-model="purpose"><option value="">全部用途</option><option value="evaluation">正式评测</option><option value="acceptance">验收</option><option value="historical">历史运行</option></select></label>
    </div>
  </section>
  <section class="card table-card spaced">
    <div v-if="error" class="empty-state"><p class="notice error" role="alert">{{ error }}</p><button class="button outline" @click="refresh++">重试</button></div>
    <p v-else-if="loading" class="empty-state" role="status">正在载入运行记录…</p>
    <p v-else-if="!rows.length" class="empty-state">当前筛选条件下没有运行。</p>
    <template v-else>
      <div class="table-scroll"><table class="history-table">
        <thead><tr><th>运行与模型</th><th>数据集 / 范围</th><th>任务路径</th><th>服务器</th><th>状态</th><th>提交时间</th><th><span class="sr-only">查看</span></th></tr></thead>
        <tbody>
          <tr v-for="run in rows" :key="run.node_id + run.id">
            <td><RouterLink class="table-title" :to="runPath(run)">{{ run.model_name }}</RouterLink><small class="digest">{{ run.id.slice(0, 12) }}</small></td>
            <td><b>{{ datasetsName[run.dataset_id] || run.dataset_id }}</b> / {{ run.scope }}<small>{{ run.condition || run.planned_count + ' 个样本' }}</small></td>
            <td>{{ taskName(run.task_protocol) }}</td><td>{{ run.node_label || nodeLabel(run.node_id) }}</td>
            <td><span class="pill" :data-state="run.status">{{ statusName[run.status] }}</span></td>
            <td>{{ date(run.created_at) }}<small>{{ run.purpose === 'acceptance' ? '验收' : run.purpose === 'evaluation' ? '正式评测' : '历史运行' }}</small></td>
            <td><RouterLink :to="runPath(run)" class="button icon-button" :aria-label="'查看运行 ' + run.id"><ArrowRight :size="16"/></RouterLink></td>
          </tr>
        </tbody>
      </table></div>
      <div class="pagination table-padding"><span>显示第 {{ offset + 1 }}–{{ offset + rows.length }} 项</span>
        <button class="button outline" :disabled="offset === 0" @click="offset -= limit">上页</button>
        <button class="button outline" :disabled="!more" @click="offset += limit">下页</button>
      </div>
    </template>
  </section>
</template>
