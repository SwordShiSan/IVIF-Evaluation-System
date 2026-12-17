<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, CheckCircle2, ChevronDown, Database, FileCheck2, Layers3, ListChecks, Plus, ScanLine, SlidersHorizontal } from 'lucide-vue-next'
import { ApiError, api, datasetsName, errorText, familyName, metricName, post, query, rememberDatasetNames, runPath, taskName, weightName } from '../lib'
import type { Dataset, Metric, Model, Preview, RunPage, SampleRef } from '../lib'
import { deviceStatusName, fleetNodes, fleetPrimaryNode, nodeLabel, nodeUrl, pollFleet } from '../fleet'

const router = useRouter()
const datasets = ref<Dataset[]>([])
const registry = ref<Model[]>([])
const metrics = ref<Metric[]>([])
const recent = ref<RunPage['runs']>([])
const form = reactive({ model_id: '', dataset_id: '', scope: '', condition: '', device_mode: 'recommend',
  node_id: '', cpu_node_id: '', device: '', task_mode: 'auto', downstream_model_id: '',
  preprocessor_model_id: '', preprocessor_input: 'auto', seed: 0 })
const selection = ref<Record<string, string>>({})
const samplePage = ref<SampleRef[]>([])
const sampleQuery = ref('')
const sampleOffset = ref(0)
const sampleTotal = ref(0)
const selectionMode = ref<'all' | 'selected'>('all')
const sampleBusy = ref(false)
const sampleError = ref('')
const metricIds = ref<string[] | null>(null)
const preview = ref<Preview | null>(null)
const issues = ref<Record<string, string>>({})
const available = ref<string[]>([])
const error = ref('')
const busy = ref('')
const showRegistration = ref(false)
const wizardStep = ref(1)
const registration = reactive({ name: '', kind: 'fusion', package: '', entry: 'adapter.py', weight: '' })
const registered = ref('')
const chosen = computed(() => datasets.value.find(item => item.dataset_id === form.dataset_id))
const scope = computed(() => chosen.value?.scopes[form.scope])
const eligibleScope = computed(() => scope.value?.conditions?.[form.condition] || scope.value)
const modelOptions = computed(() => registry.value.filter(item => !item.kind))
const activeModel = computed(() => modelOptions.value.find(item => item.model_id === form.model_id))
const eligible = computed(() => metrics.value.filter(item => chosen.value?.protocol.allowed_metrics.includes(item.family)))
const familyGroups = computed(() => [...new Set(eligible.value.map(item => item.family))])
const supportsTask = computed(() => chosen.value?.protocol.allowed_metrics.some(item => item === 'detection' || item === 'segmentation'))
const downstream = computed(() => registry.value.filter(item => item.kind && item.capabilities.contexts?.some(context =>
  context.dataset_id === form.dataset_id && context.classes.join('\0') === chosen.value?.protocol.classes.join('\0'))))
const preprocessorModels = computed(() => registry.value.filter(item => item.kind === 'preprocessor'
  && item.preprocessor?.dataset_id === form.dataset_id
  && (item.preprocessor.condition_inputs || (!!form.condition && item.preprocessor.supported_conditions.includes(form.condition)))))
const selectedPreprocessor = computed(() => preprocessorModels.value.find(item => item.model_id === form.preprocessor_model_id))
const enhancementEnabled = computed({
  get: () => !!form.preprocessor_model_id,
  set: (enabled: boolean) => { form.preprocessor_model_id = enabled ? preprocessorModels.value[0]?.model_id || '' : '' },
})
const hasPreprocessorForDataset = computed(() => registry.value.some(item => item.kind === 'preprocessor'
  && item.preprocessor?.dataset_id === form.dataset_id))
