<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { FileDown, X } from 'lucide-vue-next'
import { errorText, post, runApi, send } from '../lib'
import type { Run } from '../lib'
import { fleetPrimaryNode, nodeUrl } from '../fleet'
import { saveBlob } from '../visuals'
import type { ChartOptions, VisualEntry, VisualEvidence } from '../visuals'

const props = defineProps<{
  run?: Pick<Run, 'id' | 'source' | 'node_id'>
  comparison?: { entries: VisualEntry[]; condition: string; charts: ChartOptions[]; ours?: string; evidence?: VisualEvidence[]; nodeId?: string }
  charts: { label: string; options: ChartOptions; defaultSelected?: boolean }[]
  sampleKeys?: string[]
  analysisId?: string
  prepare?: () => Promise<void>
}>()
const dialog = ref<HTMLDialogElement | null>(null)
const opened = ref(false)
const format = ref<'html' | 'pdf'>('html')
const sections = ref(['metrics', 'charts', 'tasks', 'evidence', 'analysis'])
const selected = ref<number[]>([])
const previewUrl = ref('')
const previewBlob = ref<Blob | null>(null)
const busy = ref(false)
const error = ref('')
const preparing = ref(false)
const bundling = ref(false)
const bundleError = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let controller: AbortController | undefined
let revision = 0
const availableSections = computed(() => [
  { id: 'metrics', label: '指标表格' }, { id: 'charts', label: '图表' },
  ...(props.run ? [{ id: 'tasks', label: '逐类任务结果' }] : []),
  { id: 'evidence', label: '图像证据' },
  ...(props.analysisId ? [{ id: 'analysis', label: 'AI 分析' }] : []),
])
const chartChoices = computed(() => props.charts.map((chart, index) => ({ ...chart, index })))
const primaryCharts = computed(() => chartChoices.value.filter(item => item.defaultSelected !== false))
const extraCharts = computed(() => chartChoices.value.filter(item => item.defaultSelected === false))

async function open() {
  preparing.value = true
  try { await props.prepare?.() }
  catch (cause) { error.value = errorText(cause); return }
  finally { preparing.value = false }
  const defaults = props.charts.some(item => item.defaultSelected !== undefined)
  selected.value = props.charts.flatMap((item, index) => !defaults || item.defaultSelected ? [index] : []).slice(0, 12)
  bundleError.value = ''
  sections.value = availableSections.value.map(item => item.id)
  format.value = 'html'
  opened.value = true
  await nextTick()
  dialog.value?.showModal()
}
function release() {
  revision++
  clearTimeout(timer)
  controller?.abort()
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  previewBlob.value = null
  busy.value = false
}
function close() { dialog.value?.close() }
function onClose() { opened.value = false; release(); error.value = '' }
const configuration = computed(() => JSON.stringify({
  format: format.value, inline: true, sections: sections.value,
  charts: selected.value.map(index => props.charts[index]?.options).filter(Boolean),
  sample_keys: props.sampleKeys || [], analysis_id: props.analysisId || undefined,
  ...(props.comparison || {}),
  ...(props.comparison ? { charts: selected.value.map(index => props.charts[index]?.options).filter(Boolean) } : {}),
}))

watch([opened, configuration], () => {
  if (!opened.value) return
  release()
  error.value = ''
  busy.value = true
  const current = revision
  timer = setTimeout(async () => {
    controller = new AbortController()
    try {
      const url = props.run ? runApi(props.run, '/visual-report')
        : nodeUrl(props.comparison?.nodeId || fleetPrimaryNode.id, '/api/visualizations/comparison-report')
      const response = await send(url, { ...post(JSON.parse(configuration.value)), signal: controller.signal })
      const blob = await response.blob()
      if (revision !== current) return
      previewBlob.value = blob
      previewUrl.value = URL.createObjectURL(blob)
    } catch (cause) {
      if (revision === current && !controller.signal.aborted) error.value = errorText(cause)
    } finally { if (revision === current) busy.value = false }
  }, 500)
})
onBeforeUnmount(release)
function download() {
  if (previewBlob.value) saveBlob(previewBlob.value, (props.run?.id || 'ivif-comparison') + '.' + format.value)
}
async function downloadBundle() {
  bundling.value = true
  bundleError.value = ''
  try {
    const url = props.run ? runApi(props.run, '/visual-report')
      : nodeUrl(props.comparison?.nodeId || fleetPrimaryNode.id, '/api/visualizations/comparison-report')
    const response = await send(url, post({ ...JSON.parse(configuration.value), format: 'zip', inline: false }))
    saveBlob(await response.blob(), (props.run?.id || 'ivif-comparison') + '-report.zip')
  } catch (cause) { bundleError.value = errorText(cause) }
  finally { bundling.value = false }
}
</script>

