<script setup>
import { computed, ref, watch } from 'vue'
import SingleChoice from './SingleChoice.vue'
import MultiChoice from './MultiChoice.vue'
import JudgeChoice from './JudgeChoice.vue'
import FillBlank from './FillBlank.vue'
import SubjectiveAnswer from './SubjectiveAnswer.vue'
import { QUESTION_TYPE, QUESTION_TYPES } from '@/questionTypes'

const TYPE_COMPONENTS = {
  [QUESTION_TYPE.SINGLE]: SingleChoice,
  [QUESTION_TYPE.MULTIPLE]: MultiChoice,
  [QUESTION_TYPE.JUDGE]: JudgeChoice,
  [QUESTION_TYPE.FILL_BLANK]: FillBlank,
  [QUESTION_TYPE.TERM_DEFINITION]: SubjectiveAnswer,
  [QUESTION_TYPE.SHORT_ANSWER]: SubjectiveAnswer,
}

const props = defineProps({
  question: {
    type: Object,
    required: true,
  },
  modelValue: {
    type: [String, Array],
    default: '',
  },
  disabled: {
    type: Boolean,
    default: false,
  },
  submitted: {
    type: Boolean,
    default: false,
  },
  result: {
    type: Object,
    default: null,
  },
  showActions: {
    type: Boolean,
    default: true,
  },
})

const emit = defineEmits([
  'update:modelValue',
  'answer-change',
  'submit',
  'edit',
  'flag-issue',
  'self-eval',
  'override',
])

const analysisOpen = ref(false)
const sourceOpen = ref(false)

watch(
  () => props.submitted,
  (v) => {
    analysisOpen.value = Boolean(v)
  },
  { immediate: true },
)

watch(
  () => props.question?.id,
  () => {
    analysisOpen.value = Boolean(props.submitted)
    sourceOpen.value = false
  },
)

const displayNo = computed(() => {
  const q = props.question
  if (q.question_no && String(q.question_no).trim()) {
    return String(q.question_no).trim()
  }
  return String(q.order_index ?? '')
})

const typeComponent = computed(() => TYPE_COMPONENTS[props.question.type] ?? null)
const questionType = computed(() => QUESTION_TYPES[props.question.type])
const ownsResult = computed(() => questionType.value?.fill || questionType.value?.subjective)

const resultMode = computed(() => {
  if (!props.submitted || !props.result) return 'idle'
  return props.result.is_correct ? 'correct' : 'wrong'
})

const choiceProps = computed(() => {
  if (ownsResult.value) {
    return {
      ...(questionType.value.fill ? { question: props.question } : {}),
      modelValue: props.modelValue,
      disabled: props.disabled || props.submitted,
      busy: props.disabled,
      result: props.result,
    }
  }
  const base = {
    modelValue: props.modelValue,
    disabled: props.disabled || props.submitted,
    resultMode: resultMode.value,
    correctAnswer: props.result?.correct_answer ?? props.question.answer ?? '',
  }
  const opts = props.question.options
  if (Array.isArray(opts) && opts.length > 0) {
    return { ...base, options: opts }
  }
  return base
})

const displayAnalysis = computed(
  () => (props.submitted && props.result?.analysis) || props.question.analysis || '',
)

function onAnswerChange(val) {
  emit('update:modelValue', val)
  emit('answer-change', val)
}

function toggleAnalysis() {
  analysisOpen.value = !analysisOpen.value
}
</script>

