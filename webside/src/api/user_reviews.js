import http from './http'

// 好差评查询 → /mercariV2/src/use_web/user-reviews/*
export const userReviewsApi = {
  /** 我的客户（煤炉订单的买家）及其好差评数 */
  customers: (params) => http.get('/use_web/user-reviews/customers', { params }),
  /** q = 用户 ID / 主页链接。以下两个实时读煤炉，放宽超时 */
  profile: (q) => http.get('/use_web/user-reviews/profile', { params: { q }, timeout: 40000 }),
  /** fame = bad / good；cursor 传上一页的 next_cursor */
  reviews: (userId, params) => http.get(`/use_web/user-reviews/${userId}/reviews`, { params, timeout: 40000 }),
}
