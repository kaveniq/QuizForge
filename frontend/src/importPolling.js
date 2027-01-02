import { watch } from 'vue'

export function isImporting(job) {
  return job?.status === 'queued' || job?.status === 'running'
}

// Each view owns its timer. Vue disposes the watcher on navigation.
export function useImportPolling(activeKey, refresh) {
  watch(activeKey, (key, _, onCleanup) => {
    if (!key) return
    let stopped = false
    let timer
    async function tick() {
      try {
        await refresh(key)
      } finally {
        if (!stopped) timer = setTimeout(tick, 1000)
      }
    }
    timer = setTimeout(tick, 1000)
    onCleanup(() => {
      stopped = true
      clearTimeout(timer)
    })
  }, { immediate: true })
}
