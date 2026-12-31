<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import QuestionCard from '@/components/QuestionCard.vue'
import {
  ApiError,
  listBanks,
  listQuestions,
  getQuestion,
  submitAnswer,
  updateQuestion,
  createIssue,
  formatApiErrorMessage,
} from '@/api/client'

const route = useRoute()
const router = useRouter()

const banksLoading = ref(true)
const banksError = ref('')
const banks = ref([])

const selectedBankId = ref(null)

const questionsLoading = ref(false)
const questionsError = ref('')
const questionStubs = ref([])
const loadedBankId = ref(null)

const currentIndex = ref(0)
const currentQuestion = ref(null)
const detailLoading = ref(false)
const detailError = ref('')

const userAnswer = ref('')
const submitted = ref(false)
const submitResult = ref(null)
const submitting = ref(false)
const submitError = ref('')

/** @type {Record<number, { is_correct: boolean, answer_missing?: boolean }>} */
const answerStateById = ref({})

const editOpen = ref(false)
const editForm = ref({
  type: 'single',
  stem: '',
  options: /** @type {Array<{ key: string, text: string }>} */ ([]),
  answer: '',
  analysis: '',
})
const editSaving = ref(false)
const editError = ref('')

const issueOpen = ref(false)
const issueNote = ref('')
const issueSaving = ref(false)
const issueError = ref('')
const issueSuccess = ref('')

const QUESTION_TYPES = [
  { value: 'single', label: '单选题' },
  { value: 'multiple', label: '多选题' },
  { value: 'judge', label: '判断题' },
]

/** @type {Record<string, { usesOptions: boolean }>} */
const TYPE_EDIT_CONFIG = {
  single: { usesOptions: true },
  multiple: { usesOptions: true },
  judge: { usesOptions: false },
}

const ISSUE_NOTE_MAX = 200

let syncInFlight = false
let pendingSync = false
let replacingRoute = null

function displayNo(q) {
  if (q?.question_no && String(q.question_no).trim()) {
    return String(q.question_no).trim()
  }
  return String(q?.order_index ?? '')
}

function formatValidationDetail(detail) {
  if (Array.isArray(detail)) {
    return detail.join('、')
  }
  if (typeof detail === 'string') return detail
  return JSON.stringify(detail)
}

function questionNotFoundMessage(err) {
  if (err instanceof ApiError && err.code === 'QUESTION_NOT_FOUND') {
    return '题目不存在或已被删除。'
  }
  return formatApiErrorMessage(err)
}

/**
 * @param {typeof editForm.value} form
 */
function buildEditPayload(form) {
  const cfg = TYPE_EDIT_CONFIG[form.type] ?? TYPE_EDIT_CONFIG.single
  return {
    type: form.type,
    stem: form.stem,
    options: cfg.usesOptions
      ? form.options.map((o) => ({
          key: String(o.key).trim().toUpperCase(),
          text: String(o.text).trim(),
        }))
      : [],
    answer: form.answer,
    analysis: form.analysis,
  }
}

async function loadBanks() {
  banksLoading.value = true
  banksError.value = ''
  try {
    const data = /** @type {{ items: typeof banks.value }} */ (await listBanks({ limit: 100 }))
    banks.value = data.items || []
  } catch (e) {
    banksError.value = formatApiErrorMessage(e)
    banks.value = []
  } finally {
    banksLoading.value = false
  }
}

/**
 * @param {number} bankId
 * @param {number | null} [targetQuestionId]
 */
async function loadAllQuestionStubs(bankId, targetQuestionId = null) {
  questionsLoading.value = true
  questionsError.value = ''
  questionStubs.value = []
  currentQuestion.value = null
  currentIndex.value = 0
  submitted.value = false
  submitResult.value = null
  userAnswer.value = ''
  answerStateById.value = {}

  const pageSize = 100
  let skip = 0
  const all = /** @type {typeof questionStubs.value} */ ([])
  try {
    while (true) {
      const data = /** @type {{
        items: typeof questionStubs.value
        total: number
      }} */ (await listQuestions({ bank_id: bankId, skip, limit: pageSize }))
      const items = data.items || []
      all.push(...items)
      if (items.length < pageSize || all.length >= (data.total ?? all.length)) break
      skip += pageSize
    }
    questionStubs.value = all
    loadedBankId.value = bankId
    if (!all.length) return
    if (targetQuestionId != null) {
      const idx = all.findIndex((q) => q.id === targetQuestionId)
      currentIndex.value = idx >= 0 ? idx : 0
    }
    await loadCurrentDetail()
  } catch (e) {
    questionsError.value = formatApiErrorMessage(e)
    return e
  } finally {
    questionsLoading.value = false
  }
}

