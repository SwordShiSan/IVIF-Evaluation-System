<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Crosshair, Download, ImageOff, Minus, Plus, RotateCcw } from 'lucide-vue-next'
import { downloadResource, errorText, metricName, number, runApi, send, statusName } from '../lib'
import type { Box, Evidence, Run } from '../lib'

const props = defineProps<{ run: Pick<Run, 'id' | 'source' | 'node_id'>; evidence: Evidence }>()
const panels = computed(() => [
  { kind: 'infrared', title: '红外' }, { kind: 'visible', title: '可见光' },
  ...(props.evidence.assets.enhanced_visible ? [{ kind: 'enhanced_visible', title: '可见光预增强' }] : []),
  { kind: 'fused_image', title: '融合图' },
])
const zoom = ref(1)
const x = ref(0)
const y = ref(0)
const showTargets = ref(true)
const showPredictions = ref(true)
const markMatches = ref(false)
const minConfidence = ref(0)
const mask = ref<'none' | 'segmentation_mask' | 'label'>('segmentation_mask')
const opacity = ref(.50)
const displayMode = ref<'panels' | 'wipe'>('panels')
const split = ref(50)
let pointer: { id: number; x: number; y: number } | null = null
const broken = ref<Record<string, boolean>>({})
const imageUrls = ref<Record<string, string>>({})
const downloadError = ref('')
const sourcePath = (kind: string, extra: Record<string, string | number> = {}) =>
  runApi(props.run, '/assets/' + kind, {
    sample_key: props.evidence.sample_key,
    family: props.evidence.task || undefined,
    ...extra,
  })
const source = (kind: string) => imageUrls.value[kind] || ''
const has = (kind: string) => props.evidence.assets[kind]?.status === 'ok' && !broken.value[kind] && !!imageUrls.value[kind]
const visibleMask = computed(() => mask.value !== 'none' && has(mask.value) ? mask.value : null)
const visiblePredictions = computed(() => props.evidence.predictions
  .map((box, index) => ({ box, index })).filter(item => (item.box.score ?? 0) >= minConfidence.value))
const transform = computed(() => `translate(${x.value * 100}%, ${y.value * 100}%) scale(${zoom.value})`)
const matches = computed(() => props.evidence.matches.reduce((counts, item) => {
  counts[item.status] = (counts[item.status] || 0) + 1
  return counts
}, {} as Record<string, number>))
const aspect = computed(() => `${props.evidence.width || 4} / ${props.evidence.height || 3}`)
const truthMatch = computed(() => Object.fromEntries(props.evidence.matches.filter(item => item.target_index !== '')
  .map(item => [Number(item.target_index), item.status.toUpperCase()])))
const predictedMatch = computed(() => Object.fromEntries(props.evidence.matches.filter(item => item.prediction_index !== '')
  .map(item => [Number(item.prediction_index), item.status.toUpperCase()])))

watch(() => [props.run.node_id, props.run.id, props.evidence.sample_key], async (_, __, cleanup) => {
  let cancelled = false
  const created: string[] = []
  cleanup(() => { cancelled = true; created.forEach(URL.revokeObjectURL) })
  Object.values(imageUrls.value).forEach(URL.revokeObjectURL)
  imageUrls.value = {}
  broken.value = {}
  reset()
  const kinds = ['infrared', 'visible', 'enhanced_visible', 'enhanced_infrared',
    'fused_image', 'segmentation_mask', 'label']
    .filter(kind => props.evidence.assets[kind]?.status === 'ok')
  await Promise.all(kinds.map(async kind => {
    try {
      const response = await send(sourcePath(kind))
      const url = URL.createObjectURL(await response.blob())
      created.push(url)
      if (!cancelled) imageUrls.value[kind] = url
      else URL.revokeObjectURL(url)
    } catch { if (!cancelled) broken.value[kind] = true }
  }))
}, { immediate: true })
onBeforeUnmount(() => Object.values(imageUrls.value).forEach(URL.revokeObjectURL))
async function download(kind: string, extra: Record<string, string | number>, filename: string) {
  downloadError.value = ''
  try { await downloadResource(sourcePath(kind, extra), filename) }
  catch (error) { downloadError.value = errorText(error) }
}
function reset() { zoom.value = 1; x.value = 0; y.value = 0 }
function pan(dx: number, dy: number) {
  const limit = (zoom.value - 1) / 2
  x.value = Math.min(limit, Math.max(-limit, x.value + dx))
  y.value = Math.min(limit, Math.max(-limit, y.value + dy))
}
function zoomBy(amount: number) {
  zoom.value = Math.max(1, Math.min(4, Math.round((zoom.value + amount) * 10) / 10))
  pan(0, 0)
}
function begin(event: PointerEvent) {
  if (zoom.value === 1 || event.button !== 0) return
  pointer = { id: event.pointerId, x: event.clientX, y: event.clientY }
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}
function move(event: PointerEvent) {
  if (!pointer || pointer.id !== event.pointerId) return
  const frame = (event.currentTarget as HTMLElement).getBoundingClientRect()
  pan((event.clientX - pointer.x) / frame.width, (event.clientY - pointer.y) / frame.height)
  pointer = { id: event.pointerId, x: event.clientX, y: event.clientY }
}
function keyboard(event: KeyboardEvent) {
  const shifts: Record<string, [number, number]> = { ArrowLeft: [-.05, 0], ArrowRight: [.05, 0], ArrowUp: [0, -.05], ArrowDown: [0, .05] }
  if (event.key in shifts) { event.preventDefault(); pan(...shifts[event.key]) }
  if (event.key === '+' || event.key === '=') { event.preventDefault(); zoomBy(.5) }
  if (event.key === '-') { event.preventDefault(); zoomBy(-.5) }
  if (event.key === '0') reset()
}
function rect(box: Box) {
  const [x1, y1, x2, y2] = box.xyxy
  const { width, height } = props.evidence
  return { left: x1 / width * 100 + '%', top: y1 / height * 100 + '%',
    width: (x2 - x1) / width * 100 + '%', height: (y2 - y1) / height * 100 + '%' }
}
</script>

