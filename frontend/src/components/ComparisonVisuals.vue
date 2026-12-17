<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, datasetsName, errorText, metricName, number, post, runApi, send } from '../lib'
import type { Evidence, Run, SampleScore, ScoreDistribution } from '../lib'
import { fleetPrimaryNode, nodeUrl } from '../fleet'
import { saveResponse } from '../visuals'
import type { ChartOptions, VisualChart, VisualEntry, VisualEvidence, VisualRow } from '../visuals'
import VisualChartPanel from './VisualChart.vue'
import ReportComposer from './ReportComposer.vue'

const props = defineProps<{ runs: Run[]; metric: string; condition: string; analysisId?: string; oursKey: string }>()
const emit = defineEmits<{ 'update:oursKey': [key: string] }>()
const entries = ref<VisualEntry[]>([])
const group = ref('')
const view = ref<'matrix' | 'bars' | 'violin'>('matrix')
const chart = ref<VisualChart | null>(null)
const loading = ref(false)
const error = ref('')
const chartError = ref('')
const evidence = ref<VisualEvidence[]>([])
const evidenceOpen = ref(false)
const evidenceRun = ref(0)
const evidencePage = ref(0)
const samples = ref<SampleScore[]>([])
const sampleTotal = ref(0)
const evidenceBusy = ref(false)
const evidenceError = ref('')
const key = (run: Run) => (run.node_id || 'local') + '/' + run.source + '/' + run.id
const analysisKey = (run: Run) => (run.node_id || fleetPrimaryNode.id) + ':' + run.source + ':' + run.id
const shortLabel = (run: Run) => run.model_name.slice(0, 24) + ' · ' + (run.node_label || run.node_id).slice(0, 14)
  + ' · ' + run.source.slice(0, 8) + '/' + run.id.slice(0, 8)
const label = (run: Run) => props.runs.some(other => key(other) !== key(run) && shortLabel(other) === shortLabel(run))
  ? run.model_name.slice(0, 10) + ' · ' + run.node_id.slice(0, 40) + ' · ' + run.source.slice(0, 8) + '/' + run.id
  : shortLabel(run)
const ours = computed({
  get: () => { const run = props.runs.find(item => analysisKey(item) === props.oursKey); return run ? label(run) : '' },
  set: (value: string) => { const run = props.runs.find(item => label(item) === value); emit('update:oursKey', run ? analysisKey(run) : '') },
})
const groups = computed(() => {
  const result = new Map<string, string[]>()
  for (const entry of entries.value) {
    const row = entry.rows.find(item => item.metric === props.metric)
    if (row?.group && row.mean != null) result.set(row.group, [...(result.get(row.group) || []), entry.label])
  }
  return [...result].filter(([, labels]) => labels.length >= 2).map(([id, labels]) => ({ id, labels }))
})
const activeGroup = computed(() => groups.value.find(item => item.id === group.value))
const metricRows = computed(() => entries.value.map(entry => ({
  label: entry.label, row: entry.rows.find(row => row.metric === props.metric),
})))
const baseline = computed(() => metricRows.value.find(item => item.label === ours.value)?.row)
const canViolin = computed(() => !!activeGroup.value && metricRows.value.some(item =>
  item.row?.group === group.value && ['fusion', 'iqa'].includes(item.row.family)))
const chartOptions = computed<{ label: string; options: ChartOptions }[]>(() => [
  { label: '指标对比矩阵', options: { kind: 'matrix' } },
  ...(activeGroup.value ? [{ label: metricName(props.metric) + ' 柱状图',
    options: { kind: 'bars' as const, metric: props.metric, group: group.value } }] : []),
  ...(canViolin.value ? [{ label: metricName(props.metric) + ' 小提琴图',
    options: { kind: 'violin' as const, metric: props.metric, group: group.value } }] : []),
])
const chartOptionsCurrent = computed<ChartOptions>(() => ({ kind: view.value, metric: props.metric, group: group.value }))
const payload = computed(() => ({ entries: entries.value, condition: props.condition, charts: chartOptions.value.map(x => x.options),
  ours: ours.value, evidence: evidence.value,
  nodeId: props.analysisId ? props.runs[0]?.node_id : undefined }))
