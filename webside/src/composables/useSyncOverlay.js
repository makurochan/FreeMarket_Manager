import { reactive } from 'vue'

/**
 * 「正在调用浏览器自动化」的等待状态 + 进度轮询。只提供状态，不遮挡整页：
 * 由调用方在自己的弹窗里显示（v-loading + element-loading-text）。
 *
 * 用法：
 *   const overlay = useSyncOverlay()
 *   // 模板里：<div v-loading="overlay.state.visible" :element-loading-text="overlay.state.label">
 *   await overlay.run({
 *     title: '正在拉取交易详情',
 *     consoleTag: '[交易详情]',
 *     pollFn: (jobId) => someApi.getProgress(jobId),
 *     actionFn: (jobId) => someApi.doSomething(id, { progress_job_id: jobId }),
 *   })
 *
 * - pollFn 缺省 / 返回为空时仍可展示标题（只是没有具体步骤文案）
 * - 业务抛错时会自动展示「<title>失败」+ 错误信息 1.2s 后再关闭
 */
export function useSyncOverlay() {
  const state = reactive({
    visible: false,
    title: '',
    failed: false,
    label: '',
  })
  // 弹窗可以在抓取途中关掉、换一件再打开，几次 run 会重叠：计时器各管各的，状态只认最新那次
  const timers = new Set()
  let runSeq = 0

  function generateJobId() {
    return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `job_${Date.now()}_${Math.random().toString(36).slice(2, 11)}`
  }

  async function run({ title, failedTitle, consoleTag, pollFn, actionFn, errorHoldMs = 1200 }) {
    if (typeof actionFn !== 'function') {
      throw new Error('useSyncOverlay.run: actionFn is required')
    }
    const jobId = generateJobId()
    const seq = ++runSeq
    let timer = null
    let lastStep = ''
    const poll = async () => {
      if (typeof pollFn !== 'function') return
      try {
        const pr = await pollFn(jobId)
        const zh = pr?.data?.label_zh
        if (zh && seq === runSeq) {
          state.label = zh
          if (consoleTag && zh !== lastStep) {
            lastStep = zh
            try { console.log(consoleTag, zh) } catch {}
          }
        }
      } catch { /* 轮询失败忽略 */ }
    }

    state.title = title || '正在处理'
    state.failed = false
    state.label = '正在连接服务器…'
    state.visible = true
    if (typeof pollFn === 'function') {
      await poll()
      timer = setInterval(poll, 1000)
      timers.add(timer)
    }

    let hadError = false
    try {
      return await actionFn(jobId)
    } catch (e) {
      hadError = true
      if (seq === runSeq) {
        state.failed = true
        state.title = failedTitle || `${title || '操作'}失败`
        state.label = e?.response?.data?.detail || e?.message || '操作失败'
      }
      throw e
    } finally {
      if (timer != null) {
        clearInterval(timer)
        timers.delete(timer)
      }
      if (hadError && errorHoldMs > 0) {
        await new Promise((r) => setTimeout(r, errorHoldMs))
      }
      if (seq === runSeq) {
        state.visible = false
        state.title = ''
        state.failed = false
        state.label = ''
      }
    }
  }

  function dispose() {
    timers.forEach((id) => clearInterval(id))
    timers.clear()
  }

  return { state, run, dispose }
}
