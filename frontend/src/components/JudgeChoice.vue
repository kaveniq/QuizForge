<script setup>
const props = defineProps({
  modelValue: {
    type: String,
    default: '',
  },
  disabled: {
    type: Boolean,
    default: false,
  },
  resultMode: {
    type: String,
    default: 'idle',
  },
  correctAnswer: {
    type: String,
    default: '',
  },
})

const emit = defineEmits(['update:modelValue', 'change'])

const choices = [
  { label: '正确', value: 'true' },
  { label: '错误', value: 'false' },
]

function pick(value) {
  if (props.disabled) return
  emit('update:modelValue', value)
  emit('change', value)
}

function btnClass(value) {
  const active = props.modelValue === value
  const classes = ['judge-btn']
  if (active) classes.push('judge-btn--active')
  if (props.disabled) classes.push('judge-btn--disabled')
  if (props.resultMode !== 'idle' && props.correctAnswer) {
    if (value === props.correctAnswer) classes.push('judge-btn--correct')
    else if (active && value !== props.correctAnswer) classes.push('judge-btn--wrong')
  }
  return classes
}
</script>

<template>
  <div class="judge-group" role="group" aria-label="判断题作答">
    <button
      v-for="c in choices"
      :key="c.value"
      type="button"
      :class="btnClass(c.value)"
      :disabled="disabled"
      @click="pick(c.value)"
    >
      {{ c.label }}
    </button>
  </div>
</template>

<style scoped>
.judge-group {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
}

.judge-btn {
  flex: 1;
  min-width: 120px;
  padding: 0.75rem 1.25rem;
  border: 1px solid var(--qf-border);
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
  font-size: 1rem;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, color 0.15s;
}

.judge-btn:hover:not(:disabled) {
  border-color: #a8b4c8;
}

.judge-btn--active {
  border-color: var(--qf-accent);
  background: var(--qf-accent-soft);
  color: var(--qf-accent);
  font-weight: 600;
}

.judge-btn--disabled {
  cursor: default;
}

.judge-btn--correct {
  border-color: var(--qf-success);
  background: var(--qf-success-bg);
  color: var(--qf-success);
}

.judge-btn--wrong {
  border-color: var(--qf-danger);
  background: var(--qf-danger-bg);
  color: var(--qf-danger);
}
</style>