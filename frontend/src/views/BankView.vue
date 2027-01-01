<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ApiError,
  listBanks,
  createBank,
  renameBank,
  deleteBank,
  listDocuments,
  deleteDocument,
  uploadDocument,
  formatApiErrorMessage,
} from '@/api/client'

const router = useRouter()
const route = useRoute()

const loading = ref(true)
const listError = ref('')
const banks = ref([])

const actionError = ref('')
const actionSuccess = ref('')

const newBankName = ref('')
const creating = ref(false)

const expandedBankId = ref(null)
const documentsByBank = ref({})
const documentsLoading = ref({})
const documentsError = ref({})
const documentPages = ref({})

const renameTarget = ref(null)
const renameName = ref('')
const renaming = ref(false)
const renameError = ref('')

const deleteTarget = ref(null)
const deleting = ref(false)
const deleteError = ref('')

const uploadBankId = ref(null)
const uploadFile = ref(null)
const uploadInput = ref(null)
const uploading = ref(false)
const uploadResult = ref(null)

const BANK_NAME_MAX = 50
const DOC_MAX_BYTES = 10 * 1024 * 1024
const DOCUMENT_PAGE_SIZE = 20

function clearBanners() {
  actionError.value = ''
  actionSuccess.value = ''
}

function formatDate(iso) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return iso
  }
}

function statusLabel(status) {
  const map = {
    success: '成功',
    partial: '部分成功',
    failed: '失败',
  }
  return map[status] || status
}

function describeUploadError(err) {
  if (!(err instanceof ApiError)) {
    return formatApiErrorMessage(err)
  }
  const { code, message, detail } = err
  if (code === 'DUPLICATE_BANK_NAME') {
    return '题库名称已存在，请使用其他名称。'
  }
  if (code === 'INVALID_FILE_TYPE') {
    return '仅支持 .docx 格式的 Word 文档。'
  }
  if (code === 'FILE_TOO_LARGE') {
    return '文件不能超过 10 MB。'
  }
  if (code === 'DUPLICATE_DOCUMENT' && detail && typeof detail === 'object') {
    const d = /** @type {Record<string, string>} */ (detail)
    return `该文件已于 ${formatDate(d.imported_at)} 导入到题库「${d.bank_name}」（${d.filename}），请勿重复上传。`
  }
  if (code === 'EXTRACTION_FAILED' && detail && typeof detail === 'object') {
    const d = /** @type {{ report?: Array<{ reason: string, excerpt?: string }> }} */ (detail)
    const lines = (d.report || []).map((r) =>
      r.excerpt ? `${r.reason}（${r.excerpt}）` : r.reason || JSON.stringify(r),
    )
    return `文档抽取失败：${message}${lines.length ? '\n' + lines.join('\n') : ''}`
  }
  if (code === 'LLM_UPSTREAM_ERROR' || code === 'LLM_TIMEOUT') {
    return message || (code === 'LLM_TIMEOUT' ? '模型调用超时，请稍后重试。' : '模型服务异常，请稍后重试。')
  }
  return formatApiErrorMessage(err)
}

async function loadBanks() {
  loading.value = true
  listError.value = ''
  try {
    const data = /** @type {{ items: typeof banks.value }} */ (await listBanks({ limit: 100 }))
    banks.value = data.items || []
    if (!banks.value.length) {
      uploadBankId.value = null
    } else if (
      uploadBankId.value == null ||
      !banks.value.some((b) => b.id === uploadBankId.value)
    ) {
      uploadBankId.value = banks.value[0].id
    }
  } catch (e) {
    listError.value = formatApiErrorMessage(e)
    banks.value = []
  } finally {
    loading.value = false
  }
}

async function toggleDocuments(bankId) {
  if (expandedBankId.value === bankId) {
    expandedBankId.value = null
    return
  }
  expandedBankId.value = bankId
  await refreshDocuments(bankId, documentPages.value[bankId]?.skip ?? 0)
}