let pendingDistribution: { key: string; promise: Promise<void> } | undefined
async function prepareDistributions() {
  if (!canViolin.value) return
  const signature = JSON.stringify([props.runs.map(key), props.metric, props.condition, group.value])
  if (pendingDistribution?.key === signature) return pendingDistribution.promise
  const targets = entries.value
  const labels = activeGroup.value?.labels || []
  const promise = Promise.all(targets.map(async (entry, index) => {
    if (!labels.includes(entry.label) || entry.distribution) return
    const dist = await api<ScoreDistribution>(runApi(props.runs[index], '/distribution', {
      metric: props.metric, condition: props.condition,
    }))
    if (signature === JSON.stringify([props.runs.map(key), props.metric, props.condition, group.value])) {
      entry.distribution = { min: dist.min, q1: dist.q1, median: dist.median, q3: dist.q3, max: dist.max,
        n: dist.finite_count, density: dist.density }
    }
  })).then(() => undefined)
  pendingDistribution = { key: signature, promise }
  try { await promise } finally { if (pendingDistribution?.promise === promise) pendingDistribution = undefined }
}

watch(() => JSON.stringify([props.runs.map(key), props.condition]), async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  entries.value = []
  evidence.value = []
  loading.value = true
  error.value = ''
  try {
    const data = await Promise.all(props.runs.map(async run => {
      const result = await api<{ rows: VisualRow[] }>(runApi(run, '/visualization', {
        kind: 'overview', condition: props.condition,
      }), { signal: controller.signal })
      return { label: label(run), info: { id: run.id, source: run.source, node: run.node_label || run.node_id,
        dataset: datasetsName[run.dataset_id] || run.dataset_id, scope: run.scope, device: run.device }, rows: result.rows }
    }))
    if (!controller.signal.aborted) entries.value = data
  } catch (cause) { if (!controller.signal.aborted) error.value = errorText(cause) }
  finally { if (!controller.signal.aborted) loading.value = false }
}, { immediate: true })

watch(groups, value => { if (!value.some(item => item.id === group.value)) group.value = value[0]?.id || '' })
watch([group, () => props.metric], () => {
  if (view.value !== 'matrix') view.value = 'bars'
  for (const entry of entries.value) delete entry.distribution
})
watch([entries, group, () => props.metric, () => props.condition, view], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  chart.value = null
  chartError.value = ''
  if (entries.value.length < 2 || (view.value !== 'matrix' && !group.value)) return
  try {
    if (view.value === 'violin') {
      if (!canViolin.value) return
      await prepareDistributions()
      if (controller.signal.aborted) return
    }
    const result = await api<VisualChart>(nodeUrl(fleetPrimaryNode.id, '/api/visualizations/comparison'),
      { ...post({ ...chartOptionsCurrent.value, entries: entries.value }), signal: controller.signal })
    if (!controller.signal.aborted) chart.value = result
  } catch (cause) { if (!controller.signal.aborted) chartError.value = errorText(cause) }
}, { immediate: true })

async function exportFigure(format: 'svg' | 'png') {
  await saveResponse(nodeUrl(fleetPrimaryNode.id, '/api/visualizations/figure'), 'comparison-' + view.value + '.' + format,
    post({ ...chartOptionsCurrent.value, entries: entries.value, format }))
}
function delta(row?: VisualRow) {
  if (!row || !baseline.value || !row.group || row.group !== baseline.value.group
      || row.mean == null || baseline.value.mean == null) return '—'
  const value = baseline.value.mean - row.mean
  return (value > 0 ? '+' : '') + number(value)
}

watch([evidenceOpen, evidenceRun, evidencePage, entries], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  if (!evidenceOpen.value || !props.runs[evidenceRun.value] || !entries.value[evidenceRun.value]) return
  evidenceError.value = ''
  const row = entries.value[evidenceRun.value].rows.find(item => ['fusion', 'iqa'].includes(item.family))
  if (!row) { samples.value = []; return }
  try {
    const result = await api<{ samples: SampleScore[]; total: number }>(runApi(props.runs[evidenceRun.value], '/samples', {
      metric: row.metric, condition: props.condition, offset: evidencePage.value * 20, limit: 20,
    }), { signal: controller.signal })
    if (!controller.signal.aborted) { samples.value = result.samples; sampleTotal.value = result.total }
  } catch (cause) { if (!controller.signal.aborted) evidenceError.value = errorText(cause) }
})
async function pngBase64(blob: Blob) {
  const bitmap = await createImageBitmap(blob)
  try {
    const scale = Math.min(1, 640 / bitmap.width, 420 / bitmap.height)
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    const context = canvas.getContext('2d')
    if (!context) throw new Error('无法处理图像')
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    return canvas.toDataURL('image/png').split(',')[1]
  } finally { bitmap.close() }
}
async function addEvidence(sample?: SampleScore) {
  if (!sample || evidence.value.length >= 6) return
  const run = props.runs[evidenceRun.value]
  const title = label(run) + ' · ' + sample.sample_id + (sample.condition ? ' · ' + sample.condition : '')
  if (evidence.value.some(item => item.title === title)) return
  evidenceBusy.value = true
  evidenceError.value = ''
  try {
    const detail = await api<Evidence>(runApi(run, '/evidence', { sample_key: sample.sample_key }))
    const kinds = [{ kind: 'visible', title: '可见光' }, { kind: 'fused_image', title: '融合图' },
      ...(detail.task ? [{ kind: 'overlay', title: '任务叠加图' }] : [])]
    const images = []
    for (const item of kinds) {
      if (item.kind !== 'overlay' && detail.assets[item.kind]?.status !== 'ok') continue
      const response = await send(runApi(run, '/assets/' + item.kind, { sample_key: sample.sample_key, family: detail.task || undefined }))
      images.push({ title: item.title, base64: await pngBase64(await response.blob()) })
    }
    evidence.value = [...evidence.value, { title, images }]
  } catch (cause) { evidenceError.value = errorText(cause) }
  finally { evidenceBusy.value = false }
}
</script>

