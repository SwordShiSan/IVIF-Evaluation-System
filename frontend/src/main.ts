import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import NewRun from './views/NewRun.vue'
import RunList from './views/RunList.vue'
import RunDetail from './views/RunDetail.vue'
import CompareRuns from './views/CompareRuns.vue'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/new' },
    { path: '/new', component: NewRun, meta: { title: '新建评测' } },
    { path: '/runs', component: RunList, meta: { title: '运行记录' } },
    { path: '/runs/:source/:id', component: RunDetail, meta: { title: '运行详情' } },
    { path: '/compare', component: CompareRuns, meta: { title: '结果比较' } },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

createApp(App).use(router).mount('#app')
