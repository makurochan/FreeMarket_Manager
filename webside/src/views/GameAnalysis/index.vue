<template>
  <div class="dashboard game-analysis">
    <!-- 筛选：整页共用 -->
    <div class="dash-toolbar">
      <div class="dash-actions">
        <el-radio-group :model-value="days" size="small" @change="selectRange">
          <el-radio-button v-for="d in RANGE_PRESETS" :key="d" :label="d">
            {{ d === 0 ? tr('allTime') : tr('lastNDays', { n: d }) }}
          </el-radio-button>
        </el-radio-group>
        <el-date-picker
          v-model="customRange"
          type="daterange"
          size="small"
          value-format="YYYY-MM-DD"
          class="ga-date"
          @change="onCustomRange"
        />
        <el-select v-model="filters.platform" size="small" class="ga-select" :empty-values="[null, undefined]" @change="onPlatformChange">
          <el-option :label="tr('allPlatforms')" value="" />
          <el-option :label="tr('mercari')" value="mercari" />
          <el-option :label="tr('yahoo')" value="yahoo" />
        </el-select>
        <el-select v-model="filters.seller_id" size="small" filterable class="ga-select" :empty-values="[null, undefined]" @change="load">
          <el-option :label="tr('allAccounts')" value="" />
          <el-option v-for="a in accountOptions" :key="a.value" :label="a.label" :value="a.value" />
        </el-select>
        <el-select v-model="filters.owner_user_id" size="small" filterable class="ga-select" :empty-values="[null, undefined]" @change="load">
          <el-option :label="tr('allOwners')" value="" />
          <el-option v-for="u in owners" :key="u.id" :label="u.display_name || u.username" :value="u.id" />
        </el-select>
        <el-button size="small" :loading="loading" @click="load">
          <el-icon><Refresh /></el-icon>
        </el-button>
        <el-tag v-if="focusId != null" closable @close="clearFocus">
          {{ focusGame?.label || tr('uncategorized') }}
        </el-tag>
      </div>
      <el-radio-group v-model="metric" size="small">
        <el-radio-button v-for="m in METRICS" :key="m" :label="m">{{ tr(`metric.${m}`) }}</el-radio-button>
      </el-radio-group>
    </div>

    <div class="dash-body" :class="{ 'is-refreshing': loading && loaded }" v-loading="loading && !loaded">
      <div class="kpi-row ga-kpi-row">
        <div v-for="c in kpiCards" :key="c.key" class="kpi-tile ga-kpi" :class="{ 'is-primary': c.primary }">
          <div class="kpi-label">{{ c.label }}</div>
          <div class="kpi-value">{{ c.value }}</div>
          <div v-if="c.delta" class="kpi-meta">
            <span class="kpi-delta" :class="{ up: 'good', down: 'bad', flat: 'flat' }[c.delta.dir]">
              <template v-if="c.delta.dir === 'up'">▲</template>
              <template v-else-if="c.delta.dir === 'down'">▼</template>
              {{ c.delta.text }}
            </span>
            <span class="kpi-vs">{{ tr('vsPrev') }}</span>
          </div>
        </div>
      </div>

      <!-- 各游戏明细：点一行只看该游戏 -->
      <el-card class="dash-card" shadow="never">
        <template #header>
          <div class="card-header">
            <span class="card-title">
              <el-icon :color="SERIES[0]"><Collection /></el-icon>
              {{ tr('games') }}
            </span>
          </div>
        </template>
        <el-table
          :data="games"
          size="small"
          class="num-table ga-table"
          :row-class-name="rowClass"
          @row-click="toggleFocus"
        >
          <el-table-column :label="tr('game')" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="ga-name">{{ row.label }}</span>
              <span v-if="row.company && row.company !== row.name" class="ga-company">{{ row.company }}</span>
            </template>
          </el-table-column>
          <el-table-column :label="tr('metric.amount')" width="110" align="right">
            <template #default="{ row }">{{ money(row.amount) }}</template>
          </el-table-column>
          <el-table-column :label="tr('metric.net_income')" width="110" align="right">
            <template #default="{ row }">{{ money(row.net_income) }}</template>
          </el-table-column>
          <el-table-column :label="tr('metric.orders')" width="80" align="right">
            <template #default="{ row }">{{ formatInt(row.orders) }}</template>
          </el-table-column>
          <el-table-column :label="tr('metric.qty')" width="80" align="right">
            <template #default="{ row }">{{ formatInt(row.qty) }}</template>
          </el-table-column>
          <el-table-column :label="tr('metric.avg_price')" width="100" align="right">
            <template #default="{ row }">{{ row.qty ? money(row.avg_price) : '—' }}</template>
          </el-table-column>
          <el-table-column :label="tr('shareOf', { m: tr(`metric.${metric}`) })" width="120" align="right">
            <template #default="{ row }">{{ pct(row.share) }}</template>
          </el-table-column>
          <el-table-column v-if="data?.previous_totals" :label="tr('vsPrev')" width="120" align="right">
            <template #default="{ row }">
              <span :class="`ga-${row.delta.dir}`">{{ row.delta.text }}</span>
            </template>
          </el-table-column>
          <el-table-column :label="tr('stock')" width="80" align="right">
            <template #default="{ row }">{{ formatInt(row.stock) }}</template>
          </el-table-column>
          <el-table-column :label="tr('stockDays')" width="100" align="right">
            <template #default="{ row }">
              {{ row.stock_days == null ? '—' : tr('days', { n: formatInt(row.stock_days) }) }}
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <div class="dash-grid grid-6-6">
        <el-card class="dash-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span class="card-title">
                <el-icon :color="SERIES[0]"><Histogram /></el-icon>
                {{ tr('rank') }}
              </span>
            </div>
          </template>
          <div v-if="!soldGames.length" class="ga-empty">{{ tr('noData') }}</div>
          <EChart v-else :option="rankOption" :height="barHeight(soldGames.length)" />
        </el-card>

        <el-card class="dash-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span class="card-title">
                <el-icon :color="SERIES[1]"><TrendCharts /></el-icon>
                {{ tr('trend') }}
              </span>
            </div>
          </template>
          <div v-if="!soldGames.length" class="ga-empty">{{ tr('noData') }}</div>
          <EChart v-else :option="trendOption" :height="isMobile ? '220px' : '320px'" />
        </el-card>

        <el-card class="dash-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span class="card-title">
                <el-icon :color="SERIES[3]"><PieChart /></el-icon>
                {{ tr('types') }}
              </span>
            </div>
          </template>
          <div v-if="!types.length" class="ga-empty">{{ tr('noData') }}</div>
          <EChart v-else :option="typesOption" :height="barHeight(types.length)" />
        </el-card>

        <el-card class="dash-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span class="card-title">
                <el-icon :color="SERIES[2]"><Goods /></el-icon>
                {{ tr('items') }}
              </span>
            </div>
          </template>
          <el-table :data="items" size="small" class="num-table" max-height="420">
            <el-table-column :label="tr('item')" min-width="200">
              <template #default="{ row }">
                <div class="ga-item">
                  <el-image v-if="row.image" :src="thumb(row.image)" fit="cover" class="ga-item-img" lazy />
                  <span class="ga-item-name">{{ row.name || `#${row.inventory_id}` }}</span>
                  <el-tag v-if="row.archived" size="small" type="info">{{ tr('archived') }}</el-tag>
                </div>
              </template>
            </el-table-column>
            <el-table-column :label="tr('metric.qty')" width="70" align="right">
              <template #default="{ row }">{{ formatInt(row.qty) }}</template>
            </el-table-column>
            <el-table-column :label="tr('metric.amount')" width="100" align="right">
              <template #default="{ row }">{{ money(row.amount) }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </div>
    </div>
  </div>
</template>

<script src="./script.js"></script>
<style scoped src="../Dashboard/style.css"></style>
<style scoped src="./style.css"></style>
