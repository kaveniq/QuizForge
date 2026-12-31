<script setup>
import { useId } from 'vue'

const groupId = useId()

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
  /** 'idle' | 'correct' | 'wrong' | 'reveal' */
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

function select(key) {
  if (props.disabled) return
  emit('update:modelValue', key)
  emit('change', key)
}

function optionClass(key) {
  const selected = props.modelValue === key
  const classes = ['option']
  if (selected) classes.push('option--selected')
  if (props.disabled) classes.push('option--disabled')
  if (props.resultMode !== 'idle' && props.correctAnswer) {
    if (key === props.correctAnswer) classes.push('option--correct')
    else if (selected && key !== props.correctAnswer) classes.push('option--wrong')
  }
  return classes
}
</script>

<template>
  <div class="choice-group" role="radiogroup">
    <label
      v-for="opt in options"
      :key="opt.key"
      :class="optionClass(opt.key)"
    >
      <input
        type="radio"
        class="choice-input"
        :name="`single-${groupId}`"
        :value="opt.key"
        :checked="modelValue === opt.key"
        :disabled="disabled"
        @change="select(opt.key)"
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
  opacity: 0.92;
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