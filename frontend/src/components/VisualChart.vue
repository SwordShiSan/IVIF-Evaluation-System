<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, toRaw, watch } from 'vue'
import type { Result } from 'vega-embed'
import { Download } from 'lucide-vue-next'
import { errorText, number } from '../lib'
import type { VisualChart } from '../visuals'

const props = defineProps<{ chart: VisualChart; exportFigure?: (format: 'svg' | 'png') => Promise<void> }>()
const target = ref<HTMLElement | null>(null)
const error = ref('')
const exporting = ref(false)
let view: Result | undefined
let revision = 0

watch([target, () => props.chart], async () => {
  const current = ++revision
  view?.finalize()
  view = undefined
  error.value = ''
  await nextTick()
  if (!target.value || current !== revision) return
  try {
    const { default: embed } = await import('vega-embed')
    if (!target.value || current !== revision) return
    const result = await embed(target.value, toRaw(props.chart.spec), {
      actions: false, renderer: 'svg', tooltip: true, mode: 'vega-lite',
    })
    if (current !== revision) result.finalize()
    else view = result
  } catch (cause) {
    if (current === revision) error.value = errorText(cause)
  }
}, { immediate: true })
onBeforeUnmount(() => { revision++; view?.finalize() })

async function download(format: 'svg' | 'png') {
  if (!props.exportFigure) return
  exporting.value = true
  error.value = ''
  try { await props.exportFigure(format) }
  catch (cause) { error.value = errorText(cause) }
  finally { exporting.value = false }
}
</script>

<template>
  <section class="visual-chart">
    <div class="visual-chart-heading">
      <div><h3>{{ chart.title }}</h3><p>{{ chart.caption }}</p></div>
      <details v-if="exportFigure" class="figure-menu">
        <summary><Download :size="15"/> 导出图</summary>
        <div><button :disabled="exporting" @click="download('svg')">SVG 矢量图</button>
          <button :disabled="exporting" @click="download('png')">PNG 300 DPI</button></div>
      </details>
    </div>
    <div class="chart-body" :class="{ 'has-stats': chart.stats?.length }">
      <div>
        <p v-if="error" class="notice error" role="alert">{{ error }}</p>
        <div ref="target" class="chart-canvas" role="img" :aria-label="chart.title + '，' + chart.caption"></div>
      </div>
      <dl v-if="chart.stats?.length" class="chart-stats" aria-label="分布统计">
        <div v-for="stat in chart.stats" :key="stat.label"><dt>{{ stat.label }}</dt><dd>{{ number(stat.value) }}</dd></div>
      </dl>
    </div>
  </section>
</template>
