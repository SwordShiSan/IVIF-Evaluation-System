<script setup lang="ts">
import AiAnalysis from '../components/AiAnalysis.vue'
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowDown, ArrowUp, Download, GitCompareArrows, X } from 'lucide-vue-next'
import MetricViolinPlot from '../components/MetricViolinPlot.vue'
import type { ViolinSeries } from '../components/MetricViolinPlot.vue'
import { api, datasetsName, errorText, familyName, fleetRuns, metricName, number, post, rememberDatasetNames, runApi, runPath, send, sourceName, statusName, taskName, weightName, nodeApi } from '../lib'
import type { ComparedRun, Dataset, Metric, Run, RunPage, ScoreDistribution } from '../lib'
import { fleetNodes, nodeLabel } from '../fleet'

const rows = ref<Run[]>([])
const selected = ref<Run[]>([])
const selectedMetric = ref('')
const condition = ref('')
const dataset = ref('')
const datasets = ref<Dataset[]>([])
const nodeId = ref('')
const offset = ref(0)
const more = ref(false)
const metrics = ref<Metric[]>([])
const result = ref<{ runs: ComparedRun[]; higher_better: boolean; training_policy?: 'informational' } | null>(null)
const violinGroups = ref<{ key: string; label: string; series: ViolinSeries[] }[]>([])
const violinLoading = ref(false)
const violinError = ref('')
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const loadError = ref('')
const key = (run: Pick<Run, 'source' | 'id'> & { node_id?: string }) => (run.node_id || 'local') + '/' + run.source + '/' + run.id
const conditions = computed(() => [...new Set(datasets.value.flatMap(item =>
  Object.values(item.scopes).flatMap(scope => Object.keys(scope.conditions || {}))))])
const selectedMetricInfo = computed(() => metrics.value.find(item => item.id === selectedMetric.value))
const selectionKey = computed(() => JSON.stringify([selected.value.map(key), selectedMetric.value, condition.value]))

onMounted(async () => {
  try {
    const [metricResult, catalog] = await Promise.all([
      api<{ metrics: Metric[] }>('/api/metrics'), api<{ datasets: Dataset[] }>('/api/datasets'),
    ])
    metrics.value = metricResult.metrics
    datasets.value = catalog.datasets
    rememberDatasetNames(catalog.datasets)
    selectedMetric.value = metrics.value[0]?.id || ''
  } catch (cause) { error.value = errorText(cause) }
})
watch([dataset, nodeId], () => { offset.value = 0 }, { flush: 'sync' })
watch([dataset, nodeId, offset], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  loading.value = true
  loadError.value = ''
  try {
    const page = await fleetRuns({ dataset_id: dataset.value || undefined }, 12, offset.value, nodeId.value || undefined)
    if (controller.signal.aborted) return
    rows.value = page.runs
    more.value = page.has_more
  } catch (cause) { if (!controller.signal.aborted) loadError.value = errorText(cause) }
  finally { if (!controller.signal.aborted) loading.value = false }
}, { immediate: true })
watch(selectionKey, () => {
  result.value = null
  violinGroups.value = []
  violinLoading.value = false
  violinError.value = ''
  error.value = ''
}, { flush: 'sync' })

