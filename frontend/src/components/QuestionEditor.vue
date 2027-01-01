<script setup>
import { computed, reactive } from 'vue'

const QUESTION_TYPES = {
  single: { label: '单选题', usesOptions: true },
  multiple: { label: '多选题', usesOptions: true },
  judge: { label: '判断题', usesOptions: false },
}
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
const draft = reactive({
  type: typeof initial.type === 'string' && Object.hasOwn(QUESTION_TYPES, initial.type)
    ? initial.type
    : '',
  stem: text(initial.stem),
  options: Array.isArray(initial.options)
    ? initial.options.map((option) => ({ key: text(option?.key), text: text(option?.text) }))
    : [],
  answer: text(initial.answer),
  analysis: text(initial.analysis),
})
const usesOptions = computed(() => QUESTION_TYPES[draft.type]?.usesOptions ?? false)

function addOption() {
  const existing = draft.options.map((option) => option.key.trim().toUpperCase())
  const key = Array.from(OPTION_KEYS).find((candidate) => !existing.includes(candidate))
  draft.options.push({ key: key ?? '', text: '' })
}

function submit() {
  if (props.saving) return
  emit('submit', {
    ...draft,
    options: usesOptions.value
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
      <template v-if="usesOptions">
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
      <label>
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
