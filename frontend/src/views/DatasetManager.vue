<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, Database, Plus, RefreshCw, Send } from 'lucide-vue-next'
import { api, errorText, post } from '../lib'

type Directory = { name: string; relative_path: string }
type Scope = { scope: string; condition: string; infrared_dir: string; visible_dir: string; label_dir: string }
type CatalogItem = { dataset_id: string; version: string; status: string; manifest_sha256: string; source?: Record<string, unknown>; cleaning_report?: Record<string, unknown>; legacy?: boolean; protocol?: { allowed_metrics?: string[] }; scopes?: Record<string, unknown> }
type Job = { id: string; kind: string; status: string; result?: { error?: string; publishable?: boolean; dataset_id?: string; dataset_version?: string; issue_count?: number; unresolved_issue_count?: number; excluded_count?: number; sample_counts?: Record<string, number>; issues?: { scope?: string; sample_id?: string; asset?: string; code: string; message: string }[]; issues_truncated?: number; report_path?: string; manifest_sha256?: string; cleaning_report?: string } }

const directories = ref<Directory[]>([])
const published = ref<CatalogItem[]>([])
const legacy = ref<CatalogItem[]>([])
const scopes = ref<Scope[]>([{ scope: 'test', condition: '', infrared_dir: 'test/inf', visible_dir: 'test/vis', label_dir: '' }])
const datasetId = ref('')
const name = ref('')
const sourceDir = ref('')
const sourceUrl = ref('')
const useTerms = ref('')
const lineage = ref('')
const labelFormat = ref('')
const classesText = ref('')
const ignoreIdsText = ref('')
const metricFamilies = ref(['fusion', 'iqa'])
const exclusionsText = ref('[]')
const job = ref<Job>()
const loading = ref(true)
const sending = ref(false)
const error = ref('')
const busy = computed(() => sending.value || ['QUEUED', 'RUNNING'].includes(job.value?.status || ''))
let timer: ReturnType<typeof setTimeout> | undefined
let alive = true

onBeforeUnmount(() => { alive = false; clearTimeout(timer) })
onMounted(async () => { await Promise.all([loadCatalog(), loadDirectories()]) })

async function loadCatalog() {
  loading.value = true
  try {
    const result = await api<{ datasets: CatalogItem[]; legacy: CatalogItem[] }>('/api/admin/datasets')
    published.value = result.datasets
    legacy.value = result.legacy
  } catch (cause) { error.value = errorText(cause) }
  finally { loading.value = false }
}

async function loadDirectories() {
  try {
    directories.value = (await api<{ directories: Directory[] }>('/api/admin/staging-directories')).directories
    if (!sourceDir.value && directories.value.length) sourceDir.value = directories.value[0].relative_path
  } catch (cause) { error.value = errorText(cause) }
}

function addScope() { scopes.value.push({ scope: 'test', condition: '', infrared_dir: 'test/inf', visible_dir: 'test/vis', label_dir: '' }) }
function classes() { return classesText.value.split(/[\r\n,]+/).map(value => value.trim()).filter(Boolean) }
function ignoreIds() { return ignoreIdsText.value.split(/[,\s]+/).filter(Boolean).map(Number) }

function config() {
  let exclusions: unknown
  try { exclusions = JSON.parse(exclusionsText.value || '[]') }
  catch { throw new Error('样本排除必须是合法 JSON 列表') }
  return {
    dataset_id: datasetId.value.trim().toLowerCase(), name: name.value.trim(), source_dir: sourceDir.value,
    source_url: sourceUrl.value.trim(), use_terms: useTerms.value.trim(),
    lineage: lineage.value.split(/[\r\n,]+/).map(value => value.trim()).filter(Boolean),
    protocol: { allowed_metrics: metricFamilies.value, label_format: labelFormat.value || null,
      classes: labelFormat.value ? classes() : [], ignore_ids: labelFormat.value === 'mask' ? ignoreIds() : [] },
    default_scope: scopes.value[0]?.scope || 'test',
    scopes: scopes.value.map(scope => ({ ...scope, condition: scope.condition || null,
      label_dir: labelFormat.value ? scope.label_dir : null })),
    exclusions,
  }
}

async function submit() {
  error.value = ''
  sending.value = true
  try {
    job.value = await api<Job>('/api/admin/dataset-imports', post(config()))
    if (job.value) void poll(job.value.id)
  } catch (cause) { error.value = errorText(cause) }
  finally { sending.value = false }
}

async function publish() {
  if (!job.value) return
  error.value = ''
  sending.value = true
  try {
    job.value = await api<Job>(`/api/admin/dataset-imports/${job.value.id}/publish`, post({}))
    if (job.value) void poll(job.value.id)
  } catch (cause) { error.value = errorText(cause) }
  finally { sending.value = false }
}

