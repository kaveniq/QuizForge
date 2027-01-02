<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import ImportProgress from '@/components/ImportProgress.vue'
import { isImporting, useImportPolling } from '@/importPolling'
import QuestionEditor from '@/components/QuestionEditor.vue'
import {
  downloadDocumentCanonicalText,
  formatApiErrorMessage,
  getDocumentCanonicalText,
  listExtractionFailures,
  recoverExtractionFailure,
  retryExtractionFailures,
} from '@/api/client'

const PAGE_SIZE = 20
const RECOGNIZED_LABELS = {
  question_no: '题号',
  type: '题型',
  stem: '题干',
  options: '选项',
  answer: '答案',
  analysis: '解析',
  key_points: '采分点',
}
const CLEANING_SUMMARY_LABELS = [
  ['removed_control_chars', '清理异常字符'],
  ['stripped_header_footer_lines', '剔除页眉页脚/水印'],
  ['stripped_page_number_lines', '剔除孤立页码'],
  ['stitched_lines', '智能缝合断行'],
  ['detached_answers_merged', '对齐分离答案'],
  ['detached_answers_unmatched', '未匹配分离答案'],
]
const NO_EXCERPT = '历史记录未留存原文，无法重新识别；可手动订正或删除旧文档后重新上传。'

const route = useRoute()
const documentId = computed(() => Number(route.params.documentId))
const page = ref(null)
const loading = ref(false)
const loadError = ref('')
const skip = ref(0)
const statusFilter = ref('all')
const editingId = ref(null)
const saving = ref(false)
const saveError = ref('')
const feedback = ref('')
const retrying = ref(false)
const retryError = ref('')
const canonicalOpen = ref(false)
const canonicalLoading = ref(false)
const canonicalError = ref('')
const canonicalData = ref(null)
const exporting = ref(false)
const exportError = ref('')
const copied = ref(false)
let loadSequence = 0
let canonicalSequence = 0
let canonicalAbortController = null
let exportSequence = 0

const backLink = computed(() => ({
  name: 'banks',
  query: page.value ? { bank_id: String(page.value.document.bank_id) } : {},
}))

