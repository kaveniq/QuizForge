<script setup>
import { computed, reactive, ref, watch } from 'vue'
import {
  appendBlankPlaceholder,
  BLANK_PLACEHOLDER,
  countBlanks,
  normalizeBlankPlaceholders,
  QUESTION_TYPE,
  QUESTION_TYPES,
  removeBlankAt,
} from '@/questionTypes'
const OPTION_KEYS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'

const props = defineProps({
  initial: { type: Object, default: null },
  saving: Boolean,
  error: { type: String, default: '' },
  submitLabel: { type: String, default: '保存' },
})
const emit = defineEmits(['submit', 'cancel'])

const initial = props.initial ?? {}
const text = (value) => typeof value === 'string' ? value : ''
const lines = (value) => value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)

function buildInitialBlankAnswers(source) {
  const fromArray = Array.isArray(source.answer)
    ? source.answer.map((entry) => (
        Array.isArray(entry) ? entry.map((item) => text(item)).join('\n') : text(entry)
      ))
    : []
  const stemBlanks = countBlanks(text(source.stem))
  if (fromArray.length > 0) {
    const total = Math.max(fromArray.length, stemBlanks, 1)
    return Array.from({ length: total }, (_, index) => fromArray[index] ?? '')
  }
  if (source.type === QUESTION_TYPE.FILL_BLANK) {
    const total = Math.max(stemBlanks, 1)
    const seed = typeof source.answer === 'string' && source.answer.trim() ? [source.answer] : []
    return Array.from({ length: total }, (_, index) => seed[index] ?? '')
  }
  return []
}

const draft = reactive({
  type: typeof initial.type === 'string' && Object.hasOwn(QUESTION_TYPES, initial.type)
    ? initial.type
    : '',
  stem: text(initial.stem),
  options: Array.isArray(initial.options)
    ? initial.options.map((option) => ({ key: text(option?.key), text: text(option?.text) }))
    : [],
  answer: text(initial.answer),
  blankAnswers: buildInitialBlankAnswers(initial),
  analysis: text(initial.analysis),
  keyPoints: Array.isArray(initial.key_points) ? initial.key_points.join('\n') : '',
})
const localError = ref('')

const questionType = computed(() => QUESTION_TYPES[draft.type])
const stemBlankCount = computed(() => countBlanks(draft.stem))
const answerBlankCount = computed(() => draft.blankAnswers.length)
const blanksAligned = computed(
  () => stemBlankCount.value > 0 && stemBlankCount.value === answerBlankCount.value,
)
const hasNonCanonicalBlanks = computed(
  () => Boolean(draft.stem) && normalizeBlankPlaceholders(draft.stem) !== draft.stem,
)
const displayError = computed(() => localError.value || props.error)

watch(() => draft.type, (nextType) => {
  localError.value = ''
  if (QUESTION_TYPES[nextType]?.fill && draft.blankAnswers.length === 0) {
    const count = Math.max(countBlanks(draft.stem), 1)
    draft.blankAnswers = Array.from({ length: count }, () => '')
  }
})

watch(
  () => [draft.stem, draft.answer, draft.analysis, draft.keyPoints, draft.blankAnswers.join('\0')],
  () => { localError.value = '' },
)

function addOption() {
  const existing = draft.options.map((option) => option.key.trim().toUpperCase())
  const key = Array.from(OPTION_KEYS).find((candidate) => !existing.includes(candidate))
  draft.options.push({ key: key ?? '', text: '' })
}

function addBlank() {
  localError.value = ''
  const prevStemCount = stemBlankCount.value
  draft.blankAnswers.push('')
  if (prevStemCount < draft.blankAnswers.length) {
    draft.stem = appendBlankPlaceholder(draft.stem)
  }
}

function removeBlank(index) {
  if (draft.blankAnswers.length <= 1) return
  localError.value = ''
  const prevStemCount = stemBlankCount.value
  const prevAnswerCount = draft.blankAnswers.length
  draft.blankAnswers.splice(index, 1)
  if (prevStemCount >= prevAnswerCount && index < prevStemCount && prevStemCount > 1) {
    draft.stem = removeBlankAt(draft.stem, index)
  }
}