async function poll(id: string) {
  if (!alive) return
  try {
    job.value = await api<Job>(`/api/admin/dataset-imports/${id}`)
    if (['QUEUED', 'RUNNING'].includes(job.value.status) && alive) timer = setTimeout(() => void poll(id), 1500)
    if (job.value.status === 'SUCCEEDED' && job.value.result?.cleaning_report) await loadCatalog()
  } catch (cause) { error.value = errorText(cause) }
}

async function retire(row: CatalogItem) {
  error.value = ''
  try {
    await api(`/api/admin/datasets/${encodeURIComponent(row.dataset_id)}/versions/${encodeURIComponent(row.version)}/retire`, post({}))
    await loadCatalog()
  } catch (cause) { error.value = errorText(cause) }
}

async function republish(row: CatalogItem) {
  error.value = ''
  try {
    await api(`/api/admin/datasets/${encodeURIComponent(row.dataset_id)}/versions/${encodeURIComponent(row.version)}/publish`, post({}))
    await loadCatalog()
  } catch (cause) { error.value = errorText(cause) }
}

function issueText(item: NonNullable<Job['result']>['issues'] extends (infer T)[] | undefined ? T : never) {
  return [item.scope, item.sample_id, item.code, item.message].filter(Boolean).join(' · ')
}
</script>

