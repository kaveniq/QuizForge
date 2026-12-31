<script setup>
</script>

<template>
  <section class="view-shell">
    <header class="view-header">
      <h1>刷题练习</h1>
      <p class="view-desc">按题库顺序作答、查看解析与人工订正。（Wave 4 · T-10a 实现）</p>
    </header>
    <div class="placeholder">
      <p>此处将集成 <code>QuestionCard</code> 与作答提交流程。</p>
    </div>
  </section>
</template>

<style scoped>
.view-shell {
  max-width: 960px;
}

.view-header h1 {
  margin: 0 0 0.35rem;
  font-size: 1.35rem;
}

.view-desc {
  margin: 0 0 1.25rem;
  color: var(--qf-muted);
  font-size: 0.95rem;
}

.placeholder {
  padding: 1.25rem;
  border: 1px dashed var(--qf-border);
  border-radius: var(--qf-radius);
  background: var(--qf-surface);
}
</style>