async function refreshDocuments(bankId, skip = 0) {
  documentsLoading.value = { ...documentsLoading.value, [bankId]: true }
  documentsError.value = { ...documentsError.value, [bankId]: '' }
  try {
    const data = /** @type {{ items: unknown[], total: number }} */ (
      await listDocuments(bankId, { skip, limit: DOCUMENT_PAGE_SIZE })
    )
    documentsByBank.value = { ...documentsByBank.value, [bankId]: data.items || [] }
    documentPages.value = { ...documentPages.value, [bankId]: { skip, total: data.total } }
  } catch (e) {
    documentsError.value = {
      ...documentsError.value,
      [bankId]: formatApiErrorMessage(e),
    }
  } finally {
    documentsLoading.value = { ...documentsLoading.value, [bankId]: false }
  }
}

function validateBankName(name) {
  const trimmed = name.trim()
  if (!trimmed) return '题库名称不能为空'
  if (trimmed.length > BANK_NAME_MAX) return `题库名称不能超过 ${BANK_NAME_MAX} 个字符`
  return ''
}

async function onCreateBank() {
  clearBanners()
  const err = validateBankName(newBankName.value)
  if (err) {
    actionError.value = err
    return
  }
  creating.value = true
  try {
    await createBank(newBankName.value.trim())
    newBankName.value = ''
    actionSuccess.value = '题库已创建'
    await loadBanks()
  } catch (e) {
    actionError.value =
      e instanceof ApiError && e.code === 'DUPLICATE_BANK_NAME'
        ? '题库名称已存在，请使用其他名称。'
        : formatApiErrorMessage(e)
  } finally {
    creating.value = false
  }
}

function openRename(bank) {
  clearBanners()
  renameError.value = ''
  renameTarget.value = bank
  renameName.value = bank.name
}

function closeRename() {
  renameTarget.value = null
  renameName.value = ''
  renameError.value = ''
}

async function onRenameBank() {
  if (!renameTarget.value) return
  renameError.value = ''
  const err = validateBankName(renameName.value)
  if (err) {
    renameError.value = err
    return
  }
  renaming.value = true
  try {
    await renameBank(renameTarget.value.id, renameName.value.trim())
    actionSuccess.value = '题库已重命名'
    closeRename()
    await loadBanks()
  } catch (e) {
    renameError.value =
      e instanceof ApiError && e.code === 'DUPLICATE_BANK_NAME'
        ? '题库名称已存在，请使用其他名称。'
        : formatApiErrorMessage(e)
  } finally {
    renaming.value = false
  }
}

function openDelete(bank) {
  clearBanners()
  deleteError.value = ''
  deleteTarget.value = bank
}

function closeDelete() {
  deleteTarget.value = null
  deleteError.value = ''
}

async function onDeleteBank() {
  if (!deleteTarget.value) return
  deleting.value = true
  deleteError.value = ''
  try {
    const summary = /** @type {{
      deleted: boolean
      deleted_documents: number
      deleted_questions: number
      deleted_records?: number
      deleted_issues?: number
    }} */ (await deleteBank(deleteTarget.value.id))
    actionSuccess.value = `已删除题库：${summary.deleted_documents} 个文档、${summary.deleted_questions} 道题目已永久移除。`
    if (expandedBankId.value === deleteTarget.value.id) {
      expandedBankId.value = null
    }
    closeDelete()
    await loadBanks()
  } catch (e) {
    deleteError.value = formatApiErrorMessage(e)
  } finally {
    deleting.value = false
  }
}

function onFileChange(ev) {
  const input = /** @type {HTMLInputElement} */ (ev.target)
  uploadFile.value = input.files?.[0] ?? null
  uploadResult.value = null
  clearBanners()
}

function validateUploadFile(file) {
  if (!file) return '请选择 .docx 文件'
  const lower = file.name.toLowerCase()
  if (!lower.endsWith('.docx')) return '仅支持 .docx 格式的 Word 文档'
  if (file.size > DOC_MAX_BYTES) return '文件不能超过 10 MB'
  return ''
}

