<script setup lang="ts">
import AiAnalysis from '../components/AiAnalysis.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Activity, ArrowLeft, ChevronRight, Download, FileJson, FileText, Images, Layers3 } from 'lucide-vue-next'
import ImageEvidence from '../components/ImageEvidence.vue'
import MetricViolinPlot from '../components/MetricViolinPlot.vue'
import { api, datasetsName, date, downloadResource, errorText, familyName, metricName, number, post, runApi, send, statusName, taskName, weightName } from '../lib'
import type { Evidence, Family, MetricRow, PrecisionRecallCurve, Run, SampleScore, ScoreDistribution, Summary,
  TaskSamples, TrainingFact } from '../lib'
import { fleetPrimaryNode, nodeLabel, nodeUrl, pollFleet } from '../fleet'

const route = useRoute()
const reference = computed(() => ({ node_id: String(route.params.node || fleetPrimaryNode.id),
  source: String(route.params.source), id: String(route.params.id) }))
const info = ref<Run | null>(null)
const summary = ref<Summary | null>(null)
const error = ref('')
const loadRevision = ref(0)
const activeFamily = ref<Family>('fusion')
const condition = ref('')
const metric = ref('')
const sampleStatus = ref('')
const sampleOffset = ref(0)
const sampleCount = ref(0)
const samples = ref<SampleScore[]>([])
const loadingSamples = ref(false)
const sampleError = ref('')
const sampleKey = ref('')
const evidence = ref<Evidence | null>(null)
const evidenceLoading = ref(false)
const evidenceError = ref('')
const reportKeys = ref<Record<string, string>>({})
const reportBusy = ref(false)
const packageBusy = ref(false)
const cancelBusy = ref(false)
const reportError = ref('')
const distributionMetric = ref('')
const distribution = ref<ScoreDistribution | null>(null)
const distributionLoading = ref(false)
const distributionError = ref('')
const taskFamily = ref<'detection' | 'segmentation' | ''>('')
const taskOffset = ref(0)
const taskSamples = ref<TaskSamples['samples']>([])
const taskSampleCount = ref(0)
const taskSamplesLoading = ref(false)
const taskSamplesError = ref('')
const shouldScrollEvidence = ref(false)
const prClassId = ref(0)
const prCurve = ref<PrecisionRecallCurve | null>(null)
const prCurveError = ref('')
const gpuTelemetry = ref<{ scope: string; captured_at: string; devices: { device: string; memory_used_mb: number | null; memory_total_mb: number | null; utilization_percent: number | null }[]; issue: string | null } | null>(null)
const sampleSection = ref<HTMLElement | null>(null)
const evidenceSection = ref<HTMLElement | null>(null)
const running = computed(() => info.value?.status === 'QUEUED' || info.value?.status === 'RUNNING')
const families = computed(() => [...new Set(summary.value?.rows.map(row => row.family) || [])])
const taskFamilies = computed(() => (['detection', 'segmentation'] as const).filter(family => !!summary.value?.tasks[family]))
const conditions = computed(() => [...new Set(summary.value?.rows.map(row => row.condition).filter(Boolean) || [])])
const activeRows = computed(() => summary.value?.rows.filter(row => row.family === activeFamily.value
  && row.condition === condition.value) || [])
const taskResult = computed(() => summary.value?.tasks[activeFamily.value])
const taskPages = computed(() => Math.max(1, Math.ceil(taskSampleCount.value / 12)))
const taskPage = computed(() => Math.floor(taskOffset.value / 12) + 1)
const taskSelectedIsCurrentPage = computed(() => taskSamples.value.some(item => item.sample_key === sampleKey.value))
const distributionSeries = computed(() => distribution.value ? [{
  label: info.value?.model_name || '当前运行', sampleCount: distribution.value.finite_count,
  min: distribution.value.min, q1: distribution.value.q1, median: distribution.value.median,
  q3: distribution.value.q3, max: distribution.value.max, density: distribution.value.density,
}] : [])
const confusionMaximum = computed(() => Math.max(0, ...(taskResult.value?.confusion_matrix?.flat() || [])))
const histogramMaximum = computed(() => Math.max(1, ...(distribution.value?.bins.map(item => item.count) || [])))
const prPolyline = computed(() => (prCurve.value?.points || [])
  .map(point => (point.recall * 100).toFixed(2) + ',' + (100 - point.precision * 100).toFixed(2)).join(' '))
const reportCount = computed(() => Object.keys(reportKeys.value).length)
const packageButtonText = computed(() => packageBusy.value ? '正在打包…'
  : reportCount.value ? `完整结果 ZIP · ${reportCount.value} 张证据` : '完整结果 ZIP')