async function loadPage(offset, quiet = false) {
  const sequence = ++loadSequence
  const activeFilter = statusFilter.value
  if (!quiet) loading.value = true
  loadError.value = ''
  try {
    const params = { skip: offset, limit: PAGE_SIZE }
    if (activeFilter === 'pending') params.status = 'pending'
    let result = await listExtractionFailures(documentId.value, params)
    if (sequence !== loadSequence) return
    if (result.items.length === 0 && offset > 0 && result.total > 0) {
      const lastOffset = Math.floor((result.total - 1) / PAGE_SIZE) * PAGE_SIZE
      result = await listExtractionFailures(documentId.value, { ...params, skip: lastOffset })
      if (sequence !== loadSequence) return
      offset = lastOffset
    }
    page.value = result
    skip.value = offset
  } catch (error) {
    if (sequence === loadSequence) loadError.value = formatApiErrorMessage(error)
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

function setFilter(nextFilter) {
  if (saving.value || retrying.value || statusFilter.value === nextFilter) return
  statusFilter.value = nextFilter
  editingId.value = null
  saveError.value = ''
  loadPage(0)
}

function openEditor(id) {
  editingId.value = id
  saveError.value = ''
  feedback.value = ''
}

function changePage(offset) {
  if (saving.value || retrying.value) return
  loadPage(offset)
}

function abortCanonicalPreview() {
  canonicalSequence += 1
  if (canonicalAbortController) {
    canonicalAbortController.abort()
    canonicalAbortController = null
  }
}

async function openCanonicalPreview() {
  abortCanonicalPreview()
  const sequence = canonicalSequence
  const id = documentId.value
  const controller = new AbortController()
  canonicalAbortController = controller
  canonicalOpen.value = true
  canonicalLoading.value = true
  canonicalData.value = null
  canonicalError.value = ''
  copied.value = false
  try {
    const data = await getDocumentCanonicalText(id, { signal: controller.signal })
    if (sequence !== canonicalSequence || id !== documentId.value) return
    canonicalData.value = data
  } catch (error) {
    if (sequence !== canonicalSequence || id !== documentId.value) return
    if (error && typeof error === 'object' && error.name === 'AbortError') return
    canonicalError.value = formatApiErrorMessage(error)
  } finally {
    if (sequence === canonicalSequence) {
      canonicalLoading.value = false
      if (canonicalAbortController === controller) {
        canonicalAbortController = null
      }
    }
  }
}

function closeCanonicalPreview() {
  abortCanonicalPreview()
  canonicalOpen.value = false
  canonicalLoading.value = false
  copied.value = false
}

async function copyCanonicalText() {
  const text = canonicalData.value?.canonical_text
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    copied.value = true
  } catch {
    canonicalError.value = '复制失败，请手动选中文本复制。'
  }
}

async function exportCanonicalText() {
  if (exporting.value) return
  const sequence = ++exportSequence
  const id = documentId.value
  exporting.value = true
  exportError.value = ''
  try {
    await downloadDocumentCanonicalText(id, 'md')
  } catch (error) {
    if (sequence === exportSequence && id === documentId.value) {
      exportError.value = formatApiErrorMessage(error)
    }
  } finally {
    if (sequence === exportSequence) {
      exporting.value = false
    }
  }
}

async function recover(failure, question) {
  if (saving.value || retrying.value) return
  const id = documentId.value
  saving.value = true
  saveError.value = ''
  try {
    const result = await recoverExtractionFailure(id, failure.id, question)
    if (id !== documentId.value) return
    if (statusFilter.value === 'pending') {
      page.value.items = page.value.items.filter((item) => item.id !== failure.id)
    } else {
      page.value.items = page.value.items.map((item) => item.id === failure.id ? result.failure : item)
    }
    feedback.value = `已补录，刷题顺序号为 ${result.question.order_index}。`
    editingId.value = null
    await loadPage(skip.value)
  } catch (error) {
    if (id === documentId.value) saveError.value = formatApiErrorMessage(error)
  } finally {
    saving.value = false
  }
}

async function retry(failureId = null) {
  if (retrying.value || saving.value) return
  const id = documentId.value
  retrying.value = true
  retryError.value = ''
  feedback.value = ''
  try {
    const result = await retryExtractionFailures(id, failureId)
    if (id !== documentId.value) return
    feedback.value = `识别成功 ${result.succeeded} 项，新增 ${result.created_questions} 题，失败 ${result.failed} 项，缺原文跳过 ${result.skipped_no_excerpt} 项，已补录跳过 ${result.skipped_resolved} 项。`
    if (result.items.some((item) => item.failure_id === editingId.value && item.status === 'succeeded')) {
      editingId.value = null
    }
    await loadPage(skip.value)
  } catch (error) {
    if (id === documentId.value) retryError.value = formatApiErrorMessage(error)
  } finally {
    retrying.value = false
  }
}

function formatRecognized(value) {
  if (value == null) return '未识别'
  return typeof value === 'string' && value ? value : JSON.stringify(value, null, 2)
}

useImportPolling(() => isImporting(page.value?.document.latest_import_job) && documentId.value, async () => {
  if (!saving.value && !retrying.value && !loading.value) await loadPage(skip.value, true)
})

watch(documentId, () => {
  abortCanonicalPreview()
  exportSequence += 1
  page.value = null
  statusFilter.value = 'all'
  editingId.value = null
  feedback.value = ''
  retryError.value = ''
  canonicalOpen.value = false
  canonicalLoading.value = false
  canonicalData.value = null
  canonicalError.value = ''
  exporting.value = false
  exportError.value = ''
  copied.value = false
  loadPage(0)
}, { immediate: true })

onBeforeUnmount(() => {
  abortCanonicalPreview()
})
</script>

<template>
  <section class="document-view">
    <RouterLink :to="backLink">返回题库</RouterLink>
    <header v-if="page">
      <div class="doc-title-row">
        <div>
          <h1>{{ page.document.filename }}</h1>
          <p>导入时间 {{ new Date(page.document.created_at).toLocaleString('zh-CN', { hour12: false }) }}</p>
        </div>
        <div v-if="page.document.has_canonical_text" class="doc-canonical-actions">
          <button type="button" :disabled="canonicalLoading" @click="openCanonicalPreview">
            预览干净文本
          </button>
          <button type="button" :disabled="exporting" @click="exportCanonicalText">
            {{ exporting ? '正在导出…' : '导出文本' }}
          </button>
        </div>
      </div>
      <p v-if="exportError" class="state state--error" role="alert">{{ exportError }}</p>
      <ImportProgress v-if="page.document.latest_import_job" :job="page.document.latest_import_job" :bank-id="page.document.bank_id" />
      <div class="counts" role="group" aria-label="文档统计与失败明细筛选">
        <div class="count-card">
          <span class="count-label">导入成功</span>
          <strong class="count-value">{{ page.document.question_count }}</strong>
        </div>
        <button
          type="button"
          class="count-card count-card--filter"
          :class="{ 'count-card--active': statusFilter === 'all' }"
          :aria-pressed="statusFilter === 'all'"
          :disabled="saving || retrying"
          @click="setFilter('all')"
        >
          <span class="count-label">导入失败</span>
          <strong class="count-value">{{ page.document.failed_count }}</strong>
        </button>
        <button
          type="button"
          class="count-card count-card--filter"
          :class="{ 'count-card--active': statusFilter === 'pending' }"
          :aria-pressed="statusFilter === 'pending'"
          :disabled="saving || retrying"
          @click="setFilter('pending')"
        >
          <span class="count-label">待处理</span>
          <strong class="count-value">{{ page.document.pending_count }}</strong>
        </button>
        <div class="count-card">
          <span class="count-label">已补录</span>
          <strong class="count-value">{{ page.document.recovered_count }}</strong>
        </div>
        <div class="count-card">
          <span class="count-label">无明细</span>
          <strong class="count-value">{{ page.document.unavailable_count }}</strong>
        </div>
      </div>
      <p v-if="page.document.skipped_duplicate_count > 0" class="dedup-hint">
        去重跳过 {{ page.document.skipped_duplicate_count }} 条
      </p>
      <p v-if="page.document.unavailable_count" class="notice">
        有 {{ page.document.unavailable_count }} 条失败只保留了计数，缺少可供补录的历史明细。
      </p>
      <button
        type="button"
        :disabled="saving || retrying || loading || !page.document.retryable_count"
        @click="retry()"
      >{{ retrying ? '正在重新识别…' : `重新识别全部失败项 (${page.document.retryable_count})` }}</button>
      <p
        v-if="!page.document.retryable_count && (page.document.pending_count || page.document.unavailable_count)"
        class="notice"
      >{{ NO_EXCERPT }}</p>
    </header>

    <p v-if="loadError" class="state state--error" role="alert">
      {{ loadError }}
      <button type="button" :disabled="loading || saving" @click="loadPage(skip)">重新加载</button>
    </p>
    <p v-if="loading" class="state state--loading" role="status">正在读取失败明细…</p>
    <div v-if="feedback" class="banner banner--ok" role="status">{{ feedback }}</div>
    <div v-if="retryError" class="state state--error" role="alert">{{ retryError }}</div>

    <template v-if="page">
      <h2>{{ statusFilter === 'pending' ? '失败明细（待处理）' : '失败明细' }}</h2>
      <div v-if="page.total === 0" class="state state--empty">
        <template v-if="statusFilter === 'pending'">
          <p class="empty-text">
            {{ page.document.recovered_count > 0 ? '当前没有待处理的失败明细，所有可补录条目均已处理完成。' : '当前没有待处理的失败明细。' }}
          </p>
          <button
            v-if="page.document.failed_count > 0"
            type="button"
            class="empty-action"
            :disabled="saving || retrying"
            @click="setFilter('all')"
          >查看全部失败明细</button>
        </template>
        <p v-else class="empty-text">
          {{ page.document.unavailable_count ? '此文档没有保留失败明细。' : '此文档没有失败明细。' }}
        </p>
      </div>
      <article v-for="failure in page.items" :key="failure.id" class="failure">
        <div class="failure-header">
          <h3>{{ failure.reason }}</h3>
          <span>{{ failure.status === 'recovered' ? '已补录' : '待处理' }}</span>
        </div>
        <p v-if="failure.source_excerpt?.trim()" class="source">{{ failure.source_excerpt }}</p>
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

        <div v-if="failure.status !== 'recovered'" class="failure-actions">
          <button
            type="button" :disabled="saving || retrying || !failure.source_excerpt?.trim()"
            @click="retry(failure.id)"
          >重新识别</button>
          <button
            v-if="editingId !== failure.id" type="button" :disabled="saving || retrying"
            @click="openEditor(failure.id)"
          >人工订正</button>
          <p v-if="!failure.source_excerpt?.trim()" class="muted">{{ NO_EXCERPT }}</p>
        </div>
        <RouterLink
          v-if="failure.recovered_question_id != null"
          :to="{ name: 'quiz', query: { bank_id: page.document.bank_id, question_id: failure.recovered_question_id } }"
        >查看补录题目</RouterLink>
        <QuestionEditor
          v-else-if="editingId === failure.id"
          :key="failure.id"
          :initial="failure.recognized"
          :saving="saving || retrying"
          :error="saveError"
          submit-label="补录入库"
          @submit="recover(failure, $event)"
          @cancel="editingId = null"
        />
      </article>

      <nav v-if="page.total > PAGE_SIZE" class="pagination" aria-label="失败明细分页">
        <button type="button" :disabled="loading || saving || retrying || !skip" @click="changePage(skip - PAGE_SIZE)">上一页</button>
        <span>第 {{ 1 + skip / PAGE_SIZE }} 页，共 {{ Math.ceil(page.total / PAGE_SIZE) }} 页</span>
        <button type="button" :disabled="loading || saving || retrying || skip + PAGE_SIZE >= page.total" @click="changePage(skip + PAGE_SIZE)">下一页</button>
      </nav>
    </template>

    <div
      v-if="canonicalOpen"
      class="modal-backdrop"
      role="presentation"
      @click.self="closeCanonicalPreview"
    >
      <div class="canonical-modal" role="dialog" aria-modal="true" aria-labelledby="canonical-modal-title">
        <header class="canonical-modal-header">
          <h2 id="canonical-modal-title">标准干净文本预览</h2>
          <div class="canonical-modal-actions">
            <button
              type="button"
              :disabled="canonicalLoading || !canonicalData?.canonical_text"
              @click="copyCanonicalText"
            >{{ copied ? '已复制' : '一键复制' }}</button>
            <button
              type="button"
              :disabled="exporting || !canonicalData?.has_canonical_text"
              @click="exportCanonicalText"
            >导出文本</button>
            <button type="button" @click="closeCanonicalPreview">关闭</button>
          </div>
        </header>

        <p v-if="canonicalLoading" class="state state--loading" role="status">正在加载标准干净文本…</p>
        <p v-else-if="canonicalError" class="state state--error" role="alert">{{ canonicalError }}</p>
        <p v-else-if="!canonicalData?.has_canonical_text" class="state state--empty">
          该文档暂无可用的标准干净文本。
        </p>
        <template v-else>
          <div v-if="canonicalData.cleaning_summary" class="cleaning-summary">
            <span
              v-for="[key, label] in CLEANING_SUMMARY_LABELS"
              :key="key"
              class="summary-chip"
            >{{ label }}：{{ canonicalData.cleaning_summary[key] ?? 0 }}</span>
          </div>
          <pre class="canonical-text-body">{{ canonicalData.canonical_text }}</pre>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.document-view { max-width: 850px; margin: 0 auto; overflow-wrap: anywhere; }
a { color: var(--qf-accent); }
h1 { margin-bottom: 0.25rem; }
header p, .muted { color: var(--qf-muted); }
.doc-title-row { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 0.75rem; }
.doc-canonical-actions { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.5rem; }
.counts { display: flex; flex-wrap: wrap; gap: 0.6rem; margin: 1rem 0 0.6rem; }
.count-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  min-width: 5.5rem;
  background: var(--qf-surface);
  border: 1px solid var(--qf-border);
  border-radius: 8px;
  padding: 0.55rem 0.85rem;
  text-align: left;
}
.count-label { font-size: 0.85rem; color: var(--qf-muted); }
.count-value { margin-top: 0.2rem; font-size: 1.2rem; font-weight: 600; color: var(--qf-text); }
.count-card--filter {
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease;
}
.count-card--filter:hover:not(:disabled):not(.count-card--active) {
  border-color: var(--qf-accent);
  background: #f8fafc;
}
.count-card--active {
  border-color: var(--qf-accent);
  background: var(--qf-accent-soft);
  box-shadow: 0 0 0 1px var(--qf-accent);
}
.count-card--active .count-label,
.count-card--active .count-value {
  color: var(--qf-accent);
}
.dedup-hint { margin: 0 0 0.75rem; font-size: 0.88rem; color: var(--qf-muted); }
dt { color: var(--qf-muted); }
.empty-text { margin: 0; }
.empty-action { margin-top: 0.65rem; }
.notice { padding: 0.75rem; background: var(--qf-warn-bg); }
.failure { background: var(--qf-surface); border: 1px solid var(--qf-border); border-radius: 8px; padding: 1rem; margin: 0 0 0.7rem; }
.failure-header { display: flex; gap: 0.8rem; align-items: start; justify-content: space-between; }
.failure-header h3 { margin: 0; font-size: 1rem; }
.failure-header span { white-space: nowrap; color: var(--qf-muted); font-size: 0.85rem; }
.failure-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; margin-block: 0.5rem; }
.failure-actions p { margin: 0; }
.source { white-space: pre-wrap; background: var(--qf-bg); border-radius: 6px; padding: 0.6rem; }
details { margin: 0.6rem 0; }
summary { cursor: pointer; }
.recognized { display: grid; grid-template-columns: auto 1fr; gap: 0.35rem 0.7rem; }
.recognized dd { margin: 0; white-space: pre-wrap; }
.pagination { display: flex; gap: 0.7rem; align-items: center; justify-content: center; margin: 1rem 0; }
button { font: inherit; background: var(--qf-surface); color: var(--qf-text); border: 1px solid var(--qf-border); padding: 0.35rem 0.65rem; border-radius: 6px; cursor: pointer; }
button:disabled { opacity: 0.55; cursor: default; }
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 1rem;
  z-index: 1000;
}
.canonical-modal {
  width: min(820px, 100%);
  max-height: 85vh;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  background: var(--qf-surface);
  border: 1px solid var(--qf-border);
  border-radius: 10px;
  padding: 1rem 1.2rem;
}
.canonical-modal-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.6rem;
}
.canonical-modal-header h2 { margin: 0; font-size: 1.1rem; }
.canonical-modal-actions { display: flex; flex-wrap: wrap; gap: 0.45rem; }
.cleaning-summary { display: flex; flex-wrap: wrap; gap: 0.45rem; }
.summary-chip {
  font-size: 0.82rem;
  padding: 0.2rem 0.55rem;
  border-radius: 999px;
  background: var(--qf-bg);
  border: 1px solid var(--qf-border);
  color: var(--qf-muted);
}
.canonical-text-body {
  margin: 0;
  padding: 0.85rem;
  background: var(--qf-bg);
  border: 1px solid var(--qf-border);
  border-radius: 6px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.88rem;
  line-height: 1.55;
  flex: 1;
}
</style>
