<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowDown, ArrowUp } from 'lucide-vue-next'
import { metricName, number } from '../lib'
import type { Run, Summary } from '../lib'
import type { ChartOptions } from '../visuals'
import RunChart from './RunChart.vue'

const props = defineProps<{ run: Pick<Run, 'id' | 'source' | 'node_id'>; summary: Summary; condition: string }>()
defineEmits<{ 'update:condition': [value: string] }>()
const conditions = computed(() => [...new Set(props.summary.rows.map(row => row.condition).filter(Boolean))])
const metric = ref('')
const second = ref('')
const kind = ref<'violin' | 'histogram' | 'scatter'>('violin')
const task = ref<'detection' | 'segmentation'>('detection')
const taskView = ref<'classes' | 'confusion' | 'pr'>('classes')
const field = ref('ap50')
const classId = ref(0)
const iou = ref(.5)
const normalized = ref(true)
const rows = computed(() => props.summary.rows.filter(row => (row.condition || '') === props.condition))
const metrics = computed(() => rows.value.filter(row => row.family === 'fusion' || row.family === 'iqa'))
const higherBetter = computed(() => props.summary.metrics.find(item => item.id === metric.value)?.higher_better ?? true)
const tasks = computed(() => (['detection', 'segmentation'] as const).filter(name => !!props.summary.tasks[name]))
watch(() => props.summary.tasks.detection?.class_rows, list => {
  const candidates = (list || []).filter(row => Number(row.target_count) > 0 && Number(row.prediction_count) > 0)
    .sort((a, b) => Number(b.tp || 0) - Number(a.tp || 0) || Number(b.target_count) - Number(a.target_count))
  classId.value = Number(candidates[0]?.class_id ?? 0)
}, { immediate: true })
watch(metrics, list => {
  if (!list.some(row => row.metric === metric.value)) metric.value = list.find(row => row.metric === 'ssim')?.metric || list[0]?.metric || ''
  if (!list.some(row => row.metric === second.value) || second.value === metric.value)
    second.value = list.find(row => row.metric !== metric.value)?.metric || ''
}, { immediate: true })
watch(metric, () => {
  if (second.value === metric.value) second.value = metrics.value.find(row => row.metric !== metric.value)?.metric || ''
})
watch(tasks, list => { if (!list.includes(task.value)) task.value = list[0] || 'detection' }, { immediate: true })
watch(task, value => {
  taskView.value = 'classes'
  field.value = value === 'detection' ? 'ap50' : 'iou'
})
const highlights = computed(() => {
  const priority = ['map50_95', 'miou', 'ssim', 'niqe', 'en', 'map50']
  return priority.map(name => rows.value.find(row => row.metric === name)).filter(row => !!row).slice(0, 4)
})
const distributionOptions = computed<ChartOptions>(() => ({
  kind: kind.value, metric: metric.value, condition: props.condition,
  ...(kind.value === 'scatter' ? { y_metric: second.value } : {}),
}))
const taskOptions = computed<ChartOptions>(() => ({
  kind: taskView.value, family: task.value,
  ...(taskView.value === 'classes' ? { field: field.value } : {}),
  ...(taskView.value === 'confusion' ? { normalized: normalized.value } : {}),
  ...(taskView.value === 'pr' ? { class_id: classId.value, iou: iou.value } : {}),
}))
defineExpose({ distributionOptions, taskOptions })
</script>

<template>
  <section id="result-overview" class="visual-section anchor" aria-label="评测结果概览">
    <div class="visual-section-title"><div><span class="eyebrow">RESULTS</span><h2>评测概览</h2></div>
      <label v-if="conditions.length">退化条件<select :value="condition"
        @change="$emit('update:condition', ($event.target as HTMLSelectElement).value)">
        <option value="">总体</option><option v-for="item in conditions" :key="item" :value="item">{{ item }}</option>
      </select></label>
    </div>
    <div class="metric-highlights">
      <article v-for="row in highlights" :key="row!.metric" class="metric-highlight">
        <span>{{ metricName(row!.metric) }}</span><strong>{{ number(row!.mean) }}</strong>
        <small>{{ row!.success_count }} / {{ row!.planned_count }} 有效</small>
      </article>
    </div>
  </section>
  <section v-if="metrics.length" id="result-charts" class="visual-section anchor">
    <div class="visual-section-title"><div><span class="eyebrow">DISTRIBUTION</span><h2>指标分布</h2></div>
      <div class="visual-controls">
        <label>指标<select v-model="metric"><option v-for="row in metrics" :key="row.metric" :value="row.metric">{{ metricName(row.metric) }}</option></select></label>
        <label>图形<select v-model="kind"><option value="violin">小提琴图</option><option value="histogram">直方图</option>
          <option v-if="metrics.length > 1" value="scatter">配对散点图</option></select></label>
        <label v-if="kind === 'scatter'">纵轴指标<select v-model="second">
          <option v-for="row in metrics.filter(item => item.metric !== metric)" :key="row.metric" :value="row.metric">{{ metricName(row.metric) }}</option>
        </select></label>
      </div>
    </div>
    <p v-if="metric" class="direction muted small"><component :is="higherBetter ? ArrowUp : ArrowDown" :size="14"/>
      {{ higherBetter ? '越高越好' : '越低越好' }} · {{ condition || '总体' }}</p>
    <RunChart v-if="metric && (kind !== 'scatter' || second)" :run="run" :options="distributionOptions"/>
  </section>
  <section v-if="tasks.length" id="task-visuals" class="visual-section anchor">
    <div class="visual-section-title"><div><span class="eyebrow">TASK ANALYSIS</span><h2>下游任务表现</h2></div>
      <div class="visual-controls">
        <label v-if="tasks.length > 1">任务<select v-model="task"><option v-for="item in tasks" :key="item" :value="item">{{ item === 'detection' ? '检测' : '分割' }}</option></select></label>
        <label>图形<select v-model="taskView"><option value="classes">逐类指标</option>
          <option v-if="task === 'detection'" value="pr">PR 曲线</option><option v-if="task === 'segmentation'" value="confusion">混淆矩阵</option>
        </select></label>
        <label v-if="taskView === 'classes' && task === 'detection'">指标<select v-model="field">
          <option value="ap50">AP@0.50</option><option value="ap50_95">AP@0.50:0.95</option></select></label>
        <label v-if="taskView === 'pr'">类别<select v-model.number="classId">
          <option v-for="(name, index) in summary.task_protocol?.classes || []" :key="name" :value="index">{{ name }}</option></select></label>
        <label v-if="taskView === 'pr'">IoU<select v-model.number="iou"><option v-for="n in 10" :key="n" :value="(50 + 5 * (n - 1)) / 100">{{ ((50 + 5 * (n - 1)) / 100).toFixed(2) }}</option></select></label>
        <label v-if="taskView === 'confusion'">显示<select v-model="normalized"><option :value="true">行比例</option><option :value="false">像素数</option></select></label>
      </div>
    </div>
    <RunChart :run="run" :options="taskOptions"/>
  </section>
</template>
