/**
 * 只认最近一次发起的请求：慢的旧响应回来时直接丢掉，不盖住新结果。
 *
 *   const latestList = useLatest()
 *   const isLatest = latestList()          // 发请求前
 *   const res = await api.list(params)
 *   if (!isLatest()) return                // 期间又发起了新的一次
 */
export function useLatest() {
  let seq = 0
  return () => {
    const mine = ++seq
    return () => mine === seq
  }
}