<template>
  <div class="viewer-toolbar toolbar">
    <span class="muted small"><Crosshair :size="16"/> 联动查看</span>
    <div class="zoom-controls">
      <button class="button icon-button" title="缩小" aria-label="缩小" :disabled="zoom === 1" @click="zoomBy(-.5)"><Minus :size="16"/></button>
      <output aria-label="缩放比例">{{ Math.round(zoom * 100) }}%</output>
      <button class="button icon-button" title="放大" aria-label="放大" :disabled="zoom === 4" @click="zoomBy(.5)"><Plus :size="16"/></button>
      <button class="button icon-button" title="重置视图" aria-label="重置视图" @click="reset"><RotateCcw :size="16"/></button>
    </div>
    <span class="muted small viewer-dimensions">{{ evidence.width }} × {{ evidence.height }}</span>
    <div v-if="has('visible') && has('fused_image')" class="tabs" role="group" aria-label="图像查看方式">
      <button :aria-pressed="displayMode === 'panels'" @click="displayMode = 'panels'">并排</button>
      <button :aria-pressed="displayMode === 'wipe'" @click="displayMode = 'wipe'">滑动对照</button>
    </div>
  </div>
  <div v-if="displayMode === 'wipe' && has('visible') && has('fused_image')" class="wipe-view">
    <div class="viewport" :style="{ aspectRatio: aspect }" :class="{ pannable: zoom > 1 }" tabindex="0"
      aria-label="可见光与融合图对照，方向键平移" @pointerdown="begin" @pointermove="move"
      @pointerup="pointer = null" @pointercancel="pointer = null" @keydown="keyboard">
      <div class="view-layer" :style="{ transform }">
        <img :src="source('visible')" alt="可见光" draggable="false">
        <img :src="source('fused_image')" alt="融合图" draggable="false" :style="{ clipPath: 'inset(0 ' + (100 - split) + '% 0 0)' }">
      </div>
      <span class="wipe-line" :style="{ left: split + '%' }"></span>
    </div>
    <label>融合图 / 可见光对照 <input v-model.number="split" type="range" min="0" max="100" aria-label="对照分隔位置"></label>
  </div>
  <div v-else class="viewer-panels">
    <figure v-for="panel in panels" :key="panel.kind">
      <figcaption>{{ panel.title }}</figcaption>
      <div class="viewport" :style="{ aspectRatio: aspect }"
        :class="{ pannable: zoom > 1 }" :tabindex="has(panel.kind) ? 0 : undefined"
        :aria-label="panel.title + '，加减键缩放，方向键平移'"
        @pointerdown="begin" @pointermove="move" @pointerup="pointer = null" @pointercancel="pointer = null" @keydown="keyboard">
        <div v-if="has(panel.kind)" class="view-layer" :style="{ transform }">
          <img :src="source(panel.kind)" :alt="panel.title + ' ' + evidence.sample_id" draggable="false" @error="broken[panel.kind] = true">
          <template v-if="panel.kind === 'fused_image'">
            <img v-if="evidence.task === 'segmentation' && visibleMask" class="mask-layer" :src="source(visibleMask)"
              :alt="visibleMask === 'label' ? '真值掩码' : '预测掩码'" :style="{ opacity }" draggable="false" @error="broken[visibleMask] = true">
            <template v-if="evidence.task === 'detection'">
              <template v-if="showTargets">
                <div v-for="(box, index) in evidence.targets" :key="'t' + index" class="box target" :style="rect(box)">
                  <span v-if="markMatches">{{ truthMatch[index] || '真值' }} · {{ evidence.classes[box.class_id] || box.class_id }}</span>
                </div>
              </template>
              <template v-if="showPredictions">
              <div v-for="item in visiblePredictions" :key="'p' + item.index" class="box prediction" :style="rect(item.box)">
                  <span v-if="markMatches">{{ predictedMatch[item.index] || '预测' }} · {{ evidence.classes[item.box.class_id] || item.box.class_id }} · {{ (item.box.score || 0).toFixed(3) }}</span>
                </div>
              </template>
            </template>
          </template>
        </div>
        <div v-else class="image-placeholder"><ImageOff :size="22"/><span>{{ evidence.assets[panel.kind]?.status === 'ok' && !broken[panel.kind] ? '正在读取图像…' : evidence.assets[panel.kind]?.error || '图像不可用' }}</span></div>
      </div>
    </figure>
  </div>
  <div v-if="evidence.task === 'detection'" class="toolbar overlay-toolbar">
    <label class="check-line truth-label"><input type="checkbox" v-model="showTargets"> 真值框 · {{ evidence.targets.length }}</label>
    <label class="check-line prediction-label"><input type="checkbox" v-model="showPredictions"> 预测框 · {{ evidence.predictions.length }}</label>
    <label class="check-line"><input type="checkbox" v-model="markMatches"> 标记 TP / FP / FN</label>
    <label class="confidence-filter">置信度 ≥ {{ minConfidence.toFixed(2) }}<input v-model.number="minConfidence" type="range" min="0" max="1" step=".05"></label>
    <span class="tag">TP {{ matches.tp || 0 }} · FP {{ matches.fp || 0 }} · FN {{ matches.fn || 0 }}</span>
    <button class="button outline" @click="download('detections', { download: 1 }, run.id + '-predictions.json')"><Download :size="15"/> 预测 JSON</button>
    <button class="button outline" @click="download('overlay', {}, run.id + '-overlay.png')"><Download :size="15"/> 原尺寸叠框图</button>
    <span v-if="!has('label')" class="muted small">真值框 · {{ evidence.assets.label?.error || '不可用' }}</span>
    <span v-if="!has('detections')" class="muted small">预测框 · {{ evidence.assets.detections?.error || '不可用' }}</span>
  </div>
  <div v-if="has('enhanced_visible') || has('enhanced_infrared')" class="toolbar overlay-toolbar">
    <button v-if="has('enhanced_visible')" class="button outline"
      @click="download('enhanced_visible', { download: 1 }, run.id + '-enhanced-visible.png')"><Download :size="15"/> 下载预增强图</button>
    <button v-if="has('enhanced_infrared')" class="button outline"
      @click="download('enhanced_infrared', { download: 1 }, run.id + '-enhanced-infrared.png')"><Download :size="15"/> 下载预增强图</button>
  </div>
  <template v-if="evidence.task === 'segmentation'">
    <div class="toolbar overlay-toolbar">
      <label>分割叠加<select v-model="mask">
        <option value="none">关闭叠加</option><option value="segmentation_mask" :disabled="!has('segmentation_mask')">预测掩码</option>
        <option value="label" :disabled="!has('label')">真值掩码</option>
      </select></label>
      <label>叠加透明度 <input type="range" min="0" max="1" step=".05" v-model.number="opacity"></label>
      <p v-if="!has('label')" class="muted small">真值掩码 · {{ evidence.assets.label?.error || '不可用' }}</p>
      <p v-if="!has('segmentation_mask')" class="muted small">预测掩码 · {{ evidence.assets.segmentation_mask?.error || '不可用' }}</p>
    </div>
    <details><summary>类别图例</summary><div class="inline-tags">
      <span v-for="(name, index) in evidence.classes" :key="index" class="tag"><i class="color-dot" :style="{ background: evidence.palette[index] }"/>{{ index }} · {{ name }}</span>
    </div></details>
    <div class="toolbar overlay-toolbar">
      <button class="button outline" @click="download('segmentation_mask', { format: 'id', download: 1 }, run.id + '-mask-id.png')"><Download :size="15"/> 原始 ID 掩码</button>
      <button class="button outline" @click="download('overlay', {}, run.id + '-overlay.png')"><Download :size="15"/> 融合图叠加图</button>
      <span class="muted small">预测文件保留原始像素尺寸与类别编号。</span>
    </div>
  </template>
  <p v-if="downloadError" class="notice error" role="alert">{{ downloadError }}</p>
  <details class="sample-score-detail"><summary>该样本的指标状态</summary>
    <div class="table-scroll"><table><thead><tr><th>指标</th><th>分数</th><th>状态</th><th>原因</th></tr></thead>
      <tbody><tr v-for="row in evidence.scores" :key="row.metric"><td>{{ metricName(row.metric) }}</td><td>{{ number(row.score) }}</td><td>{{ statusName[row.status] || row.status }}</td><td class="wrap-cell">{{ row.reason || '—' }}</td></tr></tbody>
    </table></div>
  </details>
</template>