async function onUpload() {
  clearBanners()
  uploadResult.value = null
  if (uploadBankId.value == null) {
    actionError.value = '请先选择题库'
    return
  }
  const fileErr = validateUploadFile(uploadFile.value)
  if (fileErr) {
    actionError.value = fileErr
    return
  }
  uploading.value = true
  try {
    const res = /** @type {{
      document: Record<string, unknown>
      preview: unknown[]
      report: Array<{ reason: string, excerpt?: string }>
    }} */ (await uploadDocument(uploadBankId.value, /** @type {File} */ (uploadFile.value)))
    uploadResult.value = res
  } catch (e) {
    actionError.value = describeUploadError(e)
    if (e instanceof ApiError && e.code === 'EXTRACTION_FAILED') {
      await refreshDocuments(uploadBankId.value)
      await loadBanks()
    }
  } finally {
    uploading.value = false
    if (uploadResult.value) {
      actionSuccess.value = `导入完成：状态 ${statusLabel(String(uploadResult.value.document?.status))}，成功 ${uploadResult.value.document?.question_count ?? 0} 题，失败 ${uploadResult.value.document?.failed_count ?? 0} 条。`
      uploadFile.value = null
      if (uploadInput.value) uploadInput.value.value = ''
      await refreshDocuments(uploadBankId.value)
      await loadBanks()
    }
  }
}

async function onDeleteDocument(doc) {
  if (!expandedBankId.value) return
  if (!window.confirm(`确定删除文档「${doc.filename}」及其下题目？此操作不可恢复。`)) return
  clearBanners()
  try {
    const res = /** @type {{ deleted: boolean, deleted_questions: number }} */ (
      await deleteDocument(doc.id)
    )
    actionSuccess.value = `已删除文档，移除 ${res.deleted_questions} 道题目。`
    await refreshDocuments(expandedBankId.value)
    await loadBanks()
  } catch (e) {
    actionError.value = formatApiErrorMessage(e)
  }
}

function goQuiz(bankId) {
  router.push({ name: 'quiz', query: { bank_id: String(bankId) } })
}

const deleteConfirmText = computed(() => {
  const b = deleteTarget.value
  if (!b) return ''
  return `将永久删除题库「${b.name}」及其下 ${b.document_count} 个文档、${b.question_count} 道题目（含作答记录与异常标记）。此操作不可恢复，是否继续？`
})

onMounted(async () => {
  await loadBanks()
  const bankId = Number(route.query.bank_id)
  if (banks.value.some((bank) => bank.id === bankId) && expandedBankId.value == null) {
    await toggleDocuments(bankId)
  }
})
</script>

