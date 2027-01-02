<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { listBanks, listWrongRecords, formatApiErrorMessage } from '@/api/client'
import { formatAnswer, QUESTION_TYPES } from '@/questionTypes'

const router = useRouter()

const PAGE_SIZE = 20

const banksLoading = ref(true)
const banksError = ref('')
const banks = ref([])

const filterBankId = ref('')

const loading = ref(true)
const error = ref('')
const items = ref([])
const total = ref(0)
const skip = ref(0)

const page = computed(() => Math.floor(skip.value / PAGE_SIZE) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const canPrev = computed(() => skip.value > 0)
const canNext = computed(() => skip.value + PAGE_SIZE < total.value)

function typeLabel(type) {
  return QUESTION_TYPES[type]?.label ?? type ?? '—'
}

function questionNo(item) {
  const no = item.question_no
  if (no != null && String(no).trim() !== '') return no
  return item.order_index ?? '—'
}

function displayAnswer(val) {
  if (val == null || String(val).trim() === '') return '（空）'
  return formatAnswer(val)
}

function formatTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return String(iso)
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

async function loadBanks() {
  banksLoading.value = true
  banksError.value = ''
  try {
    const data = /** @type {{ items: Array<{ id: number, name: string }> }} */ (
      await listBanks({ limit: 100 })
    )
    banks.value = data.items ?? []
  } catch (e) {
    banksError.value = formatApiErrorMessage(e)
    banks.value = []
  } finally {
    banksLoading.value = false
  }
}

async function loadWrong() {
  loading.value = true
  error.value = ''
  try {
    const params = { skip: skip.value, limit: PAGE_SIZE }
    if (filterBankId.value !== '') {
      params.bank_id = Number(filterBankId.value)
    }
    const data = /** @type {{ items: Array<Record<string, unknown>>, total: number }} */ (
      await listWrongRecords(params)
    )
    items.value = data.items ?? []
    total.value = data.total ?? 0
  } catch (e) {
    error.value = formatApiErrorMessage(e)
    items.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

function goRetry(item) {
  const query = { question_id: String(item.question_id) }
  if (filterBankId.value !== '') {
    query.bank_id = filterBankId.value
  }
  router.push({ name: 'quiz', query })
}

function onFilterChange() {
  const prevSkip = skip.value
  skip.value = 0
  if (prevSkip === 0) {
    loadWrong()
  }
}

function prevPage() {
  if (!canPrev.value) return
  skip.value = Math.max(0, skip.value - PAGE_SIZE)
}

function nextPage() {
  if (!canNext.value) return
  skip.value += PAGE_SIZE
}

watch(skip, () => {
  loadWrong()
})

onMounted(async () => {
  await loadBanks()
  await loadWrong()
})
</script>

<template>
  <section class="view-shell">
    <header class="view-header">
      <h1>错题列表</h1>
      <p class="view-desc">展示最近一次作答错误的题目；答对后将从列表中消失。</p>
    </header>

    <div class="toolbar">
      <label class="filter">
        <span class="filter__label">题库筛选</span>
        <select
          v-model="filterBankId"
          class="filter__select"
          :disabled="banksLoading"
          @change="onFilterChange"
        >
          <option value="">全部题库</option>
          <option v-for="b in banks" :key="b.id" :value="String(b.id)">
            {{ b.name }}
          </option>
        </select>
      </label>
      <p v-if="banksError" class="toolbar__warn" role="alert">{{ banksError }}</p>
    </div>

    <div v-if="loading" class="state state--loading" role="status">加载中…</div>
    <div v-else-if="error" class="state state--error" role="alert">{{ error }}</div>
    <div v-else-if="total === 0" class="state state--empty">暂无错题</div>
    <template v-else>
      <ul class="wrong-list" role="list">
        <li v-for="item in items" :key="item.question_id" class="wrong-card">
          <div class="wrong-card__head">
            <span class="wrong-card__no">第 {{ questionNo(item) }} 题</span>
            <span class="badge">{{ typeLabel(item.type) }}</span>
            <time class="wrong-card__time" :datetime="String(item.answered_at)">
              {{ formatTime(item.answered_at) }}
            </time>
          </div>
          <p class="wrong-card__stem">{{ item.stem }}</p>
          <dl class="wrong-card__answers">
            <div class="answer-row answer-row--wrong">
              <dt>你的答案</dt>
              <dd>{{ displayAnswer(item.user_answer) }}</dd>
            </div>
            <div class="answer-row answer-row--correct">
              <dt>正确答案</dt>
              <dd>{{ displayAnswer(item.correct_answer) }}</dd>
            </div>
          </dl>
          <button type="button" class="btn btn--primary" @click="goRetry(item)">去重做</button>
        </li>
      </ul>

      <nav class="pager" aria-label="分页">
        <button type="button" class="btn btn--ghost" :disabled="!canPrev" @click="prevPage">
          上一页
        </button>
        <span class="pager__info">
          第 {{ page }} / {{ pageCount }} 页，共 {{ total }} 条
        </span>
        <button type="button" class="btn btn--ghost" :disabled="!canNext" @click="nextPage">
          下一页
        </button>
      </nav>
    </template>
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
  margin: 0 0 1rem;
  color: var(--qf-muted);
  font-size: 0.95rem;
}

.toolbar {
  margin-bottom: 1.25rem;
}

.filter {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.75rem;
  font-size: 0.9rem;
}

.filter__label {
  color: var(--qf-muted);
}

.filter__select {
  min-width: 12rem;
  padding: 0.4rem 0.65rem;
  border-radius: 6px;
  border: 1px solid var(--qf-border);
  background: var(--qf-surface);
  font-family: inherit;
  font-size: 0.9rem;
}

.toolbar__warn {
  margin: 0.5rem 0 0;
  font-size: 0.85rem;
  color: var(--qf-warn);
}

.wrong-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

.wrong-card {
  padding: 1rem 1.15rem;
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
  border: 1px solid var(--qf-border);
}

.wrong-card__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.75rem;
  margin-bottom: 0.5rem;
  font-size: 0.85rem;
}

.wrong-card__no {
  font-weight: 600;
}

.badge {
  padding: 0.15rem 0.5rem;
  border-radius: 999px;
  background: var(--qf-accent-soft);
  color: var(--qf-accent);
  font-size: 0.75rem;
  font-weight: 500;
}

.wrong-card__time {
  margin-left: auto;
  color: var(--qf-muted);
}

.wrong-card__stem {
  margin: 0 0 0.75rem;
  line-height: 1.5;
  font-size: 0.98rem;
}

.wrong-card__answers {
  margin: 0 0 0.85rem;
  display: grid;
  gap: 0.35rem;
}

.answer-row {
  display: grid;
  grid-template-columns: 5.5rem 1fr;
  gap: 0.5rem;
  font-size: 0.9rem;
  padding: 0.35rem 0.5rem;
  border-radius: 6px;
}

.answer-row dt {
  margin: 0;
  color: var(--qf-muted);
  font-weight: 500;
}

.answer-row dd {
  margin: 0;
  word-break: break-word;
}

.answer-row--wrong {
  background: var(--qf-danger-bg);
}

.answer-row--correct {
  background: var(--qf-success-bg);
}

.btn {
  padding: 0.45rem 0.9rem;
  border-radius: 6px;
  font-size: 0.9rem;
  font-family: inherit;
  cursor: pointer;
  border: 1px solid transparent;
  transition: background 0.15s, filter 0.15s;
}

.btn--primary {
  background: var(--qf-accent);
  color: #fff;
  border-color: var(--qf-accent);
}

.btn--primary:hover {
  filter: brightness(1.05);
}

.btn--ghost {
  background: var(--qf-surface);
  color: var(--qf-text);
  border-color: var(--qf-border);
}

.btn--ghost:hover:not(:disabled) {
  background: #eef1f6;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.pager {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 0.75rem 1.25rem;
  margin-top: 1.25rem;
  padding-top: 1rem;
  border-top: 1px solid var(--qf-border);
}

.pager__info {
  font-size: 0.9rem;
  color: var(--qf-muted);
}
</style>
