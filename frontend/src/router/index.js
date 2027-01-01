import { createRouter, createWebHistory } from 'vue-router'
import BankView from '@/views/BankView.vue'
import DocumentView from '@/views/DocumentView.vue'
import QuizView from '@/views/QuizView.vue'
import WrongView from '@/views/WrongView.vue'
import IssueView from '@/views/IssueView.vue'

const routes = [
  { path: '/', redirect: '/banks' },
  { path: '/banks', name: 'banks', component: BankView, meta: { title: '题库管理' } },
  {
    path: '/documents/:documentId',
    name: 'document',
    component: DocumentView,
    meta: { title: '文档导入明细' },
  },
  { path: '/quiz', name: 'quiz', component: QuizView, meta: { title: '刷题练习' } },
  { path: '/wrong', name: 'wrong', component: WrongView, meta: { title: '错题列表' } },
  { path: '/issues', name: 'issues', component: IssueView, meta: { title: '异常清单' } },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router
