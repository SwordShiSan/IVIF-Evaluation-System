<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ArrowUpRight, Archive, RefreshCw, Upload } from 'lucide-vue-next'
import { RouterLink } from 'vue-router'
import { api, errorText, post } from '../lib'

type Algorithm = {
  model_id: string
  name: string
  kind?: string
  algorithm_id: string
  version: string
  status: 'PUBLISHED' | 'RETIRED'
  legacy?: boolean
  training?: { status?: string; role?: string; input_domain?: string; evaluation_profile?: string; datasets?: { dataset_id: string; split?: string; task?: string }[] }
  capabilities?: { inputs?: string[]; artifacts?: string[] }
  metadata?: Record<string, unknown>
}

const rows = ref<Algorithm[]>([])
const loading = ref(true)
const busy = ref('')
const error = ref('')
const filter = ref('all')
const visibleRows = computed(() => rows.value.filter(item => filter.value === 'all' || item.status === filter.value))

async function load() {
  loading.value = true
  error.value = ''
  try { rows.value = (await api<{ algorithms: Algorithm[] }>('/api/admin/algorithms')).algorithms }
  catch (cause) { error.value = errorText(cause) }
  finally { loading.value = false }
}

async function setStatus(row: Algorithm) {
  busy.value = row.model_id
  error.value = ''
  try {
    await api(`/api/admin/algorithms/${encodeURIComponent(row.model_id)}/${row.status === 'PUBLISHED' ? 'retire' : 'publish'}`, post({}))
    await load()
  } catch (cause) { error.value = errorText(cause) }
  finally { busy.value = '' }
}

function trainingText(row: Algorithm) {
  const training = row.training
  if (training?.status === 'untrained') return '无需训练'
  if (training?.evaluation_profile === 'generalization') return '泛化性方法（训练来源不作准入限制）'
  if (!training?.datasets?.length) return '来源未知（可照常评测和比较）'
  const role = training.role === 'downstream_baseline' ? '下游基准权重 · 融合图像输入'
    : training.role === 'fusion' ? '融合算法 · 红外/可见光源图输入' : ''
  const taskName: Record<string, string> = { image_fusion: '图像融合',
    object_detection_on_fused_images: '融合图像目标检测',
    semantic_segmentation_on_fused_images: '融合图像语义分割' }
  const datasets = training.datasets.map(item => `${item.dataset_id}${item.split ? ` · ${item.split}` : ''}`
    + (item.task ? ` · ${taskName[item.task] || item.task}` : '')).join('、')
  return [role, datasets].filter(Boolean).join('；')
}

onMounted(load)
</script>

<template>
  <div class="page-heading">
    <div><h1>算法管理</h1><p>管理已登记的算法版本、能力声明和训练来源说明。只有已发布版本可用于新评测。</p></div>
    <div class="toolbar">
      <button class="button outline" :disabled="loading" @click="load"><RefreshCw :size="16"/> 刷新</button>
      <RouterLink class="button solid" to="/algorithms/import"><Upload :size="16"/> 导入算法</RouterLink>
    </div>
  </div>

  <p v-if="error" class="notice error" role="alert">{{ error }}</p>

      <section class="card">
    <div class="section-heading"><div><h2>算法版本</h2><p class="muted">源码和权重按摘要区分；下架不会删除历史评测。</p></div>
      <label class="compact-label">状态
        <select v-model="filter" aria-label="筛选算法状态">
          <option value="all">全部</option><option value="PUBLISHED">已发布</option><option value="RETIRED">已下架</option>
        </select>
      </label>
    </div>
    <p v-if="loading" class="empty-state" role="status">正在载入算法目录…</p>
    <p v-else-if="!visibleRows.length" class="empty-state">没有符合条件的版本。可从算法导入开始。</p>
    <div v-else class="table-scroll">
      <table>
      <thead><tr><th>算法 / 版本</th><th>输出能力</th><th>训练来源（说明）</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="row in visibleRows" :key="row.model_id">
            <td class="wrap-cell"><strong>{{ row.name }}</strong><small>{{ row.algorithm_id }} · {{ row.version }}</small><small class="digest">{{ row.model_id }}</small></td>
            <td class="wrap-cell"><span>{{ (row.capabilities?.artifacts || []).join('、') || row.kind || '融合输出' }}</span><small>输入：{{ (row.capabilities?.inputs || []).join('、') || '—' }}</small></td>
            <td class="wrap-cell">{{ trainingText(row) }}</td>
            <td><span class="pill" :data-state="row.status">{{ row.status === 'PUBLISHED' ? '已发布' : '已下架' }}</span><small v-if="row.legacy">兼容登记版本</small></td>
            <td><button class="button outline" :disabled="busy === row.model_id" @click="setStatus(row)">
              <Archive v-if="row.status === 'PUBLISHED'" :size="15"/><ArrowUpRight v-else :size="15"/>
              {{ busy === row.model_id ? '处理中…' : row.status === 'PUBLISHED' ? '下架' : '重新发布' }}
            </button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>

  <section class="card spaced manager-note">
    <strong>导入新算法</strong>
    <p>打开导入向导后，选择 ZIP 或服务器暂存目录，尽量说明权重训练来源，并用真实样本完成脚本验收。来源未知不影响评测和比较，系统会在结果中如实标注。</p>
    <RouterLink class="button text-button" to="/algorithms/import">前往导入向导 <ArrowUpRight :size="15"/></RouterLink>
  </section>
</template>

<style scoped>
.section-heading { align-items: end; }
.section-heading p { margin: 5px 0 0; }
.compact-label { display: grid; gap: 5px; font-size: 12px; color: var(--muted); }
.manager-note p { max-width: 760px; color: var(--muted); font-size: 13px; }
td .button { white-space: nowrap; }
</style>
