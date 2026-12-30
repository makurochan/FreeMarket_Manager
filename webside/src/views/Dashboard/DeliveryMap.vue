<template>
  <div class="dmap" :class="{ 'is-mobile': isMobile }">
    <div class="dmap-main">
      <div class="dmap-bar">
        <span class="dmap-crumb" :class="{ link: !!pref }" @click="pref && backToCountry()">
          {{ t('dashboard.geo.country') }}
        </span>
        <template v-if="pref">
          <span class="dmap-sep">/</span>
          <span class="dmap-crumb">{{ pref.name }}</span>
        </template>
        <span class="dmap-spacer"></span>
        <el-checkbox v-model="officesOn" size="small">{{ t('dashboard.geo.offices') }}</el-checkbox>
        <el-button size="small" text @click="resetZoom">{{ t('dashboard.geo.resetZoom') }}</el-button>
      </div>
      <div ref="host" v-loading="mapLoading" class="dmap-host" :style="{ height: mapHeight }"></div>
      <div class="dmap-source">{{ t('dashboard.geo.source') }}</div>
    </div>

    <div class="dmap-side">
      <div class="dmap-rank-title">{{ sideTitle }}</div>
      <div v-if="!sideRows.length" class="dmap-empty">{{ t('dashboard.noData') }}</div>
      <div class="dmap-rank-list" :style="{ maxHeight: mapHeight }">
        <div
          v-for="(r, i) in sideRows"
          :key="r.key"
          class="dmap-rank-row"
          :class="{ link: !!r.region, active: !!r.region && r.region === selected, low: r.low }"
          :style="{ '--bar': `${r.bar}%` }"
          @click="r.region && pick(r.region)"
          @mouseenter="hover(r.region, true)"
          @mouseleave="hover(r.region, false)"
        >
          <span class="dmap-rank-no">{{ r.low ? '' : i + 1 }}</span>
          <span class="dmap-rank-name">{{ r.name }}</span>
          <span class="dmap-rank-pref">{{ r.sub }}</span>
          <span class="dmap-rank-count">{{ r.low ? '—' : formatValue(r.count) }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
/**
 * 购入热点地图：都道府县 / 市区町村着色 + 派送局气泡（气泡大小 = 订单数），可滚轮缩放 / 拖动。
 *
 * - 全国视图：放大到 DETAIL_ZOOM 以上自动换成全国市区町村边界（muni-all），缩小回去换回县界；
 *   两张图用同一个 boundingCoords，切换时 center / zoom 原样带过去，位置不跳。
 * - 点击某县下钻到该县市区町村图（muni-<县代码>）；侧栏排行与地图联动（悬停高亮、点击同地图）。
 * - 着色按**分位分级**，不用线性色标：东京一家的单量是中位县的十几倍，线性时其余各县会挤成同一种深色。
 * - 行上带 `low: true` = 样本不足（只有两三单的平均值），涂灰、不参与分级也不进排名。
 * 边界数据存在库表 geo_boundaries，经 /dashboard/geo-boundary/{key} 读取，用到时才加载。
 * 全国图里沖縄本岛被平移到日本海做插图（+3.5°, +10.2°），沖縄的局气泡在全国图里也同样平移。
 * 市区町村按行政代码（N03_007）对应后端 municipality_code。
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as echarts from 'echarts/core'
import { MapChart, ScatterChart } from 'echarts/charts'
import { GeoComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import { LabelLayout } from 'echarts/features'
import { CanvasRenderer } from 'echarts/renderers'
import { dashboardApi } from '@/api/index.js'
import { useIsMobile } from '@/composables/useIsMobile.js'
import { INK, SERIES, formatInt, tooltipStyle } from './chartTheme.js'

echarts.use([MapChart, ScatterChart, GeoComponent, TooltipComponent, VisualMapComponent, CanvasRenderer, LabelLayout])

const props = defineProps({
  geo: { type: Object, default: null },
  /** 区域数值的显示格式（地区分析页切换指标时传入；默认整数千分位） */
  formatValue: { type: Function, default: formatInt },
  /** 以 1 为中点的指数（人口指数）：用两端异色的固定分级，而不是分位 */
  diverging: { type: Boolean, default: false },
  /** 全国视图放大时是否换成市区町村边界；指标没有市区町村值时传 false */
  detailable: { type: Boolean, default: true },
  /** 派送局气泡初始是否显示 */
  offices: { type: Boolean, default: true },
  /** 当前选中的市区町村代码（描边） */
  selected: { type: String, default: '' },
  /** 地区悬停提示里的明细行：(地区行) => [[标签, 值], …] */
  detailRows: { type: Function, default: null },
})