<template>
  <article class="question-card">
    <header class="question-card__head">
      <span class="question-no">第 {{ displayNo }} 题</span>
      <span
        v-if="question.review_status === 'unverified'"
        class="badge badge--warn"
      >
        AI 提取，未核验
      </span>
    </header>

    <p v-if="question.answer === ''" class="notice notice--missing">
      原文未提供答案
    </p>

    <div v-if="!questionType?.fill" class="stem">{{ question.stem }}</div>

    <component
      :is="typeComponent"
      v-if="typeComponent"
      v-bind="choiceProps"
      @update:modelValue="onAnswerChange"
      @self-eval="emit('self-eval', $event)"
      @override="emit('override', $event)"
    />
    <p v-else class="notice notice--error">不支持的题型：{{ question.type }}</p>

    <div
      v-if="submitted && result && !ownsResult"
      class="result-banner"
      :class="result.is_correct ? 'result-banner--ok' : 'result-banner--bad'"
    >
      <span v-if="result.answer_missing">无法自动判题（缺少标准答案）</span>
      <span v-else-if="result.is_correct">回答正确</span>
      <span v-else>回答错误</span>
      <span v-if="result.correct_answer" class="result-answer">
        参考答案：{{ result.correct_answer }}
      </span>
    </div>

    <section v-if="displayAnalysis" class="analysis">
      <button
        type="button"
        class="analysis-toggle"
        :aria-expanded="analysisOpen"
        @click="toggleAnalysis"
      >
        答案解析
        <span class="chevron" :class="{ 'chevron--open': analysisOpen }">▼</span>
      </button>
      <div v-show="analysisOpen" class="analysis-body">
        {{ displayAnalysis }}
      </div>
    </section>

    <section v-if="question.source_excerpt" class="source">
      <button
        type="button"
        class="analysis-toggle"
        :aria-expanded="sourceOpen"
        @click="sourceOpen = !sourceOpen"
      >
        原文片段
        <span v-if="question.source_filename" class="source-file">
          （{{ question.source_filename }}）
        </span>
        <span class="chevron" :class="{ 'chevron--open': sourceOpen }">▼</span>
      </button>
      <div v-show="sourceOpen" class="source-body">
        <slot name="source-excerpt">
          <pre class="source-pre">{{ question.source_excerpt }}</pre>
        </slot>
      </div>
    </section>

    <footer v-if="showActions" class="actions">
      <button
        type="button"
        class="btn btn--primary"
        :disabled="disabled || submitted"
        @click="emit('submit', modelValue)"
      >
        提交答案
      </button>
      <button type="button" class="btn btn--ghost" @click="emit('edit')">
        人工订正
      </button>
      <button type="button" class="btn btn--ghost" @click="emit('flag-issue')">
        标记异常
      </button>
    </footer>
  </article>
</template>

<style scoped>
.question-card {
  padding: 1.25rem;
  border: 1px solid var(--qf-border);
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
}

.question-card__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.75rem;
  margin-bottom: 0.75rem;
}

.question-no {
  font-weight: 600;
  font-size: 0.95rem;
}

.badge {
  font-size: 0.75rem;
  padding: 0.2rem 0.5rem;
  border-radius: 4px;
  font-weight: 500;
}

.badge--warn {
  background: var(--qf-warn-bg);
  color: var(--qf-warn);
  border: 1px solid #fde68a;
}

.notice {
  margin: 0 0 0.75rem;
  padding: 0.5rem 0.75rem;
  border-radius: 6px;
  font-size: 0.9rem;
}

.notice--missing {
  background: var(--qf-warn-bg);
  color: var(--qf-warn);
  border: 1px solid #fde68a;
}

.notice--error {
  background: var(--qf-danger-bg);
  color: var(--qf-danger);
}

.stem {
  margin-bottom: 1rem;
  line-height: 1.55;
  white-space: pre-wrap;
}

.result-banner {
  margin-top: 1rem;
  padding: 0.65rem 0.85rem;
  border-radius: 6px;
  font-size: 0.95rem;
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1rem;
}

.result-banner--ok {
  background: var(--qf-success-bg);
  color: var(--qf-success);
}

.result-banner--bad {
  background: var(--qf-danger-bg);
  color: var(--qf-danger);
}

.result-answer {
  font-weight: 500;
}

.analysis,
.source {
  margin-top: 1rem;
  border-top: 1px solid var(--qf-border);
  padding-top: 0.75rem;
}

.analysis-toggle {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  width: 100%;
  padding: 0.35rem 0;
  border: none;
  background: none;
  font-size: 0.95rem;
  font-weight: 500;
  color: var(--qf-accent);
  cursor: pointer;
  text-align: left;
}

.chevron {
  margin-left: auto;
  font-size: 0.65rem;
  transition: transform 0.15s;
}

.chevron--open {
  transform: rotate(180deg);
}

.analysis-body,
.source-body {
  margin-top: 0.5rem;
  padding: 0.75rem;
  background: #f8fafc;
  border-radius: 6px;
  line-height: 1.5;
  white-space: pre-wrap;
  font-size: 0.95rem;
}

.source-pre {
  margin: 0;
  font-family: inherit;
  white-space: pre-wrap;
  word-break: break-word;
}

.source-file {
  font-weight: 400;
  color: var(--qf-muted);
  font-size: 0.85rem;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: 1.25rem;
  padding-top: 1rem;
  border-top: 1px solid var(--qf-border);
}

.btn {
  padding: 0.5rem 1rem;
  border-radius: 6px;
  font-size: 0.9rem;
  cursor: pointer;
  border: 1px solid transparent;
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

.btn--ghost:hover {
  background: #f1f5f9;
}
</style>
