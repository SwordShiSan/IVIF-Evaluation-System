import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'
import { readFileSync } from 'node:fs'

const violinSpec = JSON.parse(readFileSync(new URL('./fixtures/ssim-violin.json', import.meta.url), 'utf8'))

const id = 'a'.repeat(32)
const row = (metric: string, mean: number) => ({ metric, mean, family: metric === 'niqe' ? 'iqa' : 'fusion',
  condition: '', device: 'cpu', planned_count: 80, success_count: 80, failed_count: 0, undefined_count: 0, infinite_count: 0, finite_count: 80 })
const rows = [row('ssim', .82), row('en', 6.8), row('niqe', 3.1)]
const run = { id, node_id: 'main', node_label: '实验节点', source: 'main', status: 'SUCCEEDED',
  created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:01:00Z', attempt_count: 1,
  dataset_id: 'fmb', scope: 'val', condition: null, model_id: 'pixel', model_name: '像素平均', device: 'cpu',
  planned_count: 80, task_protocol: null, result: { csv: ['summary.csv', 'samples.csv'], metric_status_counts: { ok: 240 } } }
const secondRun = { ...run, id: 'c'.repeat(32), model_id: 'ada', model_name: 'AdaFusion' }
const metrics = rows.map(item => ({ id: item.metric, family: item.family, higher_better: item.metric !== 'niqe' }))
const gpu = { device: 'cuda:0', gpu_uuid: 'GPU-1', name: 'RTX 3090', memory_used_mb: 2048, memory_total_mb: 24576,
  memory_free_mb: 22528, utilization_percent: 5, queued_runs: 0, running_runs: 0, cuda_healthy: true,
  status: 'available', recommendable: true, error: null, physical_index: 0 }
const gpus = Array.from({ length: 4 }, (_, index) => ({ ...gpu, device: 'cuda:' + index, physical_index: index }))
const chart = (kind: string) => ({ version: 1, kind, title: kind === 'violin' ? 'SSIM · 分布' : '指标图表',
  caption: '有限分数 n=80，越高越好。', stats: [{ label: '有效样本', value: 80 }, { label: '最小值', value: .66 },
    { label: '第一四分位', value: .78 }, { label: '中位数', value: .82 }, { label: '第三四分位', value: .86 }, { label: '最大值', value: .96 }],
  spec: kind === 'violin' ? violinSpec : { $schema: 'https://vega.github.io/schema/vega-lite/v5.json',
    background: 'white', width: 420, height: 250, data: { values: [
      { x: .75, y: 1 }, { x: .82, y: 3 }, { x: .9, y: 2 } ] },
    mark: { type: 'bar', color: '#27658A' }, encoding: {
      x: { field: 'x', type: 'quantitative', title: 'SSIM' }, y: { field: 'y', type: 'quantitative', title: '样本数' },
    } } })