<template>
  <div class="page-heading">
    <div><h1>数据集管理</h1><p>从共享暂存目录导入测试数据，先检查配对、标签和评测范围，再发布到评测目录。</p></div>
    <button class="button outline" :disabled="loading" @click="loadCatalog(); loadDirectories()"><RefreshCw :size="16"/> 刷新目录</button>
  </div>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p>

  <section class="card">
    <div class="section-heading"><div class="section-icon"><Database :size="18"/></div><div><h2>导入测试数据集</h2><p class="muted">数据文件需要先放到服务器配置的共享暂存目录；网页表单只传配置。</p></div></div>
    <ol class="run-steps"><li><span>1</span>选择源目录并填写来源</li><li><span>2</span>声明范围和标签协议</li><li><span>3</span>验证后发布</li></ol>
    <form class="manager-form" @submit.prevent="submit">
      <div class="fields">
        <label>数据集 ID<input v-model.trim="datasetId" required maxlength="60" placeholder="例如 roadscene"></label>
        <label>显示名称<input v-model.trim="name" required maxlength="100" placeholder="例如 RoadScene"></label>
        <label>暂存目录<select v-model="sourceDir" required><option value="" disabled>选择暂存目录</option><option v-for="item in directories" :key="item.relative_path" :value="item.relative_path">{{ item.name }}</option></select></label>
        <label>来源页面或 DOI<input v-model.trim="sourceUrl" required placeholder="https://… 或 doi:…"></label>
      </div>
      <label>使用条件或授权说明<input v-model.trim="useTerms" required maxlength="512" placeholder="按发布方说明填写，仅记录可核验的条件"></label>
      <details><summary>数据来源关系与清洗设置</summary>
        <label>母集或衍生来源，每行一项<textarea v-model="lineage" rows="2" placeholder="例如 M3FD"></textarea></label>
        <label>显式排除样本（JSON，可留空）<textarea v-model="exclusionsText" rows="3" placeholder='[{"scope":"test","sample_id":"001","reason":"发布方标记损坏"}]'></textarea></label>
      </details>
      <fieldset>
        <legend>任务标签协议</legend>
        <label>标签格式<select v-model="labelFormat"><option value="">无任务标签（融合与 IQA）</option><option value="yolo">YOLO 检测框</option><option value="mask">单通道分割掩码</option></select></label>
        <template v-if="labelFormat">
          <label>有序类别，每行一个类别<textarea v-model="classesText" required rows="4" placeholder="class_0&#10;class_1"></textarea></label>
          <label v-if="labelFormat === 'mask'">忽略类别 ID<input v-model="ignoreIdsText" placeholder="255"></label>
          <p class="muted">检测标签按 YOLO txt 解析；分割标签为单通道 PNG。没有兼容的下游评测器时，任务指标不会进入预检。</p>
        </template>
        <div class="check-row">
          <label><input v-model="metricFamilies" type="checkbox" value="fusion" :disabled="datasetId.toLowerCase() === 'ddl-12'"> 融合指标</label>
          <label><input v-model="metricFamilies" type="checkbox" value="iqa"> IQA</label>
          <label v-if="labelFormat === 'yolo'"><input v-model="metricFamilies" type="checkbox" value="detection"> 检测指标</label>
          <label v-if="labelFormat === 'mask'"><input v-model="metricFamilies" type="checkbox" value="segmentation"> 分割指标</label>
        </div>
      </fieldset>
      <fieldset>
        <legend>评测范围</legend>
        <div v-for="(scope, index) in scopes" :key="index" class="scope-card">
          <div class="fields">
            <label>范围 ID<input v-model.trim="scope.scope" required placeholder="test"></label>
            <label>退化条件（可选）<input v-model.trim="scope.condition" placeholder="fog-light"></label>
            <label>红外目录<input v-model.trim="scope.infrared_dir" required placeholder="test/inf"></label>
            <label>可见光目录<input v-model.trim="scope.visible_dir" required placeholder="test/vis"></label>
            <label v-if="labelFormat">标签目录<input v-model.trim="scope.label_dir" required placeholder="test/labels"></label>
          </div>
          <button v-if="scopes.length > 1" type="button" class="button text-button" @click="scopes.splice(index, 1)">移除此范围</button>
        </div>
        <button type="button" class="button outline" @click="addScope"><Plus :size="15"/> 添加范围</button>
      </fieldset>
      <button class="button solid" :disabled="busy || !sourceDir"><Send :size="16"/> {{ busy ? '处理中…' : '验证数据集' }}</button>
    </form>
  </section>

  <section v-if="job" class="card spaced" aria-live="polite">
    <div class="section-heading"><div><h2>导入结果</h2><p class="muted">{{ job.result?.dataset_id }} · {{ job.result?.dataset_version || job.id }}</p></div><span class="pill" :data-state="job.status">{{ job.status }}</span></div>
    <p v-if="job.result?.error" class="notice error">{{ job.result.error }}</p>
    <div v-if="job.result?.sample_counts" class="stats-strip">
      <div v-for="(count, scope) in job.result.sample_counts" :key="scope" class="stat"><span>{{ scope }} 有效样本</span><strong>{{ count.toLocaleString() }}</strong></div>
      <div class="stat"><span>问题 / 排除</span><strong>{{ job.result.issue_count }} / {{ job.result.excluded_count }}</strong></div>
    </div>
    <p v-if="job.result?.report_path || job.result?.cleaning_report" class="muted">
      <a v-if="job.kind === 'validate_dataset'" :href="`/api/admin/dataset-imports/${job.id}/report`">下载完整清洗报告</a>
      <a v-else-if="job.result.dataset_id && job.result.dataset_version" :href="`/api/admin/datasets/${job.result.dataset_id}/versions/${job.result.dataset_version}/report`">下载完整清洗报告</a>
      <span v-else>完整清洗报告：{{ job.result.report_path || job.result.cleaning_report }}</span>
    </p>
    <ul v-if="job.result?.issues?.length" class="issues"><li v-for="(item, index) in job.result.issues" :key="index">{{ issueText(item) }}</li></ul>
    <p v-if="job.result?.issues_truncated" class="muted">另有 {{ job.result.issues_truncated }} 条问题，详见完整清洗报告。</p>
    <div class="toolbar">
      <button v-if="job.kind === 'validate_dataset' && job.status === 'SUCCEEDED' && job.result?.publishable" class="button solid" @click="publish"><Check :size="16"/> 发布版本</button>
      <span v-else-if="job.kind === 'validate_dataset' && job.status === 'SUCCEEDED'" class="notice warning">请先修复问题，或在清洗设置中为排除项填写理由后重新验证。</span>
    </div>
  </section>

  <section class="card spaced table-card">
    <div class="section-heading table-padding"><div><h2>已发布版本</h2><p class="muted">下架不会删除已完成运行引用的版本。</p></div></div>
    <p v-if="loading" class="empty-state">正在载入目录…</p>
    <p v-else-if="!published.length && !legacy.length" class="empty-state">尚无已发布数据集。</p>
    <div v-else class="table-scroll"><table><thead><tr><th>数据集 / 版本</th><th>来源 / 任务</th><th>状态</th><th>操作</th></tr></thead><tbody>
      <tr v-for="row in [...legacy, ...published]" :key="row.dataset_id + row.version">
        <td><strong>{{ row.dataset_id }}</strong><small class="digest">{{ row.version }}</small></td>
        <td class="wrap-cell">{{ row.source?.url || '已有版本' }}<small>{{ (row.protocol?.allowed_metrics || []).join('、') }}</small></td>
        <td><span class="pill" :data-state="row.status">{{ row.status === 'PUBLISHED' ? '已发布' : row.status }}</span><small v-if="row.legacy">内置兼容版本</small></td>
        <td>
          <button v-if="!row.legacy && row.status === 'PUBLISHED'" class="button outline" @click="retire(row)">下架版本</button>
          <button v-else-if="!row.legacy && row.status === 'RETIRED'" class="button outline" @click="republish(row)">重新发布</button>
          <span v-else class="muted">—</span>
        </td>
      </tr>
    </tbody></table></div>
  </section>
</template>

<style scoped>
.section-heading p { margin: 5px 0 0; }
.manager-form { display: grid; gap: 16px; }
.manager-form > label { display: grid; gap: 6px; font-size: 13px; font-weight: 650; }
.manager-form fieldset { display: grid; gap: 12px; }
.check-row { display: flex; flex-wrap: wrap; gap: 16px; }
.scope-card { display: grid; gap: 8px; border: 1px solid var(--line); border-radius: 9px; padding: 12px; }
.issues { max-height: 220px; overflow: auto; color: #8a2435; font-size: 12px; }
.table-padding { padding-bottom: 0; }
td .digest { max-width: 230px; }
</style>