/**
 * @param {number} bankId
 * @param {number} questionId
 */
async function replaceQuizRoute(bankId, questionId) {
  const target = {
    name: 'quiz',
    query: { bank_id: String(bankId), question_id: String(questionId) },
  }
  // Ignore the watcher only for this replacement's destination.
  replacingRoute = router.resolve(target).fullPath
  try {
    await router.replace(target)
  } finally {
    replacingRoute = null
  }
}

async function syncFromRoute() {
  if (syncInFlight || route.name !== 'quiz' || banksLoading.value || !banks.value.length) return

  syncInFlight = true
  try {
    questionsError.value = ''
    const qidRaw = route.query.question_id
    const requestedBankId = Number(route.query.bank_id)
    const qid =
      qidRaw != null && qidRaw !== '' && !Number.isNaN(Number(qidRaw))
        ? Number(qidRaw)
        : null
    let bid = Number.isSafeInteger(requestedBankId) && requestedBankId > 0 ? requestedBankId : null

    const fetchBankForQuestion = async () => {
      if (qid == null) return null
      try {
        const q = /** @type {{ bank_id: number }} */ (await getQuestion(qid))
        return q.bank_id
      } catch (e) {
        questionsError.value = questionNotFoundMessage(e)
        return null
      }
    }

    if (qid != null) {
      if (bid == null) {
        const resolved = await fetchBankForQuestion()
        if (resolved == null || pendingSync) return
        bid = resolved
        await replaceQuizRoute(bid, qid)
        if (pendingSync) return
      }

      selectedBankId.value = bid
      if (loadedBankId.value === bid && questionStubs.value.length > 0 && !questionsLoading.value) {
        const quickIdx = questionStubs.value.findIndex((q) => q.id === qid)
        if (quickIdx >= 0) {
          if (currentIndex.value !== quickIdx) {
            currentIndex.value = quickIdx
            await loadCurrentDetail()
          }
          return
        }
      }

      const loadError = await loadAllQuestionStubs(bid, qid)
      if (pendingSync) return

      const found = questionStubs.value.some((q) => q.id === qid)
      const bankNotFound = loadError instanceof ApiError && loadError.code === 'BANK_NOT_FOUND'
      if (!found && (!questionsError.value || bankNotFound)) {
        const resolved = await fetchBankForQuestion()
        if (resolved == null || pendingSync) return
        if (resolved !== bid) {
          await replaceQuizRoute(resolved, qid)
          if (pendingSync) return
          selectedBankId.value = resolved
          await loadAllQuestionStubs(resolved, qid)
        }
        if (!questionsError.value && !questionStubs.value.some((q) => q.id === qid)) {
          questionsError.value = '题目不在当前题库列表中。'
        }
      }
      return
    }

    if (bid != null) {
      selectedBankId.value = bid
      await loadAllQuestionStubs(bid, null)
      return
    }

    const fallback = banks.value[0].id
    selectedBankId.value = fallback
    await loadAllQuestionStubs(fallback, null)
  } finally {
    syncInFlight = false
    if (pendingSync) {
      pendingSync = false
      await syncFromRoute()
    }
  }
}

async function loadCurrentDetail() {
  const stub = questionStubs.value[currentIndex.value]
  if (!stub) {
    currentQuestion.value = null
    return
  }
  detailLoading.value = true
  detailError.value = ''
  submitted.value = false
  submitResult.value = null
  submitError.value = ''
  userAnswer.value = ''
  try {
    currentQuestion.value = /** @type {typeof currentQuestion.value} */ (
      await getQuestion(stub.id)
    )
    const prior = answerStateById.value[stub.id]
    if (prior) {
      submitted.value = true
      submitResult.value = {
        is_correct: prior.is_correct,
        answer_missing: prior.answer_missing,
        correct_answer: currentQuestion.value.answer,
        analysis: currentQuestion.value.analysis,
      }
    }
  } catch (e) {
    detailError.value = formatApiErrorMessage(e)
    currentQuestion.value = null
  } finally {
    detailLoading.value = false
  }
}

function onBankChange() {
  if (selectedBankId.value == null) return
  router.replace({
    name: 'quiz',
    query: { bank_id: String(selectedBankId.value) },
  })
}

