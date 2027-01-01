<script setup>
const navItems = [
  { to: '/banks', label: '题库管理' },
  { to: '/quiz', label: '刷题练习' },
  { to: '/wrong', label: '错题列表' },
  { to: '/issues', label: '异常清单' },
]
</script>

<template>
  <div class="app">
    <header class="topbar">
      <div class="brand">
        <span class="brand-mark">QF</span>
        <span class="brand-name">QuizForge</span>
      </div>
      <nav class="nav" aria-label="主菜单">
        <RouterLink
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-link"
          active-class="nav-link--active"
        >
          {{ item.label }}
        </RouterLink>
      </nav>
    </header>
    <main class="main">
      <RouterView v-slot="{ Component }">
        <transition name="fade" mode="out-in">
          <component :is="Component" />
        </transition>
      </RouterView>
    </main>
  </div>
</template>

<style>
:root {
  --qf-bg: #f4f6f9;
  --qf-surface: #ffffff;
  --qf-text: #1a1d26;
  --qf-muted: #5c6370;
  --qf-border: #d8dde6;
  --qf-accent: #2563eb;
  --qf-accent-soft: #dbeafe;
  --qf-danger: #b91c1c;
  --qf-danger-bg: #fef2f2;
  --qf-warn: #b45309;
  --qf-warn-bg: #fffbeb;
  --qf-success: #15803d;
  --qf-success-bg: #f0fdf4;
  --qf-radius: 8px;
  --qf-font: system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
}

*,
*::before,
*::after {
  box-sizing: border-box;
}

html,
body {
  margin: 0;
  min-height: 100%;
  font-family: var(--qf-font);
  color: var(--qf-text);
  background: var(--qf-bg);
}

#app {
  min-height: 100vh;
}

code {
  font-size: 0.9em;
  padding: 0.1em 0.35em;
  border-radius: 4px;
  background: #eef1f6;
}

.state {
  padding: 1rem 1.25rem;
  border-radius: var(--qf-radius);
  font-size: 0.95rem;
}

.state--loading {
  background: var(--qf-surface);
  border: 1px solid var(--qf-border);
  color: var(--qf-muted);
}

.state--empty {
  background: var(--qf-surface);
  border: 1px dashed var(--qf-border);
  color: var(--qf-muted);
  text-align: center;
}

.state--error {
  background: var(--qf-danger-bg);
  border: 1px solid #fecaca;
  color: var(--qf-danger);
}

.banner {
  margin-bottom: 1rem;
  padding: 0.75rem 1rem;
  border-radius: var(--qf-radius);
  font-size: 0.95rem;
}

.banner--ok {
  background: var(--qf-success-bg);
  color: var(--qf-success);
  border: 1px solid #bbf7d0;
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.15s ease;
}

.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>

<style scoped>
.app {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 1rem 2rem;
  padding: 0.75rem 1.5rem;
  background: var(--qf-surface);
  border-bottom: 1px solid var(--qf-border);
  box-shadow: 0 1px 0 rgba(0, 0, 0, 0.04);
}

.brand {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-weight: 600;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 2rem;
  height: 2rem;
  border-radius: 6px;
  background: var(--qf-accent);
  color: #fff;
  font-size: 0.75rem;
  letter-spacing: 0.02em;
}

.brand-name {
  font-size: 1.05rem;
}

.nav {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem;
}

.nav-link {
  padding: 0.45rem 0.85rem;
  border-radius: 6px;
  color: var(--qf-muted);
  text-decoration: none;
  font-size: 0.95rem;
  transition: background 0.15s, color 0.15s;
}

.nav-link:hover {
  background: #eef1f6;
  color: var(--qf-text);
}

.nav-link--active {
  background: var(--qf-accent-soft);
  color: var(--qf-accent);
  font-weight: 500;
}

.main {
  flex: 1;
  padding: 1.5rem;
  max-width: 1100px;
  width: 100%;
  margin: 0 auto;
}
</style>
