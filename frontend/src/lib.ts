export type Status = 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'PARTIAL' | 'FAILED'
export type Family = 'fusion' | 'iqa' | 'detection' | 'segmentation'

export interface Metric {
  id: string
  family: Family
  higher_better: boolean
}

export interface Scope {
  planned_count: number
  deployed_count?: number
  deployment_complete?: boolean
  paired_count: number
  annotated_count: number
  eligible_counts: Record<string, number>
  conditions?: Record<string, Scope>
}

export interface Dataset {
  deployed_only?: boolean
  dataset_id: string
  dataset_version: string
  default_scope: string
  manifest_sha256: string
  protocol: { allowed_metrics: Family[]; classes: string[]; ignore_ids: number[] }
  scopes: Record<string, Scope>
}

export interface SampleRef {
  sample_id: string
  sample_key: string
  condition: string | null
  eligible_metrics: Family[]
}

export interface Model {
  model_id: string
  name: string
  kind?: 'detection' | 'segmentation'
  code_sha256: string
  weight_sha256: string | null
  capabilities: {
    inputs?: string[]
    artifacts?: string[]
    contexts?: { id: string; dataset_id: string; inputs: string[]; artifacts: string[]; classes: string[] }[]
  }
}

export interface Protocol {
  source: 'native' | 'cascade'
  weight_source?: 'default' | 'user'
  weight_sha256: string | null
  config_sha256?: string
  classes: string[]
  exclude_from_mean: number[]
  ignore_ids: number[]
  device?: string
}

export interface Preview {
  preview_id: string
  manifest_sha256: string
  planned_count: number
  device: string
  task_protocol: Protocol | null
  skipped_metrics: Record<string, string>
  metrics: Metric[]
}

export interface Run {
  id: string
  source: string
  status: Status
  created_at: string
  updated_at: string
  attempt_count: number
  attempt_started_at?: string | null
  lease_expires_at?: string | null
  last_error?: string | null
  worker_id?: string | null
  purpose?: 'evaluation' | 'acceptance' | 'historical'
  progress?: { stage: string; label: string; phase_index: number; phase_count: number; updated_at: string } | null
  dataset_id: string
  scope: string
  condition: string | null
  model_id: string
  model_name: string
  device: string
  planned_count: number
  task_protocol: Protocol | null
  result: { csv?: string[]; metric_status_counts?: Record<string, number>; error?: string;
    output_directory?: string } | null
}

export interface ScoreDistribution {
  metric: string
  condition: string
  higher_better: boolean
  planned_count: number
  finite_count: number
  status_counts: Record<string, number>
  min: number | null
  q1: number | null
  median: number | null
  q3: number | null
  max: number | null
  bins: { start: number; end: number; count: number }[]
  density: { score: number; relative_density: number }[]
  best_samples: { sample_key: string; sample_id: string; score: number; condition: string }[]
  worst_samples: { sample_key: string; sample_id: string; score: number; condition: string }[]
}

export interface TaskSamples {
  family: 'detection' | 'segmentation'
  samples: { sample_key: string; sample_id: string; condition: string | null; status: string }[]
  total: number
}

export interface PrecisionRecallCurve {
  class_id: number
  class_name: string
  iou_threshold: number
  points: { rank: number; score: number; precision: number; recall: number }[]
}

export interface MetricRow {
  metric: string
  family: Family
  condition: string
  device: string
  mean: number | null
  planned_count: number
  success_count: number
  failed_count: number
  undefined_count: number
  infinite_count: number
  finite_count: number
  target_count?: number
  valid_pixels?: number
  evaluated_count?: number
  scored_class_count?: number
}

export interface SampleScore {
  sample_key: string
  sample_id: string
  condition: string
  metric: string
  score: number | null
  status: string
  reason: string
}

export interface TaskResult {
  class_rows: Record<string, string | number | boolean | null>[]
  confusion_matrix?: number[][]
}