function syncAnswersToStem() {
  localError.value = ''
  const target = Math.max(stemBlankCount.value, 1)
  if (draft.blankAnswers.length < target) {
    while (draft.blankAnswers.length < target) draft.blankAnswers.push('')
  } else if (draft.blankAnswers.length > target) {
    draft.blankAnswers.splice(target)
  }
}

function syncStemToAnswers() {
  localError.value = ''
  const target = Math.max(draft.blankAnswers.length, 1)
  let current = stemBlankCount.value
  let nextStem = draft.stem
  while (current < target) {
    nextStem = appendBlankPlaceholder(nextStem)
    current += 1
  }
  while (current > target) {
    nextStem = removeBlankAt(nextStem, current - 1)
    current -= 1
  }
  draft.stem = nextStem
}

function normalizeStemBlanks() {
  localError.value = ''
  draft.stem = normalizeBlankPlaceholders(draft.stem)
}

function submit() {
  if (props.saving) return
  localError.value = ''
  if (questionType.value?.fill) {
    if (stemBlankCount.value === 0) {
      localError.value = `填空题题干至少需要 1 个空位（如 ${BLANK_PLACEHOLDER}），可点击「按答案同步题干」或手动插入。`
      return
    }
    if (stemBlankCount.value !== answerBlankCount.value) {
      localError.value = `题干空位数（${stemBlankCount.value}）与答案空位数（${answerBlankCount.value}）不一致，请点击同步按钮或调整空位后再提交。`
      return
    }
    const emptyIndexes = draft.blankAnswers
      .map((entry, index) => (lines(entry ?? '').length === 0 ? index + 1 : null))
      .filter((index) => index !== null)
    if (emptyIndexes.length > 0) {
      localError.value = `第 ${emptyIndexes.join('、')} 空尚未填写参考答案，请填写内容或删除多余空位。`
      return
    }
  }
  emit('submit', {
    type: draft.type,
    stem: draft.stem,
    analysis: draft.analysis,
    answer: questionType.value?.fill
      ? draft.blankAnswers.map((entry) => lines(entry ?? ''))
      : draft.answer,
    key_points: questionType.value?.subjective && draft.keyPoints.trim()
      ? lines(draft.keyPoints)
      : null,
    options: questionType.value?.usesOptions
      ? draft.options.map(({ key, text }) => ({ key: key.trim().toUpperCase(), text: text.trim() }))
      : [],
  })
}
</script>

