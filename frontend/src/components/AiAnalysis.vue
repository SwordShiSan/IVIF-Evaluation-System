<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { api, downloadResource, errorText, post } from '../lib'
import { fleetPrimaryNode, nodeUrl } from '../fleet'
import { runPath } from '../lib'

type RunRef = { id: string; source: string; node_id?: string; model_name?: string }
type Claim = { claim: string; evidence_ids: string[] }
type Report = {
  report: Record<string, Claim[]>
  facts: { evidence: Record<string, { kind: string; run?: RunRef; metric?: string; row?: { metric: string }; family?: string }> }
}
type Job = { id: string; status: string; result?: Report & { error?: string } }
const props = defineProps<{ runs: RunRef[]; oursKey?: string }>()
const localOurs = ref('')
const job = ref<Job>()
const error = ref('')
const submitting = ref(false)
const key = (run: RunRef) => (run.node_id || fleetPrimaryNode.id) + ':' + run.source + ':' + run.id
const analysisNodeId = computed(() => props.runs[0]?.node_id || fleetPrimaryNode.id)
const emit = defineEmits<{ completed: [id: string]; 'update:oursKey': [key: string] }>()
const ours = computed({ get: () => props.oursKey ?? localOurs.value, set: (value: string) => {
  localOurs.value = value
  emit('update:oursKey', value)
} })
watch(() => job.value?.status === 'SUCCEEDED' ? job.value.id : '', id => { emit('completed', id) })
const sameNode = computed(() => props.runs.every(run => (run.node_id || fleetPrimaryNode.id) === analysisNodeId.value))
const running = computed(() => submitting.value || ['QUEUED', 'RUNNING'].includes(job.value?.status || ''))
let generation = 0
let timer: ReturnType<typeof setTimeout> | undefined
const id = (evidence: string) => 'analysis-' + job.value?.id + '-' + evidence
function reset() { generation++; clearTimeout(timer); job.value = undefined; error.value = ''; submitting.value = false; emit('completed', '') }
watch(() => props.runs.map(key).join('|'), () => { reset(); ours.value = '' })
watch(ours, reset)
onBeforeUnmount(reset)

async function poll(instance: number, identifier: string) {
  if (instance !== generation) return
  try {
    const result = await api<Job>(nodeUrl(analysisNodeId.value, '/api/analyses/' + identifier))
    if (instance !== generation) return
    job.value = result
    if (running.value) timer = setTimeout(() => void poll(instance, identifier), 1200)
  } catch (failure) { if (instance === generation) { error.value = String(failure); job.value = undefined } }
}

async function analyze() {
  if (!sameNode.value) { error.value = 'AI 对比分析暂时要求所选运行位于同一服务器；指标对比仍可跨服务器进行。'; return }
  reset()
  const instance = generation
  submitting.value = true
  const runs = props.runs.map(({ id, source }) => ({ id, source }))
  try {
    const created = await api<Job>(nodeUrl(analysisNodeId.value, '/api/analyses'), post({
      runs, ours: runs.find(run => key(run) === ours.value) || null,
    }))
    if (instance !== generation) return
    job.value = created
    void poll(instance, created.id)
  } catch (failure) { if (instance === generation) error.value = String(failure) }
  finally { if (instance === generation) submitting.value = false }
}
async function exportAnalysis(format: 'json' | 'html') {
  if (!job.value) return
  try { await downloadResource(nodeUrl(analysisNodeId.value, `/api/analyses/${job.value.id}/export/${format}`),
    `analysis-${job.value.id}.${format}`) }
  catch (failure) { error.value = errorText(failure) }
}
</script>

<template>
  <section class="card ai-panel spaced">
    <h2>AI 分析</h2>
    <label v-if="runs.length > 1">Ours<select v-model="ours">
      <option value="">未指定</option>
      <option v-for="run in runs" :key="key(run)" :value="key(run)">{{ run.model_name || run.id.slice(0, 8) }} · {{ run.id.slice(0, 8) }}</option>
    </select></label>
    <button class="button outline" :disabled="running || !runs.length || !sameNode" @click="analyze">
      {{ running ? '分析进行中…' : (job?.status === 'FAILED' ? '重试分析' : '生成分析') }}
    </button>
    <p v-if="!sameNode" class="notice">AI 对比分析暂时要求所选运行位于同一服务器。</p>
    <p v-if="error || job?.result?.error" role="alert">{{ error || job?.result?.error }}</p>
    <div v-if="job?.status === 'SUCCEEDED' && job.result">
      <section v-for="[field, title] in [['findings', '结论'], ['tradeoffs', '取舍'], ['limitations', '限制']]" :key="field">
        <h3>{{ title }}</h3>
        <ul><li v-for="(claim, index) in job.result.report[field]" :key="index">{{ claim.claim }}
          <a v-for="ref in claim.evidence_ids" :key="ref" :href="'#' + id(ref)" class="tag">{{ ref }}</a>
        </li></ul>
      </section>
      <details v-for="(fact, ref) in job.result.facts.evidence" :id="id(ref)" :key="ref">
        <summary>{{ ref }} · {{ fact.metric || fact.row?.metric || fact.family || '评测协议' }}</summary>
        <RouterLink v-if="fact.run" :to="runPath({ ...fact.run, node_id: analysisNodeId })">查看原运行</RouterLink>
        <pre style="white-space: pre-wrap; overflow-wrap: anywhere">{{ JSON.stringify(fact, null, 2) }}</pre>
      </details>
      <button class="button" @click="exportAnalysis('json')">下载 JSON</button>
      <button class="button" @click="exportAnalysis('html')">下载离线报告</button>
    </div>
  </section>
</template>
