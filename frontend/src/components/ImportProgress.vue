<script setup>
defineProps({ job: { type: Object, required: true }, bankId: { type: Number, required: true } })
const labels = {
  queued: '排队中', parse: '解析文档', normalize: '清洗文本', chunk: '划分题块',
  extract: '抽取题目', validate: '校验入库', success: '导入完成', partial: '部分成功', failed: '导入失败',
}
</script>

<template>
  <div class="import-progress">
    <strong>{{ labels[job.stage === 'finished' ? job.status : job.stage] }}</strong>
    <progress aria-label="导入进度" :max="job.total_chunks || 1" :value="job.total_chunks ? job.completed_chunks : undefined" />
    <span>已完成 {{ job.completed_chunks }} / {{ job.total_chunks }} 块</span>
    <span>
      已入库 {{ job.created_questions_count }} 题（规则 {{ job.rule_extracted_count }} / AI {{ job.llm_extracted_count }}） · 失败 {{ job.failed_items_count }} 条<template v-if="job.skipped_duplicate_count > 0"> · 去重跳过 {{ job.skipped_duplicate_count }} 条</template>
    </span>
    <span v-if="job.error_message">{{ job.error_message }}</span>
    <RouterLink v-if="job.created_questions_count" :to="{name: 'quiz', query: {bank_id: bankId, document_id: job.document_id}}">去刷题</RouterLink>
  </div>
</template>

<style scoped>
.import-progress { display: grid; gap: .25rem; min-width: 13rem; font-size: .88rem; }
progress { width: 100%; accent-color: var(--qf-accent); }
a { color: var(--qf-accent); }
</style>
