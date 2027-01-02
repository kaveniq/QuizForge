<script setup>
import { computed, reactive } from 'vue'
import { BLANK_PLACEHOLDER, QUESTION_TYPES } from '@/questionTypes'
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
const draft = reactive({
  type: typeof initial.type === 'string' && Object.hasOwn(QUESTION_TYPES, initial.type)
    ? initial.type
    : '',
  stem: text(initial.stem),
  options: Array.isArray(initial.options)
    ? initial.options.map((option) => ({ key: text(option?.key), text: text(option?.text) }))
    : [],
  answer: text(initial.answer),
  blankAnswers: Array.isArray(initial.answer)
    ? initial.answer.map((entry) => Array.isArray(entry) ? entry.join('\n') : text(entry))
    : [],
  analysis: text(initial.analysis),
  keyPoints: Array.isArray(initial.key_points) ? initial.key_points.join('\n') : '',
})
const questionType = computed(() => QUESTION_TYPES[draft.type])
const blankCount = computed(() => draft.stem.split(BLANK_PLACEHOLDER).length - 1)

function addOption() {
  const existing = draft.options.map((option) => option.key.trim().toUpperCase())
  const key = Array.from(OPTION_KEYS).find((candidate) => !existing.includes(candidate))
  draft.options.push({ key: key ?? '', text: '' })
}

function submit() {
  if (props.saving) return
  emit('submit', {
    type: draft.type,
    stem: draft.stem,
    analysis: draft.analysis,
    answer: questionType.value?.fill
      ? Array.from({ length: blankCount.value }, (_, index) => lines(draft.blankAnswers[index] ?? ''))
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
    <div v-if="error" class="state state--error error" role="alert">{{ error }}</div>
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
        <span>题干每空使用 {{ BLANK_PLACEHOLDER }}，同一空的同义答案每行一项。</span>
        <label v-for="number in blankCount" :key="number">
          <span>第 {{ number }} 空的参考答案</span>
          <textarea v-model="draft.blankAnswers[number - 1]" rows="2" required />
        </label>
      </template>
      <template v-else-if="questionType?.subjective">
        <label>
          <span>参考答案</span>
          <textarea v-model="draft.answer" rows="4" required />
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
.actions { justify-content: flex-end; padding-top: 0.4rem; }
.primary { background: var(--qf-accent); color: white; border-color: var(--qf-accent); }
</style>
