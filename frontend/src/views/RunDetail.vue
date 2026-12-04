<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Activity, ArrowLeft, ChevronRight, Download, FileJson, FileText, Images, Layers3 } from 'lucide-vue-next'
import ImageEvidence from '../components/ImageEvidence.vue'
import { api, datasetsName, date, errorText, familyName, metricName, number, post, runApi, send, sourceName, statusName, taskName, weightName } from '../lib'
import type { Evidence, Family, MetricRow, Run, SampleScore, Summary } from '../lib'

const route = useRoute()
const reference = computed(() => ({ source: String(route.params.source), id: String(route.params.id) }))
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
const reportError = ref('')
const sampleSection = ref<HTMLElement | null>(null)
const evidenceSection = ref<HTMLElement | null>(null)
const running = computed(() => info.value?.status === 'QUEUED' || info.value?.status === 'RUNNING')
const families = computed(() => [...new Set(summary.value?.rows.map(row => row.family) || [])])
const conditions = computed(() => [...new Set(summary.value?.rows.map(row => row.condition).filter(Boolean) || [])])
const activeRows = computed(() => summary.value?.rows.filter(row => row.family === activeFamily.value
  && row.condition === condition.value) || [])
const taskResult = computed(() => summary.value?.tasks[activeFamily.value])
const confusionMaximum = computed(() => Math.max(0, ...(taskResult.value?.confusion_matrix?.flat() || [])))
const reportCount = computed(() => Object.keys(reportKeys.value).length)
const packageButtonText = computed(() => packageBusy.value ? '正在打包…'
  : reportCount.value ? `完整结果 ZIP · ${reportCount.value} 张证据` : '完整结果 ZIP')
