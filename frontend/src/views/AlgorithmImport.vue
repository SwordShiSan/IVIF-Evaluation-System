<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, post } from '../lib'

const name = ref('')
const source = ref('archive')
const archive = ref<File>()
const folder = ref('')
const weight = ref('')
const notes = ref('')
const trainingStatus = ref<'declared' | 'unknown'>('unknown')
const evaluationProfile = ref<'standard' | 'generalization'>('standard')
const training = ref([{ dataset_id: '', split: 'train', task: '' }])
const smoke = ref(['m3fd'])
const device = ref('cpu')
const devices = ref([{ device: 'cpu', name: 'CPU' }])
const presets = [
  { dataset_id: 'm3fd', title: 'M3FD 检测', scope: 'val', sample_ids: ['00048'], metrics: ['en', 'map50'] },
  { dataset_id: 'fmb', title: 'FMB 分割', scope: 'val', sample_ids: ['00043'], metrics: ['en', 'miou'] },
  { dataset_id: 'ddl-12', title: 'DDL-12 退化', scope: 'test', condition: 'llsn', sample_ids: ['010167'], metrics: ['niqe'] },
]
type ImportAttempt = { attempt: number; status: string; stage?: string; error?: string; questions?: string[]; validations?: { dataset_id: string; scope: string; condition?: string; sample_ids: string[]; sample_count: number; metric_status_counts: Record<string, number> }[] }
type Job = { id: string; status: string; result?: { error?: string; questions?: string[]; model_id?: string; evidence?: string[]; message?: string; stage?: string; attempt?: number; attempt_limit?: number; attempts?: ImportAttempt[] } }
const job = ref<Job>()
const error = ref('')
const sending = ref(false)
const running = computed(() => sending.value || ['QUEUED', 'RUNNING'].includes(job.value?.status || ''))
let timer: ReturnType<typeof setTimeout> | undefined
let alive = true
onBeforeUnmount(() => { alive = false; clearTimeout(timer) })
onMounted(async () => {
  try {
    const info = await api<{ devices: { device: string; name: string }[] }>('/api/devices')
    if (alive && info.devices.length) devices.value = info.devices
  } catch { /* CPU can still be selected when GPU inventory is unavailable. */ }
})

function file(event: Event) { archive.value = (event.target as HTMLInputElement).files?.[0] }

async function poll(id: string) {
  if (!alive) return
  try {
    job.value = await api<Job>('/api/algorithm-imports/' + id)
    if (running.value && alive) timer = setTimeout(() => void poll(id), 1800)
  } catch (failure) { error.value = String(failure) }
}

async function submit(retry: boolean) {
  error.value = ''
  sending.value = true
  const config = {
    name: name.value, weight: weight.value || null, notes: notes.value,
    folder: source.value === 'folder' ? folder.value : null,
    training: { status: trainingStatus.value, evaluation_profile: evaluationProfile.value,
      datasets: trainingStatus.value === 'declared'
      ? training.value.filter(row => row.dataset_id).map(row =>
        ({ dataset_id: row.dataset_id.trim().toLowerCase(), split: row.split || null, task: row.task || null }))
      : [] },
    smoke: presets.filter(item => smoke.value.includes(item.dataset_id)).map(item => ({ ...item, device: device.value })),
  }
  try {
    if (retry && job.value) {
      job.value = await api<Job>('/api/algorithm-imports/' + job.value.id + '/retry', post(config))
    } else if (source.value === 'folder') {
      job.value = await api<Job>('/api/algorithm-imports', post(config))
    } else {
      if (!archive.value) throw new Error('请选择包含源码和权重的 ZIP 文件')
      const form = new FormData()
      form.append('archive', archive.value)
      form.append('config', JSON.stringify(config))
      job.value = await api<Job>('/api/algorithm-imports', { method: 'POST', body: form })
    }
    if (job.value) void poll(job.value.id)
  } catch (failure) { error.value = String(failure) }
  finally { sending.value = false }
}
</script>

