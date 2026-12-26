import http from './http'

// 拍卖出价历史 → /mercariV2/src/use_web/auction-bids/*
export const auctionBidsApi = {
  /** 本店拍卖过的商品 */
  items: (params) => http.get('/use_web/auction-bids/items', { params }),
  /** 实时查出价历史；q = 商品 ID / 商品链接。出价人多时要逐个读主页，放宽超时 */
  history: (q) => http.get('/use_web/auction-bids/history', { params: { q }, timeout: 90000 }),
}