async function mockWorkbench(page: Page, detection = false) {
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    const path = url.pathname
    const json = (value: unknown) => route.fulfill({ json: value })
    if (path === '/api/fleet/config') return json({ primary_node_id: 'main', nodes: [{ id: 'main', label: '实验节点', api_base: '', token: null }] })
    if (path === '/api/devices') return json({ node: { id: 'main', label: '实验节点' }, primary_node_id: 'main',
      devices: [{ device: 'cpu', name: 'CPU' }, gpu], gpu_issue: null, capabilities: { ai_sandbox: false },
      runtime: {}, catalog_digest: 'digest', gpu_telemetry: { captured_at: '2026-12-01T10:00:00Z', devices: gpus, issue: null } })
    if (path === '/api/datasets') return json({ datasets: [{ dataset_id: 'fmb', dataset_name: 'FMB', dataset_version: 'v1',
      default_scope: 'val', manifest_sha256: 'd', protocol: { allowed_metrics: ['fusion', 'iqa'], classes: [], ignore_ids: [] },
      scopes: { val: { planned_count: 3, paired_count: 3, annotated_count: 0, eligible_counts: {} } } }] })
    if (path === '/api/metrics') return json({ metrics })
    if (path === '/api/model-packages') return json({ models: [{ model_id: 'pixel', name: '像素平均', code_sha256: 'abc', capabilities: {} }] })
    if (path === '/api/runs/preview') return json({ preview_id: 'preview', manifest_sha256: 'd', planned_count: 3,
      device: 'cpu', metrics, skipped_metrics: {}, task_protocol: null, node: { id: 'main', label: '实验节点', runtime: {} } })
    if (path === '/api/runs' && route.request().method() === 'POST') return route.fulfill({ status: 202, json: { run_id: id } })
    if (path === '/api/runs') return json({ runs: [run, secondRun], sources: ['main'], has_more: false })
    if (path === '/api/run-comparisons') {
      const body = route.request().postDataJSON() as { metric: string; runs: { id: string }[] }
      const item = body.runs[0].id === id ? run : secondRun
      return json({ higher_better: true, runs: [{ ...item, row: rows.find(r => r.metric === body.metric),
        group: 'b'.repeat(64), rank: 1, reason: null, comparisons: [] }] })
    }
    if (path === '/api/visualizations/comparison') {
      const body = route.request().postDataJSON() as { kind: string }
      return json(chart(body.kind))
    }
    if (path === '/api/visualizations/figure') return route.fulfill({ contentType: 'image/svg+xml', body: '<svg/>' })
    if (path.endsWith('/summary')) return json({ ...run, rows, metrics,
      tasks: detection ? { detection: { class_rows: [
        { class_id: 0, class_name: '行人', target_count: 0, prediction_count: 0 },
        { class_id: 1, class_name: '车辆', target_count: 3, prediction_count: 2, tp: 2, ap50: .7 },
      ] } } : {},
      task_protocol: detection ? { classes: ['行人', '车辆'] } : null, manifest_sha256: 'd',
      dataset_version: 'v1', metric_runtime: {}, model_sha256: null, seed: 0, protocol_version: 1 })
    if (path.endsWith('/visualization')) return json(url.searchParams.get('kind') === 'overview'
      ? { version: 1, rows: rows.map(item => ({ ...item, group: 'b'.repeat(64), higher_better: true })) }
      : chart(url.searchParams.get('kind') || 'violin'))
    if (path.endsWith('/distribution')) return json({ metric: 'ssim', condition: '', higher_better: true, planned_count: 3,
      finite_count: 3, status_counts: { ok: 3 }, min: .75, q1: .78, median: .82, q3: .86, max: .9,
      bins: [], density: [], best_samples: [], worst_samples: [] })
    if (path.endsWith('/task-samples')) return json({ family: 'detection', total: 1,
      samples: [{ sample_key: 'fmb/v1/val/00043', sample_id: '00043', condition: null, status: 'ok' }] })
    if (path.endsWith('/evidence')) return json({ sample_key: 'fmb/v1/val/00043', sample_id: '00043',
      condition: null, task: 'detection', width: 8, height: 6, assets: {}, predictions: [], targets: [],
      matches: [], palette: {}, classes: ['车辆'], scores: [] })
    if (path.endsWith('/samples')) return json({ samples: [{ sample_key: 'fmb/v1/val/00043', sample_id: '00043',
      condition: '', metric: 'ssim', score: .82, status: 'ok', reason: '' }], total: 1 })
    if (path.endsWith('/visual-report') || path === '/api/visualizations/comparison-report') {
      const body = route.request().postDataJSON() as { format: string }
      if (body.format === 'pdf') return route.fulfill({ contentType: 'application/pdf', body: '%PDF-1.4\n%%EOF' })
      if (body.format === 'zip') return route.fulfill({ contentType: 'application/zip', body: 'PK-test' })
      return route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html><meta charset="utf-8"><h1>融合评测报告</h1>' })
    }
    if (path.endsWith('/figure')) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg"/>' })
    if (path === '/api/runs/' + id) return json(run)
    return route.fulfill({ status: 404, json: { error: '未模拟的接口 ' + path } })
  })
}

