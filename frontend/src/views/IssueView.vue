<script setup>
</script>

<template>
  <section class="view-shell">
    <header class="view-header">
      <h1>异常清单</h1>
      <p class="view-desc">查看与取消题目异常标记。（Wave 4 · T-10b 实现）</p>
    </header>
    <div class="state state--empty">暂无异常标记（占位视图）</div>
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
</style>