/** 下钻 / 返回 / 点选市区町村时通知外层当前焦点：{} = 全国；{ prefecture } ；{ prefecture, municipality_code, municipality } */
const emit = defineEmits(['focus'])

const { t } = useI18n()
const isMobile = useIsMobile()
const mapHeight = computed(() => (isMobile.value ? '380px' : '600px'))

const host = ref(null)
const chart = shallowRef(null)
const mapLoading = ref(false)
/** 当前下钻的县：null = 全国；否则 { code, name } */
const pref = ref(null)
/** 全国视图是否已放大到市区町村边界 */
const detail = ref(false)
/** 已注册的地图：key → { names: 区域键→显示名, codes: 显示名→县代码 } */
const registered = new Map()
let observer = null
let renderSeq = 0

const COUNTRY_MAP = 'jp'
const COUNTRY_DETAIL_MAP = 'muni-all'
const DETAIL_ZOOM = 2.5
/** 全国两张图共用的经纬度范围（含奄美与日本海里的沖縄插图），保证切换时投影一致 */
const COUNTRY_BOUNDS = [[128.5, 46.0], [146.2, 26.5]]
/** 离岛极远的县下钻时只对准本土 / 本岛（否则东京会被小笠原群岛挤成一个点），离岛拖动可见 */
const PREF_BOUNDS = {
  13: [[138.9, 35.92], [139.95, 35.48]],
  46: [[129.9, 32.35], [131.3, 30.95]],
  47: [[127.5, 26.95], [128.4, 26.0]],
}
const OKINAWA_SHIFT = [3.5, 10.2]
const EMPTY_AREA = '#1a2438'
const LOW_AREA = '#3a4356'
const BUBBLE = SERIES[3]
const MAX_CLASSES = 6
/** 分位分级的顺序色：深 → 浅 = 小 → 大（最深一档仍明显亮于无数据的 EMPTY_AREA） */
const SEQ = ['#1f4272', '#285a9c', '#3074c6', '#4a96ea', '#84bbf5', '#cfe4ff']
/** 指数分级：橙 = 低于人口应有的量，灰 = 相称，蓝 = 高于 */
const DIV = [
  { lt: 0.5, color: '#d9713f', label: '< 0.5' },
  { gte: 0.5, lt: 0.8, color: '#8f553d', label: '0.5 – 0.8' },
  { gte: 0.8, lt: 1.2, color: '#8390a8', label: '0.8 – 1.2' },
  { gte: 1.2, lt: 1.5, color: '#3987e5', label: '1.2 – 1.5' },
  { gte: 1.5, color: '#a9d0ff', label: '≥ 1.5' },
]

const officesOn = ref(props.offices)

/** 要素最大那块多边形的重心，作标注位置（有离岛的县不能取整体中心，会落在海里） */
function labelPoint(geometry) {
  const polys = geometry?.type === 'Polygon' ? [geometry.coordinates] : geometry?.coordinates || []
  let best = null
  for (const [ring] of polys) {
    let a = 0
    let x = 0
    let y = 0
    for (let i = 0; i < ring.length - 1; i++) {
      const k = ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
      a += k
      x += (ring[i][0] + ring[i + 1][0]) * k
      y += (ring[i][1] + ring[i + 1][1]) * k
    }
    if (a && (!best || Math.abs(a) > best.area)) best = { area: Math.abs(a), pt: [x / (3 * a), y / (3 * a)] }
  }
  return best?.pt || null
}

