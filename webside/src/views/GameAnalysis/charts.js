/** 游戏类型分析页的 ECharts option，配色 / 坐标轴沿用系统概览的 chartTheme。 */
import {
  INK,
  NEUTRAL,
  SERIES,
  SURFACE,
  categoryAxis,
  formatInt,
  tooltipStyle,
  valueAxis,
} from '../Dashboard/chartTheme.js'

/** 横向排行柱（最大的在最上面）；rows = [{ label, value, dim }]，dim 的画成中性灰 */
export function buildRankOption(rows, format, color = SERIES[0]) {
  const list = [...rows].reverse()
  return {
    grid: { top: 4, left: 8, right: 64, bottom: 4, containLabel: true },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      ...tooltipStyle,
      valueFormatter: format,
    },
    // 柱端已标数值，不再画刻度文字（手机宽度下会互相重叠）
    xAxis: valueAxis({ extra: { axisLabel: { show: false } } }),
    yAxis: {
      ...categoryAxis(list.map((r) => r.label)),
      axisLabel: { color: INK.secondary, fontSize: 11, width: 120, overflow: 'truncate' },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 16,
        itemStyle: { borderRadius: [0, 4, 4, 0] },
        label: {
          show: true,
          position: 'right',
          color: INK.secondary,
          fontSize: 11,
          formatter: (p) => format(p.value),
        },
        data: list.map((r) => ({ value: r.value, itemStyle: { color: r.dim ? NEUTRAL : color } })),
      },
    ],
  }
}

/** 月度走势折线；series = [{ name, values }]，颜色按顺位取 */
export function buildTrendOption(months, series, format = formatInt) {
  return {
    grid: { top: 34, left: 8, right: 12, bottom: 4, containLabel: true },
    legend: {
      top: 0,
      right: 0,
      type: 'scroll',
      itemWidth: 12,
      itemHeight: 8,
      itemGap: 14,
      icon: 'roundRect',
      textStyle: { color: INK.secondary, fontSize: 12 },
      pageTextStyle: { color: INK.secondary },
      data: series.map((s) => s.name),
    },
    tooltip: { trigger: 'axis', ...tooltipStyle, valueFormatter: format },
    xAxis: categoryAxis(months, { boundaryGap: false }),
    yAxis: valueAxis(),
    series: series.map((s, i) => ({
      name: s.name,
      type: 'line',
      showSymbol: true,
      symbolSize: 6,
      lineStyle: { color: SERIES[i], width: 2 },
      itemStyle: { color: SERIES[i], borderColor: SURFACE, borderWidth: 1 },
      data: s.values,
    })),
  }
}