const gpuProvenance = (device: string, uuid?: string | null) => device === 'cpu' ? 'CPU' : uuid || 'GPU UUID 未记录'
function trainingDescription(value?: TrainingFact | null) {
  if (!value) return '—'
  const role = value.role === 'downstream_baseline' ? '下游基准权重 · 融合图像输入'
    : value.role === 'fusion' ? '融合算法 · 红外/可见光源图输入' : ''
  const taskNames: Record<string, string> = { image_fusion: '图像融合',
    object_detection_on_fused_images: '融合图像目标检测',
    semantic_segmentation_on_fused_images: '融合图像语义分割' }
  const datasets = value.datasets.map(item => `${item.dataset_id}${item.split ? `/${item.split}` : ''}`
    + (item.task ? `（${taskNames[item.task] || item.task}）` : '')).join('、')
  return [value.category_label, role, datasets ? `训练数据：${datasets}` : ''].filter(Boolean).join('；')
}
const completedCount = computed(() => {
  const counts = info.value?.result?.metric_status_counts || {}
  return (counts.ok || 0) + (counts.positive_infinity || 0) + (counts.negative_infinity || 0)
})
const csvNames: Record<string, string> = {
  'summary.csv': '汇总 CSV', 'samples.csv': '逐样本 CSV', 'classes.csv': '逐类 CSV',
  'detection-matches.csv': '检测匹配 CSV', 'pr-curves.csv': '检测 PR 曲线 CSV',
  'confusion-matrix.csv': '混淆矩阵 CSV',
}
const classColumns = computed(() => activeFamily.value === 'detection'
  ? [['class_id', 'ID'], ['class_name', '类别'], ['target_count', '真值'], ['prediction_count', '预测'],
    ['ap50', 'AP@0.50'], ['ap50_95', 'AP@0.50:0.95'], ['tp', 'TP'], ['fp', 'FP'], ['fn', 'FN']]
  : [['class_id', 'ID'], ['class_name', '类别'], ['target_count', '真值像素'], ['prediction_count', '预测像素'],
    ['intersection', '交集'], ['union', '并集'], ['iou', 'IoU'], ['in_mean', '参与均值']])
const cell = (value: string | number | boolean | null | undefined) => typeof value === 'number' ? number(value) : typeof value === 'boolean' ? (value ? '是' : '否') : value ?? '—'
const confusionCellStyle = (value: number) => ({
  backgroundColor: `rgba(41, 97, 126, ${confusionMaximum.value ? 0.04 + 0.30 * value / confusionMaximum.value : 0.04})`,
})

watch([reference, loadRevision], async ([run], __, cleanup) => {
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  let telemetryTimer: ReturnType<typeof setInterval> | undefined
  cleanup(() => { controller.abort(); clearTimeout(timer); clearInterval(telemetryTimer) })
  info.value = null
  summary.value = null
  reportKeys.value = {}
  distribution.value = null
  distributionMetric.value = ''
  prCurve.value = null
  gpuTelemetry.value = null
  metric.value = ''
  sampleKey.value = ''
  taskFamily.value = ''
  taskOffset.value = 0
  taskSamples.value = []
  taskSampleCount.value = 0
  shouldScrollEvidence.value = false
  condition.value = ''
  reportError.value = ''
  error.value = ''
  await pollFleet()
  if (controller.signal.aborted) return
  async function update() {
    try {
      const status = await api<Run>(runApi(run), { signal: controller.signal })
      info.value = status
      if (status.status === 'QUEUED' || status.status === 'RUNNING') {
        if (!telemetryTimer && status.device !== 'cpu') {
          const refreshTelemetry = async () => {
            try { gpuTelemetry.value = (await api<{ gpu_telemetry: typeof gpuTelemetry.value }>(
              nodeUrl(run.node_id, '/api/devices'))).gpu_telemetry }
            catch { gpuTelemetry.value = null }
          }
          void refreshTelemetry()
          telemetryTimer = setInterval(refreshTelemetry, 15000)
        }
        timer = setTimeout(update, 1800)
      } else if (status.result?.csv?.includes('summary.csv')) {
        summary.value = await api<Summary>(runApi(run, '/summary'), { signal: controller.signal })
        activeFamily.value = families.value[0] || 'fusion'
        taskFamily.value = taskFamilies.value[0] || ''
      }
    } catch (cause) { if (!controller.signal.aborted) error.value = errorText(cause) }
  }
  await update()
}, { immediate: true })