/** 注册一张地图并记下显示名。区域键：县级图 = 县名；市区町村图 = 行政代码（同名町村会跨县重复）。 */
async function ensureMap(key) {
  if (registered.has(key)) return registered.get(key)
  const json = await dashboardApi.geoBoundary(key)
  const byCode = key.startsWith('muni-') && key !== COUNTRY_DETAIL_MAP
  const names = {}
  const codes = {}
  const points = {}
  for (const f of json.features || []) {
    const p = f.properties || {}
    if (byCode) f.properties = { ...p, name: p.code }
    names[f.properties.name] = p.label || p.name
    codes[p.name] = p.code
    points[f.properties.name] = labelPoint(f.geometry)
  }
  echarts.registerMap(key, json)
  const reg = { names, codes, points }
  registered.set(key, reg)
  return reg
}

const prefRows = computed(() => props.geo?.prefectures || [])
const muniRows = computed(() => props.geo?.municipalities || [])
const officePoints = computed(() => props.geo?.office_points || [])

const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])

const tipRow = (label, value) =>
  `<div style="display:flex;justify-content:space-between;gap:16px"><span>${esc(label)}</span>` +
  `<span style="font-variant-numeric:tabular-nums">${esc(value)}</span></div>`

function regionTooltip(name, row, labels) {
  const title = esc(labels[name] || name)
  if (!row) return title
  const head = `<div style="font-weight:600;margin-bottom:4px">${title}`
  const offices = (row.offices || []).map((o) => tipRow(o.office || '—', formatInt(o.count))).join('')
  if (!props.detailRows) return `${head} · ${esc(props.formatValue(row.count))}</div>${offices}`
  return (
    `${head}</div>${props.detailRows(row).map(([k, v]) => tipRow(k, v)).join('')}` +
    (offices && `<div style="margin-top:6px;padding-top:6px;border-top:1px solid ${INK.axis};color:${INK.secondary}">${offices}</div>`)
  )
}

function officeTooltip(p) {
  const o = p.data?.office || {}
  return (
    `<div style="font-weight:600;margin-bottom:4px">${esc(o.name || o.office_code)} · ${formatInt(o.count)}</div>` +
    `<div>${esc(o.prefecture)} ${esc(o.municipality)}</div>` +
    `<div style="color:${INK.muted}">${esc(o.address)}</div>`
  )
}

function bubbleData(shiftOkinawa) {
  const pts = officePoints.value
  const max = Math.max(1, ...pts.map((o) => o.count))
  return pts.map((o) => {
    let lng = o.lng
    let lat = o.lat
    if (shiftOkinawa && o.prefecture === '沖縄県') {
      lng += OKINAWA_SHIFT[0]
      lat += OKINAWA_SHIFT[1]
    }
    // 面积按订单数线性 → 直径按平方根
    const size = 5 + 19 * Math.sqrt(o.count / max)
    return { name: o.office_code, value: [lng, lat, o.count], symbolSize: size, office: o }
  })
}

/** 按「不同取值」的分位切成几档：重复值多的单量（大量 1 单的町村）也不会挤掉高位的档 */
function quantilePieces(values) {
  const vals = [...new Set(values)].sort((a, b) => a - b)
  const n = Math.min(MAX_CLASSES, vals.length)
  const pieces = []
  for (let i = 0; i < n; i++) {
    const lo = vals[Math.floor((i * vals.length) / n)]
    const hi = vals[Math.floor(((i + 1) * vals.length) / n) - 1]
    const a = props.formatValue(lo)
    const b = props.formatValue(hi)
    pieces.push({
      gte: lo,
      lte: hi,
      color: SEQ[n === 1 ? 3 : Math.round((i * (SEQ.length - 1)) / (n - 1))],
      label: a === b ? a : `${a} – ${b}`,
    })
  }
  return pieces
}

