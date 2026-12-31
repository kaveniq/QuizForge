<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { listIssues, deleteIssue, formatApiErrorMessage } from '@/api/client'

const router = useRouter()

const PAGE_SIZE = 20

const loading = ref(true)
const error = ref('')
const items = ref([])
const total = ref(0)
const skip = ref(0)

const deletingId = ref(null)
const actionError = ref('')

const page = computed(() => Math.floor(skip.value / PAGE_SIZE) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const canPrev = computed(() => skip.value > 0)
const canNext = computed(() => skip.value + PAGE_SIZE < total.value)

function noteLabel(note) {
  const trimmed = (note ?? '').trim()
  return trimmed || '（无备注）'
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

async function loadIssues() {
  loading.value = true
  error.value = ''
  try {
    const data = /** @type {{ items: Array<Record<string, unknown>>, total: number }} */ (
      await listIssues({ skip: skip.value, limit: PAGE_SIZE })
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

function goToQuestion(item) {
  router.push({
    name: 'quiz',
    query: {
      bank_id: String(item.bank_id),
      question_id: String(item.question_id),
    },
  })
}

async function onDelete(item) {
  if (deletingId.value != null) return
  actionError.value = ''
  deletingId.value = item.id
  try {
    await deleteIssue(item.id)
    const nextSkip =
      items.value.length === 1 && skip.value > 0 ? skip.value - PAGE_SIZE : skip.value
    if (nextSkip !== skip.value) {
      skip.value = nextSkip
    } else {
      await loadIssues()
    }
  } catch (e) {
    actionError.value = formatApiErrorMessage(e)
  } finally {
    deletingId.value = null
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
  loadIssues()
})

onMounted(() => {
  loadIssues()
})
</script>

<template>
  <section class="view-shell">
    <header class="view-header">
      <h1>异常清单</h1>
      <p class="view-desc">查看与取消题目异常标记；取消标记不会修改题目本身。</p>
    </header>

    <div v-if="actionError" class="banner banner--error" role="alert">
      {{ actionError }}
    </div>

    <div v-if="loading" class="state state--loading" role="status">加载中…</div>
    <div v-else-if="error" class="state state--error" role="alert">{{ error }}</div>
    <div v-else-if="total === 0" class="state state--empty">暂无异常标记</div>
    <template v-else>
      <ul class="issue-list" role="list">
        <li v-for="item in items" :key="item.id" class="issue-card">
          <div class="issue-card__meta">
            <span class="issue-card__bank">{{ item.bank_name }}</span>
            <time class="issue-card__time" :datetime="String(item.created_at)">
              {{ formatTime(item.created_at) }}
            </time>
          </div>
          <p class="issue-card__stem">{{ item.stem_excerpt }}</p>
          <p class="issue-card__note">
            <span class="label">备注</span>
            {{ noteLabel(item.note) }}
          </p>
          <p class="issue-card__id">
            题目 ID：<code>{{ item.question_id }}</code>
          </p>
          <div class="issue-card__actions">
            <button type="button" class="btn btn--primary" @click="goToQuestion(item)">
              去查看/订正
            </button>
            <button
              type="button"
              class="btn btn--ghost"
              :disabled="deletingId === item.id"
              @click="onDelete(item)"
            >
              {{ deletingId === item.id ? '取消中…' : '取消标记' }}
            </button>
          </div>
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
  margin: 0 0 1.25rem;
  color: var(--qf-muted);
  font-size: 0.95rem;
}

.banner {
  margin-bottom: 1rem;
  padding: 0.65rem 1rem;
  border-radius: var(--qf-radius);
  font-size: 0.9rem;
}

.banner--error {
  background: var(--qf-danger-bg);
  border: 1px solid #fecaca;
  color: var(--qf-danger);
}

.issue-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

.issue-card {
  padding: 1rem 1.15rem;
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
  border: 1px solid var(--qf-border);
}

.issue-card__meta {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.35rem 1rem;
  margin-bottom: 0.5rem;
  font-size: 0.85rem;
}

.issue-card__bank {
  font-weight: 600;
  color: var(--qf-accent);
}

.issue-card__time {
  color: var(--qf-muted);
}

.issue-card__stem {
  margin: 0 0 0.5rem;
  line-height: 1.5;
  font-size: 0.98rem;
}

.issue-card__note {
  margin: 0 0 0.35rem;
  font-size: 0.9rem;
  color: var(--qf-text);
}

.issue-card__note .label {
  display: inline-block;
  margin-right: 0.35rem;
  padding: 0.1rem 0.4rem;
  border-radius: 4px;
  background: var(--qf-warn-bg);
  color: var(--qf-warn);
  font-size: 0.75rem;
  font-weight: 500;
}

.issue-card__id {
  margin: 0 0 0.85rem;
  font-size: 0.85rem;
  color: var(--qf-muted);
}

.issue-card__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}

.btn {
  padding: 0.45rem 0.9rem;
  border-radius: 6px;
  font-size: 0.9rem;
  font-family: inherit;
  cursor: pointer;
  border: 1px solid transparent;
  transition: background 0.15s, border-color 0.15s, opacity 0.15s;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn--primary {
  background: var(--qf-accent);
  color: #fff;
  border-color: var(--qf-accent);
}

.btn--primary:hover:not(:disabled) {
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