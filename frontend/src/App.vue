<script setup lang="ts">
import { Boxes, ChevronRight, Database, GitCompareArrows, Layers3, LayoutDashboard, ListChecks, Menu, Plus, X } from 'lucide-vue-next'
import { onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { fleetNodes, startFleetPolling } from './fleet'

const route = useRoute()
onMounted(startFleetPolling)
const menuOpen = ref(false)
watch(() => route.fullPath, () => { menuOpen.value = false })
const workNav = [
  { to: '/', label: '工作台概览', icon: LayoutDashboard },
  { to: '/new', label: '新建评测', icon: Plus },
  { to: '/runs', label: '运行记录', icon: ListChecks },
  { to: '/compare', label: '结果比较', icon: GitCompareArrows },
]
const assetNav = [
  { to: '/algorithms', label: '算法管理', icon: Boxes },
  { to: '/datasets', label: '数据集管理', icon: Database },
]
const active = (path: string) => path === '/' ? route.path === '/' : route.path === path || route.path.startsWith(path + '/')
</script>

<template>
  <a class="skip-link" href="#main-content">跳转到主要内容</a>
  <div class="shell">
    <aside class="sidebar" :class="{ 'menu-open': menuOpen }">
      <RouterLink class="brand" to="/" aria-label="IVIF 评测工作台">
        <span class="brand-mark"><Layers3 :size="22" :stroke-width="2.3" /></span>
        <span><strong>IVIF</strong><small>融合评测工作台</small></span>
      </RouterLink>
      <nav aria-label="主导航">
        <span class="nav-heading">评测工作台</span>
        <RouterLink v-for="item in workNav" :key="item.to" :to="item.to" :class="{ active: active(item.to) }">
          <component :is="item.icon" :size="18" />{{ item.label }}
        </RouterLink>
        <span class="nav-heading">资产管理</span>
        <RouterLink v-for="item in assetNav" :key="item.to" :to="item.to" :class="{ active: active(item.to) }">
          <component :is="item.icon" :size="18" />
          {{ item.label }}
        </RouterLink>
      </nav>
      <div class="sidebar-footer"><span class="online-dot" :class="{ off: !fleetNodes.some(n => n.online) }"></span>
        {{ fleetNodes.filter(n => n.online).length }} / {{ fleetNodes.length }} 节点在线</div>
    </aside>
    <div class="workspace">
      <header class="workspace-bar">
        <button class="button icon-button mobile-menu" :aria-expanded="menuOpen" aria-label="展开导航" @click="menuOpen = !menuOpen">
          <X v-if="menuOpen" :size="19"/><Menu v-else :size="19"/></button>
        <span>IVIF 工作台</span><ChevronRight :size="15"/><strong>{{ route.meta.title || '工作台概览' }}</strong>
      </header>
      <main id="main-content" class="content" tabindex="-1">
        <RouterView />
      </main>
    </div>
  </div>
</template>