test('dashboard and three-step evaluation wizard work on desktop and mobile', async ({ page }) => {
  await mockWorkbench(page)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台概览' })).toBeVisible()
  await expect(page.getByText('RTX 3090').first()).toBeVisible()
  await expect(page.locator('.gpu-row')).toHaveCount(3)
  await page.getByRole('button', { name: '查看全部 4 张 GPU' }).click()
  await expect(page.locator('.gpu-row')).toHaveCount(4)
  await page.getByRole('button', { name: '收起 GPU 列表' }).click()
  await page.getByRole('link', { name: '新建评测' }).first().click()
  await page.getByLabel('模型版本').selectOption('pixel')
  await page.getByRole('button', { name: '下一步' }).click()
  await page.getByLabel('计算资源').selectOption('cpu')
  await page.getByRole('button', { name: '下一步' }).click()
  await page.getByRole('button', { name: '运行预检' }).click()
  await expect(page.getByTestId('preview-ready')).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: '展开导航' }).click()
  await expect(page.getByRole('link', { name: '运行记录' })).toBeVisible()
})

test('compares compatible runs, changes Ours and previews a comparison report', async ({ page }) => {
  await mockWorkbench(page)
  await page.goto('/compare')
  await expect(page.locator('.run-option')).toHaveCount(2)
  for (const option of await page.locator('.run-option input[type=checkbox]').all()) await option.check()
  await page.getByRole('button', { name: '比较 2 项运行' }).click()
  await expect(page.getByRole('heading', { name: '学术对比视图' })).toBeVisible()
  await page.getByRole('combobox', { name: 'Ours 基准' }).selectOption({ index: 1 })
  await page.getByRole('combobox', { name: '图形', exact: true }).selectOption('violin')
  await expect(page.locator('.chart-canvas svg').first()).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: '预览与导出报告' }).click()
  await expect(page.frameLocator('iframe[title="HTML 报告预览"]').getByRole('heading', { name: '融合评测报告' })).toBeVisible()
})

test('selects only supported detection IoU thresholds', async ({ page }) => {
  await mockWorkbench(page, true)
  await page.goto('/runs/main/main/' + id)
  const task = page.locator('#task-visuals')
  await task.getByLabel('图形').selectOption('pr')
  await expect(task.getByLabel('类别')).toHaveValue('1')
  await expect(task.getByLabel('IoU').locator('option')).toHaveCount(10)
  const request = page.waitForRequest(req => req.url().includes('/visualization?') && req.url().includes('iou=0.75')
    && req.url().includes('class_id=1'))
  await task.getByLabel('IoU').selectOption('0.75')
  await request
  await page.getByRole('button', { name: '加入报告', exact: true }).click()
  await expect(page.getByRole('button', { name: '移出报告', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('button', { name: '移出报告', exact: true }).click()
  await expect(page.getByRole('button', { name: '加入报告', exact: true })).toBeVisible()
})

test('renders an interactive chart and previews the actual report before download', async ({ page }) => {
  await mockWorkbench(page)
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/runs/main/main/' + id)
  await expect(page.getByRole('heading', { name: '评测概览' })).toBeVisible()
  await expect(page.locator('.chart-canvas svg').first()).toBeVisible({ timeout: 30_000 })
  if (process.env.IVIF_VISUAL_SCREENSHOTS) await page.screenshot({
    path: join(process.env.IVIF_VISUAL_SCREENSHOTS, 'result-visualization.png'), fullPage: true })
  await page.getByRole('combobox', { name: '图形', exact: true }).first().selectOption('histogram')
  await page.getByText('导出图', { exact: true }).first().click()
  const [figure] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'SVG 矢量图' }).click()])
  expect(figure.suggestedFilename()).toContain('.svg')
  await page.getByRole('button', { name: '预览与导出报告' }).click()
  await expect(page.frameLocator('iframe[title="HTML 报告预览"]').getByRole('heading', { name: '融合评测报告' })).toBeVisible()
  const [report] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: '下载当前报告' }).click()])
  expect(report.suggestedFilename()).toBe(id + '.html')
  await page.getByRole('combobox', { name: '报告格式', exact: true }).selectOption('pdf')
  await expect(page.locator('iframe[title="PDF 报告预览"]')).toBeVisible()
  const [bundle] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: '下载结果包' }).click()])
  expect(bundle.suggestedFilename()).toContain('-report.zip')
  expect(errors).toEqual([])
})
