import { computed, defineComponent, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { authApi, gameAnalysisApi } from '@/api/index.js'
import { useIsMobile } from '@/composables/useIsMobile.js'
import { useMercariAccountStore } from '@/stores/mercariAccount.js'
import {
  localYmdToDayEndTs,
  localYmdToDayStartTs,
  rollingLocalDayRangeTs,
} from '@/utils/orderStatsTime.js'
import EChart from '../Dashboard/EChart.vue'
import { SERIES, formatInt } from '../Dashboard/chartTheme.js'
import { buildRankOption, buildTrendOption } from './charts.js'

/** 区间预设；0 = 全部（起点由后端取全库最早的购入时间） */
const RANGE_PRESETS = [30, 90, 180, 365, 0]
/** 排行 / 走势 / 增减共用的指标：key = 后端指标字段 */
const METRICS = ['amount', 'orders', 'qty', 'net_income']
const TREND_TOP = 5

export default defineComponent({
  components: { EChart },
  setup() {
    const { t } = useI18n()
    const tr = (k, p) => t(`gameAnalysis.${k}`, p)
    const isMobile = useIsMobile()
    const accountStore = useMercariAccountStore()

    const days = ref(90)
    const customRange = ref(null)
    const filters = ref({ platform: '', seller_id: '', owner_user_id: '' })
    const metric = ref('amount')
    /** 焦点游戏的分类 id；null = 全部，0 = 未分类 */
    const focusId = ref(null)

    const loading = ref(false)
    const loaded = ref(false)
    const data = ref(null)
    const owners = ref([])
    let seq = 0

    // ── 取数 ────────────────────────────────────────────────────────────────
    function rangeParams() {
      if (customRange.value?.length === 2) {
        return {
          start_ts: localYmdToDayStartTs(customRange.value[0]),
          end_ts: localYmdToDayEndTs(customRange.value[1]),
        }
      }
      if (days.value === 0) return { end_ts: rollingLocalDayRangeTs(1).end_ts, all_time: true }
      return rollingLocalDayRangeTs(days.value)
    }

    async function load() {
      const my = ++seq
      loading.value = true
      try {
        const f = filters.value
        const res = await gameAnalysisApi.summary({
          ...rangeParams(),
          tz_offset_min: -new Date().getTimezoneOffset(),
          ...(f.platform ? { platform: f.platform } : {}),
          ...(f.seller_id ? { seller_id: f.seller_id } : {}),
          ...(f.owner_user_id ? { owner_user_id: f.owner_user_id } : {}),
          ...(focusId.value != null ? { category_id: focusId.value } : {}),
        })
        if (my !== seq) return // 连点筛选时丢弃过时的响应
        data.value = res
        loaded.value = true
      } finally {
        if (my === seq) loading.value = false
      }
    }

    function selectRange(d) {
      customRange.value = null
      days.value = d
      load()
    }

    function onCustomRange(v) {
      if (v?.length === 2) days.value = null
      else if (days.value == null) days.value = 90
      load()
    }

    /** 点表格行 = 只看该游戏；再点一次取消 */
    function toggleFocus(row) {
      focusId.value = focusId.value === row.category_id ? null : row.category_id
      load()
    }

    function clearFocus() {
      focusId.value = null
      load()
    }

    // ── 选项 ────────────────────────────────────────────────────────────────
    const accountOptions = computed(() => {
      const m = new Map()
      for (const a of accountStore.accounts || []) {
        const plat = String(a?.platform || 'mercari')
        if (filters.value.platform && plat !== filters.value.platform) continue
        const sid = String(a?.seller_id ?? '').trim()
        if (sid) m.set(sid, { value: sid, label: a.account_name || sid })
      }
      return [...m.values()]
    })

    function onPlatformChange() {
      if (filters.value.seller_id && !accountOptions.value.some((o) => o.value === filters.value.seller_id)) {
        filters.value.seller_id = ''
      }
      load()
    }

    // ── 展示辅助 ────────────────────────────────────────────────────────────
    const money = (v) => `¥${formatInt(v)}`
    const pct = (v) => `${(Number(v || 0) * 100).toFixed(1)}%`
    const metricFormat = computed(() => (['amount', 'net_income'].includes(metric.value) ? money : formatInt))

    function delta(cur, prev) {
      const c = Number(cur || 0)
      const p = Number(prev || 0)
      if (!p) return { text: c ? tr('noPrev') : '—', dir: 'flat' }
      const v = ((c - p) / Math.abs(p)) * 100
      const dir = v > 0.05 ? 'up' : v < -0.05 ? 'down' : 'flat'
      return { text: `${v > 0 ? '+' : ''}${v.toFixed(1)}%`, dir }
    }

    // ── 各游戏 ──────────────────────────────────────────────────────────────
    const games = computed(() => {
      const total = Number(data.value?.totals?.[metric.value] || 0)
      return (data.value?.games || [])
        .map((g) => ({
          ...g,
          label: g.name || tr('uncategorized'),
          share: total ? g[metric.value] / total : 0,
          delta: delta(g[metric.value], g.previous[metric.value]),
        }))
        .sort((a, b) => b[metric.value] - a[metric.value])
    })
    const soldGames = computed(() => games.value.filter((g) => g.orders > 0))
    const focusGame = computed(() =>
      focusId.value == null ? null : games.value.find((g) => g.category_id === focusId.value) || null,
    )
    const rowClass = ({ row }) => (row.category_id === focusId.value ? 'ga-row is-focus' : 'ga-row')

    const kpiCards = computed(() => {
      const d = data.value
      if (!d) return []
      const cur = focusId.value == null ? d.totals : focusGame.value || {}
      const prev = d.previous_totals && (focusId.value == null ? d.previous_totals : focusGame.value?.previous || {})
      const card = (key, label, format, primary = false) => ({
        key, label: tr(label), value: format(cur[key]), delta: prev ? delta(cur[key], prev[key]) : null, primary,
      })
      const stock = focusId.value == null
        ? games.value.reduce((s, g) => s + g.stock, 0)
        : focusGame.value?.stock
      return [
        card('amount', 'metric.amount', money, true),
        card('net_income', 'metric.net_income', money),
        card('orders', 'metric.orders', formatInt),
        card('qty', 'metric.qty', formatInt),
        card('avg_price', 'metric.avg_price', money),
        { key: 'stock', label: tr('stock'), value: formatInt(stock), delta: null },
      ]
    })

    // ── 图表 ────────────────────────────────────────────────────────────────
    const rankOption = computed(() =>
      buildRankOption(
        soldGames.value.map((g) => ({
          label: g.label,
          value: g[metric.value],
          dim: focusId.value != null && g.category_id !== focusId.value,
        })),
        metricFormat.value,
      ),
    )
    const trendOption = computed(() => {
      const picked = focusId.value == null
        ? soldGames.value.slice(0, TREND_TOP)
        : soldGames.value.filter((g) => g.category_id === focusId.value)
      return buildTrendOption(
        data.value?.months || [],
        picked.map((g) => ({ name: g.label, values: g.months.map((m) => m[metric.value]) })),
        metricFormat.value,
      )
    })
    const types = computed(() => data.value?.types || [])
    const typesOption = computed(() =>
      buildRankOption(
        types.value.map((x) => ({ label: x.name || tr('untyped'), value: x.qty })),
        formatInt,
        SERIES[3],
      ),
    )
    const items = computed(() => data.value?.items || [])
    const barHeight = (n) => `${Math.max(120, n * 28)}px`

    function thumb(src) {
      const s = String(src || '').trim()
      if (!s.startsWith('/imges/')) return s
      return `/mercariV2/src/use_web/inventory/image-thumb?path=${encodeURIComponent(s)}&size=120`
    }

    onMounted(async () => {
      load()
      accountStore.ensureLoaded().catch(() => {})
      try {
        const users = await authApi.listUserOptions()
        owners.value = Array.isArray(users) ? users : []
      } catch {
        owners.value = []
      }
    })

    return {
      tr, isMobile, RANGE_PRESETS, METRICS, SERIES,
      days, customRange, filters, metric, focusId, focusGame,
      loading, loaded, data, owners, accountOptions,
      load, selectRange, onCustomRange, onPlatformChange, toggleFocus, clearFocus,
      money, pct, formatInt, metricFormat, rowClass, barHeight, thumb,
      games, soldGames, kpiCards, types, items,
      rankOption, trendOption, typesOption,
    }
  },
})