watch([distributionMetric, condition, summary], async ([metricId, selectedCondition], __, cleanup) => {
  distribution.value = null
  distributionError.value = ''
  if (!summary.value || !metricId) { distributionLoading.value = false; return }
  const controller = new AbortController()
  cleanup(() => controller.abort())
  distributionLoading.value = true
  try {
    distribution.value = await api<ScoreDistribution>(runApi(reference.value, '/distribution', {
      metric: metricId, condition: selectedCondition,
    }), { signal: controller.signal })
  } catch (cause) { if (!controller.signal.aborted) distributionError.value = errorText(cause) }
  finally { if (!controller.signal.aborted) distributionLoading.value = false }
})

watch([reference, taskFamily, taskOffset, summary], async ([run, selectedFamily, offset, currentSummary], __, cleanup) => {
  taskSamples.value = []
  taskSamplesError.value = ''
  if (!currentSummary || !selectedFamily) { taskSamplesLoading.value = false; return }
  const controller = new AbortController()
  cleanup(() => controller.abort())
  taskSamplesLoading.value = true
  try {
    const page = await api<TaskSamples>(runApi(run, '/task-samples', {
      family: selectedFamily, offset, limit: 12,
    }), { signal: controller.signal })
    taskSamples.value = page.samples
    taskSampleCount.value = page.total
    if (!page.samples.some(item => item.sample_key === sampleKey.value)) {
      const first = page.samples.find(item => item.status === 'ok') || page.samples[0]
      shouldScrollEvidence.value = false
      sampleKey.value = first?.sample_key || ''
    }
  } catch (cause) { if (!controller.signal.aborted) taskSamplesError.value = errorText(cause) }
  finally { if (!controller.signal.aborted) taskSamplesLoading.value = false }
})
watch(taskFamily, () => { taskOffset.value = 0 }, { flush: 'sync' })

watch([activeFamily, prClassId, summary], async (_, __, cleanup) => {
  prCurve.value = null
  prCurveError.value = ''
  if (!summary.value || activeFamily.value !== 'detection' || !taskResult.value) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  try {
    prCurve.value = await api<PrecisionRecallCurve>(runApi(reference.value, '/pr-curve', {
      class_id: prClassId.value, iou_threshold: 0.5,
    }), { signal: controller.signal })
  } catch (cause) { if (!controller.signal.aborted) prCurveError.value = errorText(cause) }
})

watch([metric, condition, sampleStatus], () => {
  sampleOffset.value = 0
  sampleKey.value = ''
}, { flush: 'sync' })
watch([metric, condition, sampleStatus, sampleOffset, summary], async (_, __, cleanup) => {
  samples.value = []
  sampleError.value = ''
  if (!summary.value || !metric.value) { loadingSamples.value = false; return }
  const controller = new AbortController()
  cleanup(() => controller.abort())
  loadingSamples.value = true
  try {
    const result = await api<{ samples: SampleScore[]; total: number }>(runApi(reference.value, '/samples', {
      metric: metric.value, condition: condition.value || undefined, status: sampleStatus.value || undefined,
      offset: sampleOffset.value, limit: 20,
    }), { signal: controller.signal })
    samples.value = result.samples
    sampleCount.value = result.total
  } catch (cause) { if (!controller.signal.aborted) sampleError.value = errorText(cause) }
  finally { if (!controller.signal.aborted) loadingSamples.value = false }
})
watch([sampleKey, reference, taskFamily], async ([key, run, selectedFamily], __, cleanup) => {
  evidence.value = null
  evidenceError.value = ''
  if (!key) { evidenceLoading.value = false; return }
  const controller = new AbortController()
  cleanup(() => controller.abort())
  evidenceLoading.value = true
  try {
    evidence.value = await api<Evidence>(runApi(run, '/evidence', {
      sample_key: key, family: selectedFamily || undefined,
    }), { signal: controller.signal })
    await nextTick()
    if (shouldScrollEvidence.value) evidenceSection.value?.scrollIntoView({ block: 'start' })
    shouldScrollEvidence.value = false
  } catch (cause) { if (!controller.signal.aborted) evidenceError.value = errorText(cause) }
  finally { if (!controller.signal.aborted) evidenceLoading.value = false }
})