<template>
  <section class="visual-section">
    <div class="visual-section-title"><div><span class="eyebrow">COMPARISON</span><h2>学术对比视图</h2></div>
      <ReportComposer v-if="entries.length >= 2" :comparison="payload" :charts="chartOptions" :analysis-id="analysisId"
        :prepare="prepareDistributions"/>
    </div>
    <p v-if="loading" class="empty-state" role="status">正在读取各节点的评分协议…</p>
    <p v-else-if="error" class="notice error" role="alert">{{ error }}</p>
    <template v-else-if="entries.length >= 2">
      <div class="visual-controls">
        <label>图形<select v-model="view"><option value="matrix">指标矩阵</option>
          <option value="bars" :disabled="!activeGroup">柱状图</option>
          <option value="violin" :disabled="!canViolin">小提琴图</option></select></label>
        <label v-if="view !== 'matrix' && groups.length > 1">兼容组<select v-model="group">
          <option v-for="item in groups" :key="item.id" :value="item.id">{{ item.labels.join('、') }}</option></select></label>
        <label>Ours 基准<select v-model="ours"><option value="">未指定</option>
          <option v-for="entry in entries" :key="entry.label" :value="entry.label">{{ entry.label }}</option></select></label>
      </div>
      <p v-if="chartError" class="notice error" role="alert">{{ chartError }}</p>
      <VisualChartPanel v-else-if="chart" :chart="chart" :export-figure="exportFigure"/>
      <p v-else class="empty-state" role="status">正在准备图表…</p>
      <div v-if="ours" class="table-scroll spaced"><table><thead><tr><th>运行</th><th>{{ metricName(metric) }}</th><th>Ours − 当前</th></tr></thead>
        <tbody><tr v-for="item in metricRows" :key="item.label"><th>{{ item.label }}</th><td>{{ number(item.row?.mean) }}</td><td>{{ delta(item.row) }}</td></tr></tbody></table></div>
      <p v-if="!groups.length" class="notice">当前指标没有至少两条评分协议兼容的运行。矩阵保留原始分数。</p>
      <details class="evidence-picker" @toggle="evidenceOpen = ($event.target as HTMLDetailsElement).open">
        <summary>选择报告图像证据 · {{ evidence.length }} / 6</summary>
        <div class="visual-controls spaced">
          <label>运行<select v-model.number="evidenceRun" @change="evidencePage = 0">
            <option v-for="(run, index) in runs" :key="key(run)" :value="index">{{ label(run) }}</option></select></label>
          <label>样本<select :disabled="evidenceBusy || evidence.length >= 6" @change="addEvidence(samples.find(s => s.sample_key === ($event.target as HTMLSelectElement).value)!) ; ($event.target as HTMLSelectElement).value = ''">
            <option value="">选择样本并添加</option><option v-for="sample in samples" :key="sample.sample_key" :value="sample.sample_key">{{ sample.sample_id }} {{ sample.condition }}</option></select></label>
          <button class="button outline" :disabled="!evidencePage" @click="evidencePage--">上页</button>
          <button class="button outline" :disabled="(evidencePage + 1) * 20 >= sampleTotal" @click="evidencePage++">下页</button>
        </div>
        <p v-if="evidenceError" class="notice error">{{ evidenceError }}</p>
        <p v-if="evidenceBusy" class="muted">正在读取图像证据…</p>
        <div class="inline-tags"><button v-for="(item, index) in evidence" :key="item.title" class="tag" @click="evidence.splice(index, 1)">{{ item.title }} ×</button></div>
      </details>
    </template>
  </section>
</template>
