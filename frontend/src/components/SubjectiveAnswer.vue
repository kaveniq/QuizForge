<script setup>
defineProps({
  modelValue: { type: String, default: '' },
  disabled: Boolean,
  busy: Boolean,
  result: { type: Object, default: null },
})
const emit = defineEmits(['update:modelValue', 'self-eval', 'override'])
</script>

<template>
  <label v-if="!result" class="answer-field">
    <span>我的作答</span>
    <textarea
      rows="5" :value="modelValue" :disabled="disabled"
      @input="emit('update:modelValue', $event.target.value)"
    />
  </label>
  <section v-else class="subjective-result" aria-live="polite">
    <header class="result-header">
      <strong v-if="result.is_correct == null">请对照参考答案自评</strong>
      <strong v-else :class="result.is_correct ? 'correct' : 'incorrect'">
        {{ result.is_correct ? '回答正确' : '回答错误' }}
      </strong>
      <div v-if="result.is_correct != null" class="actions">
        <button type="button" :disabled="busy" @click="emit('override', !result.is_correct)">
          {{ result.is_correct ? '改判为错误' : '改判为正确' }}
        </button>
        <button
          v-if="result.judge_mode === 'manual_override'"
          type="button" :disabled="busy" @click="emit('override', null)"
        >撤销改判</button>
      </div>
    </header>
    <dl>
      <div><dt>我的作答</dt><dd>{{ result.user_answer || '未填写' }}</dd></div>
      <div><dt>参考答案</dt><dd>{{ result.correct_answer }}</dd></div>
    </dl>
    <div v-if="result.key_points?.length">
      <strong>采分点</strong>
      <ul>
        <li v-for="(point, index) in result.key_points" :key="index">
          {{ point }}<span v-if="result.matched_key_points?.includes(point)" class="correct">（命中）</span>
        </li>
      </ul>
    </div>
    <p v-if="result.judge_feedback"><strong>AI 评语</strong> {{ result.judge_feedback }}</p>
    <div v-if="result.judge_status === 'pending_self_eval'" class="actions">
      <button type="button" :disabled="busy" @click="emit('self-eval', true)">我答对了</button>
      <button type="button" :disabled="busy" @click="emit('self-eval', false)">答错了，加入错题本</button>
    </div>
  </section>
</template>

<style scoped>
.answer-field { display: grid; gap: 0.4rem; }
textarea { font: inherit; padding: 0.6rem; border: 1px solid var(--qf-border); border-radius: 6px; resize: vertical; }
.subjective-result { padding: 0.8rem; background: var(--qf-bg); border-radius: 6px; }
.result-header, .actions { display: flex; align-items: center; flex-wrap: wrap; gap: 0.5rem; }
.result-header { justify-content: space-between; }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); gap: 0.8rem; }
dt { font-weight: 600; }
dd { margin: 0.3rem 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.correct { color: var(--qf-success); }
.incorrect { color: var(--qf-danger); }
button { font: inherit; color: var(--qf-accent); border: 1px solid var(--qf-border); border-radius: 6px; background: var(--qf-surface); padding: 0.3rem 0.65rem; cursor: pointer; }
button:disabled { opacity: 0.6; cursor: default; }
</style>