function included(run: Run) { return selected.value.some(item => key(item) === key(run)) }
function trainingSummary(run: ComparedRun) {
  const fact = (label: string, value: NonNullable<ComparedRun['training']>['fusion'] | null) => {
    if (!value) return `${label}：—`
    const role = value.role === 'downstream_baseline' ? '下游基准，融合图像输入'
      : value.role === 'fusion' ? '融合算法，红外/可见光输入' : ''
    const taskNames: Record<string, string> = { image_fusion: '图像融合',
      object_detection_on_fused_images: '融合图像目标检测',
      semantic_segmentation_on_fused_images: '融合图像语义分割' }
    const datasets = (value.datasets || []).map(item => `${item.dataset_id}${item.split ? `/${item.split}` : ''}`
      + (item.task ? `（${taskNames[item.task] || item.task}）` : '')).join('、')
    return `${label}：${value.category_label || (value.status === 'untrained' ? '无需训练' : '训练来源未知')}`
      + (role ? `；${role}` : '') + (datasets ? `；训练集：${datasets}` : '')
  }
  return [fact('融合', run.training?.fusion || null),
    ...(run.training?.preprocessor ? [fact('预处理', run.training.preprocessor)] : []),
    ...(run.training?.downstream ? [fact('下游', run.training.downstream)] : [])].join('；')
}
function toggle(run: Run) {
  if (included(run)) selected.value = selected.value.filter(item => key(item) !== key(run))
  else if (selected.value.length < 8) selected.value = [...selected.value, run]
}
async function compare() {
  busy.value = true
  error.value = ''
  const signature = selectionKey.value
  try {
    const snapshots = await Promise.all(selected.value.map(async run => {
      const response = await send(runApi(run, '/snapshot'))
      return response.json() as Promise<Record<string, any>>
    }))
    const perRun = await Promise.all(selected.value.map(run => nodeApi<NonNullable<typeof result.value>>(
      run.node_id, '/api/run-comparisons', post({ metric: selectedMetric.value, condition: condition.value,
        runs: [{ id: run.id, source: run.source }] }))))
    const entries = perRun.map((item, index) => ({ ...item.runs[0], node_id: selected.value[index].node_id,
      node_label: selected.value[index].node_label || nodeLabel(selected.value[index].node_id) }))
    const groups = new Map<string, ComparedRun[]>()
    for (const entry of entries) if (entry.group) groups.set(entry.group, [...(groups.get(entry.group) || []), entry])
    for (const group of groups.values()) {
      if (group.length < 2) { group[0].reason = '没有指标协议相同的对照运行'; continue }
      const higherBetter = perRun[0]?.higher_better ?? true
      group.sort((a, b) => (a.row!.mean! - b.row!.mean!) * (higherBetter ? -1 : 1))
      let previous: number | null = null
      let rank = 0
      group.forEach((entry, index) => {
        const score = entry.row!.mean!
        if (score !== previous) rank = index + 1
        entry.rank = rank
        entry.reason = null
        previous = score
      })
    }
    for (const entry of entries) {
      entry.comparisons = entries.filter(other => other.node_id !== entry.node_id || other.id !== entry.id)
        .filter(other => other.group !== entry.group).map(other => {
          const index = entries.indexOf(entry)
          const otherIndex = entries.indexOf(other)
          const left = snapshots[index], right = snapshots[otherIndex]
          const sameDataset = ['dataset_id', 'dataset_version', 'manifest_sha256', 'scope']
            .every(field => left[field] === right[field])
          const leftKeys = left.samples?.map((sample: { sample_key: string }) => sample.sample_key) || []
          const rightKeys = right.samples?.map((sample: { sample_key: string }) => sample.sample_key) || []
          const sameSamples = JSON.stringify([...leftKeys].sort()) === JSON.stringify([...rightKeys].sort())
          const reason = !sameDataset || !sameSamples ? '数据版本、范围或样本集合不同'
            : (entry.task_protocol?.source !== other.task_protocol?.source
              ? '原生与级联任务协议分别排名' : '指标设备、依赖或任务评分协议不同')
          return { id: other.id, source: other.source, node_id: other.node_id, reason }
        })
    }
    const data = { runs: entries, higher_better: perRun[0]?.higher_better ?? true,
      training_policy: 'informational' as const }
    if (signature === selectionKey.value) {
      result.value = data
      await loadViolinGroups(data, signature)
    }
  } catch (cause) { if (signature === selectionKey.value) error.value = errorText(cause) }
  finally { busy.value = false }
}
async function loadViolinGroups(data: NonNullable<typeof result.value>, signature: string) {
  const groups = new Map<string, ComparedRun[]>()
  for (const row of data.runs) {
    if (!row.row || !row.group || !row.rank) continue
    groups.set(row.group, [...(groups.get(row.group) || []), row])
  }
  violinGroups.value = []
  violinError.value = ''
  if (!groups.size) return
  violinLoading.value = true
  try {
    const charts = await Promise.all([...groups].map(async ([group, entries]) => {
      const series = await Promise.all(entries.map(async row => {
        const distribution = await api<ScoreDistribution>(runApi(row, '/distribution', {
          metric: selectedMetric.value, condition: condition.value,
        }))
        return {
          label: `${row.model_name} · ${row.id.slice(0, 6)}`,
          sampleCount: distribution.finite_count,
          min: distribution.min, q1: distribution.q1, median: distribution.median,
          q3: distribution.q3, max: distribution.max, density: distribution.density,
        }
      }))
      const first = entries[0]
      return {
        key: group,
        label: `${datasetsName[first.dataset_id] || first.dataset_id} · ${first.scope}${condition.value ? ' · ' + condition.value : ''}`,
        series,
      }
    }))
    if (signature === selectionKey.value) violinGroups.value = charts
  } catch (cause) {
    if (signature === selectionKey.value) violinError.value = errorText(cause)
  } finally {
    if (signature === selectionKey.value) violinLoading.value = false
  }
}
function downloadCsv() {
  if (!result.value) return
  const escape = (value: unknown) => '"' + String(value ?? '').replaceAll('"', '""') + '"'
const header = ['运行 ID', '服务器', '来源', '模型', '数据集', '范围', '条件', '指标', '分数', '训练来源与评测关系',
    '成功数', '计划数', '任务路径', '权重来源', '权重 SHA-256', '组内排名', '比较组',
    '不可比原因', '对照说明']
  const rows = result.value.runs.map(row => [
    row.id, row.node_label || nodeLabel(row.node_id), sourceName(row.source), row.model_name,
    datasetsName[row.dataset_id] || row.dataset_id,
    row.scope, row.condition, metricName(selectedMetric.value), row.row?.mean, trainingSummary(row),
    row.row?.success_count, row.row?.planned_count, taskName(row.task_protocol),
    weightName(row.task_protocol), row.task_protocol?.weight_sha256 || '', row.rank,
    row.group, row.reason, row.comparisons.map(item => item.id.slice(0, 8) + ': ' + item.reason).join('；'),
  ].map(escape).join(','))
  const blob = new Blob(['\ufeff' + [header.map(escape).join(','), ...rows].join('\r\n')], { type: 'text/csv;charset=utf-8' })
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href; link.download = 'run-comparison-' + selectedMetric.value + '.csv'; link.click()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}
</script>

