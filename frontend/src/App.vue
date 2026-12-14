<script setup lang="ts">
import { Boxes, Database, GitCompareArrows, Layers3, ListChecks, Plus } from 'lucide-vue-next'
import { onMounted } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { startFleetPolling } from './fleet'

const route = useRoute()
onMounted(startFleetPolling)
const nav = [
  { to: '/new', label: '新建评测', icon: Plus },
  { to: '/algorithms', label: '算法管理', icon: Boxes },
  { to: '/datasets', label: '数据集管理', icon: Database },
  { to: '/runs', label: '运行记录', icon: ListChecks },
  { to: '/compare', label: '结果比较', icon: GitCompareArrows },
]
</script>

<template>
  <a class="skip-link" href="#main-content">跳转到主要内容</a>
  <div class="shell">
    <aside class="sidebar">
      <RouterLink class="brand" to="/new" aria-label="IVIF 评测工作台">
        <span class="brand-mark"><Layers3 :size="22" :stroke-width="2.3" /></span>
        <span><strong>IVIF</strong><small>融合评测工作台</small></span>
      </RouterLink>
      <nav aria-label="主导航">
        <RouterLink v-for="item in nav" :key="item.to" :to="item.to"
          :class="{ active: route.path === item.to || route.path.startsWith(item.to + '/') }">
          <component :is="item.icon" :size="18" />
          {{ item.label }}
        </RouterLink>
      </nav>
    </aside>
    <div class="workspace">
      <main id="main-content" class="content" tabindex="-1">
        <RouterView />
      </main>
    </div>
  </div>
</template>