function goIndex(idx) {
  if (idx < 0 || idx >= questionStubs.value.length) return
  currentIndex.value = idx
  const stub = questionStubs.value[idx]
  router.replace({
    name: 'quiz',
    query: {
      bank_id: String(selectedBankId.value),
      question_id: String(stub.id),
    },
  })
  loadCurrentDetail()
}

function prevQuestion() {
  goIndex(currentIndex.value - 1)
}

function nextQuestion() {
  goIndex(currentIndex.value + 1)
}

async function onSubmitAnswer(answer) {
  if (!currentQuestion.value || submitting.value) return
  submitting.value = true
  submitError.value = ''
  try {
    const res = /** @type {{
      is_correct: boolean
      answer_missing: boolean
      correct_answer: string
      analysis: string
    }} */ (await submitAnswer(currentQuestion.value.id, answer ?? ''))
    submitted.value = true
    submitResult.value = res
    answerStateById.value = {
      ...answerStateById.value,
      [currentQuestion.value.id]: {
        is_correct: res.is_correct,
        answer_missing: res.answer_missing,
      },
    }
  } catch (e) {
    submitError.value = formatApiErrorMessage(e)
  } finally {
    submitting.value = false
  }
}

function openEdit() {
  if (!currentQuestion.value) return
  const q = currentQuestion.value
  editForm.value = {
    type: q.type,
    stem: q.stem,
    options: Array.isArray(q.options) ? q.options.map((o) => ({ ...o })) : [],
    answer: q.answer ?? '',
    analysis: q.analysis ?? '',
  }
  editError.value = ''
  editOpen.value = true
}

function closeEdit() {
  editOpen.value = false
}

function addOption() {
  const keys = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
  const next = keys[editForm.value.options.length] || '?'
  editForm.value.options.push({ key: next, text: '' })
}

function removeOption(idx) {
  editForm.value.options.splice(idx, 1)
}

async function saveEdit() {
  if (!currentQuestion.value) return
  editSaving.value = true
  editError.value = ''
  const prevType = currentQuestion.value.type
  const prevAnswer = currentQuestion.value.answer ?? ''
  try {
    const payload = buildEditPayload(editForm.value)
    const updated = /** @type {typeof currentQuestion.value} */ (
      await updateQuestion(currentQuestion.value.id, payload)
    )
    currentQuestion.value = updated
    const stubIdx = questionStubs.value.findIndex((s) => s.id === updated.id)
    if (stubIdx >= 0) {
      questionStubs.value[stubIdx] = { ...questionStubs.value[stubIdx], ...updated }
    }
    const answerChanged = (updated.answer ?? '') !== prevAnswer
    const typeChanged = updated.type !== prevType
    if (typeChanged || answerChanged) {
      submitted.value = false
      submitResult.value = null
      userAnswer.value = ''
      const { [updated.id]: _removed, ...rest } = answerStateById.value
      answerStateById.value = rest
    } else if (submitted.value && submitResult.value) {
      const answerMissing = updated.answer === ''
      submitResult.value = {
        ...submitResult.value,
        correct_answer: updated.answer,
        analysis: updated.analysis,
        answer_missing: answerMissing,
      }
      answerStateById.value = {
        ...answerStateById.value,
        [updated.id]: {
          is_correct: submitResult.value.is_correct,
          answer_missing: answerMissing,
        },
      }
    }
    editOpen.value = false
  } catch (e) {
    if (e instanceof ApiError && e.code === 'QUESTION_VALIDATION_FAILED') {
      editError.value = `校验未通过：${formatValidationDetail(e.detail)}`
    } else {
      editError.value = formatApiErrorMessage(e)
    }
  } finally {
    editSaving.value = false
  }
}

function openIssue() {
  issueNote.value = ''
  issueError.value = ''
  issueSuccess.value = ''
  issueOpen.value = true
}

function closeIssue() {
  issueOpen.value = false
}

async function saveIssue() {
  if (!currentQuestion.value) return
  if (issueNote.value.length > ISSUE_NOTE_MAX) {
    issueError.value = `备注不能超过 ${ISSUE_NOTE_MAX} 字`
    return
  }
  issueSaving.value = true
  issueError.value = ''
  try {
    await createIssue(currentQuestion.value.id, issueNote.value.trim())
    issueSuccess.value = '异常标记已创建'
    issueOpen.value = false
  } catch (e) {
    issueError.value = formatApiErrorMessage(e)
  } finally {
    issueSaving.value = false
  }
}

