import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import NewRun from './views/NewRun.vue'
import RunList from './views/RunList.vue'
import RunDetail from './views/RunDetail.vue'
import CompareRuns from './views/CompareRuns.vue'
import AlgorithmImport from './views/AlgorithmImport.vue'
import AlgorithmManager from './views/AlgorithmManager.vue'
import DatasetManager from './views/DatasetManager.vue'
import Dashboard from './views/Dashboard.vue'
import './style.css'
import './design.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Dashboard, meta: { title: '工作台概览' } },
    { path: '/new', component: NewRun, meta: { title: '新建评测' } },
    { path: '/runs', component: RunList, meta: { title: '运行记录' } },
    { path: '/runs/:node/:source/:id', component: RunDetail, meta: { title: '运行详情' } },
    { path: '/runs/:source/:id', component: RunDetail, meta: { title: '运行详情' } },
    { path: '/compare', component: CompareRuns, meta: { title: '结果比较' } },
    { path: '/algorithms/import', component: AlgorithmImport, meta: { title: '导入算法' } },
    { path: '/algorithms', component: AlgorithmManager, meta: { title: '算法管理' } },
    { path: '/datasets', component: DatasetManager, meta: { title: '数据集管理' } },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

createApp(App).use(router).mount('#app')
