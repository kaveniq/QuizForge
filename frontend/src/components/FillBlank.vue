<script setup>
import { computed } from 'vue'
import { BLANK_PLACEHOLDER, formatAnswer } from '@/questionTypes'

const props = defineProps({
  question: { type: Object, required: true },
  modelValue: { type: Array, default: () => [] },
  disabled: Boolean,
  busy: Boolean,
  result: { type: Object, default: null },
})
const emit = defineEmits(['update:modelValue', 'override'])
const parts = computed(() => props.question.stem.split(BLANK_PLACEHOLDER))

function updateBlank(index, value) {
  const answers = parts.value.slice(1).map((_, i) => props.modelValue[i] ?? '')
  answers[index] = value
  emit('update:modelValue', answers)
}
</script>

<template>
  <div class="fill-blank">
    <div class="fill-stem">
      <template v-for="(part, index) in parts" :key="index">
        <span>{{ part }}</span>
        <span v-if="index < parts.length - 1" class="blank-row">
          <input
            :aria-label="`第 ${index + 1} 空`"
            :value="modelValue[index] ?? ''"
            :disabled="disabled"
            @input="updateBlank(index, $event.target.value)"
          />
          <span
            v-if="result?.blank_results?.[index] != null"
            class="blank-result"
            :class="result.blank_results[index] ? 'correct' : 'incorrect'"
          >{{ result.blank_results[index] ? '正确' : '错误' }}</span>
        </span>
      </template>
    </div>
    <div v-if="result" class="result" aria-live="polite">
      <p>
        <strong :class="result.is_correct ? 'correct' : 'incorrect'">
          {{ result.is_correct ? '回答正确' : '回答错误' }}
        </strong>
        <span v-if="result.judge_mode === 'manual_override'" class="note">已手动改判</span>
      </p>
      <p>参考答案：{{ formatAnswer(result.correct_answer) }}</p>
      <button
        v-if="result.judge_mode === 'manual_override'"
        type="button" :disabled="busy" @click="emit('override', null)"
      >撤销改判</button>
      <button
        v-else-if="result.is_correct === false"
        type="button" :disabled="busy" @click="emit('override', true)"
      >意思一致，手动改判为正确</button>
    </div>
  </div>
</template>

<style scoped>
.fill-stem { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.8; }
.blank-row { display: inline-flex; align-items: baseline; gap: 0.35rem; max-width: 100%; margin: 0.2rem; }
input { font: inherit; min-width: 0; width: 9rem; padding: 0.1rem 0.4rem; border: 1px solid var(--qf-border); border-radius: 5px; }
.blank-result { font-size: inherit; white-space: nowrap; flex-shrink: 0; }
.correct { color: var(--qf-success); }
.incorrect { color: var(--qf-danger); }
.result { margin-top: 0.75rem; padding: 0.65rem 0.85rem; background: var(--qf-bg); border-radius: 6px; }
.result p { margin: 0.35rem 0; overflow-wrap: anywhere; }
.note { margin-inline-start: 0.5rem; color: var(--qf-muted); }
button { font: inherit; color: var(--qf-accent); border: 1px solid var(--qf-border); border-radius: 6px; background: var(--qf-surface); padding: 0.3rem 0.65rem; cursor: pointer; }
button:disabled { opacity: 0.6; cursor: default; }
</style>