<template>
  <AiAnalysis v-if="selected.length >= 2" :runs="selected" />
  <div class="page-heading"><div><h1>结果比较</h1><p>并排查看分数、有效分母与权重来源，按兼容协议组排名。</p></div></div>
  <div class="compare-grid">
    <section class="card">
      <div class="section-heading"><div class="section-icon"><GitCompareArrows :size="18"/></div><div><h2>选择运行</h2><p>可跨服务器选择 2 至 8 条运行。</p></div></div>
      <div class="fields">
        <label>数据集<select v-model="dataset" aria-label="数据集"><option value="">全部数据集</option><option v-for="(name, id) in datasetsName" :key="id" :value="id">{{ name }}</option></select></label>
        <label>服务器<select v-model="nodeId"><option value="">全部服务器</option><option v-for="node in fleetNodes" :key="node.id" :value="node.id">{{ node.label }}{{ node.online ? '' : '（离线）' }}</option></select></label>
      </div>
      <p v-if="loadError" class="notice error" role="alert">{{ loadError }}</p>
      <p v-else-if="loading" role="status" class="muted">正在载入运行…</p>
      <p v-else-if="!rows.length" class="muted">没有匹配的运行。</p>
      <div v-else class="option-list">
        <label v-for="run in rows" :key="key(run)" class="run-option">
          <input type="checkbox" :checked="included(run)" :disabled="!included(run) && selected.length >= 8" @change="toggle(run)">
          <span><strong>{{ run.model_name }}</strong><small>{{ nodeLabel(run.node_id) }} · {{ datasetsName[run.dataset_id] }} {{ run.scope }} · {{ sourceName(run.source) }} · {{ run.id.slice(0, 8) }}</small></span>
          <span class="pill" :data-state="run.status">{{ statusName[run.status] }}</span>
        </label>
      </div>
      <div class="pagination"><button class="button outline" :disabled="offset === 0" @click="offset -= 12">上页</button><button class="button outline" :disabled="!more" @click="offset += 12">下页</button></div>
    </section>
    <section class="card compare-config">
      <h2>比较配置</h2>
      <label>指标<select v-model="selectedMetric" aria-label="指标"><option v-for="metric in metrics" :key="metric.id" :value="metric.id">{{ metricName(metric.id) }} · {{ familyName[metric.family] }}</option></select></label>
      <label>条件<select v-model="condition"><option value="">总体</option><option v-for="value in conditions" :key="value" :value="value">{{ value }}</option></select></label>
      <div class="inline-tags"><button v-for="run in selected" :key="key(run)" class="tag remove-tag" :aria-label="'移除 ' + run.model_name + ' ' + run.id.slice(0, 8)" @click="toggle(run)">{{ run.model_name }} · {{ run.id.slice(0, 6) }} <X :size="13"/></button></div>
      <button class="button solid full" :disabled="selected.length < 2 || busy || !selectedMetric" @click="compare">{{ busy ? '比较中…' : '比较 ' + selected.length + ' 项运行' }}</button>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    </section>
  </div>
  <section v-if="result" class="card table-card spaced">
    <div class="section-heading table-padding"><div>
      <h2>{{ metricName(selectedMetric) }} <small class="muted">{{ condition || '总体' }}</small></h2>
      <p class="muted">比较分组依据测试数据、样本与评分协议；训练来源作为背景说明，不阻止跨数据集或来源未知的对比。</p>
      <p class="direction"><component :is="result.higher_better ? ArrowUp : ArrowDown" :size="15"/> {{ result.higher_better ? '越高越好' : '越低越好' }} <span v-if="selectedMetricInfo">· {{ familyName[selectedMetricInfo.family] }}</span></p>
    </div><button class="button outline push" @click="downloadCsv"><Download :size="16"/> 下载比较 CSV</button></div>
    <div class="table-scroll"><table><thead><tr><th>运行</th><th>分数</th><th>成功 / 计划</th><th>任务与权重</th><th>训练来源 / 评测关系</th><th>组内排名</th><th>比较说明</th></tr></thead>
      <tbody><tr v-for="row in result.runs" :key="key(row)">
        <td><RouterLink class="table-title" :to="runPath(row)">{{ row.model_name }}</RouterLink><small>{{ row.node_label || nodeLabel(row.node_id) }} · {{ datasetsName[row.dataset_id] }} · {{ sourceName(row.source) }} · {{ row.id.slice(0, 8) }}</small></td>
        <td class="numeric strong">{{ number(row.row?.mean) }}</td><td>{{ row.row ? row.row.success_count + ' / ' + row.row.planned_count : '—' }}</td>
        <td>{{ taskName(row.task_protocol) }}<small>{{ weightName(row.task_protocol) }} {{ row.task_protocol?.weight_sha256?.slice(0, 8) }}</small></td>
        <td class="wrap-cell"><small>{{ trainingSummary(row) }}</small></td>
        <td><span v-if="row.rank" class="tag">第 {{ row.rank }} 名</span><span v-else>—</span><small v-if="row.group" class="digest">{{ row.group.slice(0, 8) }}</small></td>
        <td class="wrap-cell"><span v-if="row.reason">{{ row.reason }}</span><small v-for="item in row.comparisons" :key="key(item)">{{ item.id.slice(0, 8) }} · {{ item.reason }}</small></td>
      </tr></tbody>
    </table></div>
  </section>
  <section v-if="result" class="card spaced violin-comparison">
    <div class="section-heading"><div><h2>指标分布对比</h2><p>仅对完全兼容的运行组绘制；每个小提琴对应一种方法的逐样本得分。</p></div></div>
    <p v-if="violinLoading" class="muted" role="status">正在读取兼容运行的逐样本分布…</p>
    <p v-else-if="violinError" class="notice error" role="alert">分布图读取失败：{{ violinError }}</p>
    <template v-else-if="violinGroups.length">
      <div v-for="group in violinGroups" :key="group.key" class="violin-comparison-group">
        <MetricViolinPlot :title="metricName(selectedMetric) + ' · ' + group.label"
          :caption="(result.higher_better ? '分数越高越好' : '分数越低越好') + ' · 箱体表示 Q1–Q3，横线表示中位数。'"
          :series="group.series" :filename="'ivif-' + selectedMetric + '-' + group.key + '-violin.svg'"/>
      </div>
    </template>
    <p v-else class="empty-state">所选运行没有至少两条完整且协议兼容的结果，无法绘制方法间小提琴图。可在单次运行详情查看该指标自身的分布。</p>
  </section>
</template>