const selectedCount = computed(() => Object.keys(selection.value).length)
const readyNodes = computed(() => fleetNodes.filter(node => node.online && node.catalog_synced && node.devices))
const activeModelIsGenerated = computed(() => activeModel.value?.package?.split('/')[0]?.toLowerCase() === 'ai-generated')
const compatibleNodes = computed(() => readyNodes.value.filter(node => !activeModelIsGenerated.value
  || node.devices?.capabilities.ai_sandbox))
const recommendedTarget = computed(() => {
  const candidates = compatibleNodes.value.flatMap(node => (node.devices?.gpu_telemetry.devices || [])
    .filter(device => device.cuda_healthy && device.recommendable)
    .map(device => ({ node, device })))
  const ordered = candidates.sort((a, b) => (a.device.queued_runs + a.device.running_runs)
    - (b.device.queued_runs + b.device.running_runs)
    || (a.device.utilization_percent ?? 100) - (b.device.utilization_percent ?? 100)
    || (b.device.memory_free_mb ?? 0) - (a.device.memory_free_mb ?? 0))
  if (ordered.length) return { ...ordered[0], willQueue: ordered[0].device.status !== 'available' }
  const queueable = compatibleNodes.value.flatMap(node => (node.devices?.gpu_telemetry.devices || [])
    .filter(device => device.cuda_healthy && device.status !== 'unknown' && device.status !== 'unavailable')
    .map(device => ({ node, device })))
    .sort((a, b) => (a.device.queued_runs + a.device.running_runs)
      - (b.device.queued_runs + b.device.running_runs)
      || (b.device.memory_free_mb ?? 0) - (a.device.memory_free_mb ?? 0))
  return queueable.length ? { ...queueable[0], willQueue: true } : null
})
const manualNode = computed(() => compatibleNodes.value.find(node => node.id === form.node_id))
const manualDevices = computed(() => manualNode.value?.devices?.gpu_telemetry.devices.filter(device =>
  device.cuda_healthy && !['unavailable', 'unknown'].includes(device.status)) || [])
const target = computed(() => {
  if (form.device_mode === 'cpu') return { node_id: form.cpu_node_id || fleetPrimaryNode.id, device: 'cpu' }
  if (form.device_mode === 'manual') return { node_id: form.node_id, device: form.device }
  return recommendedTarget.value ? { node_id: recommendedTarget.value.node.id,
    device: recommendedTarget.value.device.device } : null
})
const needsCondition = computed(() => !!scope.value?.conditions && !form.condition)
const stage = computed(() => preview.value ? 3 : form.model_id && form.dataset_id ? 2 : 1)
const canContinue = computed(() => wizardStep.value === 1
  ? !!(form.model_id && form.scope && (selectionMode.value === 'all' || selectedCount.value))
  : !!(target.value?.device && Number.isSafeInteger(form.seed) && form.seed >= 0 && metricIds.value?.length !== 0))
function nextStep() { if (canContinue.value) wizardStep.value = Math.min(3, wizardStep.value + 1) }
const payload = computed(() => ({
  model_id: form.model_id, dataset_id: form.dataset_id, scope: form.scope, node_id: target.value?.node_id,
  purpose: 'evaluation',
  condition: form.condition || undefined,
  device: target.value?.device || '', task_mode: supportsTask.value ? form.task_mode : 'auto',
  downstream_model_id: form.task_mode !== 'native' ? form.downstream_model_id || undefined : undefined,
  preprocessor_model_id: form.preprocessor_model_id || undefined,
  preprocessor_input: selectedPreprocessor.value?.preprocessor?.condition_inputs ? form.preprocessor_input : undefined,
  seed: form.seed, selection_mode: selectionMode.value,
  sample_keys: selectionMode.value === 'selected' ? Object.keys(selection.value) : undefined,
  metrics: metricIds.value ?? undefined,
}))

