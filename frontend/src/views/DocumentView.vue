<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import QuestionEditor from '@/components/QuestionEditor.vue'
import {
  formatApiErrorMessage,
  listExtractionFailures,
  recoverExtractionFailure,
} from '@/api/client'

const PAGE_SIZE = 20
const RECOGNIZED_LABELS = {
  question_no: '题号',
  type: '题型',
  stem: '题干',
  options: '选项',
  answer: '答案',
  analysis: '解析',
}

const route = useRoute()
const documentId = computed(() => Number(route.params.documentId))
const page = ref(null)
const loading = ref(false)
const loadError = ref('')
const skip = ref(0)
const editingId = ref(null)
const saving = ref(false)
const saveError = ref('')
const feedback = ref('')
let loadSequence = 0

const backLink = computed(() => ({
  name: 'banks',
  query: page.value ? { bank_id: String(page.value.document.bank_id) } : {},
}))

async function loadPage(offset) {
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = ''
  try {
    const result = await listExtractionFailures(documentId.value, { skip: offset, limit: PAGE_SIZE })
    if (sequence !== loadSequence) return
    page.value = result
    skip.value = offset
  } catch (error) {
    if (sequence === loadSequence) loadError.value = formatApiErrorMessage(error)
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

function openEditor(id) {
  editingId.value = id
  saveError.value = ''
  feedback.value = ''
}

function changePage(offset) {
  if (saving.value) return
  loadPage(offset)
}

async function recover(failure, question) {
  if (saving.value) return
  const id = documentId.value
  saving.value = true
  saveError.value = ''
  try {
    const result = await recoverExtractionFailure(id, failure.id, question)
    if (id !== documentId.value) return
    page.value.items = page.value.items.map((item) => item.id === failure.id ? result.failure : item)
    feedback.value = `已补录，刷题顺序号为 ${result.question.order_index}。`
    editingId.value = null
    await loadPage(skip.value)
  } catch (error) {
    if (id === documentId.value) saveError.value = formatApiErrorMessage(error)
  } finally {
    saving.value = false
  }
}

function formatRecognized(value) {
  if (value == null) return '未识别'
  return typeof value === 'string' && value ? value : JSON.stringify(value, null, 2)
}

watch(documentId, () => {
  page.value = null
  editingId.value = null
  feedback.value = ''
  loadPage(0)
}, { immediate: true })
</script>

<template>
  <section class="document-view">
    <RouterLink :to="backLink">返回题库</RouterLink>
    <header v-if="page">
      <h1>{{ page.document.filename }}</h1>
      <p>导入时间 {{ new Date(page.document.created_at).toLocaleString('zh-CN', { hour12: false }) }}</p>
      <dl class="counts">
        <div><dt>导入成功</dt><dd>{{ page.document.question_count }}</dd></div>
        <div><dt>导入失败</dt><dd>{{ page.document.failed_count }}</dd></div>
        <div><dt>待处理</dt><dd>{{ page.document.pending_count }}</dd></div>
        <div><dt>已补录</dt><dd>{{ page.document.recovered_count }}</dd></div>
        <div><dt>无明细</dt><dd>{{ page.document.unavailable_count }}</dd></div>
      </dl>
      <p v-if="page.document.unavailable_count" class="notice">
        有 {{ page.document.unavailable_count }} 条失败只保留了计数，缺少可供补录的历史明细。
      </p>
    </header>

    <p v-if="loadError" class="state state--error" role="alert">
      {{ loadError }}
      <button type="button" :disabled="loading || saving" @click="loadPage(skip)">重新加载</button>
    </p>
    <p v-if="loading" class="state state--loading" role="status">正在读取失败明细…</p>
    <div v-if="feedback" class="banner banner--ok" role="status">{{ feedback }}</div>

    <template v-if="page">
      <h2>失败明细</h2>
      <p v-if="page.total === 0" class="state state--empty">
        {{ page.document.unavailable_count ? '此文档没有保留失败明细。' : '此文档没有失败明细。' }}
      </p>
      <article v-for="failure in page.items" :key="failure.id" class="failure">
        <div class="failure-header">
          <h3>{{ failure.reason }}</h3>
          <span>{{ failure.status === 'recovered' ? '已补录' : '待处理' }}</span>
        </div>
        <p v-if="failure.source_excerpt" class="source">{{ failure.source_excerpt }}</p>
        <p v-else-if="failure.excerpt" class="source">导入摘要 · {{ failure.excerpt }}</p>
        <p v-else class="muted">没有可定位的原文片段。</p>
        <details v-if="Object.values(failure.recognized).some((value) => value != null)">
          <summary>已识别字段</summary>
          <dl class="recognized">
            <template v-for="(label, field) in RECOGNIZED_LABELS" :key="field">
              <dt>{{ label }}</dt>
              <dd>{{ formatRecognized(failure.recognized[field]) }}</dd>
            </template>
          </dl>
        </details>
        <p v-else class="muted">没有已识别的题目字段，可对照原题手动填写。</p>

        <RouterLink
          v-if="failure.recovered_question_id != null"
          :to="{ name: 'quiz', query: { bank_id: page.document.bank_id, question_id: failure.recovered_question_id } }"
        >查看补录题目</RouterLink>
        <QuestionEditor
          v-else-if="editingId === failure.id"
          :initial="failure.recognized"
          :saving="saving"
          :error="saveError"
          submit-label="补录入库"
          @submit="recover(failure, $event)"
          @cancel="editingId = null"
        />
        <button v-else type="button" :disabled="saving" @click="openEditor(failure.id)">订正</button>
      </article>

      <nav v-if="page.total > PAGE_SIZE" class="pagination" aria-label="失败明细分页">
        <button type="button" :disabled="loading || saving || !skip" @click="changePage(skip - PAGE_SIZE)">上一页</button>
        <span>第 {{ 1 + skip / PAGE_SIZE }} 页，共 {{ Math.ceil(page.total / PAGE_SIZE) }} 页</span>
        <button type="button" :disabled="loading || saving || skip + PAGE_SIZE >= page.total" @click="changePage(skip + PAGE_SIZE)">下一页</button>
      </nav>
    </template>
  </section>
</template>

<style scoped>
.document-view { max-width: 850px; margin: 0 auto; overflow-wrap: anywhere; }
a { color: var(--qf-accent); }
h1 { margin-bottom: 0.25rem; }
header p, .muted { color: var(--qf-muted); }
.counts { display: flex; flex-wrap: wrap; gap: 0.6rem; }
.counts div { background: var(--qf-surface); border: 1px solid var(--qf-border); border-radius: 8px; padding: 0.55rem 0.8rem; }
dt { color: var(--qf-muted); }
.counts dd { margin: 0.2rem 0 0; font-size: 1.2rem; font-weight: 600; }
.notice { padding: 0.75rem; background: var(--qf-warn-bg); }
.failure { background: var(--qf-surface); border: 1px solid var(--qf-border); border-radius: 8px; padding: 1rem; margin: 0 0 0.7rem; }
.failure-header { display: flex; gap: 0.8rem; align-items: start; justify-content: space-between; }
.failure-header h3 { margin: 0; font-size: 1rem; }
.failure-header span { white-space: nowrap; color: var(--qf-muted); font-size: 0.85rem; }
.source { white-space: pre-wrap; background: var(--qf-bg); border-radius: 6px; padding: 0.6rem; }
details { margin: 0.6rem 0; }
summary { cursor: pointer; }
.recognized { display: grid; grid-template-columns: auto 1fr; gap: 0.35rem 0.7rem; }
.recognized dd { margin: 0; white-space: pre-wrap; }
.pagination { display: flex; gap: 0.7rem; align-items: center; justify-content: center; margin: 1rem 0; }
button { font: inherit; background: var(--qf-surface); color: var(--qf-text); border: 1px solid var(--qf-border); padding: 0.35rem 0.65rem; border-radius: 6px; cursor: pointer; }
button:disabled { opacity: 0.55; cursor: default; }
</style>
