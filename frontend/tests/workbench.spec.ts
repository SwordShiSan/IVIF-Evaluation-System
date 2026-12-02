import { expect, test } from '@playwright/test'
import { readFile, mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const nativeFmb = '42e61557732c40e8b9a4328b1930e7b1'
const cascadeFmb = '63e6a646a72e46deaf749577021d2297'
const cascadeMsrs = '1a08eb7a2280441e9f0247d12d4d67ea'
const cascadeM3fd = '4f20281ad9e041c28712c0685a9f891e'
const selectedM3fd = '04bae4a924c445c1aa8c9c2adf37115e'
const archivedDdl = 'bd6bb4d35d8040c89883f35fc1a7ee3c'

test('registers, preflights, submits and verifies a real CPU cascade', async ({ page }) => {
  await page.goto('/new')
  await expect(page.getByRole('button', { name: 'M3FD', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '登记模型' }).click()
  await page.getByLabel('显示名称').fill('像素平均 · 工作台验收')
  await page.getByLabel('模型包目录').fill('pixel_average')
  await page.getByRole('button', { name: '保存模型版本' }).click()
  await expect(page.getByText('已登记 像素平均 · 工作台验收', { exact: false })).toBeVisible({ timeout: 60_000 })

  await page.getByLabel('样本选择', { exact: true }).selectOption({ label: '查看并选择样本' })
  const find = page.getByLabel('搜索样本编号')
  for (const sample of ['00048', '00736']) {
    await find.fill(sample)
    await page.getByRole('checkbox', { name: sample, exact: true }).check()
  }
  await page.getByText('指标与随机种子', { exact: true }).click()
  await page.getByRole('checkbox', { name: '自动选择可评测指标' }).uncheck()
  const metrics = page.locator('.metric-options input')
  for (const checkbox of await metrics.all()) {
    const value = await checkbox.getAttribute('value')
    if (value !== 'en' && value !== 'map50') await checkbox.uncheck()
  }

  const previewResponse = page.waitForResponse(response => response.url().endsWith('/api/runs/preview') && response.request().method() === 'POST')
  await page.getByRole('button', { name: '运行预检' }).click()
  const preview = await (await previewResponse).json()
  await expect(page.getByTestId('preview-ready')).toContainText('级联评测 · 默认权重')
  expect(preview.planned_count).toBe(2)
  if (process.env.IVIF_EVIDENCE_DIR) {
    await mkdir(process.env.IVIF_EVIDENCE_DIR, { recursive: true })
    await page.evaluate(() => window.scrollTo(0, 0))
    await page.screenshot({ path: join(process.env.IVIF_EVIDENCE_DIR, '预检.png'), fullPage: true })
  }

  const submittedResponse = page.waitForResponse(response => response.url().endsWith('/api/runs') && response.request().method() === 'POST')
  await page.getByRole('button', { name: '提交评测' }).click()
  const submission = await submittedResponse
  const first = await submission.json()
  await expect(page).toHaveURL(new RegExp('/runs/main/' + first.run_id))
  const repeated = await page.request.post('/api/runs', {
    headers: { 'Idempotency-Key': (await submission.request().allHeaders())['idempotency-key'] },
    data: { preview_id: preview.preview_id },
  })
  expect(repeated.status()).toBe(202)
  expect((await repeated.json()).run_id).toBe(first.run_id)
  await expect(page.getByText('已完成', { exact: true })).toBeVisible({ timeout: 100_000 })
  await page.getByRole('button', { name: '目标检测', exact: true }).click()
  await page.getByRole('button', { name: '查看 mAP@0.50 样本' }).click()
  await page.getByRole('button', { name: '00048', exact: true }).click()
  await expect(page.getByRole('heading', { name: '样本证据 · 00048' })).toBeVisible()
  await expect(page.getByLabel('真值框', { exact: false })).toBeChecked()
  const summary = await (await page.request.get('/api/runs/' + first.run_id + '/summary')).json()
  expect(summary.rows.find((row: { metric: string }) => row.metric === 'map50').target_count).toBe(11)
  console.log('CPU browser run:', first.run_id)
})

test('explains the LLVIP default weight gap and allows a fusion-only preview', async ({ page }) => {
  await page.goto('/new')
  const models = await (await page.request.get('/api/model-packages')).json()
  const model = models.models.find((item: { name: string }) => item.name === '像素平均 · 工作台验收')
  await page.getByRole('button', { name: 'LLVIP', exact: true }).click()
  await page.getByLabel('模型版本').selectOption(model.model_id)
  await page.getByLabel('测试范围').selectOption('test')
  await page.getByText('指标与随机种子', { exact: true }).click()
  await page.getByRole('checkbox', { name: '自动选择可评测指标' }).uncheck()
  for (const checkbox of await page.locator('.metric-options input').all()) {
    const value = await checkbox.getAttribute('value')
    if (value !== 'en' && value !== 'map50') await checkbox.uncheck()
  }
  await page.getByRole('button', { name: '运行预检' }).click()
  await expect(page.getByText('mAP@0.50 · No default detection weight is registered for llvip')).toBeVisible()
  await page.getByRole('checkbox', { name: 'mAP@0.50', exact: true }).uncheck()
  await page.getByRole('button', { name: '运行预检' }).click()
  await expect(page.getByTestId('preview-ready')).toContainText('1 项指标')
})

test('reads archives, toggles evidence and exports an offline report', async ({ page, context }, testInfo) => {
  const catalog = await (await page.request.get('/api/datasets/ddl-12/samples?scope=test&q=010167')).json()
  const sameStem = catalog.samples.filter((sample: { sample_id: string }) => sample.sample_id === '010167')
  expect(sameStem.length).toBeGreaterThan(1)
  expect(new Set(sameStem.map((sample: { sample_key: string }) => sample.sample_key)).size).toBe(sameStem.length)
  await page.goto('/runs/phase-2/' + archivedDdl)
  await page.getByLabel('退化条件').selectOption('llsn')
  await page.getByRole('button', { name: '查看 NIQE 样本' }).click()
  await expect(page.getByRole('button', { name: '010167', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '010189', exact: true })).toBeVisible()

  await page.goto('/runs/phase-3/' + nativeFmb)
  await expect(page.getByText('原生输出', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '语义分割', exact: true }).click()
  await expect(page.getByText('排除类别 Bicycle', { exact: false })).toBeVisible()

  await page.goto('/runs/phase-4/' + cascadeM3fd)
  await page.getByRole('button', { name: '目标检测', exact: true }).click()
  await page.getByRole('button', { name: '查看 mAP@0.50 样本' }).click()
  await page.getByRole('button', { name: '00048', exact: true }).click()
  await expect(page.getByRole('heading', { name: '样本证据 · 00048' })).toBeVisible()
  await page.getByRole('button', { name: '放大' }).click()
  await expect(page.getByLabel('缩放比例')).toHaveText('150%')
  await page.locator('.viewport').first().focus()
  await page.keyboard.press('ArrowRight')
  const transforms = await page.locator('.view-layer').evaluateAll(nodes => nodes.map(node => (node as HTMLElement).style.transform))
  expect(new Set(transforms).size).toBe(1)
  expect(transforms[0]).toContain('translate(5%')
  await page.getByRole('checkbox', { name: '标记 TP / FP / FN' }).check()
  await expect(page.locator('.box span').first()).toBeVisible()

  await page.goto('/runs/phase-4/' + cascadeMsrs)
  await page.getByRole('button', { name: '语义分割', exact: true }).click()
  await expect(page.locator('tbody').nth(1).getByRole('row')).toHaveCount(9)

  await page.goto('/runs/phase-4/' + cascadeFmb)
  await page.getByRole('button', { name: '语义分割', exact: true }).click()
  await expect(page.getByRole('cell', { name: '0.520678', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '查看 mIoU 样本' }).click()
  await page.getByRole('button', { name: '00043', exact: true }).click()
  await expect(page.getByRole('heading', { name: '样本证据 · 00043' })).toBeVisible()
  await page.getByLabel('分割叠加').selectOption('label')
  await expect(page.getByAltText('真值掩码')).toBeVisible()
  await page.getByRole('checkbox', { name: /在 HTML 中包含样本 00043/ }).check()
  const frozen = '/api/runs/' + cascadeFmb
  const summary = await (await page.request.get(frozen + '/summary?source=phase-4')).json()
  const config = await (await page.request.get(frozen + '/snapshot?source=phase-4')).json()
  const csv = await (await page.request.get(frozen + '/csv/summary?source=phase-4')).text()
  const table = csv.trimEnd().split(/\r?\n/).map(row => row.split(','))
  const [header, ...rows] = table
  for (const [index, row] of rows.entries()) {
    const expected = summary.rows[index]
    expect(row[header.indexOf('metric')]).toBe(expected.metric)
    expect(Number(row[header.indexOf('mean')])).toBe(expected.mean)
    expect(Number(row[header.indexOf('planned_count')])).toBe(config.samples.length)
    expect(Number(row[header.indexOf('success_count')])).toBe(expected.success_count)
  }
  const [archive] = await Promise.all([
    page.waitForEvent('download'), page.getByRole('button', { name: '下载 HTML' }).click(),
  ])
  const directory = process.env.IVIF_EVIDENCE_DIR || testInfo.outputDir
  await mkdir(directory, { recursive: true })
  if (process.env.IVIF_EVIDENCE_DIR) {
    await page.evaluate(() => window.scrollTo(0, 0))
    await page.screenshot({ path: join(directory, '分割证据.png'), fullPage: true })
  }
  const output = join(directory, 'fmb-offline-report.html')
  await archive.saveAs(output)
  const raw = await readFile(output, 'utf8')
  expect(raw).toContain('0.520677663295628')
  expect(raw).toContain('960000')
  expect(raw.match(/src="data:image\/png;base64,/g)).toHaveLength(5)
  await context.setOffline(true)
  await page.goto(pathToFileURL(output).href)
  await expect(page.getByRole('heading', { name: '样本证据' })).toBeVisible()
  const reportRows = await page.locator('table').first().locator('tbody tr').evaluateAll(rows =>
    rows.map(row => Array.from((row as HTMLTableRowElement).cells, cell => cell.textContent?.trim())))
  expect(reportRows).toHaveLength(summary.rows.length)
  for (const [index, cells] of reportRows.entries()) {
    const expected = summary.rows[index]
    expect(cells[0]).toBe(expected.metric)
    expect(Number(cells[2])).toBe(expected.mean)
    expect(cells[3]).toBe(expected.success_count + ' / ' + expected.planned_count)
    expect(cells[4]).toBe(String(expected.failed_count))
  }
  await expect.poll(() => page.locator('img').evaluateAll(images =>
    images.every(image => (image as HTMLImageElement).complete && (image as HTMLImageElement).naturalWidth > 0))).toBe(true)
})

test('ranks compatible runs and keeps navigation usable on a narrow screen', async ({ page }) => {
  await page.goto('/compare')
  await page.getByLabel('数据集', { exact: true }).selectOption('m3fd')
  for (const id of [cascadeM3fd, selectedM3fd]) {
    await page.locator('.run-option').filter({ hasText: id.slice(0, 8) }).getByRole('checkbox').check()
  }
  await page.getByLabel('指标', { exact: true }).selectOption('map50')
  await page.getByRole('button', { name: '比较 2 项运行' }).click()
  await expect(page.getByText('第 1 名', { exact: true })).toHaveCount(2)
  const comparison = await (await page.request.post('/api/run-comparisons', { data: {
    metric: 'miou', runs: [{ id: nativeFmb, source: 'phase-3' }, { id: cascadeFmb, source: 'phase-4' }],
  } })).json()
  expect(comparison.runs.map((run: { rank: number | null }) => run.rank)).toEqual([null, null])
  expect(comparison.runs[0].comparisons[0].reason).toContain('原生与级联')

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/runs')
  await expect(page.getByRole('heading', { name: '运行记录' })).toBeVisible()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: '跳转到主要内容' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('main')).toBeFocused()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  await expect(page.locator('.history-table tbody .pill').first()).toBeVisible()
  if (process.env.IVIF_EVIDENCE_DIR) {
    await page.locator('main').evaluate(element => element.blur())
    await page.screenshot({ path: join(process.env.IVIF_EVIDENCE_DIR, '窄屏运行记录.png'), fullPage: true })
  }
})