/** 地区名标注：透明散点 + hideOverlap，放大后自然显出更多；数值大的优先（按宿主图元大小排优先级） */
function labelData(rows, reg) {
  return rows
    .filter((r) => r.count != null && reg.points[r.key])
    .sort((a, b) => b.count - a.count)
    .map((r, i, all) => ({
      name: r.key,
      value: reg.points[r.key],
      symbolSize: 1 + (9 * (all.length - i)) / all.length,
      text: `${String(reg.names[r.key] || r.key).replace(/^(..+)[都府県]$/, '$1')}\n${props.formatValue(r.count)}`,
    }))
}

function buildOption({ mapKey, rows, reg, country, view }) {
  const byKey = new Map(rows.map((r) => [r.key, r]))
  const bounds = country ? COUNTRY_BOUNDS : PREF_BOUNDS[pref.value.code]
  const scored = rows.filter((r) => r.count != null)
  const regions = rows.filter((r) => r.low).map((r) => ({ name: r.key, itemStyle: { areaColor: LOW_AREA } }))
  if (props.selected && !country) {
    regions.push({ name: props.selected, itemStyle: { borderColor: '#fff', borderWidth: 2 } })
  }
  return {
    tooltip: {
      ...tooltipStyle,
      trigger: 'item',
      formatter: (p) => (p.seriesType === 'scatter' ? officeTooltip(p) : regionTooltip(p.name, byKey.get(p.name), reg.names)),
    },
    visualMap: {
      type: 'piecewise',
      show: scored.length > 0,
      seriesIndex: 0,
      pieces: props.diverging ? DIV : quantilePieces(scored.map((r) => r.count)),
      outOfRange: { color: EMPTY_AREA },
      left: 0,
      top: 0,
      zlevel: 3, // 压在标注之上
      itemWidth: 12,
      itemHeight: 12,
      itemGap: 5,
      padding: 6,
      backgroundColor: 'rgba(19, 28, 47, 0.85)',
      textStyle: { color: INK.secondary, fontSize: 11 },
    },
    geo: {
      map: mapKey,
      roam: true,
      // 撑满容器并保持比例（默认四周各留一大截）
      top: 8,
      bottom: 8,
      left: 8,
      right: 8,
      preserveAspect: 'contain',
      scaleLimit: { min: 0.8, max: 80 },
      selectedMode: false,
      ...(bounds ? { boundingCoords: bounds } : {}),
      ...(view?.center ? { center: view.center } : {}),
      ...(view?.zoom ? { zoom: view.zoom } : {}),
      itemStyle: { areaColor: EMPTY_AREA, borderColor: '#0f1830', borderWidth: country && mapKey === COUNTRY_DETAIL_MAP ? 0.3 : 0.6 },
      emphasis: {
        label: { show: false },
        itemStyle: { areaColor: 'inherit', borderColor: '#fff', borderWidth: 1.5 },
      },
      regions,
      tooltip: { show: false },
    },
    series: [
      { type: 'map', geoIndex: 0, data: scored.map((r) => ({ name: r.key, value: r.count })) },
      {
        type: 'scatter',
        coordinateSystem: 'geo',
        data: officesOn.value ? bubbleData(country) : [],
        itemStyle: { color: BUBBLE, opacity: 0.85, borderColor: '#0f1830', borderWidth: 1 },
        emphasis: { scale: 1.3, itemStyle: { borderColor: '#e6edf7' } },
        zlevel: 1,
      },
      {
        type: 'scatter',
        coordinateSystem: 'geo',
        silent: true,
        data: officesOn.value ? [] : labelData(rows, reg),
        itemStyle: { opacity: 0 },
        label: {
          show: true,
          position: 'inside',
          formatter: (p) => p.data.text,
          align: 'center',
          color: '#fff',
          opacity: 1, // 不写会继承宿主散点的 0
          fontSize: isMobile.value ? 9 : 10,
          lineHeight: isMobile.value ? 11 : 12,
          textBorderColor: '#0f1830',
          textBorderWidth: 2.5,
        },
        labelLayout: { hideOverlap: true },
        zlevel: 2,
      },
    ],
  }
}