async function drill(row: MetricRow) {
  metric.value = row.metric
  sampleStatus.value = ''
  await nextTick()
  sampleSection.value?.focus({ preventScroll: true })
  sampleSection.value?.scrollIntoView({ block: 'start' })
}
function inspectDistribution(row: MetricRow) {
  distributionMetric.value = row.metric
}
function inspectScore(sample: { sample_key: string }, selectedMetric: string) {
  sampleKey.value = ''
  sampleStatus.value = ''
  metric.value = selectedMetric
  shouldScrollEvidence.value = true
  void nextTick(() => { sampleKey.value = sample.sample_key })
}
function selectEvidence(key: string) {
  shouldScrollEvidence.value = true
  sampleKey.value = key
}
function selectTaskSample(key: string) {
  shouldScrollEvidence.value = false
  sampleKey.value = key
}
function onTaskSampleChange(event: Event) {
  selectTaskSample((event.target as HTMLSelectElement).value)
}
function toggleReport(key: string, label: string) {
  if (reportKeys.value[key]) delete reportKeys.value[key]
  else if (reportCount.value < 6) reportKeys.value[key] = label
}
async function downloadReport() {
  const run = reference.value
  reportBusy.value = true
  reportError.value = ''
  try {
    const response = await send(runApi(run, '/report'), post({ sample_keys: Object.keys(reportKeys.value) }))
    const href = URL.createObjectURL(await response.blob())
    const link = document.createElement('a')
    link.href = href; link.download = run.id + '.html'
    link.click()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (cause) { reportError.value = errorText(cause) }
  finally { reportBusy.value = false }
}
async function downloadPackage() {
  const run = reference.value
  packageBusy.value = true
  reportError.value = ''
  try {
    const response = await send(runApi(run, '/package'), post({ sample_keys: Object.keys(reportKeys.value) }))
    const href = URL.createObjectURL(await response.blob())
    const link = document.createElement('a')
    link.href = href; link.download = run.id + '-results.zip'
    link.click()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (cause) {
    reportError.value = errorText(cause)
    await nextTick()
    document.querySelector('#report-export')?.scrollIntoView({ block: 'center' })
  }
  finally { packageBusy.value = false }
}
async function downloadFile(path: string, filename: string) {
  try { await downloadResource(runApi(reference.value, path), filename) }
  catch (cause) { reportError.value = errorText(cause) }
}
async function cancelQueued() {
  if (!info.value || info.value.status !== 'QUEUED' || cancelBusy.value) return
  cancelBusy.value = true
  error.value = ''
  try {
    await api(nodeUrl(reference.value.node_id, `/api/runs/${encodeURIComponent(reference.value.id)}/cancel`), post({}))
    loadRevision.value++
  } catch (cause) { error.value = errorText(cause) }
  finally { cancelBusy.value = false }
}
</script>

<template>
  <RouterLink class="back-link" to="/runs"><ArrowLeft :size="16"/> 运行记录</RouterLink>
  <div class="page-heading">
    <div><h1>{{ info?.model_name || '运行详情' }}</h1>
      <p v-if="info">{{ datasetsName[info.dataset_id] }} / {{ info.scope }}<span v-if="info.condition"> / {{ info.condition }}</span> · {{ info.node_label || nodeLabel(reference.node_id) }} · {{ info.id }}</p></div>
    <div v-if="info" class="heading-actions">
      <span class="pill hero-pill" :data-state="info.status" role="status">{{ statusName[info.status] }}</span>
      <button v-if="info.status === 'QUEUED'" class="button outline" :disabled="cancelBusy" @click="cancelQueued">
        {{ cancelBusy ? '正在取消…' : '取消排队' }}
      </button>
      <button class="button solid" :disabled="!summary || running || packageBusy" @click="downloadPackage">
        <Download :size="16"/> {{ packageButtonText }}
      </button>
    </div>
  </div>
  <div v-if="error" class="notice error toolbar" role="alert"><span class="grow">{{ error }}</span><button class="button outline" @click="loadRevision++">重试</button></div>
  <p v-else-if="!info" class="empty-state">正在读取运行…</p>
  <template v-if="info">
    <div class="stats-strip">
      <div class="stat"><span>执行尝试</span><strong>{{ info.attempt_count || '—' }}</strong><small v-if="info.lease_expires_at">租约至 {{ date(info.lease_expires_at) }}</small></div>
      <div class="stat"><span>计划样本</span><strong>{{ info.planned_count }}</strong></div>
      <div class="stat"><span>成功评测项</span><strong>{{ info.result ? completedCount : '—' }}</strong></div>
      <div class="stat"><span>服务器 / 推理设备</span><strong>{{ info.node_label || nodeLabel(reference.node_id) }}</strong><small>{{ info.device }} · {{ gpuProvenance(info.device, info.execution_node?.gpu_uuid) }}</small></div>
      <div class="stat"><span>任务路径</span><strong>{{ taskName(info.task_protocol) }}</strong><small v-if="info.task_protocol">{{ weightName(info.task_protocol) }}</small></div>
    </div>
    <p v-if="info.last_error" class="notice error" role="status">最近一次执行恢复信息：{{ info.last_error }}</p>
    <div v-if="running" class="card working" role="status"><Activity :size="22"/><div>
      <h2>{{ statusName[info.status] }}<span v-if="info.progress?.label"> · {{ info.progress.label }}</span></h2>
      <p>{{ info.node_label || nodeLabel(reference.node_id) }} · 工作台会自动刷新。提交于 {{ date(info.created_at) }}。<span v-if="info.worker_id"> 执行进程 {{ info.worker_id }}。</span></p>
      <div v-if="info.progress" class="phase-progress">
        <progress :value="info.progress.phase_index" :max="info.progress.phase_count"></progress>
        <small>阶段 {{ info.progress.phase_index }} / {{ info.progress.phase_count }} · 更新于 {{ date(info.progress.updated_at) }}</small>
      </div>
      <p v-if="gpuTelemetry" class="muted small">服务器共享 GPU 状态（{{ date(gpuTelemetry.captured_at) }}）：
        {{ gpuTelemetry.devices.find(item => item.device === info?.device)?.memory_used_mb ?? '—' }} /
        {{ gpuTelemetry.devices.find(item => item.device === info?.device)?.memory_total_mb ?? '—' }} MiB，
        利用率 {{ gpuTelemetry.devices.find(item => item.device === info?.device)?.utilization_percent ?? '—' }}%
      </p>
    </div></div>
    <p v-else-if="!summary && info.result?.error" class="notice error" role="alert">{{ info.result.error }}</p>
  </template>

  <template v-if="summary">
    <AiAnalysis :runs="[reference]" />
    <section v-if="taskFamily" ref="evidenceSection" class="card evidence-card task-gallery spaced anchor">
      <div class="section-heading"><div class="section-icon"><Images :size="18"/></div><div>
        <h2>{{ taskFamily === 'detection' ? '目标检测可视化' : '语义分割可视化' }}<span v-if="evidence"> · {{ evidence.sample_id }}</span></h2>
        <p>直接浏览本次推理的任务结果；可下载原尺寸叠加图、预测 JSON 或类别 ID 掩码。</p>
      </div></div>
      <div class="task-gallery-controls">
        <label class="task-sample-select">评测样本<select :value="sampleKey" aria-label="任务可视化样本"
          @change="onTaskSampleChange">
          <option v-if="sampleKey && !taskSelectedIsCurrentPage" :value="sampleKey">当前样本 · {{ evidence?.sample_id || sampleKey }}</option>
          <option v-for="item in taskSamples" :key="item.sample_key" :value="item.sample_key">
            {{ item.sample_id }}{{ item.condition ? ' · ' + item.condition : '' }} · {{ statusName[item.status] || item.status }}
          </option>
        </select></label>
        <label v-if="taskFamilies.length > 1" class="task-family-select">任务<select v-model="taskFamily" aria-label="可视化任务类型">
          <option v-for="family in taskFamilies" :key="family" :value="family">{{ familyName[family] }}</option>
        </select></label>
        <div class="pagination task-gallery-pagination"><span>{{ taskSampleCount.toLocaleString('zh-CN') }} 张 · 第 {{ taskPage }} / {{ taskPages }} 页</span>
          <button class="button outline" :disabled="taskOffset === 0 || taskSamplesLoading" @click="taskOffset = Math.max(0, taskOffset - 12)">上一页</button>
          <button class="button outline" :disabled="taskOffset + 12 >= taskSampleCount || taskSamplesLoading" @click="taskOffset += 12">下一页</button>
        </div>
      </div>
      <p v-if="taskSamplesError" class="notice error" role="alert">{{ taskSamplesError }}</p>
      <p v-else-if="evidenceError" class="notice error" role="alert">{{ evidenceError }}</p>
      <p v-else-if="evidenceLoading || (taskSamplesLoading && !evidence)" class="empty-state">正在读取任务样本…</p>
      <ImageEvidence v-else-if="evidence" :run="reference" :evidence="evidence"/>
    </section>

    <section class="card table-card">
      <div class="section-heading table-padding"><div class="section-icon"><Activity :size="18"/></div>
        <div><h2>指标汇总</h2><p>打开一项指标查看支撑样本。</p></div>
        <label v-if="conditions.length" class="push compact-label">退化条件<select v-model="condition" aria-label="退化条件"><option value="">总体</option><option v-for="value in conditions" :key="value" :value="value">{{ value }}</option></select></label>
      </div>
      <div class="tabs table-padding" role="group" aria-label="指标分组">
        <button v-for="family in families" :key="family" :aria-pressed="activeFamily === family" @click="activeFamily = family; metric = ''">{{ familyName[family] }}</button>
      </div>
      <div class="table-scroll"><table><thead><tr><th>指标</th><th>分数</th><th>成功 / 计划</th><th v-if="taskResult">计分分母</th><th>失败</th><th>未定义</th><th>无穷</th><th>设备</th><th><span class="sr-only">定位样本</span></th></tr></thead>
        <tbody><tr v-for="row in activeRows" :key="row.metric">
          <th scope="row">{{ metricName(row.metric) }}</th><td class="numeric strong">{{ number(row.mean) }}</td>
          <td>{{ row.success_count }} / {{ row.planned_count }}</td>
          <td v-if="row.family === 'detection'">{{ row.target_count ?? '—' }} 个真值框</td>
          <td v-if="row.family === 'segmentation'">{{ row.valid_pixels?.toLocaleString('zh-CN') ?? '—' }} 像素 · {{ row.scored_class_count ?? '—' }} 类</td>
          <td>{{ row.failed_count }}</td><td>{{ row.undefined_count }}</td><td>{{ row.infinite_count }}</td><td>{{ row.device }}</td>
          <td class="toolbar"><button class="button text-button" :aria-label="'查看 ' + metricName(row.metric) + ' 样本'" @click="drill(row)">样本 <ChevronRight :size="15"/></button>
            <button class="button text-button" :aria-label="'查看 ' + metricName(row.metric) + ' 分布'" @click="inspectDistribution(row)">分布</button></td>
        </tr></tbody>
      </table></div>
      <p v-if="!activeRows.length" class="empty-state">当前条件下没有此组指标。</p>
    </section>

    <section v-if="distributionMetric" class="card distribution-card spaced">
      <div class="section-heading"><div><h2>{{ metricName(distributionMetric) }} 分数分布</h2>
        <p>{{ condition || '总体' }} · {{ distribution?.higher_better ? '越高越好' : '越低越好' }} · {{ distribution?.finite_count || 0 }} 个有限分数</p></div>
        <button class="button text-button push" @click="distributionMetric = ''">收起</button></div>
      <p v-if="distributionError" class="notice error" role="alert">{{ distributionError }}</p>
      <p v-else-if="distributionLoading" class="muted">正在计算分布…</p>
      <template v-else-if="distribution">
        <dl class="distribution-stats"><div><dt>最小</dt><dd>{{ number(distribution.min) }}</dd></div>
          <div><dt>Q1</dt><dd>{{ number(distribution.q1) }}</dd></div><div><dt>中位数</dt><dd>{{ number(distribution.median) }}</dd></div>
          <div><dt>Q3</dt><dd>{{ number(distribution.q3) }}</dd></div><div><dt>最大</dt><dd>{{ number(distribution.max) }}</dd></div>
          <div><dt>失败 / 未定义 / 无穷</dt><dd>{{ distribution.status_counts.failed || 0 }} / {{ distribution.status_counts.undefined || 0 }} / {{ (distribution.status_counts.positive_infinity || 0) + (distribution.status_counts.negative_infinity || 0) }}</dd></div>
        </dl>
        <MetricViolinPlot :title="metricName(distributionMetric) + ' 样本分数分布'"
          :caption="'每个小提琴展示单条运行的有限逐样本分数 · ' + (distribution.higher_better ? '越高越好' : '越低越好')"
          :series="distributionSeries" :filename="'ivif-' + distributionMetric + '-violin.svg'" compact/>
        <div v-if="distribution.bins.length" class="histogram" role="img" :aria-label="metricName(distributionMetric) + ' 分数直方图'">
          <div v-for="(bin, index) in distribution.bins" :key="index" class="histogram-bin" :title="number(bin.start) + '–' + number(bin.end) + ' · ' + bin.count + ' 张'">
            <span :style="{ height: Math.max(4, bin.count / histogramMaximum * 100) + '%' }"></span>
            <small>{{ bin.count }}</small>
          </div>
        </div>
        <div class="distribution-extremes">
          <div><h3>较优样本</h3><button v-for="item in distribution.best_samples" :key="item.sample_key" class="button text-button" @click="inspectScore(item, distributionMetric)">{{ item.sample_id }} · {{ number(item.score) }}</button></div>
          <div><h3>较差样本</h3><button v-for="item in distribution.worst_samples" :key="item.sample_key" class="button text-button" @click="inspectScore(item, distributionMetric)">{{ item.sample_id }} · {{ number(item.score) }}</button></div>
        </div>
      </template>
    </section>

    <section v-if="metric" ref="sampleSection" tabindex="-1" class="card table-card spaced anchor">
      <div class="section-heading table-padding"><div class="section-icon"><Images :size="18"/></div><div><h2>{{ metricName(metric) }} 支撑样本</h2><p>{{ condition || '总体' }} · {{ sampleCount }} 个样本</p></div>
        <label class="push compact-label">样本状态<select v-model="sampleStatus"><option value="">全部</option><option v-for="value in ['ok', 'failed', 'undefined', 'positive_infinity', 'negative_infinity']" :key="value" :value="value">{{ statusName[value] }}</option></select></label>
      </div>
      <p v-if="sampleError" class="notice error table-padding" role="alert">{{ sampleError }}</p>
      <p v-else-if="loadingSamples" class="empty-state">正在读取样本…</p>
      <p v-else-if="!samples.length" class="empty-state">没有匹配的样本。</p>
      <template v-else>
        <div class="table-scroll"><table><thead><tr><th>样本编号</th><th>条件</th><th>分数</th><th>状态</th><th>原因</th><th>HTML 证据</th></tr></thead>
          <tbody><tr v-for="sample in samples" :key="sample.sample_key" :class="{ 'is-selected': sample.sample_key === sampleKey }">
            <td><button class="button text-button" @click="selectEvidence(sample.sample_key)">{{ sample.sample_id }} <ChevronRight :size="15"/></button></td>
            <td>{{ sample.condition || '—' }}</td><td class="numeric">{{ number(sample.score) }}</td><td>{{ statusName[sample.status] || sample.status }}</td>
            <td class="wrap-cell">{{ sample.reason || '—' }}</td>
            <td><input type="checkbox" :aria-label="'在 HTML 中包含样本 ' + sample.sample_id + ' ' + sample.condition" :checked="!!reportKeys[sample.sample_key]"
              :disabled="reportCount >= 6 && !reportKeys[sample.sample_key]" @change="toggleReport(sample.sample_key, sample.sample_id + (sample.condition ? ' · ' + sample.condition : ''))"></td>
          </tr></tbody></table></div>
        <div class="pagination table-padding"><span>已选 {{ reportCount }} / 6</span><button class="button outline" :disabled="!sampleOffset" @click="sampleOffset -= 20">上页</button>
          <button class="button outline" :disabled="sampleOffset + 20 >= sampleCount" @click="sampleOffset += 20">下页</button></div>
      </template>
    </section>

    <section v-if="sampleKey && !taskFamily" ref="evidenceSection" class="card evidence-card spaced anchor">
      <div class="section-heading"><div class="section-icon"><Images :size="18"/></div><div><h2>样本证据<span v-if="evidence"> · {{ evidence.sample_id }}</span></h2><p v-if="evidence?.condition">{{ evidence.condition }}</p></div></div>
      <p v-if="evidenceError" class="notice error" role="alert">{{ evidenceError }}</p>
      <p v-else-if="evidenceLoading" class="muted">正在核对并读取资产…</p>
      <ImageEvidence v-else-if="evidence" :run="reference" :evidence="evidence"/>
    </section>

    <section v-if="taskResult" class="card table-card spaced">
      <div class="section-heading table-padding"><div class="section-icon"><Layers3 :size="18"/></div><div>
        <h2>逐类结果</h2><p v-if="activeFamily === 'segmentation' && summary.task_protocol?.exclude_from_mean.length">
          排除类别 {{ summary.task_protocol.exclude_from_mean.map(index => summary!.task_protocol!.classes[index]).join('、') }}，保留在混淆矩阵。
        </p></div></div>
      <div class="table-scroll"><table><thead><tr><th v-for="[key, title] in classColumns" :key="key">{{ title }}</th></tr></thead>
        <tbody><tr v-for="row in taskResult.class_rows" :key="String(row.class_id)">
          <td v-for="[key] in classColumns" :key="key" class="numeric">{{ cell(row[key]) }}</td>
        </tr></tbody>
      </table></div>
      <details v-if="taskResult.confusion_matrix" class="table-padding"><summary>混淆矩阵（行是真值，列是预测）</summary>
        <p class="muted small">颜色越深表示像素数越多；悬停类别编号可查看类别名称。</p>
        <div class="table-scroll confusion"><table><thead><tr><th>ID</th><th v-for="(_, index) in taskResult.confusion_matrix" :key="index" :title="summary.task_protocol?.classes[index]">{{ index }}</th></tr></thead>
          <tbody><tr v-for="(row, index) in taskResult.confusion_matrix" :key="index"><th scope="row" :title="summary.task_protocol?.classes[index]">{{ index }}</th><td v-for="(value, j) in row" :key="j" :class="{ diagonal: index === j }" :style="confusionCellStyle(value)" :title="`${summary.task_protocol?.classes[index] || index} → ${summary.task_protocol?.classes[j] || j}: ${value}`">{{ value }}</td></tr></tbody>
        </table></div>
      </details>
      <div v-if="activeFamily === 'segmentation'" class="table-padding muted small">
        忽略真值类别 ID：{{ summary.task_protocol?.ignore_ids.join('、') || '无' }}。
        {{ summary.task_protocol?.exclude_from_mean.length ? '均值排除：' + summary.task_protocol.exclude_from_mean.map(index => summary!.task_protocol!.classes[index]).join('、') + '；这些类别仍保留在矩阵和逐类结果中。' : '所有有效类别均参与均值。' }}
      </div>
      <div v-if="activeFamily === 'detection'" class="pr-curve-panel table-padding">
        <div class="section-heading"><div><h3>精确率–召回率曲线</h3><p>全数据集按置信度排序 · IoU 0.50</p></div>
          <label class="compact-label">类别<select v-model.number="prClassId" aria-label="PR 曲线类别">
            <option v-for="(name, index) in summary.task_protocol?.classes || []" :key="index" :value="index">{{ name }}</option>
          </select></label></div>
        <p v-if="prCurveError" class="muted small">{{ prCurveError }}</p>
        <svg v-else-if="prCurve" class="pr-chart" viewBox="0 0 100 100" role="img" :aria-label="prCurve.class_name + ' PR 曲线，IoU 0.50'">
          <path d="M10 10V90H90 M10 50H90 M50 10V90" class="pr-grid"/>
          <polyline v-if="prPolyline" :points="prPolyline" class="pr-line"/>
          <text x="10" y="98">召回率 0</text><text x="78" y="98">1.0</text>
          <text x="0" y="12">精确率 1.0</text><text x="2" y="88">0</text>
        </svg>
        <p v-else class="muted small">该类别没有可绘制的预测点。</p>
        <p v-if="prCurve" class="muted small">{{ prCurve.points.length }} 个置信度点。详细点表见“检测 PR 曲线 CSV”。</p>
      </div>
    </section>

    <section id="report-export" class="card spaced">
      <div class="section-heading"><div class="section-icon"><FileText :size="18"/></div><div><h2>报告与导出</h2><p>最多选择 6 张样本证据；完整结果 ZIP 可从页首下载。</p></div></div>
      <div class="inline-tags" v-if="reportCount"><button class="tag remove-tag" v-for="(label, key) in reportKeys" :key="key" @click="toggleReport(key, label)">{{ label }} ×</button></div>
      <p v-if="reportError" class="notice error" role="alert">{{ reportError }}</p>
      <div class="toolbar exports">
        <button class="button solid" :disabled="reportBusy" @click="downloadReport"><Download :size="16"/> {{ reportBusy ? '正在生成…' : '下载 HTML' }}</button>
        <button class="button outline" @click="downloadFile('/snapshot', reference.id + '.json')"><FileJson :size="16"/> 快照 JSON</button>
        <button v-for="name in summary.result?.csv || []" :key="name" class="button outline"
          @click="downloadFile('/csv/' + name.replace('.csv', ''), name)">{{ csvNames[name] || name }}</button>
      </div>
      <details class="run-provenance"><summary>运行协议与摘要</summary>
        <dl class="key-values digest-grid">
          <dt>清单 SHA-256</dt><dd>{{ summary.manifest_sha256 }}</dd>
          <dt>执行节点</dt><dd>{{ summary.execution_node?.label || nodeLabel(reference.node_id) }} · {{ gpuProvenance(summary.device, summary.execution_node?.gpu_uuid) }}</dd>
          <dt>融合权重</dt><dd>{{ summary.model_sha256 || '无独立权重' }}</dd>
          <dt>融合模型训练来源</dt><dd>{{ trainingDescription(summary.training?.fusion) }}</dd>
          <dt v-if="summary.preprocessor">预处理器</dt><dd v-if="summary.preprocessor">{{ summary.preprocessor.name }} · {{ summary.preprocessor.condition }}</dd>
          <dt v-if="summary.training?.preprocessor">预处理器训练来源</dt><dd v-if="summary.training?.preprocessor">{{ trainingDescription(summary.training.preprocessor) }}</dd>
          <dt v-if="summary.training?.downstream">下游基准训练来源</dt><dd v-if="summary.training?.downstream">{{ trainingDescription(summary.training.downstream) }}</dd>
          <dt v-if="summary.task_protocol">任务权重</dt><dd v-if="summary.task_protocol">{{ summary.task_protocol.weight_sha256 || '无独立权重' }}</dd>
          <dt v-if="summary.task_protocol?.config_sha256">下游配置</dt><dd v-if="summary.task_protocol?.config_sha256">{{ summary.task_protocol.config_sha256 }}</dd>
          <dt>随机种子</dt><dd>{{ summary.seed }}</dd><dt>协议版本</dt><dd>{{ summary.protocol_version }}</dd>
        </dl>
      </details>
    </section>
  </template>
</template>
