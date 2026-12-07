import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import JointInspectionView from '@/views/JointInspectionView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/joint-supplement', name: 'joint-supplement', component: JointInspectionView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