/** 当前 geo 的 center / zoom（用户拖动 / 缩放过才有） */
function currentView() {
  const g = chart.value?.getOption()?.geo?.[0]
  return g ? { center: g.center, zoom: g.zoom } : null
}

/** 上一次画的是哪个范围（县代码 / 空串 = 全国）：只有范围没变才沿用用户的拖动缩放 */
let drawnScope = null
let roamTimer = 0

async function render({ reset = false } = {}) {
  if (!chart.value) return
  const seq = ++renderSeq
  mapLoading.value = true
  try {
    const country = !pref.value
    const muni = !country || detail.value
    const mapKey = country ? (muni ? COUNTRY_DETAIL_MAP : COUNTRY_MAP) : `muni-${pref.value.code}`
    const reg = await ensureMap(mapKey)
    if (seq !== renderSeq || !chart.value) return // 加载期间又切换过，丢弃过时的这次
    const src = !muni ? prefRows.value : country ? muniRows.value : muniRows.value.filter((m) => m.prefecture === pref.value.name)
    const rows = src.map((x) => ({ ...x, key: muni ? x.code : x.prefecture }))
    const scope = pref.value?.code || ''
    const view = !reset && drawnScope === scope ? currentView() : null
    chart.value.setOption(buildOption({ mapKey, rows, reg, country, view }), true)
    drawnScope = scope
  } catch (e) {
    console.error('[DeliveryMap] 地图数据加载失败', e)
  } finally {
    if (seq === renderSeq) mapLoading.value = false
  }
}

/** 全国视图按缩放级别在县界 / 市区町村边界之间切换 */
function onRoam() {
  // 标注的避让只在整图重画时计算：停下来后重画一次，放大腾出的位置才会补上标注
  clearTimeout(roamTimer)
  if (!officesOn.value) roamTimer = setTimeout(() => render(), 200)
  if (pref.value) return
  const zoomedIn = props.detailable && (currentView()?.zoom || 1) >= DETAIL_ZOOM
  if (zoomedIn !== detail.value) {
    detail.value = zoomedIn
    render()
  }
}

/** 点选一个地区（地图或侧栏）：全国视图 = 下钻到该县；县视图 = 选中 / 再点取消该市区町村 */
async function pick(key) {
  if (pref.value) {
    const name = registered.get(`muni-${pref.value.code}`)?.names?.[key]
    if (!name) return
    emit('focus', key === props.selected
      ? { prefecture: pref.value.name }
      : { prefecture: pref.value.name, municipality_code: key, municipality: name })
    return
  }
  // 县界图点的是县；市区町村图点的是行政代码，前两位就是县代码
  const codes = registered.get(COUNTRY_MAP)?.codes || {}
  const code = codes[key] || (/^\d{5}$/.test(key || '') ? key.slice(0, 2) : '')
  if (!code) return
  const name = Object.entries(codes).find(([, c]) => c === code)?.[0]
  pref.value = { code, name: name || code }
  emit('focus', { prefecture: pref.value.name })
  await render()
}

function onClick(params) {
  if (params.seriesType !== 'scatter') pick(params.name)
}

/** 侧栏悬停 → 地图上高亮对应地区（全国放大到市区町村边界时没有对应的县图形，跳过） */
function hover(region, on) {
  if (!region || !chart.value || (!pref.value && detail.value)) return
  chart.value.dispatchAction({ type: on ? 'highlight' : 'downplay', geoIndex: 0, name: region })
}

function backToCountry() {
  emit('focus', {})
  pref.value = null
  detail.value = false
  render()
}

function resetZoom() {
  if (!pref.value) detail.value = false
  render({ reset: true })
}

const sideTitle = computed(() => {
  if (pref.value) return t('dashboard.geo.topMunicipalities', { pref: pref.value.name })
  return props.geo?.top_offices ? t('dashboard.geo.topOffices') : t('dashboard.geo.topPrefectures')
})

