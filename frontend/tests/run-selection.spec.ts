import { expect, test } from '@playwright/test'

const samples = Array.from({ length: 21 }, (_, index) => {
  const sampleId = String(index).padStart(5, '0')
  return {
    sample_id: sampleId,
    sample_key: `m3fd/val/${sampleId}`,
    condition: null,
    eligible_metrics: ['fusion', 'iqa', 'detection'],
  }
})

test('keeps full-range and cross-page subset selection distinct on desktop and mobile', async ({ page }) => {
  const previews: Record<string, unknown>[] = []
  await page.route('**/api/datasets', route => route.fulfill({ json: { datasets: [{
    dataset_id: 'm3fd', dataset_version: 'test', default_scope: 'val', manifest_sha256: 'a'.repeat(64),
    deployed_only: true,
    protocol: { allowed_metrics: ['fusion', 'iqa', 'detection'], classes: ['Person'], ignore_ids: [] },
    scopes: { val: { planned_count: 21, deployed_count: 21, deployment_complete: true,
      paired_count: 21, annotated_count: 21, eligible_counts: { fusion: 21, iqa: 21, detection: 21 } } },
  }] } }))
  await page.route('**/api/metrics', route => route.fulfill({ json: { metrics: [
    { id: 'en', family: 'fusion', higher_better: true },
    { id: 'niqe', family: 'iqa', higher_better: false },
    { id: 'map50', family: 'detection', higher_better: true },
  ] } }))
  await page.route('**/api/model-packages', route => route.fulfill({ json: { models: [{
    model_id: 'pixel-average-v1', name: '像素平均', code_sha256: 'b'.repeat(64), weight_sha256: null,
    capabilities: { inputs: ['infrared', 'visible'], artifacts: ['fused_image'] },
  }] } }))
  await page.route('**/api/runs?limit=3', route => route.fulfill({ json: { runs: [], sources: [], has_more: false } }))
  await page.route('**/api/devices', route => route.fulfill({ json: {
    devices: [{ device: 'cpu', name: 'CPU' }, { device: 'cuda:8', name: 'NVIDIA GPU 8' }], gpu_issue: null,
  } }))
  await page.route('**/api/datasets/m3fd/samples?*', async route => {
    const url = new URL(route.request().url())
    const offset = Number(url.searchParams.get('offset') || 0)
    const limit = Number(url.searchParams.get('limit') || 20)
    await route.fulfill({ json: { samples: samples.slice(offset, offset + limit), total: samples.length } })
  })
  await page.route('**/api/datasets/**/preview*', route => route.fulfill({
    status: 200, contentType: 'image/jpeg', body: Buffer.from([0xff, 0xd8, 0xff, 0xd9]),
  }))
  await page.route('**/api/runs/preview', async route => {
    const body = route.request().postDataJSON() as Record<string, unknown>
    previews.push(body)
    await route.fulfill({ json: {
      preview_id: `preview-${previews.length}`, manifest_sha256: 'a'.repeat(64),
      planned_count: body.selection_mode === 'selected' ? (body.sample_keys as string[]).length : 21,
      device: body.device, task_protocol: null, skipped_metrics: {},
      metrics: [{ id: 'en', family: 'fusion' }, { id: 'niqe', family: 'iqa' }, { id: 'map50', family: 'detection' }],
    } })
  })

  await page.goto('/new')
  await page.getByLabel('模型版本').selectOption('pixel-average-v1')
  await page.getByLabel('样本选择').selectOption('selected')
  await page.getByRole('checkbox', { name: '选择样本 00000' }).check()
  await page.getByRole('button', { name: '下页' }).click()
  await page.getByRole('checkbox', { name: '选择样本 00020' }).check()
  await expect(page.getByText('已选 2 张').first()).toBeVisible()

  await page.setViewportSize({ width: 390, height: 844 })
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
  expect(overflow).toBe(false)

  await page.getByRole('button', { name: '清除已选' }).click()
  await expect(page.getByText('已选 0 张').first()).toBeVisible()
  await expect(page.getByRole('button', { name: '运行预检' })).toBeDisabled()
  await page.getByRole('checkbox', { name: '选择样本 00020' }).check()
  await expect(page.getByText('已选 1 张').first()).toBeVisible()

  await page.getByLabel('样本选择').selectOption('all')
  await expect(page.getByText('已选 0 张').first()).not.toBeVisible()
  await page.getByRole('button', { name: '运行预检' }).click()
  await expect(page.getByTestId('preview-ready')).toBeVisible()
  expect(previews[0]).toMatchObject({ selection_mode: 'all', device: 'cpu' })
  expect(previews[0]).not.toHaveProperty('sample_keys')

  await page.getByLabel('样本选择').selectOption('selected')
  const preflight = page.getByRole('button', { name: '运行预检' })
  await expect(preflight).toBeDisabled()
  await page.getByRole('checkbox', { name: '选择样本 00020' }).check()
  await page.getByLabel('运行设备').selectOption('cuda:8')
  await preflight.click()
  await expect(page.getByTestId('preview-ready')).toBeVisible()
  expect(previews[1]).toMatchObject({
    selection_mode: 'selected', sample_keys: ['m3fd/val/00020'], device: 'cuda:8',
  })
})

test('downloads a complete result package from run details', async ({ page }) => {
  const run = {
    id: 'package-run', source: 'main', status: 'SUCCEEDED', created_at: '2026-12-04T00:00:00Z',
    updated_at: '2026-12-04T00:01:00Z', attempt_count: 1, dataset_id: 'm3fd', scope: 'val',
    condition: null, model_id: 'pixel-average-v1', model_name: '像素平均', device: 'cpu',
    planned_count: 1, task_protocol: null,
    result: { csv: ['samples.csv', 'summary.csv'], metric_status_counts: { ok: 2 } },
  }
  const summary = {
    ...run, rows: [{ metric: 'en', family: 'fusion', condition: '', device: 'cpu', mean: 1.2,
      planned_count: 1, success_count: 1, failed_count: 0, undefined_count: 0, infinite_count: 0, finite_count: 1 }],
    tasks: {}, metrics: [{ id: 'en', family: 'fusion', higher_better: true }],
    manifest_sha256: 'a'.repeat(64), dataset_version: 'test', seed: 12345,
    metric_runtime: { en: 'numpy' }, model_sha256: null, protocol_version: 3,
  }
  let requested: unknown
  await page.route('**/api/runs/package-run?source=main', route => route.fulfill({ json: run }))
  await page.route('**/api/runs/package-run/summary?source=main', route => route.fulfill({ json: summary }))
  await page.route('**/api/runs/package-run/package?source=main', async route => {
    requested = route.request().postDataJSON()
    await route.fulfill({ status: 200, contentType: 'application/zip', body: Buffer.from('PK\u0003\u0004test') })
  })

  await page.goto('/runs/main/package-run')
  await expect(page.getByRole('button', { name: '完整结果 ZIP' })).toHaveCount(1)
  const [download] = await Promise.all([
    page.waitForEvent('download'), page.getByRole('button', { name: '完整结果 ZIP' }).click(),
  ])
  expect(download.suggestedFilename()).toBe('package-run-results.zip')
  expect(requested).toEqual({ sample_keys: [] })
})