<template>
  <button class="button solid" type="button" :disabled="preparing" @click="open"><FileDown :size="16"/> {{ preparing ? '正在准备…' : '预览与导出报告' }}</button>
  <p v-if="error && !opened" class="notice error" role="alert">{{ error }}</p>
  <Teleport to="body">
    <dialog ref="dialog" class="report-dialog" @close="onClose" aria-labelledby="report-title">
      <div class="report-dialog-header">
        <div><h2 id="report-title">报告预览</h2><p>调整内容后自动生成预览，下载使用当前预览文件。</p></div>
        <button class="button icon-button" aria-label="关闭报告预览" @click="close"><X :size="19"/></button>
      </div>
      <div class="report-dialog-body">
        <aside class="report-settings">
          <label>报告格式<select v-model="format"><option value="html">离线 HTML</option><option value="pdf">PDF</option></select></label>
          <fieldset><legend>报告内容</legend>
            <label v-for="item in availableSections" :key="item.id" class="check-line">
              <input type="checkbox" v-model="sections" :value="item.id">{{ item.label }}
            </label>
          </fieldset>
          <fieldset v-if="sections.includes('charts') && charts.length"><legend>图表</legend>
            <label v-for="chart in primaryCharts" :key="chart.label" class="check-line">
              <input type="checkbox" v-model="selected" :value="chart.index" :disabled="selected.length >= 12 && !selected.includes(chart.index)">
              {{ chart.label }}
            </label>
            <details v-if="extraCharts.length"><summary>更多图表（{{ extraCharts.length }}）</summary>
              <label v-for="chart in extraCharts" :key="chart.label" class="check-line">
                <input type="checkbox" v-model="selected" :value="chart.index" :disabled="selected.length >= 12 && !selected.includes(chart.index)">
                {{ chart.label }}
              </label>
            </details>
            <small class="muted">最多选择 12 张</small>
          </fieldset>
          <p v-if="run && sampleKeys?.length" class="muted small">已选 {{ sampleKeys.length }} / 6 份样本证据</p>
          <p v-else-if="run" class="muted small">可在详情页样本表中勾选最多 6 份图像证据。</p>
          <p v-else class="muted small">已选 {{ comparison?.evidence?.length || 0 }} / 6 份图像证据</p>
          <p class="muted small">结果包包含报告、图表 SVG / 300 DPI PNG、数据表与摘要清单。</p>
        </aside>
        <div class="report-preview" aria-live="polite">
          <p v-if="busy" class="empty-state">正在生成报告预览…</p>
          <p v-else-if="error" class="notice error" role="alert">{{ error }}</p>
          <iframe v-else-if="previewUrl && format === 'html'" :src="previewUrl" sandbox="" title="HTML 报告预览"></iframe>
          <iframe v-else-if="previewUrl" :src="previewUrl" title="PDF 报告预览"></iframe>
        </div>
      </div>
      <div class="report-dialog-footer">
        <p v-if="bundleError" class="notice error" role="alert">{{ bundleError }}</p>
        <button class="button outline" @click="close">关闭</button>
        <button class="button outline" :disabled="!previewBlob || busy || bundling" @click="downloadBundle">{{ bundling ? '正在打包…' : '下载结果包' }}</button>
        <button class="button solid" :disabled="!previewBlob || busy" @click="download"><FileDown :size="16"/> 下载当前报告</button>
      </div>
    </dialog>
  </Teleport>
</template>