export interface Summary extends Run {
  rows: MetricRow[]
  tasks: Partial<Record<Family, TaskResult>>
  metrics: Metric[]
  manifest_sha256: string
  dataset_version: string
  metric_runtime: Record<string, string>
  model_sha256: string | null
  seed: number
  protocol_version: number
}

export interface Box {
  class_id: number
  xyxy: [number, number, number, number]
  score?: number
}

export interface Evidence {
  sample_id: string
  sample_key: string
  condition: string | null
  task: '' | 'detection' | 'segmentation'
  width: number
  height: number
  assets: Record<string, { status: string; error?: string }>
  predictions: Box[]
  targets: Box[]
  matches: { status: string; target_index: string; prediction_index: string; iou: string }[]
  palette: Record<string, string>
  classes: string[]
  scores: SampleScore[]
}

export interface RunPage {
  runs: Run[]
  sources: string[]
  has_more: boolean
}

export interface ComparedRun {
  id: string
  source: string
  model_name: string
  dataset_id: string
  scope: string
  condition: string | null
  task_protocol: Protocol | null
  row: MetricRow | null
  rank: number | null
  group: string | null
  reason: string | null
  comparisons: { id: string; source: string; reason: string }[]
}

export class ApiError extends Error {
  constructor(message: string, readonly details: Record<string, unknown>) {
    super(message)
  }
}

export async function send(url: string, options?: RequestInit) {
  const response = await fetch(url, options)
  if (!response.ok) {
    const details = await response.json().catch(() => ({}))
    throw new ApiError(details.error || `请求失败（${response.status}）`, details)
  }
  return response
}

export async function api<T>(url: string, options?: RequestInit): Promise<T> {
  return (await send(url, options)).json() as Promise<T>
}

export function post(data: unknown, headers: Record<string, string> = {}): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(data) }
}

export function query(path: string, filters: Record<string, string | number | undefined>) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined) params.set(key, String(value))
  }
  return params.size ? `${path}?${params.toString()}` : path
}

export function runApi(run: Pick<Run, 'id' | 'source'>, suffix = '', filters = {}) {
  return query(`/api/runs/${encodeURIComponent(run.id)}${suffix}`, { source: run.source, ...filters })
}

export const runPath = (run: Pick<Run, 'id' | 'source'>) => `/runs/${run.source}/${run.id}`
export const statusName: Record<string, string> = {
  QUEUED: '排队中', RUNNING: '执行中', SUCCEEDED: '已完成', PARTIAL: '部分完成', FAILED: '失败',
  ok: '成功', failed: '失败', undefined: '未定义', positive_infinity: '正无穷', negative_infinity: '负无穷',
}
export const familyName: Record<Family, string> = { fusion: '融合指标', iqa: '图像质量', detection: '目标检测', segmentation: '语义分割' }
export const datasetsName: Record<string, string> = { m3fd: 'M3FD', llvip: 'LLVIP', fmb: 'FMB', msrs: 'MSRS', 'ddl-12': 'DDL-12' }
export const metricName = (id: string) => ({ map50: 'mAP@0.50', map50_95: 'mAP@0.50:0.95', miou: 'mIoU', qabf: 'Qabf' })[id] || id.toUpperCase()
export const sourceName = (value: string) => value === 'main' ? '主目录' : value
export const taskName = (p: Protocol | null) => p?.source === 'native' ? '原生输出' : p?.source === 'cascade' ? '级联评测' : '融合与 IQA'
export const weightName = (p: Protocol | null) => p?.source === 'native' ? '原生权重' : p?.weight_source === 'user' ? '用户权重' : p?.weight_source === 'default' ? '默认权重' : '—'
export const number = (value: number | null | undefined) => value == null ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: 6, useGrouping: false })
export const date = (value: string) => new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
export const errorText = (error: unknown) => error instanceof Error ? error.message : String(error)