<template>
  <header><h1>导入算法</h1><p class="muted">上传项目后，DeepSeek 会读取必要的源码片段，生成并验证评测适配器。</p></header>
  <form class="panel stack" @submit.prevent="submit(false)">
    <label>算法名称<input v-model.trim="name" required maxlength="100"></label>
    <label>源码与权重<select v-model="source"><option value="archive">上传 ZIP</option><option value="folder">服务器算法目录</option></select></label>
    <label v-if="source === 'archive'">项目文件<input type="file" accept=".zip" @change="file"></label>
    <label v-else>算法目录中的相对路径<input v-model.trim="folder" required></label>
    <fieldset><legend>训练来源（可选）</legend>
      <p class="muted">训练集不限制评测范围。填写后用于标记同数据集测试或跨数据集泛化，未知时也能正常评测和对比。</p>
      <label>评测定位<select v-model="evaluationProfile"><option value="standard">常规评测</option><option value="generalization">泛化性方法</option></select></label>
      <label><input v-model="trainingStatus" type="radio" value="declared"> 我知道训练数据集</label>
      <label><input v-model="trainingStatus" type="radio" value="unknown"> 暂不填写</label>
      <p v-if="trainingStatus === 'unknown'" class="muted">仍可正常评测和比较；结果会标注训练来源未知，便于解释泛化范围。</p>
      <template v-if="trainingStatus === 'declared'">
        <div v-for="(row, index) in training" :key="index" class="inline-tags">
          <label>数据集 ID<input v-model.trim="row.dataset_id" required placeholder="例如 ddl-12"></label>
          <label>划分<input v-model.trim="row.split" placeholder="例如 train"></label>
          <label>训练任务<input v-model.trim="row.task" placeholder="例如 detection"></label>
          <button v-if="training.length > 1" type="button" class="button" @click="training.splice(index, 1)">移除</button>
        </div>
        <button type="button" class="button" @click="training.push({ dataset_id: '', split: 'train', task: '' })">添加训练数据集</button>
      </template>
    </fieldset>
    <fieldset><legend>试跑范围</legend>
      <label v-for="item in presets" :key="item.dataset_id"><input v-model="smoke" type="checkbox" :value="item.dataset_id"> {{ item.title }}</label>
      <label>设备<select v-model="device"><option v-for="item in devices" :key="item.device" :value="item.device">{{ item.name }} · {{ item.device }}</option></select></label>
    </fieldset>
    <details><summary>指定权重或补充入口</summary>
      <label>权重相对路径<input v-model.trim="weight"></label>
      <label for="algorithm-description">给 AI 的可选源码说明</label>
      <p class="muted">可留空。说明会作为用户提示与通用解析规则一并发送，帮助 AI 定位测试入口、推理流程和默认权重；训练数据集请在上方单独声明。</p>
      <textarea id="algorithm-description" v-model.trim="notes" maxlength="512" rows="4"
        placeholder="例如：test.py 的 evaluate() 是推理入口；权重在 checkpoints/best.pth；模型用 M3FD 训练。"></textarea>
      <span class="muted">{{ notes.length }}/512</span>
    </details>
    <button class="button solid" :disabled="running || !smoke.length">开始导入</button>
  </form>
  <p v-if="error" role="alert">{{ error }}</p>
  <section v-if="job" class="panel stack" aria-live="polite">
    <h2>{{ ({ QUEUED: '排队中', RUNNING: '解析和验证中', NEEDS_INPUT: '需要补充信息', SUCCEEDED: '已登记', FAILED: '验证失败' } as Record<string, string>)[job.status] }}</h2>
    <p v-if="job.result?.message">{{ job.result.message }}</p>
    <p v-if="job.result?.attempt">脚本测试第 {{ job.result.attempt }} 轮<span v-if="job.result.attempt_limit"> / {{ job.result.attempt_limit }} 轮</span> · {{ job.result.stage }}</p>
    <p v-if="job.result?.error">{{ job.result.error }}</p>
    <ul v-if="job.result?.questions"><li v-for="question in job.result.questions" :key="question">{{ question }}</li></ul>
    <details v-if="job.result?.attempts?.length" open>
      <summary>脚本测试记录（{{ job.result.attempts.length }} 轮）</summary>
      <ol class="stack">
        <li v-for="item in job.result.attempts" :key="item.attempt">
          <strong>第 {{ item.attempt }} 轮 · {{ item.status === 'SUCCEEDED' ? '通过' : item.status === 'NEEDS_INPUT' ? '等待补充' : item.status === 'RUNNING' ? '测试中' : '未通过' }}</strong>
          <span v-if="item.stage"> · {{ item.stage }}</span>
          <p v-if="item.error" class="muted">{{ item.error }}</p>
          <ul v-if="item.questions?.length"><li v-for="question in item.questions" :key="question">{{ question }}</li></ul>
          <p v-for="check in item.validations || []" :key="check.dataset_id" class="muted">
            {{ check.dataset_id }} {{ check.scope }}<span v-if="check.condition"> / {{ check.condition }}</span>
            · {{ check.sample_count }} 个真实样本（{{ check.sample_ids.join('、') }}），指标状态 {{ JSON.stringify(check.metric_status_counts) }}
          </p>
        </li>
      </ol>
    </details>
    <button v-if="['FAILED', 'NEEDS_INPUT'].includes(job.status)" type="button" class="button" @click="submit(true)">用更新后的信息重试</button>
    <ul v-if="job.result?.evidence"><li v-for="item in job.result.evidence" :key="item">{{ item }}</li></ul>
    <RouterLink v-if="job.result?.model_id" class="button" to="/new">新建评测</RouterLink>
  </section>
</template>