const completedCount = computed(() => {
  const counts = info.value?.result?.metric_status_counts || {}
  return (counts.ok || 0) + (counts.positive_infinity || 0) + (counts.negative_infinity || 0)
})
const csvNames: Record<string, string> = {
  'summary.csv': '汇总 CSV', 'samples.csv': '逐样本 CSV', 'classes.csv': '逐类 CSV',
  'detection-matches.csv': '检测匹配 CSV', 'confusion-matrix.csv': '混淆矩阵 CSV',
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
  cleanup(() => { controller.abort(); clearTimeout(timer) })
  info.value = null
  summary.value = null
  reportKeys.value = {}
  metric.value = ''
  sampleKey.value = ''
  condition.value = ''
  reportError.value = ''
  error.value = ''
  async function update() {
    try {
      const status = await api<Run>(runApi(run), { signal: controller.signal })
      info.value = status
      if (status.status === 'QUEUED' || status.status === 'RUNNING') {
        timer = setTimeout(update, 1800)
      } else if (status.result?.csv?.includes('summary.csv')) {
        summary.value = await api<Summary>(runApi(run, '/summary'), { signal: controller.signal })
        activeFamily.value = families.value[0] || 'fusion'
      }
    } catch (cause) { if (!controller.signal.aborted) error.value = errorText(cause) }
  }
  await update()
}, { immediate: true })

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
watch([sampleKey, reference], async ([key, run], __, cleanup) => {
  evidence.value = null
  evidenceError.value = ''
  if (!key) { evidenceLoading.value = false; return }
  const controller = new AbortController()
  cleanup(() => controller.abort())
  evidenceLoading.value = true
  try {
    evidence.value = await api<Evidence>(runApi(run, '/evidence', { sample_key: key }), { signal: controller.signal })
    await nextTick()
    evidenceSection.value?.scrollIntoView({ block: 'start' })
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
</script>

<template>
  <RouterLink class="back-link" to="/runs"><ArrowLeft :size="16"/> 运行记录</RouterLink>
  <div class="page-heading">
    <div><h1>{{ info?.model_name || '运行详情' }}</h1>
      <p v-if="info">{{ datasetsName[info.dataset_id] }} / {{ info.scope }}<span v-if="info.condition"> / {{ info.condition }}</span> · {{ sourceName(info.source) }} · {{ info.id }}</p></div>
    <div v-if="info" class="heading-actions">
      <span class="pill hero-pill" :data-state="info.status" role="status">{{ statusName[info.status] }}</span>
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
      <div class="stat"><span>推理设备</span><strong>{{ info.device }}</strong></div>
      <div class="stat"><span>任务路径</span><strong>{{ taskName(info.task_protocol) }}</strong><small v-if="info.task_protocol">{{ weightName(info.task_protocol) }}</small></div>
    </div>
    <p v-if="info.last_error" class="notice error" role="status">最近一次执行恢复信息：{{ info.last_error }}</p>
    <div v-if="running" class="card working" role="status"><Activity :size="22"/><div><h2>{{ statusName[info.status] }}</h2><p>工作台会自动刷新。提交于 {{ date(info.created_at) }}。<span v-if="info.worker_id"> 执行进程 {{ info.worker_id }}。</span></p></div></div>
    <p v-else-if="!summary && info.result?.error" class="notice error" role="alert">{{ info.result.error }}</p>
  </template>

  <template v-if="summary">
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
          <td><button class="button text-button" :aria-label="'查看 ' + metricName(row.metric) + ' 样本'" @click="drill(row)">样本 <ChevronRight :size="15"/></button></td>
        </tr></tbody>
      </table></div>
      <p v-if="!activeRows.length" class="empty-state">当前条件下没有此组指标。</p>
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
            <td><button class="button text-button" @click="sampleKey = sample.sample_key">{{ sample.sample_id }} <ChevronRight :size="15"/></button></td>
            <td>{{ sample.condition || '—' }}</td><td class="numeric">{{ number(sample.score) }}</td><td>{{ statusName[sample.status] || sample.status }}</td>
            <td class="wrap-cell">{{ sample.reason || '—' }}</td>
            <td><input type="checkbox" :aria-label="'在 HTML 中包含样本 ' + sample.sample_id + ' ' + sample.condition" :checked="!!reportKeys[sample.sample_key]"
              :disabled="reportCount >= 6 && !reportKeys[sample.sample_key]" @change="toggleReport(sample.sample_key, sample.sample_id + (sample.condition ? ' · ' + sample.condition : ''))"></td>
          </tr></tbody></table></div>
        <div class="pagination table-padding"><span>已选 {{ reportCount }} / 6</span><button class="button outline" :disabled="!sampleOffset" @click="sampleOffset -= 20">上页</button>
          <button class="button outline" :disabled="sampleOffset + 20 >= sampleCount" @click="sampleOffset += 20">下页</button></div>
      </template>
    </section>

    <section v-if="sampleKey" ref="evidenceSection" class="card evidence-card spaced anchor">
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
    </section>

    <section id="report-export" class="card spaced">
      <div class="section-heading"><div class="section-icon"><FileText :size="18"/></div><div><h2>报告与导出</h2><p>最多选择 6 张样本证据；完整结果 ZIP 可从页首下载。</p></div></div>
      <div class="inline-tags" v-if="reportCount"><button class="tag remove-tag" v-for="(label, key) in reportKeys" :key="key" @click="toggleReport(key, label)">{{ label }} ×</button></div>
      <p v-if="reportError" class="notice error" role="alert">{{ reportError }}</p>
      <div class="toolbar exports">
        <button class="button solid" :disabled="reportBusy" @click="downloadReport"><Download :size="16"/> {{ reportBusy ? '正在生成…' : '下载 HTML' }}</button>
        <a class="button outline" :href="runApi(reference, '/snapshot')"><FileJson :size="16"/> 快照 JSON</a>
        <a v-for="name in summary.result?.csv || []" :key="name" class="button outline" :href="runApi(reference, '/csv/' + name.replace('.csv', ''))">{{ csvNames[name] || name }}</a>
      </div>
      <details class="run-provenance"><summary>运行协议与摘要</summary>
        <dl class="key-values digest-grid">
          <dt>清单 SHA-256</dt><dd>{{ summary.manifest_sha256 }}</dd>
          <dt>融合权重</dt><dd>{{ summary.model_sha256 || '无独立权重' }}</dd>
          <dt v-if="summary.task_protocol">任务权重</dt><dd v-if="summary.task_protocol">{{ summary.task_protocol.weight_sha256 || '无独立权重' }}</dd>
          <dt v-if="summary.task_protocol?.config_sha256">下游配置</dt><dd v-if="summary.task_protocol?.config_sha256">{{ summary.task_protocol.config_sha256 }}</dd>
          <dt>随机种子</dt><dd>{{ summary.seed }}</dd><dt>协议版本</dt><dd>{{ summary.protocol_version }}</dd>
        </dl>
      </details>
    </section>
  </template>
</template>