async function initialize() {
  try {
    await pollFleet()
    form.node_id = fleetPrimaryNode.id
    form.cpu_node_id = fleetPrimaryNode.id
    const [catalog, catalogMetrics, models, runHistory] = await Promise.all([
      api<{ datasets: Dataset[] }>('/api/datasets'),
      api<{ metrics: Metric[] }>('/api/metrics'),
      api<{ models: Model[] }>('/api/model-packages'),
      api<RunPage>('/api/runs?limit=3'),
    ])
    datasets.value = catalog.datasets
    rememberDatasetNames(catalog.datasets)
    metrics.value = catalogMetrics.metrics
    registry.value = models.models
    recent.value = runHistory.runs
    form.dataset_id = catalog.datasets[0]?.dataset_id || ''
  } catch (cause) { error.value = errorText(cause) }
}
onMounted(initialize)

watch(() => form.dataset_id, () => {
  form.scope = chosen.value?.default_scope || ''
  form.task_mode = 'auto'
  form.downstream_model_id = ''
  form.preprocessor_model_id = ''
  form.preprocessor_input = 'auto'
  metricIds.value = null
}, { flush: 'sync' })
watch(() => form.scope, () => { form.condition = '' }, { flush: 'sync' })
watch(() => form.condition, () => {
  if (!preprocessorModels.value.some(item => item.model_id === form.preprocessor_model_id)) {
    form.preprocessor_model_id = ''
  }
}, { flush: 'sync' })
watch(() => [form.dataset_id, form.scope, form.condition], () => {
  selection.value = {}
  sampleOffset.value = 0
}, { flush: 'sync' })
watch(() => form.task_mode, value => { if (value !== 'cascade') form.downstream_model_id = '' }, { flush: 'sync' })
watch(() => [form.node_id, form.device_mode, manualDevices.value.map(item => item.device).join(',')], () => {
  if (!manualDevices.value.some(item => item.device === form.device)) form.device = manualDevices.value[0]?.device || ''
}, { flush: 'sync' })
watch(payload, () => {
  preview.value = null
  issues.value = {}
  available.value = []
}, { flush: 'sync' })
watch(sampleQuery, () => { sampleOffset.value = 0 }, { flush: 'sync' })
watch(() => selectionMode.value, value => {
  if (value === 'all') selection.value = {}
}, { flush: 'sync' })
watch(() => [selectionMode.value, form.dataset_id, form.scope, form.condition, sampleQuery.value, sampleOffset.value], async (_, __, cleanup) => {
  if (selectionMode.value !== 'selected' || !form.scope || needsCondition.value) {
    samplePage.value = []
    sampleTotal.value = 0
    sampleBusy.value = false
    return
  }
  const controller = new AbortController()
  cleanup(() => controller.abort())
  sampleBusy.value = true
  sampleError.value = ''
  try {
    const result = await api<{ samples: SampleRef[]; total: number }>(query(`/api/datasets/${form.dataset_id}/samples`, {
      scope: form.scope, condition: form.condition || undefined, q: sampleQuery.value.trim(),
      offset: sampleOffset.value, limit: 20,
    }), { signal: controller.signal })
    samplePage.value = result.samples
    sampleTotal.value = result.total
  } catch (cause) {
    if (!controller.signal.aborted) sampleError.value = errorText(cause)
  } finally { if (!controller.signal.aborted) sampleBusy.value = false }
})

function toggleSample(sample: SampleRef) {
  if (selection.value[sample.sample_key]) delete selection.value[sample.sample_key]
  else selection.value[sample.sample_key] = sample.sample_id
}

function samplePreview(sample: SampleRef, modality: 'infrared' | 'visible') {
  const path = '/api/datasets/' + encodeURIComponent(form.dataset_id) + '/samples/'
    + encodeURIComponent(sample.sample_key) + '/preview'
  return query(path, { scope: form.scope, modality })
}

