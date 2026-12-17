<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, errorText, runApi } from '../lib'
import type { Run } from '../lib'
import { saveResponse } from '../visuals'
import type { ChartOptions, VisualChart } from '../visuals'
import VisualChartPanel from './VisualChart.vue'

const props = defineProps<{ run: Pick<Run, 'id' | 'source' | 'node_id'>; options: ChartOptions }>()
const chart = ref<VisualChart | null>(null)
const loading = ref(false)
const error = ref('')
function filters(options: ChartOptions) {
  return Object.fromEntries(Object.entries(options).map(([key, value]) => [key, String(value)]))
}
watch(() => [props.run.node_id, props.run.source, props.run.id, JSON.stringify(props.options)], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  chart.value = null
  error.value = ''
  loading.value = true
  try {
    chart.value = await api<VisualChart>(runApi(props.run, '/visualization', filters(props.options)), { signal: controller.signal })
  } catch (cause) { if (!controller.signal.aborted) error.value = errorText(cause) }
  finally { if (!controller.signal.aborted) loading.value = false }
}, { immediate: true })
async function exportFigure(format: 'svg' | 'png') {
  await saveResponse(runApi(props.run, '/figure', { ...filters(props.options), format }),
    props.run.id + '-' + props.options.kind + '.' + format)
}
</script>

<template>
  <p v-if="loading" class="empty-state" role="status">正在载入图表…</p>
  <p v-else-if="error" class="notice error" role="alert">{{ error }}</p>
  <VisualChartPanel v-else-if="chart" :chart="chart" :export-figure="exportFigure"/>
</template>
