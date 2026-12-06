<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download } from 'lucide-vue-next'
import { number } from '../lib'

export interface ViolinSeries {
  label: string
  sampleCount: number
  min: number | null
  q1: number | null
  median: number | null
  q3: number | null
  max: number | null
  density: { score: number; relative_density: number }[]
}

const props = withDefaults(defineProps<{
  title: string
  caption: string
  series: ViolinSeries[]
  filename: string
  compact?: boolean
}>(), { compact: false })

const svg = ref<SVGSVGElement | null>(null)
const palette = ['#3477b8', '#d88742', '#4d946d', '#bd5b61', '#8068a7', '#4f9a9f', '#b17a9e', '#877852']
const width = computed(() => Math.max(450, 92 + props.series.length * (props.compact ? 88 : 112)))
const height = computed(() => props.compact ? 245 : 315)
const plot = computed(() => ({ left: 58, right: width.value - 16, top: 18, bottom: height.value - 52 }))
const numericBounds = computed(() => {
  const values = props.series.flatMap(item => [item.min, item.max].filter((value): value is number => value != null && Number.isFinite(value)))
  if (!values.length) return { min: 0, max: 1 }
  const low = Math.min(...values)
  const high = Math.max(...values)
  const padding = high > low ? (high - low) * .04 : Math.max(Math.abs(low) * .04, .01)
  return { min: low - padding, max: high + padding }
})
const ticks = computed(() => Array.from({ length: 5 }, (_, index) =>
  numericBounds.value.min + (numericBounds.value.max - numericBounds.value.min) * index / 4))
const y = (value: number) => plot.value.bottom - (value - numericBounds.value.min)
  / (numericBounds.value.max - numericBounds.value.min) * (plot.value.bottom - plot.value.top)
const centerX = (index: number) => plot.value.left + 30 + index * (props.compact ? 88 : 112)
const clipped = (label: string) => label.length > 18 ? label.slice(0, 17) + '…' : label
const fillColor = (index: number) => palette[index % palette.length]
const shape = (item: ViolinSeries, index: number) => {
  if (item.density.length < 2) return ''
  const center = centerX(index)
  const maxHalfWidth = props.compact ? 21 : 30
  const right = item.density.map(point =>
    `${center + Math.max(0, Math.min(1, point.relative_density)) * maxHalfWidth},${y(point.score)}`)
  const left = [...item.density].reverse().map(point =>
    `${center - Math.max(0, Math.min(1, point.relative_density)) * maxHalfWidth},${y(point.score)}`)
  return `M${right.join(' L')} L${left.join(' L')} Z`
}

function download() {
  if (!svg.value) return
  const copy = svg.value.cloneNode(true) as SVGSVGElement
  copy.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
  copy.setAttribute('width', String(width.value))
  copy.setAttribute('height', String(height.value))
  const styles = document.createElementNS('http://www.w3.org/2000/svg', 'style')
  styles.textContent = '.violin-grid{stroke:#dce5ef;stroke-width:1}.violin-shape{stroke-width:2;fill-opacity:.3}.violin-box{fill:#fff;stroke-width:2}.violin-whisker,.violin-median{stroke:#23364d;stroke-width:2}.violin-dot{fill:#23364d}.violin-axis{font:11px Inter,"Microsoft YaHei UI",sans-serif;fill:#596b82}.violin-label{font:12px Inter,"Microsoft YaHei UI",sans-serif;fill:#172840}.violin-n{font:10px Inter,"Microsoft YaHei UI",sans-serif;fill:#596b82}'
  copy.insertBefore(styles, copy.firstChild)
  const blob = new Blob([new XMLSerializer().serializeToString(copy)], { type: 'image/svg+xml;charset=utf-8' })
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href
  link.download = props.filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}
</script>

<template>
  <section class="violin-card" :class="{ compact: compact }">
    <div class="violin-heading">
      <div><h3>{{ title }}</h3><p>{{ caption }}</p></div>
      <button class="button outline" type="button" @click="download"><Download :size="15"/> 导出 SVG</button>
    </div>
    <div v-if="!series.length" class="empty-state">当前没有可绘制的分布。</div>
    <div v-else class="violin-scroll">
      <svg ref="svg" class="violin-plot" :viewBox="`0 0 ${width} ${height}`" role="img" :aria-label="title + '小提琴图'">
        <g v-for="(tick, index) in ticks" :key="index">
          <line class="violin-grid" :x1="plot.left" :x2="plot.right" :y1="y(tick)" :y2="y(tick)"/>
          <text class="violin-axis" :x="plot.left - 8" :y="y(tick) + 4" text-anchor="end">{{ number(tick) }}</text>
        </g>
        <text class="violin-axis" x="5" y="13">分数</text>
        <g v-for="(item, index) in series" :key="item.label" :aria-label="`${item.label}，${item.sampleCount} 个有效分数`">
          <title>{{ item.label }} · n={{ item.sampleCount }} · Q1 {{ number(item.q1) }} · 中位数 {{ number(item.median) }} · Q3 {{ number(item.q3) }}</title>
          <path v-if="shape(item, index)" class="violin-shape" :d="shape(item, index)"
            :fill="fillColor(index)" :stroke="fillColor(index)"/>
          <line v-if="item.min != null && item.max != null" class="violin-whisker"
            :x1="centerX(index)" :x2="centerX(index)" :y1="y(item.min)" :y2="y(item.max)"/>
          <rect v-if="item.q1 != null && item.q3 != null" class="violin-box"
            :x="centerX(index) - 7" :y="y(item.q3)" width="14" :height="Math.max(1, y(item.q1) - y(item.q3))"
            :stroke="fillColor(index)"/>
          <line v-if="item.median != null" class="violin-median"
            :x1="centerX(index) - 10" :x2="centerX(index) + 10" :y1="y(item.median)" :y2="y(item.median)"/>
          <circle v-if="item.median != null && !item.density.length" class="violin-dot"
            :cx="centerX(index)" :cy="y(item.median)" r="4"/>
          <text class="violin-label" :x="centerX(index)" :y="height - 27" text-anchor="middle">{{ clipped(item.label) }}</text>
          <text class="violin-n" :x="centerX(index)" :y="height - 11" text-anchor="middle">n={{ item.sampleCount }}</text>
        </g>
      </svg>
    </div>
    <p v-if="series.some(item => !item.density.length)" class="muted small violin-note">少于两个不同分数的运行以中位数标记显示，不估计小提琴形状。</p>
  </section>
</template>
