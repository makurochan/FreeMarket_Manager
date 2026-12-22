import http from './http'

/** 游戏类型分析页：一次请求返回整页数据 */
export const gameAnalysisApi = {
  summary: (params) => http.get('/use_web/game-analysis/summary', { params }),
}