function dotClass(q) {
  const st = answerStateById.value[q.id]
  if (!st) return ''
  if (st.answer_missing) return 'dot--warn'
  return st.is_correct ? 'dot--ok' : 'dot--bad'
}

const canPrev = computed(() => currentIndex.value > 0)
const canNext = computed(() => currentIndex.value < questionStubs.value.length - 1)

const editUsesOptions = computed(() => {
  const cfg = TYPE_EDIT_CONFIG[editForm.value.type]
  return cfg?.usesOptions ?? true
})

watch(
  () => route.fullPath,
  (fullPath) => {
    if (fullPath === replacingRoute) return
    if (syncInFlight) {
      pendingSync = true
      return
    }
    return syncFromRoute()
  },
)

onMounted(async () => {
  await loadBanks()
  await syncFromRoute()
})
</script>

<template>
  <section class="view-shell">
    <header class="view-header">
      <h1>刷题练习</h1>
      <p class="view-desc">按题库原文顺序作答、查看解析与人工订正。</p>
    </header>

    <div v-if="issueSuccess" class="banner banner--ok" role="status">{{ issueSuccess }}</div>

    <section class="panel toolbar">
      <label class="field">
        <span class="field-label">选择题库</span>
        <select
          v-model="selectedBankId"
          class="input"
          :disabled="banksLoading || questionsLoading"
          @change="onBankChange"
        >
          <option v-for="b in banks" :key="b.id" :value="b.id">{{ b.name }}</option>
        </select>
      </label>
    </section>

    <div v-if="banksLoading" class="state state--loading" role="status">加载题库…</div>
    <div v-else-if="banksError" class="state state--error" role="alert">{{ banksError }}</div>
    <div v-else-if="!banks.length" class="state state--empty">暂无题库，请先在题库管理中创建。</div>

    <template v-else>
      <div v-if="questionsLoading" class="state state--loading" role="status">加载题目…</div>
      <div v-else-if="questionsError" class="state state--error" role="alert">
        {{ questionsError }}
      </div>
      <div v-else-if="!questionStubs.length" class="state state--empty">
        该题库暂无题目，请先导入文档。
      </div>

      <template v-else>
        <nav class="stepper" aria-label="题目导航">
          <button
            type="button"
            class="btn btn--ghost"
            :disabled="!canPrev || detailLoading"
            @click="prevQuestion"
          >
            上一题
          </button>
          <div class="dots" role="list">
            <button
              v-for="(q, idx) in questionStubs"
              :key="q.id"
              type="button"
              class="dot"
              :class="[
                dotClass(q),
                { 'dot--active': idx === currentIndex },
              ]"
              :title="`第 ${displayNo(q)} 题`"
              role="listitem"
              @click="goIndex(idx)"
            >
              {{ displayNo(q) }}
            </button>
          </div>
          <button
            type="button"
            class="btn btn--ghost"
            :disabled="!canNext || detailLoading"
            @click="nextQuestion"
          >
            下一题
          </button>
        </nav>

        <div v-if="detailLoading" class="state state--loading" role="status">加载题目详情…</div>
        <div v-else-if="detailError" class="state state--error" role="alert">{{ detailError }}</div>
        <QuestionCard
          v-else-if="currentQuestion"
          v-model="userAnswer"
          :question="currentQuestion"
          :submitted="submitted"
          :result="submitResult"
          :disabled="submitting"
          @submit="onSubmitAnswer"
          @edit="openEdit"
          @flag-issue="openIssue"
        />
        <div v-if="submitError" class="state state--error inline-error" role="alert">
          {{ submitError }}
        </div>
      </template>
    </template>

    <div v-if="editOpen" class="modal-backdrop" role="presentation" @click.self="closeEdit">
      <div class="modal modal--wide" role="dialog" aria-labelledby="edit-title">
        <h2 id="edit-title">人工订正</h2>
        <p class="hint">仅可修改题型、题干、选项、答案与解析。</p>
        <div v-if="editError" class="state state--error modal-error" role="alert">
          {{ editError }}
        </div>
        <label class="field block">
          <span class="field-label">题型</span>
          <select v-model="editForm.type" class="input input--block">
            <option v-for="t in QUESTION_TYPES" :key="t.value" :value="t.value">
              {{ t.label }}
            </option>
          </select>
        </label>
        <label class="field block">
          <span class="field-label">题干</span>
          <textarea v-model="editForm.stem" class="textarea" rows="4" />
        </label>
        <div v-if="editUsesOptions" class="options-edit">
          <div class="options-head">
            <span class="field-label">选项</span>
            <button type="button" class="btn btn--ghost btn--sm" @click="addOption">添加</button>
          </div>
          <div v-for="(opt, idx) in editForm.options" :key="idx" class="option-row">
            <input v-model="opt.key" class="input input--key" />
            <input v-model="opt.text" class="input input--grow" />
            <button type="button" class="btn btn--ghost btn--sm" @click="removeOption(idx)">
              删
            </button>
          </div>
        </div>
        <label class="field block">
          <span class="field-label">答案</span>
          <input v-model="editForm.answer" class="input input--block" />
        </label>
        <label class="field block">
          <span class="field-label">解析</span>
          <textarea v-model="editForm.analysis" class="textarea" rows="3" />
        </label>
        <div class="modal-actions">
          <button type="button" class="btn btn--ghost" @click="closeEdit">取消</button>
          <button type="button" class="btn btn--primary" :disabled="editSaving" @click="saveEdit">
            {{ editSaving ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="issueOpen" class="modal-backdrop" role="presentation" @click.self="closeIssue">
      <div class="modal" role="dialog" aria-labelledby="issue-title">
        <h2 id="issue-title">标记异常</h2>
        <p class="hint">不会修改题目内容，仅创建异常记录。</p>
        <div v-if="issueError" class="state state--error modal-error" role="alert">
          {{ issueError }}
        </div>
        <label class="field block">
          <span class="field-label">备注（可选，≤ {{ ISSUE_NOTE_MAX }} 字）</span>
          <textarea
            v-model="issueNote"
            class="textarea"
            rows="3"
            :maxlength="ISSUE_NOTE_MAX"
          />
        </label>
        <div class="modal-actions">
          <button type="button" class="btn btn--ghost" @click="closeIssue">取消</button>
          <button type="button" class="btn btn--primary" :disabled="issueSaving" @click="saveIssue">
            {{ issueSaving ? '提交中…' : '确认标记' }}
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
}

.banner--ok {
  background: var(--qf-success-bg);
  color: var(--qf-success);
  border: 1px solid #bbf7d0;
}

.panel {
  margin-bottom: 1rem;
  padding: 1rem 1.25rem;
  border: 1px solid var(--qf-border);
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}

.field.block {
  width: 100%;
  margin-bottom: 0.65rem;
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
  min-width: 14rem;
}

.input--block {
  width: 100%;
  min-width: 0;
}

.input--key {
  width: 3rem;
  min-width: 3rem;
}

.input--grow {
  flex: 1;
  min-width: 8rem;
}

.textarea {
  width: 100%;
  padding: 0.45rem 0.65rem;
  border: 1px solid var(--qf-border);
  border-radius: 6px;
  font-size: 0.95rem;
  font-family: inherit;
  resize: vertical;
}

.hint {
  margin: 0 0 0.75rem;
  font-size: 0.85rem;
  color: var(--qf-muted);
}

.stepper {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 1rem;
  padding: 0.75rem 1rem;
  background: var(--qf-surface);
  border: 1px solid var(--qf-border);
  border-radius: var(--qf-radius);
}

.dots {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
  flex: 1;
  justify-content: center;
  max-height: 8rem;
  overflow-y: auto;
}

.dot {
  min-width: 2rem;
  padding: 0.25rem 0.4rem;
  border: 1px solid var(--qf-border);
  border-radius: 6px;
  background: #f8fafc;
  font-size: 0.8rem;
  cursor: pointer;
}

.dot--active {
  border-color: var(--qf-accent);
  background: var(--qf-accent-soft);
  font-weight: 600;
}

.dot--ok {
  background: var(--qf-success-bg);
  border-color: #86efac;
}

.dot--bad {
  background: var(--qf-danger-bg);
  border-color: #fecaca;
}

.dot--warn {
  background: var(--qf-warn-bg);
  border-color: #fde68a;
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

.btn--ghost:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.inline-error {
  margin-top: 0.75rem;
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
  max-height: 90vh;
  overflow-y: auto;
  padding: 1.25rem;
  background: var(--qf-surface);
  border-radius: var(--qf-radius);
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.15);
}

.modal--wide {
  max-width: 560px;
}

.modal-error {
  margin-bottom: 0.75rem;
  padding: 0.5rem 0.75rem;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.5rem;
  margin-top: 0.75rem;
}

.options-edit {
  margin-bottom: 0.65rem;
}

.options-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 0.35rem;
}

.option-row {
  display: flex;
  gap: 0.35rem;
  margin-bottom: 0.35rem;
}
</style>