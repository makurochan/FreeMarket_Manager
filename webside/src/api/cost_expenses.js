import http from './http'

// 成本支出（System 二级页面）→ /mercariV2/src/use_web/system/cost-expenses/*
export const costExpenseApi = {
  list: (params) => http.get('/use_web/system/cost-expenses', { params }),
  create: (data) => http.post('/use_web/system/cost-expenses', data),
  // 待办发货向导：把该单由向导记的包材设成 items（重复提交不会重复记）
  setShipPackaging: (data) => http.post('/use_web/system/cost-expenses/ship-packaging', data),
  update: (id, data) => http.put(`/use_web/system/cost-expenses/${id}`, data),
  remove: (id) => http.delete(`/use_web/system/cost-expenses/${id}`)
}