<template>
  <form @submit.prevent="submit">
    <div v-if="displayError" class="state state--error error" role="alert">{{ displayError }}</div>
    <fieldset :disabled="saving">
      <label>
        <span>题型</span>
        <select v-model="draft.type">
          <option value="" disabled>请选择题型</option>
          <option v-for="(config, type) in QUESTION_TYPES" :key="type" :value="type">
            {{ config.label }}
          </option>
        </select>
      </label>
      <label>
        <span>题干</span>
        <textarea v-model="draft.stem" rows="4" />
      </label>
      <template v-if="questionType?.usesOptions">
        <div class="options-heading">
          <span>选项</span>
          <button type="button" @click="addOption">添加选项</button>
        </div>
        <div v-for="(option, index) in draft.options" :key="index" class="option">
          <input v-model="option.key" class="option-key" :aria-label="'选项 ' + (index + 1) + ' 标识'" />
          <input v-model="option.text" :aria-label="'选项 ' + (index + 1) + ' 内容'" />
          <button type="button" @click="draft.options.splice(index, 1)">删除</button>
        </div>
      </template>
      <template v-if="questionType?.fill">
        <div class="blank-toolbar">
          <div class="blank-status" :class="blanksAligned ? 'blank-status--ok' : 'blank-status--warn'">
            <span>题干空位数：<strong>{{ stemBlankCount }}</strong> / 答案空位数：<strong>{{ answerBlankCount }}</strong></span>
            <span>{{ blanksAligned ? '已对齐' : '数量不一致' }}</span>
          </div>
          <div class="blank-toolbar-actions">
            <button type="button" @click="addBlank">+ 添加空位</button>
            <button
              v-if="stemBlankCount !== answerBlankCount && stemBlankCount > 0"
              type="button"
              @click="syncAnswersToStem"
            >按题干同步答案（{{ stemBlankCount }} 空）</button>
            <button
              v-if="stemBlankCount !== answerBlankCount && answerBlankCount > 0"
              type="button"
              @click="syncStemToAnswers"
            >按答案同步题干（{{ answerBlankCount }} 空）</button>
            <button
              v-if="hasNonCanonicalBlanks"
              type="button"
              @click="normalizeStemBlanks"
            >统一题干空位为 {{ BLANK_PLACEHOLDER }}</button>
          </div>
        </div>
        <span class="hint">
          题干每空支持 {{ BLANK_PLACEHOLDER }} 或带编号下划线（如 ___1___），同一空的同义答案每行一项。删除空位时会同步处理题干空位。
        </span>
        <div v-for="(_, index) in draft.blankAnswers" :key="index" class="blank-item">
          <div class="blank-item-header">
            <span>第 {{ index + 1 }} 空的参考答案</span>
            <button
              type="button"
              class="btn-remove"
              :disabled="draft.blankAnswers.length <= 1"
              :title="draft.blankAnswers.length <= 1 ? '至少保留 1 个空位' : `删除第 ${index + 1} 空`"
              @click="removeBlank(index)"
            >删除</button>
          </div>
          <textarea
            v-model="draft.blankAnswers[index]"
            rows="2"
            :aria-label="`第 ${index + 1} 空的参考答案`"
            placeholder="每行填写一个可接受的同义答案"
          />
        </div>
      </template>
      <template v-else-if="questionType?.subjective">
        <label>
          <span>参考答案</span>
          <textarea v-model="draft.answer" rows="4" />
        </label>
        <label>
          <span>采分点（每行一项，可选）</span>
          <textarea v-model="draft.keyPoints" rows="3" />
        </label>
      </template>
      <label v-else>
        <span>答案</span>
        <input v-model="draft.answer" />
      </label>
      <label>
        <span>解析</span>
        <textarea v-model="draft.analysis" rows="3" />
      </label>
      <div class="actions">
        <button type="button" @click="emit('cancel')">取消</button>
        <button type="submit" class="primary">{{ saving ? '提交中…' : submitLabel }}</button>
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; display: grid; gap: 0.65rem; }
label { display: grid; gap: 0.25rem; }
span { font-size: 0.85rem; color: var(--qf-muted); }
input, select, textarea, button {
  font: inherit;
  border: 1px solid var(--qf-border);
  border-radius: 6px;
  background: var(--qf-surface);
  color: var(--qf-text);
  padding: 0.45rem 0.65rem;
  min-width: 0;
}
textarea { resize: vertical; }
button { cursor: pointer; }
button:disabled { opacity: 0.6; cursor: default; }
.error { margin-bottom: 0.65rem; }
.options-heading, .option, .actions { display: flex; gap: 0.4rem; align-items: center; }
.options-heading { justify-content: space-between; }
.option input { flex: 1; }
.option .option-key { flex: 0 0 3rem; width: 3rem; }
.blank-toolbar { display: grid; gap: 0.45rem; }
.blank-status {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 0.4rem;
  padding: 0.45rem 0.65rem;
  border-radius: 6px;
  border: 1px solid var(--qf-border);
}
.blank-status span { color: inherit; }
.blank-status--ok { background: var(--qf-success-bg); border-color: #bbf7d0; color: var(--qf-success); }
.blank-status--warn { background: var(--qf-warn-bg); border-color: #fde68a; color: var(--qf-warn); }
.blank-toolbar-actions { display: flex; flex-wrap: wrap; gap: 0.4rem; }
.blank-item { display: grid; gap: 0.25rem; }
.blank-item-header { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; }
.btn-remove { padding: 0.2rem 0.55rem; font-size: 0.85rem; }
.hint { line-height: 1.45; }
.actions { justify-content: flex-end; padding-top: 0.4rem; }
.primary { background: var(--qf-accent); color: white; border-color: var(--qf-accent); }
</style>
