<script setup>
import { computed } from 'vue'

const props = defineProps({
  options: {
    type: Array,
    default: () => [],
  },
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

const selectedSet = computed(() => {
  if (!props.modelValue) return new Set()
  return new Set(
    props.modelValue
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
  )
})

const correctSet = computed(() => {
  if (!props.correctAnswer) return new Set()
  return new Set(
    props.correctAnswer
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
  )
})

function normalizeKeys(keys) {
  return [...new Set(keys)].sort().join(',')
}

function toggle(key) {
  if (props.disabled) return
  const next = new Set(selectedSet.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  const value = normalizeKeys([...next])
  emit('update:modelValue', value)
  emit('change', value)
}

function optionClass(key) {
  const selected = selectedSet.value.has(key)
  const classes = ['option']
  if (selected) classes.push('option--selected')
  if (props.disabled) classes.push('option--disabled')
  if (props.resultMode !== 'idle' && props.correctAnswer) {
    if (correctSet.value.has(key)) classes.push('option--correct')
    else if (selected) classes.push('option--wrong')
  }
  return classes
}
</script>

<template>
  <div class="choice-group" role="group">
    <label
      v-for="opt in options"
      :key="opt.key"
      :class="optionClass(opt.key)"
    >
      <input
        type="checkbox"
        class="choice-input"
        :checked="selectedSet.has(opt.key)"
        :disabled="disabled"
        @change="toggle(opt.key)"
      />
      <span class="choice-label">{{ opt.key }}. {{ opt.text }}</span>
    </label>
  </div>
</template>

<style scoped>
.choice-group {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.option {
  display: flex;
  align-items: flex-start;
  gap: 0.5rem;
  padding: 0.65rem 0.85rem;
  border: 1px solid var(--qf-border);
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}

.option:hover:not(.option--disabled) {
  border-color: #a8b4c8;
}

.option--selected {
  border-color: var(--qf-accent);
  background: var(--qf-accent-soft);
}

.option--disabled {
  cursor: default;
}

.option--correct {
  border-color: var(--qf-success);
  background: var(--qf-success-bg);
}

.option--wrong {
  border-color: var(--qf-danger);
  background: var(--qf-danger-bg);
}

.choice-input {
  margin-top: 0.2rem;
  flex-shrink: 0;
}

.choice-label {
  line-height: 1.45;
}
</style>