<template>
  <section class="view-shell">
    <header class="view-header">
      <h1>题库管理</h1>
      <p class="view-desc">创建题库、上传 Word 文档并管理导入记录。</p>
    </header>

    <div v-if="actionError" class="state state--error banner" role="alert">
      {{ actionError }}
    </div>
    <div v-if="actionSuccess" class="banner banner--ok" role="status">
      {{ actionSuccess }}
    </div>

    <section class="panel">
      <h2 class="panel-title">新建题库</h2>
      <div class="row">
        <input
          v-model="newBankName"
          type="text"
          class="input"
          maxlength="60"
          placeholder="题库名称（1–50 字）"
          :disabled="creating"
          @keyup.enter="onCreateBank"
        />
        <button type="button" class="btn btn--primary" :disabled="creating" @click="onCreateBank">
          {{ creating ? '创建中…' : '创建' }}
        </button>
      </div>
    </section>

    <section class="panel">
      <h2 class="panel-title">上传文档</h2>
      <p class="hint">选择目标题库后上传 .docx（≤ 10 MB）。</p>
      <div class="row row--wrap">
        <label class="field">
          <span class="field-label">目标题库</span>
          <select v-model="uploadBankId" class="input" :disabled="uploading || !banks.length">
            <option v-for="b in banks" :key="b.id" :value="b.id">{{ b.name }}</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">Word 文件</span>
          <input
            ref="uploadInput"
            type="file"
            accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            :disabled="uploading"
            @change="onFileChange"
          />
        </label>
        <button
          type="button"
          class="btn btn--primary"
          :disabled="uploading || !banks.length"
          @click="onUpload"
        >
          {{ uploading ? '导入中…' : '开始导入' }}
        </button>
      </div>

      <div v-if="uploadResult" class="upload-result">
        <h3>导入结果</h3>
        <ul class="meta-list">
          <li>状态：{{ statusLabel(String(uploadResult.document?.status)) }}</li>
          <li>成功题数：{{ uploadResult.document?.question_count }}</li>
          <li>失败条目：{{ uploadResult.document?.failed_count }}</li>
        </ul>
        <div v-if="uploadResult.report?.length" class="report">
          <p class="report-title">失败/跳过明细</p>
          <ul>
            <li v-for="(row, i) in uploadResult.report" :key="i">
              {{ row.reason }}
              <span v-if="row.excerpt" class="excerpt">{{ row.excerpt }}</span>
            </li>
          </ul>
        </div>
        <div v-if="uploadResult.preview?.length" class="preview">
          <p class="report-title">题目预览（前 {{ uploadResult.preview.length }} 条）</p>
          <ul>
            <li v-for="q in uploadResult.preview" :key="q.id">
              #{{ q.question_no || q.order_index }} · {{ q.type }} ·
              {{ String(q.stem).slice(0, 48) }}{{ String(q.stem).length > 48 ? '…' : '' }}
            </li>
          </ul>
        </div>
      </div>
    </section>

    <section class="panel">
      <h2 class="panel-title">题库列表</h2>

      <div v-if="loading" class="state state--loading" role="status">加载中…</div>
      <div v-else-if="listError" class="state state--error" role="alert">{{ listError }}</div>
      <div v-else-if="!banks.length" class="state state--empty">暂无题库，请先创建。</div>

      <ul v-else class="bank-list">
        <li v-for="bank in banks" :key="bank.id" class="bank-item">
          <div class="bank-row">
            <button
              type="button"
              class="expand-btn"
              :aria-expanded="expandedBankId === bank.id"
              @click="toggleDocuments(bank.id)"
            >
              {{ expandedBankId === bank.id ? '▼' : '▶' }}
            </button>
            <div class="bank-main">
              <span class="bank-name">{{ bank.name }}</span>
              <span class="bank-stats">
                {{ bank.document_count }} 文档 · {{ bank.question_count }} 题 ·
                {{ formatDate(bank.created_at) }}
              </span>
            </div>
            <div class="bank-actions">
              <button type="button" class="btn btn--ghost btn--sm" @click="goQuiz(bank.id)">
                进入刷题
              </button>
              <button type="button" class="btn btn--ghost btn--sm" @click="openRename(bank)">
                重命名
              </button>
              <button type="button" class="btn btn--danger btn--sm" @click="openDelete(bank)">
                删除
              </button>
            </div>
          </div>

          <div v-if="expandedBankId === bank.id" class="docs-panel">
            <div v-if="documentsLoading[bank.id]" class="state state--loading" role="status">
              加载文档…
            </div>
            <div
              v-else-if="documentsError[bank.id]"
              class="state state--error"
              role="alert"
            >
              {{ documentsError[bank.id] }}
            </div>
            <div
              v-else-if="!(documentsByBank[bank.id] || []).length"
              class="state state--empty docs-empty"
            >
              该题库尚无导入文档。
            </div>
            <template v-else>
              <div class="docs-scroll">
                <table class="docs-table">
                  <thead>
                    <tr>
                      <th>文件名</th>
                    <th>导入状态</th>
                      <th>导入成功</th>
                      <th>导入失败</th>
                      <th>待处理</th>
                      <th>已补录</th>
                      <th>无明细</th>
                      <th>导入时间</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="doc in documentsByBank[bank.id]" :key="doc.id">
                      <td>
                        <RouterLink class="doc-link" :to="{ name: 'document', params: { documentId: doc.id } }">
                          {{ doc.filename }}
                        </RouterLink>
                      </td>
                      <td>
                        <span class="tag" :class="'tag--' + doc.status">
                          {{ statusLabel(doc.status) }}
                        </span>
                      </td>
                      <td>{{ doc.question_count }}</td>
                      <td>{{ doc.failed_count }}</td>
                      <td>{{ doc.pending_count }}</td>
                      <td>{{ doc.recovered_count }}</td>
                      <td>{{ doc.unavailable_count }}</td>
                      <td>{{ formatDate(doc.created_at) }}</td>
                      <td>
                        <button
                          type="button"
                          class="btn btn--ghost btn--sm"
                          @click="onDeleteDocument(doc)"
                        >
                          删除
                        </button>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <nav v-if="documentPages[bank.id].total > DOCUMENT_PAGE_SIZE" class="docs-pages" aria-label="文档分页">
                <button
                  type="button" class="btn btn--ghost btn--sm"
                  :disabled="documentPages[bank.id].skip === 0"
                  @click="refreshDocuments(bank.id, documentPages[bank.id].skip - DOCUMENT_PAGE_SIZE)"
                >上一页</button>
                <span>第 {{ 1 + documentPages[bank.id].skip / DOCUMENT_PAGE_SIZE }} 页</span>
                <button
                  type="button" class="btn btn--ghost btn--sm"
                  :disabled="documentPages[bank.id].skip + DOCUMENT_PAGE_SIZE >= documentPages[bank.id].total"
                  @click="refreshDocuments(bank.id, documentPages[bank.id].skip + DOCUMENT_PAGE_SIZE)"
                >下一页</button>
              </nav>
            </template>
          </div>
        </li>
      </ul>
    </section>

    <div v-if="renameTarget" class="modal-backdrop" role="presentation" @click.self="closeRename">
      <div class="modal" role="dialog" aria-labelledby="rename-title">
        <h2 id="rename-title">重命名题库</h2>
        <div v-if="renameError" class="state state--error modal-error" role="alert">
          {{ renameError }}
        </div>
        <input
          v-model="renameName"
          type="text"
          class="input input--block"
          maxlength="60"
          @keyup.enter="onRenameBank"
        />
        <div class="modal-actions">
          <button type="button" class="btn btn--ghost" @click="closeRename">取消</button>
          <button type="button" class="btn btn--primary" :disabled="renaming" @click="onRenameBank">
            {{ renaming ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="deleteTarget" class="modal-backdrop" role="presentation" @click.self="closeDelete">
      <div class="modal modal--danger" role="dialog" aria-labelledby="delete-title">
        <h2 id="delete-title">确认删除题库</h2>
        <p class="modal-text">{{ deleteConfirmText }}</p>
        <div v-if="deleteError" class="state state--error modal-error" role="alert">
          {{ deleteError }}
        </div>
        <div class="modal-actions">
          <button type="button" class="btn btn--ghost" @click="closeDelete">取消</button>
          <button type="button" class="btn btn--danger" :disabled="deleting" @click="onDeleteBank">
            {{ deleting ? '删除中…' : '永久删除' }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.view-shell {
  max-width: 960px;
}

.view-header h1 {
  margin: 0 0 0.35rem;
  font-size: 1.35rem;
}

.view-desc {
  margin: 0 0 1.25rem;
  color: var(--qf-muted);
  font-size: 0.95rem;
}

.banner {
  margin-bottom: 1rem;
  padding: 0.75rem 1rem;
  border-radius: var(--qf-radius);
  font-size: 0.95rem;
  white-space: pre-wrap;
}

.banner--ok {
  background: var(--qf-success-bg);
  color: var(--qf-success);
  border: 1px solid #bbf7d0;
}

.panel {
  margin-bottom: 1.25rem;
  padding: 1.25rem;
  border: 1px solid var(--qf-border);
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
}

.panel-title {
  margin: 0 0 0.75rem;
  font-size: 1.05rem;
}

.hint {
  margin: -0.35rem 0 0.75rem;
  font-size: 0.85rem;
  color: var(--qf-muted);
}

.row {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: flex-end;
}

.row--wrap {
  align-items: flex-end;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}

.field-label {
  font-size: 0.8rem;
  color: var(--qf-muted);
}

.input {
  padding: 0.45rem 0.65rem;
  border: 1px solid var(--qf-border);
  border-radius: 6px;
  font-size: 0.95rem;
  min-width: 12rem;
}

.input--block {
  width: 100%;
  margin: 0.75rem 0 1rem;
}

.btn {
  padding: 0.45rem 0.9rem;
  border-radius: 6px;
  font-size: 0.9rem;
  cursor: pointer;
  border: 1px solid transparent;
}

.btn--sm {
  padding: 0.3rem 0.55rem;
  font-size: 0.85rem;
}

.btn--primary {
  background: var(--qf-accent);
  color: #fff;
  border-color: var(--qf-accent);
}

.btn--primary:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn--ghost {
  background: var(--qf-surface);
  border-color: var(--qf-border);
  color: var(--qf-text);
}

.btn--danger {
  background: var(--qf-danger);
  color: #fff;
  border-color: var(--qf-danger);
}

.upload-result {
  margin-top: 1rem;
  padding-top: 1rem;
  border-top: 1px solid var(--qf-border);
  font-size: 0.9rem;
}

.upload-result h3 {
  margin: 0 0 0.5rem;
  font-size: 0.95rem;
}

.meta-list {
  margin: 0 0 0.5rem;
  padding-left: 1.2rem;
}

.report-title {
  margin: 0.5rem 0 0.25rem;
  font-weight: 600;
}

.excerpt {
  display: block;
  color: var(--qf-muted);
  font-size: 0.85rem;
}

.bank-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.bank-item {
  border: 1px solid var(--qf-border);
  border-radius: var(--qf-radius);
  margin-bottom: 0.65rem;
  overflow: hidden;
}

.bank-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  padding: 0.75rem 1rem;
  background: #fafbfc;
}

.expand-btn {
  border: none;
  background: none;
  cursor: pointer;
  width: 1.5rem;
  color: var(--qf-muted);
}

.bank-main {
  flex: 1;
  min-width: 10rem;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}

.bank-name {
  font-weight: 600;
}

.bank-stats {
  font-size: 0.85rem;
  color: var(--qf-muted);
}

.bank-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
}

.docs-panel {
  padding: 0.75rem 1rem 1rem 2.5rem;
  border-top: 1px solid var(--qf-border);
  background: var(--qf-surface);
}

.docs-empty {
  margin: 0;
}

.docs-scroll { overflow-x: auto; }
.doc-link { color: var(--qf-accent); }
.docs-pages { display: flex; align-items: center; justify-content: center; gap: 0.6rem; margin-top: 0.6rem; }

.docs-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.88rem;
}

.docs-table th,
.docs-table td {
  text-align: left;
  padding: 0.4rem 0.5rem;
  border-bottom: 1px solid var(--qf-border);
}

.tag {
  font-size: 0.75rem;
  padding: 0.15rem 0.4rem;
  border-radius: 4px;
}

.tag--success {
  background: var(--qf-success-bg);
  color: var(--qf-success);
}

.tag--partial {
  background: var(--qf-warn-bg);
  color: var(--qf-warn);
}

.tag--failed {
  background: var(--qf-danger-bg);
  color: var(--qf-danger);
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 50;
  padding: 1rem;
}

.modal {
  width: 100%;
  max-width: 420px;
  padding: 1.25rem;
  background: var(--qf-surface);
  border-radius: var(--qf-radius);
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.15);
}

.modal--danger h2 {
  color: var(--qf-danger);
}

.modal-text {
  margin: 0.75rem 0 1rem;
  line-height: 1.5;
  font-size: 0.95rem;
}

.modal-error {
  margin-bottom: 0.75rem;
  padding: 0.5rem 0.75rem;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.5rem;
}
</style>