async function register() {
  busy.value = 'register'
  registered.value = ''
  error.value = ''
  try {
    const model = await api<Model>('/api/model-packages', post({ ...registration, weight: registration.weight || null }))
    registry.value = [...registry.value.filter(item => item.model_id !== model.model_id), model]
    if (!model.kind) form.model_id = model.model_id
    else if (downstream.value.some(item => item.model_id === model.model_id)) {
      form.task_mode = 'cascade'
      form.downstream_model_id = model.model_id
    }
    showRegistration.value = false
    registered.value = `已登记 ${model.name} · ${model.code_sha256.slice(0, 10)}`
  } catch (cause) { error.value = errorText(cause) }
  finally { busy.value = '' }
}

async function runPreview() {
  if (!target.value) { error.value = '当前没有可用的评测节点或 GPU。'; return }
  const destination = target.value
  const node = fleetNodes.find(item => item.id === destination.node_id)
  if (!node?.online || !node.catalog_synced) { error.value = '目标节点离线或目录尚未同步，请刷新后重试。'; return }
  const submitted = JSON.stringify(payload.value)
  busy.value = 'preview'
  error.value = ''
  preview.value = null
  issues.value = {}
  available.value = []
  try {
    const result = await api<Preview>(nodeUrl(destination.node_id, '/api/runs/preview'), post(payload.value))
    if (submitted === JSON.stringify(payload.value)) preview.value = result
  } catch (cause) {
    if (submitted === JSON.stringify(payload.value)) {
      error.value = errorText(cause)
      if (cause instanceof ApiError) {
        issues.value = (cause.details.unavailable as Record<string, string>) || {}
        available.value = (cause.details.available_metrics as string[]) || []
      }
    }
  } finally { busy.value = '' }
}

async function submit() {
  if (!preview.value || busy.value) return
  busy.value = 'submit'
  error.value = ''
  const id = preview.value.preview_id
  const node_id = preview.value.node?.id || target.value?.node_id || fleetPrimaryNode.id
  try {
    const storageKey = `ivif-submit:${id}`
    const key = sessionStorage.getItem(storageKey) || crypto.randomUUID()
    sessionStorage.setItem(storageKey, key)
    const result = await api<{ run_id: string }>(nodeUrl(node_id, '/api/runs'), post({ preview_id: id }, { 'Idempotency-Key': key }))
    await router.push(runPath({ id: result.run_id, source: 'main', node_id }))
  } catch (cause) { error.value = errorText(cause) }
  finally { busy.value = '' }
}
</script>

