import type { TopLevelSpec } from 'vega-lite'
import { send } from './lib'

export interface ChartOptions {
  kind: 'violin' | 'histogram' | 'scatter' | 'classes' | 'confusion' | 'pr' | 'bars' | 'matrix'
  metric?: string
  y_metric?: string
  condition?: string
  family?: string
  field?: string
  normalized?: boolean
  class_id?: number
  iou?: number
  group?: string
}

export interface VisualChart {
  version: number
  kind: string
  title: string
  caption: string
  spec: TopLevelSpec
  stats?: { label: string; value: number | null }[]
}

export interface VisualRow {
  metric: string
  family: string
  mean: number | null
  higher_better: boolean
  group: string | null
  comparison_reason: string | null
  success_count: number
  planned_count: number
}

export interface VisualEntry {
  label: string
  info: { id: string; source: string; node: string; dataset: string; scope: string; device: string }
  rows: VisualRow[]
  distribution?: {
    min: number | null; q1: number | null; median: number | null; q3: number | null; max: number | null
    n: number; density: { score: number; relative_density: number }[]
  }
}

export interface VisualEvidence {
  title: string
  images: { title: string; base64: string }[]
}

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export async function saveResponse(url: string, filename: string, options?: RequestInit) {
  saveBlob(await (await send(url, options)).blob(), filename)
}
