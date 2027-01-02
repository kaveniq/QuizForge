<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import QuestionCard from '@/components/QuestionCard.vue'
import QuestionEditor from '@/components/QuestionEditor.vue'
import { emptyAnswer, QUESTION_TYPES } from '@/questionTypes'
import {
  ApiError,
  listBanks,
  listQuestions,
  getQuestion,
  submitAnswer,
  selfEvaluateAnswer,
  overrideAnswer,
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
const loadedDocumentId = ref(null)
const selectedType = ref('')
const visibleQuestions = computed(() => selectedType.value
  ? questionStubs.value.filter((question) => question.type === selectedType.value)
  : questionStubs.value)
const typeCounts = computed(() => {
  const counts = {}
  for (const question of questionStubs.value) counts[question.type] = (counts[question.type] ?? 0) + 1
  return counts
})

const currentIndex = ref(0)
const currentQuestion = ref(null)
const detailLoading = ref(false)
const detailError = ref('')

const userAnswer = ref('')
const submitted = ref(false)
const submitResult = ref(null)
const submitting = ref(false)
const submitError = ref('')

const answerStateById = ref({})

const editOpen = ref(false)
const editSaving = ref(false)
const editError = ref('')

const issueOpen = ref(false)
const issueNote = ref('')
const issueSaving = ref(false)
const issueError = ref('')
const issueSuccess = ref('')

const ISSUE_NOTE_MAX = 200

let syncInFlight = false
let pendingSync = false
let replacingRoute = null
let detailSequence = 0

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
  ++detailSequence
  detailLoading.value = false
  questionsLoading.value = true
  questionsError.value = ''
  questionStubs.value = []
  currentQuestion.value = null
  currentIndex.value = 0
  selectedType.value = ''
  submitted.value = false
  submitResult.value = null
  userAnswer.value = ''
  answerStateById.value = {}

  const documentId = route.query.document_id || null
  const pageSize = 100
  let skip = 0
  const all = /** @type {typeof questionStubs.value} */ ([])
  try {
    while (true) {
      const data = /** @type {{
        items: typeof questionStubs.value
        total: number
      }} */ (await listQuestions({ bank_id: bankId, document_id: documentId, skip, limit: pageSize }))
      const items = data.items || []
      all.push(...items)
      if (items.length < pageSize || all.length >= (data.total ?? all.length)) break
      skip += pageSize
    }
    questionStubs.value = all
    loadedDocumentId.value = documentId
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
async function replaceQuizRoute(bankId, questionId, keepDocument = true) {
  const target = {
    name: 'quiz',
    query: {
      ...(keepDocument && route.query.document_id ? { document_id: String(route.query.document_id) } : {}),
      bank_id: String(bankId),
      question_id: String(questionId),
    },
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
      if (loadedDocumentId.value === (route.query.document_id || null) && loadedBankId.value === bid && questionStubs.value.length > 0 && !questionsLoading.value) {
        if (
          questionStubs.value.some((q) => q.id === qid)
          && !visibleQuestions.value.some((q) => q.id === qid)
        ) selectedType.value = ''
        const quickIdx = visibleQuestions.value.findIndex((q) => q.id === qid)
        if (quickIdx >= 0) {
          if (currentIndex.value !== quickIdx || currentQuestion.value?.id !== qid) {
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
          await replaceQuizRoute(resolved, qid, false)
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
  const sequence = ++detailSequence
  const stub = visibleQuestions.value[currentIndex.value]
  if (!stub) {
    currentQuestion.value = null
    detailLoading.value = false
    return
  }
  detailLoading.value = true
  detailError.value = ''
  submitted.value = false
  submitResult.value = null
  submitError.value = ''
  userAnswer.value = ''
  try {
    const question = await getQuestion(stub.id)
    if (sequence !== detailSequence) return
    currentQuestion.value = question
    const prior = answerStateById.value[stub.id]
    userAnswer.value = prior?.user_answer ?? emptyAnswer(question)
    if (prior) {
      submitted.value = true
      submitResult.value = prior
    }
  } catch (e) {
    if (sequence !== detailSequence) return
    detailError.value = formatApiErrorMessage(e)
    currentQuestion.value = null
  } finally {
    if (sequence === detailSequence) detailLoading.value = false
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
  if (idx < 0 || idx >= visibleQuestions.value.length) return
  currentIndex.value = idx
  const stub = visibleQuestions.value[idx]
  replaceQuizRoute(selectedBankId.value, stub.id)
  loadCurrentDetail()
}

function selectType(type) {
  if (selectedType.value === type) return
  const currentId = currentQuestion.value?.id
  selectedType.value = type
  if (!visibleQuestions.value.length) {
    currentIndex.value = 0
    loadCurrentDetail()
    return
  }
  const index = visibleQuestions.value.findIndex((question) => question.id === currentId)
  goIndex(Math.max(index, 0))
}

function prevQuestion() {
  goIndex(currentIndex.value - 1)
}

function nextQuestion() {
  goIndex(currentIndex.value + 1)
}

async function onSubmitAnswer(answer) {
  const question = currentQuestion.value
  if (!question || submitting.value || detailLoading.value) return
  await saveAnswerResult(question.id, () => submitAnswer(question.id, answer ?? emptyAnswer(question)))
}

async function saveAnswerResult(questionId, request) {
  submitting.value = true
  submitError.value = ''
  try {
    const bankId = selectedBankId.value
    const result = await request()
    if (bankId === selectedBankId.value) {
      answerStateById.value[questionId] = result
      if (currentQuestion.value?.id === questionId && !detailLoading.value) {
        submitted.value = true
        submitResult.value = result
      }
    }
  } catch (e) {
    if (currentQuestion.value?.id === questionId) submitError.value = formatApiErrorMessage(e)
  } finally {
    submitting.value = false
  }
}

function onGrade(isCorrect, submitGrade) {
  const result = submitResult.value
  if (!result || submitting.value || detailLoading.value) return
  return saveAnswerResult(result.question_id, () => submitGrade(result.record_id, isCorrect))
}

function openEdit() {
  if (!currentQuestion.value) return
  editError.value = ''
  editOpen.value = true
}

function closeEdit() {
  editOpen.value = false
}

async function saveEdit(payload) {
  if (!currentQuestion.value) return
  editSaving.value = true
  editError.value = ''
  const prevType = currentQuestion.value.type
  const prevAnswer = JSON.stringify(currentQuestion.value.answer)
  const prevPoints = JSON.stringify(currentQuestion.value.key_points)
  try {
    const updated = /** @type {typeof currentQuestion.value} */ (
      await updateQuestion(currentQuestion.value.id, payload)
    )
    currentQuestion.value = updated
    const stubIdx = questionStubs.value.findIndex((s) => s.id === updated.id)
    if (stubIdx >= 0) {
      questionStubs.value[stubIdx] = { ...questionStubs.value[stubIdx], ...updated }
    }
    const answerChanged = JSON.stringify(updated.answer) !== prevAnswer
      || JSON.stringify(updated.key_points) !== prevPoints
    const typeChanged = updated.type !== prevType
    if (typeChanged || answerChanged) {
      submitted.value = false
      submitResult.value = null
      userAnswer.value = emptyAnswer(updated)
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
      answerStateById.value[updated.id] = submitResult.value
    }
    if (typeChanged && selectedType.value && selectedType.value !== updated.type) {
      selectedType.value = ''
      currentIndex.value = stubIdx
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
  if (st.answer_missing || st.is_correct == null) return 'dot--warn'
  return st.is_correct ? 'dot--ok' : 'dot--bad'
}

const canPrev = computed(() => currentIndex.value > 0)
const canNext = computed(() => currentIndex.value < visibleQuestions.value.length - 1)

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
        <nav class="type-filters" aria-label="按题型筛选">
          <button type="button" :aria-pressed="!selectedType" @click="selectType('')">
            全部 {{ questionStubs.length }}
          </button>
          <button
            v-for="(config, type) in QUESTION_TYPES" :key="type"
            type="button" :aria-pressed="selectedType === type" @click="selectType(type)"
          >{{ config.label }} {{ typeCounts[type] ?? 0 }}</button>
        </nav>
        <p v-if="!visibleQuestions.length" class="state state--empty">该题库暂无此题型。</p>
        <nav v-else class="stepper" aria-label="题目导航">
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
              v-for="(q, idx) in visibleQuestions"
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
          :disabled="submitting || editSaving"
          @submit="onSubmitAnswer"
          @edit="openEdit"
          @flag-issue="openIssue"
          @self-eval="onGrade($event, selfEvaluateAnswer)"
          @override="onGrade($event, overrideAnswer)"
        />
        <div v-if="submitError" class="state state--error inline-error" role="alert">
          {{ submitError }}
        </div>
      </template>
    </template>

    <div v-if="editOpen" class="modal-backdrop" role="presentation" @click.self="closeEdit">
      <div class="modal modal--wide" role="dialog" aria-labelledby="edit-title">
        <h2 id="edit-title">人工订正</h2>
        <QuestionEditor
          :initial="currentQuestion"
          :saving="editSaving"
          :error="editError"
          @submit="saveEdit"
          @cancel="closeEdit"
        />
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
.type-filters { display: flex; flex-wrap: wrap; gap: 0.45rem; margin: 0.75rem 0; }
.type-filters button { font: inherit; padding: 0.35rem 0.7rem; border: 1px solid var(--qf-border); border-radius: 999px; background: var(--qf-surface); color: var(--qf-text); cursor: pointer; }
.type-filters button[aria-pressed="true"] { color: var(--qf-accent); border-color: var(--qf-accent); }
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

</style>
