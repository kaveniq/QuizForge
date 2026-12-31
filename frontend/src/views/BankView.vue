<script setup>
import { ref, onMounted } from 'vue'
import { getHealth, formatApiErrorMessage } from '@/api/client'

const loading = ref(true)
const error = ref('')
const healthHint = ref('')

onMounted(async () => {
  loading.value = true
  error.value = ''
  try {
    const health = await getHealth()
    healthHint.value = `后端 ${health.version} · 数据库 ${health.db}`
  } catch (e) {
    error.value = formatApiErrorMessage(e)
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <section class="view-shell">
    <header class="view-header">
      <h1>题库管理</h1>
      <p class="view-desc">创建题库、上传 Word 文档并管理导入记录。（Wave 4 · T-10a 实现业务界面）</p>
    </header>

    <div v-if="loading" class="state state--loading" role="status">加载中…</div>
    <div v-else-if="error" class="state state--error" role="alert">{{ error }}</div>
    <div v-else class="placeholder">
      <p>此处将展示题库列表、文档上传与导入结果。</p>
      <p v-if="healthHint" class="hint">{{ healthHint }}</p>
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

.hint {
  margin-top: 0.75rem;
  font-size: 0.85rem;
  color: var(--qf-muted);
}
</style>