<template>
  <div class="page-heading">
    <div><h1>新建评测</h1><p>选择融合模型、测试样本与指标，预检通过后提交运行。</p></div>
    <button type="button" class="button outline" @click="showRegistration = !showRegistration" :aria-expanded="showRegistration">
      <Plus :size="17" /> 登记模型
    </button>
  </div>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p>
  <p v-if="registered" class="notice successful" role="status">{{ registered }}</p>
  <nav class="wizard-nav" aria-label="评测配置步骤">
    <button v-for="(name, index) in ['模型与数据', '任务与设备', '预检与提交']" :key="name"
      :class="{ current: wizardStep === index + 1, done: wizardStep > index + 1 }"
      :disabled="index + 1 > wizardStep" :aria-current="wizardStep === index + 1 ? 'step' : undefined"
      @click="wizardStep = index + 1"><span>{{ index + 1 }}</span>{{ name }}</button>
  </nav>
  <section v-if="showRegistration" class="card registration">
    <div class="section-heading"><div class="section-icon"><Layers3 :size="18" /></div><div><h2>登记模型包</h2><p>填写受控模型根目录下的相对路径。</p></div></div>
    <form class="fields registration-fields" @submit.prevent="register">
      <label>显示名称<input v-model.trim="registration.name" placeholder="例如 Pixel Average" required></label>
      <label>包类型<select v-model="registration.kind"><option value="fusion">融合模型</option><option value="detection">下游检测</option><option value="segmentation">下游分割</option></select></label>
      <label>模型包目录<input v-model.trim="registration.package" placeholder="例如 pixel_average" required></label>
      <label>Python 入口<input v-model.trim="registration.entry" placeholder="adapter.py" required></label>
      <label>权重路径<input v-model.trim="registration.weight" placeholder="相对模型根目录，可留空" :required="registration.kind !== 'fusion'"></label>
      <div class="field-action"><button class="button solid" :disabled="!!busy">{{ busy === 'register' ? '正在登记…' : '保存模型版本' }}</button></div>
    </form>
  </section>
  <div class="run-grid">
    <div class="stack">
      <section v-show="wizardStep === 1" class="card">
        <div class="section-heading"><div class="section-icon"><Layers3 :size="18" /></div><div><h2>融合模型</h2><p>选择已登记的模型版本。</p></div></div>
        <label>模型版本<select v-model="form.model_id" aria-label="模型版本">
          <option value="">选择融合模型</option>
          <option v-for="item in modelOptions" :key="item.model_id" :value="item.model_id">{{ item.name }} · {{ item.code_sha256.slice(0, 8) }}</option>
        </select></label>
        <div v-if="activeModel" class="inline-tags">
          <span class="tag">{{ activeModel.capabilities.contexts?.length ? '含任务上下文' : '融合图输出' }}</span>
          <span class="digest">{{ activeModel.code_sha256.slice(0, 12) }}</span>
        </div>
        <p v-else-if="!modelOptions.length" class="muted small">当前主目录尚未登记融合模型。</p>
      </section>

      <section v-show="wizardStep === 1" class="card">
        <div class="section-heading"><div class="section-icon"><Database :size="18" /></div><div><h2>数据与样本</h2><p>按数据清单的范围或退化条件选择。</p></div></div>
        <div class="dataset-options" role="group" aria-label="数据集">
          <button v-for="item in datasets" :key="item.dataset_id" class="dataset-option" type="button"
            :aria-pressed="form.dataset_id === item.dataset_id" @click="form.dataset_id = item.dataset_id">
            {{ datasetsName[item.dataset_id] || item.dataset_id }}
          </button>
        </div>
        <div class="fields">
          <label>测试范围<select v-model="form.scope" aria-label="测试范围"><option v-for="(_, key) in chosen?.scopes" :key="key" :value="key">{{ key }}</option></select></label>
          <label v-if="scope?.conditions">退化条件<select v-model="form.condition" aria-label="退化条件"><option value="">全部条件</option>
            <option v-for="(_, condition) in scope.conditions" :key="condition" :value="condition">{{ condition }}</option>
          </select></label>
          <label>样本范围<select v-model="selectionMode" aria-label="样本选择">
            <option value="all">整个范围（{{ eligibleScope?.planned_count ?? 0 }} 张）</option>
            <option value="selected">自选图像</option>
          </select></label>
        </div>
        <div v-if="hasPreprocessorForDataset" class="preprocessor-choice">
          <label class="checkbox-label"><input v-model="enhancementEnabled" type="checkbox" :disabled="!preprocessorModels.length" /> 使用退化图像预增强</label>
          <template v-if="enhancementEnabled">
            <label v-if="preprocessorModels.length > 1">增强模型<select v-model="form.preprocessor_model_id">
              <option v-for="item in preprocessorModels" :key="item.model_id" :value="item.model_id">{{ item.name }}</option>
            </select></label>
            <span v-else class="muted">{{ selectedPreprocessor?.name }}</span>
            <label v-if="selectedPreprocessor?.preprocessor?.condition_inputs">增强对象<select v-model="form.preprocessor_input">
              <option value="auto">按退化条件自动选择</option><option value="infrared">红外图像</option><option value="visible">可见光图像</option>
            </select></label>
            <small v-if="selectedPreprocessor?.preprocessor?.condition_inputs" class="muted">手动选择会对所选模态应用当前退化提示。红外条纹和低对比度使用近似提示。</small>
          </template>
          <small v-if="!preprocessorModels.length" class="muted">请先选择支持的退化条件。</small>
        </div>
        <div v-if="eligibleScope" class="inline-tags">
          <span class="tag">{{ eligibleScope.paired_count }} 对红外/可见光</span>
          <span v-if="supportsTask" class="tag">{{ eligibleScope.annotated_count }} 张有任务标签</span>
        </div>
        <p v-if="chosen?.deployed_only && !eligibleScope?.deployment_complete" class="muted">服务器当前开放 {{ eligibleScope?.deployed_count ?? eligibleScope?.planned_count ?? 0 }} / 清单 {{ eligibleScope?.planned_count ?? 0 }} 张</p>
        <p v-else-if="eligibleScope?.deployment_complete" class="muted">完整范围 · {{ eligibleScope.planned_count }} 张</p>
        <p v-if="selectionMode === 'selected'" class="selection-count">已选 {{ selectedCount }} 张</p>
        <div v-if="selectionMode === 'selected'" class="sample-picker">
          <p v-if="needsCondition" class="notice">选择具体退化条件后可选取单张样本。</p>
          <template v-else>
            <div class="toolbar"><label class="grow">搜索样本编号<input v-model="sampleQuery" placeholder="例如 00048"></label>
              <button v-if="selectedCount" type="button" class="button outline" @click="selection = {}">清除已选</button></div>
            <p v-if="sampleError" class="notice error">{{ sampleError }}</p><p v-else-if="sampleBusy" class="muted">正在载入样本…</p>
            <div v-else-if="samplePage.length" class="sample-options">
              <label v-for="sample in samplePage" :key="sample.sample_key" class="sample-option">
                <input type="checkbox" :aria-label="'选择样本 ' + sample.sample_id" :checked="!!selection[sample.sample_key]" @change="toggleSample(sample)">
                <span class="sample-thumbnails">
                  <img :src="samplePreview(sample, 'infrared')" :alt="sample.sample_id + ' 红外'" loading="lazy">
                  <img :src="samplePreview(sample, 'visible')" :alt="sample.sample_id + ' 可见光'" loading="lazy">
                </span>
                <span>{{ sample.sample_id }}<small v-if="sample.condition"> · {{ sample.condition }}</small></span>
              </label>
            </div>
            <p v-else class="muted">没有匹配的样本。</p>
            <div class="pagination small"><span>已选 {{ selectedCount }} 张 · 当前范围 {{ sampleTotal }} 张</span>
              <button class="button outline" :disabled="sampleOffset === 0 || sampleBusy" @click="sampleOffset -= 20">上页</button>
              <button class="button outline" :disabled="sampleOffset + 20 >= sampleTotal || sampleBusy" @click="sampleOffset += 20">下页</button></div>
          </template>
        </div>
      </section>

      <section v-show="wizardStep === 2" class="card">
        <div class="section-heading"><div class="section-icon"><SlidersHorizontal :size="18" /></div><div><h2>评测配置</h2><p>设备和任务路径将在预检中确认。</p></div></div>
        <div class="fields">
          <label>计算资源<select v-model="form.device_mode" aria-label="计算资源">
            <option value="recommend">推荐空闲 GPU</option><option value="manual">指定服务器和 GPU</option><option value="cpu">CPU</option>
          </select></label>
          <label v-if="form.device_mode === 'manual'">服务器<select v-model="form.node_id" aria-label="评测服务器">
            <option v-for="node in compatibleNodes" :key="node.id" :value="node.id">{{ node.label }}</option>
          </select></label>
          <label v-if="form.device_mode === 'manual'">GPU<select v-model="form.device" aria-label="评测 GPU">
            <option v-for="item in manualDevices" :key="item.device" :value="item.device">
              {{ item.device }} · 物理 GPU {{ item.physical_index ?? '—' }} · {{ deviceStatusName(item.status) }} · 空闲显存 {{ item.memory_free_mb ?? '—' }} MiB
            </option>
          </select></label>
          <label v-if="form.device_mode === 'cpu'">服务器<select v-model="form.cpu_node_id" aria-label="CPU 服务器">
            <option v-for="node in compatibleNodes" :key="node.id" :value="node.id">{{ node.label }}</option>
          </select></label>
          <label v-if="supportsTask">任务路径<select v-model="form.task_mode" aria-label="任务路径"><option value="auto">自动选择</option><option value="native">原生输出</option><option value="cascade">级联评测</option></select></label>
          <label v-if="supportsTask && form.task_mode === 'cascade'">下游权重<select v-model="form.downstream_model_id">
            <option value="">使用该数据集默认权重</option>
            <option v-for="item in downstream" :key="item.model_id" :value="item.model_id">{{ item.name }} · {{ item.weight_sha256?.slice(0, 8) }}</option>
          </select></label>
        </div>
        <div v-if="form.device_mode === 'recommend' && recommendedTarget" class="notice">
          推荐 {{ recommendedTarget.node.label }} · {{ recommendedTarget.device.device }} ·
          物理 GPU {{ recommendedTarget.device.physical_index ?? '—' }} ·
          空闲显存 {{ recommendedTarget.device.memory_free_mb ?? '—' }} MiB
          <span v-if="recommendedTarget.willQueue">；设备繁忙，任务将在该节点排队</span>
        </div>
        <p v-else-if="form.device_mode === 'recommend'" class="notice error">暂时没有在线且兼容的 GPU 节点；可稍后重试或明确选择 CPU。</p>
        <p v-if="activeModelIsGenerated && !compatibleNodes.length" class="notice error">
          当前算法需要隔离执行环境，但尚无节点通过隔离能力检查。
        </p>
        <details class="device-inventory">
          <summary>查看服务器 GPU 状态</summary>
          <div v-for="node in fleetNodes" :key="node.id" class="node-device-row">
            <b>{{ node.label }}</b><span>{{ node.online ? (node.catalog_synced ? '在线 · 目录已同步' : '在线 · 目录同步中') : '离线' }}</span>
            <div v-if="node.devices?.gpu_telemetry?.devices.length" class="inline-tags">
              <span v-for="gpu in node.devices.gpu_telemetry.devices" :key="gpu.gpu_uuid || gpu.device" class="tag">
                {{ gpu.device }} · 物理 GPU {{ gpu.physical_index ?? '—' }} · {{ deviceStatusName(gpu.status) }} · {{ gpu.memory_free_mb ?? '—' }} MiB 空闲
              </span>
            </div>
            <small v-else class="muted">{{ node.error || node.devices?.gpu_issue || '正在查询设备' }}</small>
          </div>
        </details>
        <details class="advanced"><summary><ChevronDown :size="16"/> 指标与随机种子</summary>
          <label class="seed">随机种子<input type="number" min="0" :max="Number.MAX_SAFE_INTEGER" v-model.number="form.seed"></label>
          <label class="check-line"><input type="checkbox" :checked="metricIds === null" @change="metricIds = metricIds === null ? eligible.map(item => item.id) : null"> 自动选择可评测指标</label>
          <div v-for="family in familyGroups" :key="family" class="metric-options">
            <strong>{{ familyName[family] }}</strong>
            <div class="inline-tags">
              <label v-for="metric in eligible.filter(item => item.family === family)" :key="metric.id" class="check-chip">
                <input v-if="metricIds !== null" type="checkbox" :value="metric.id" v-model="metricIds">{{ metricName(metric.id) }}
              </label>
            </div>
          </div>
        </details>
      </section>
      <div v-if="wizardStep < 3" class="wizard-actions">
        <button v-if="wizardStep > 1" class="button outline" @click="wizardStep--">上一步</button>
        <button class="button solid" :disabled="!canContinue" @click="nextStep">下一步 <ArrowRight :size="16"/></button>
      </div>
      <section v-else class="card">
        <h2>确认评测配置</h2><p class="muted">检查右侧运行概览，执行预检后即可提交。</p>
        <div class="wizard-actions"><button class="button outline" @click="wizardStep = 2">返回修改</button></div>
      </section>
    </div>

    <aside class="stack run-aside">
      <section class="card overview">
        <div class="section-heading"><div class="section-icon"><FileCheck2 :size="18" /></div><div><h2>运行概览</h2><p>确认范围后运行预检。</p></div></div>
        <dl class="key-values">
          <dt>融合模型</dt><dd>{{ activeModel?.name || '待选择' }}</dd>
          <dt v-if="form.preprocessor_model_id">预处理器</dt><dd v-if="form.preprocessor_model_id">{{ preprocessorModels.find(item => item.model_id === form.preprocessor_model_id)?.name }} · {{ form.condition }}</dd>
          <dt>测试范围</dt><dd>{{ datasetsName[form.dataset_id] || '待选择' }} {{ form.scope }} {{ form.condition }}</dd>
          <dt>计划样本</dt><dd>{{ preview?.planned_count ?? (selectedCount || eligibleScope?.planned_count || '—') }}</dd>
          <dt>执行节点</dt><dd>{{ preview?.node?.label || (target ? nodeLabel(target.node_id) : '—') }}</dd>
          <dt>推理设备</dt><dd>{{ preview?.device || target?.device || '—' }}</dd>
        </dl>
        <div v-if="preview" class="preview-state" data-testid="preview-ready">
          <div class="preview-title"><CheckCircle2 :size="17"/> 预检通过</div>
          <p>{{ taskName(preview.task_protocol) }}<template v-if="preview.task_protocol"> · {{ weightName(preview.task_protocol) }}</template></p>
          <p>{{ preview.metrics.length }} 项指标 · 清单 {{ preview.manifest_sha256.slice(0, 10) }}</p>
          <p v-if="preview.preprocessor">已冻结预处理器 · {{ preview.preprocessor.condition }}</p>
          <p v-if="preview.task_protocol?.weight_sha256" class="digest">{{ preview.task_protocol.weight_sha256 }}</p>
        </div>
        <div v-if="Object.keys(preview?.skipped_metrics || issues).length" class="notice warning">
          <p v-for="(reason, metric) in preview?.skipped_metrics || issues" :key="metric">{{ metricName(metric) }} · {{ reason }}</p>
        </div>
        <button v-if="available.length" class="button outline full" @click="metricIds = available.slice()">使用可评测指标</button>
        <button v-if="wizardStep === 3 && !preview" class="button solid full" :disabled="!!busy || !form.model_id || !form.scope || !target?.device || !Number.isSafeInteger(form.seed) || form.seed < 0 || metricIds?.length === 0 || (selectionMode === 'selected' && selectedCount === 0)" @click="runPreview">
          <ScanLine :size="17" /> {{ busy === 'preview' ? '正在预检…' : '运行预检' }}
        </button>
        <button v-else-if="wizardStep === 3 && preview" class="button solid full" :disabled="!!busy" @click="submit">
          {{ busy === 'submit' ? '正在提交…' : '提交评测' }} <ArrowRight :size="17" />
        </button>
      </section>

      <section class="card recent">
        <div class="section-heading"><div class="section-icon neutral"><ListChecks :size="18" /></div><div><h2>最近运行</h2></div></div>
        <p v-if="!recent.length" class="muted">暂无运行记录。</p>
        <RouterLink v-for="run in recent" :key="run.source + run.id" class="recent-row" :to="runPath(run)">
          <strong>{{ run.model_name }}</strong><span>{{ datasetsName[run.dataset_id] }} {{ run.scope }}</span><ArrowRight :size="15"/>
        </RouterLink>
      </section>
    </aside>
  </div>
</template>