/** 侧栏：给了 top_offices 时全国视图排派送局，否则排都道府县；县视图排市区町村。样本不足的沉底 */
const sideRows = computed(() => {
  let rows
  if (!pref.value && props.geo?.top_offices) {
    rows = props.geo.top_offices.map((o) => ({
      key: `${o.office}@${o.prefecture}`, name: o.office || '—', sub: o.prefecture, count: o.count,
    }))
  } else {
    const src = pref.value ? muniRows.value.filter((m) => m.prefecture === pref.value.name) : prefRows.value
    rows = src.map((x) => {
      const region = pref.value ? x.code : x.prefecture
      return {
        key: region,
        region,
        name: pref.value ? x.name : x.prefecture,
        sub: x.sub ?? (pref.value ? x.offices?.[0]?.office || '' : ''),
        count: x.count,
        low: x.low,
      }
    })
    rows.sort((a, b) => (b.count ?? -Infinity) - (a.count ?? -Infinity))
  }
  const max = Math.max(...rows.map((r) => r.count || 0), 0) || 1
  return rows.map((r) => ({ ...r, bar: Math.round(((r.count || 0) / max) * 100) }))
})

onMounted(() => {
  chart.value = echarts.init(host.value, null, { renderer: 'canvas' })
  chart.value.on('click', onClick)
  chart.value.on('georoam', onRoam)
  observer = new ResizeObserver(() => chart.value && chart.value.resize())
  observer.observe(host.value)
  render()
})

watch(() => props.detailable, (v) => {
  if (!v && !pref.value) detail.value = false
})
watch([() => props.geo, () => props.selected, officesOn], () => render())

onBeforeUnmount(() => {
  clearTimeout(roamTimer)
  if (observer) observer.disconnect()
  if (chart.value) chart.value.dispose()
  chart.value = null
})
</script>

<style scoped>
.dmap {
  display: grid;
  grid-template-columns: minmax(0, 7fr) minmax(0, 3fr);
  gap: 20px;
  align-items: start;
}
.dmap.is-mobile {
  grid-template-columns: minmax(0, 1fr);
}
.dmap-main {
  min-width: 0;
}
.dmap-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #e6edf7;
  min-height: 28px;
}
.dmap-crumb.link {
  color: #3987e5;
  cursor: pointer;
}
.dmap-sep {
  color: #7f8da6;
}
.dmap-spacer {
  flex: 1;
}
.dmap-host {
  width: 100%;
}
.dmap-source {
  font-size: 11px;
  color: #7f8da6;
  text-align: right;
}
.dmap-side {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.dmap-rank-title {
  font-size: 13px;
  color: #9ba8bf;
  margin-bottom: 2px;
}
.dmap-empty {
  font-size: 12px;
  color: #7f8da6;
}
.dmap-rank-list {
  overflow-y: auto;
}
.dmap-rank-row {
  padding: 5px 6px;
  border-radius: 4px;
  background: linear-gradient(to right, rgba(57, 135, 229, 0.2) var(--bar), transparent var(--bar));
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr) auto auto;
  gap: 8px;
  align-items: center;
  font-size: 13px;
  color: #e6edf7;
}
.dmap-rank-row + .dmap-rank-row {
  margin-top: 2px;
}
.dmap-rank-row.link {
  cursor: pointer;
}
.dmap-rank-row.active {
  box-shadow: inset 0 0 0 1px #3987e5;
}
.dmap-rank-row.low {
  color: #7f8da6;
}
@media (hover: hover) {
  .dmap-rank-row.link:hover {
    background-color: #1c2942;
  }
}
.dmap-rank-no {
  color: #7f8da6;
  font-variant-numeric: tabular-nums;
}
.dmap-rank-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dmap-rank-pref {
  color: #9ba8bf;
  font-size: 12px;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dmap-rank-count {
  font-variant-numeric: tabular-nums;
  text-align: right;
  min-width: 28px;
}
</style>
