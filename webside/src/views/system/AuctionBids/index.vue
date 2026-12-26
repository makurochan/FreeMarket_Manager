<template>
  <div>
    <el-card shadow="never" class="search-card">
      <div class="search-row">
        <div class="search-left-group">
          <div class="search-field">
            <span class="search-label">{{ t('auctionBids.itemId') }}</span>
            <el-input v-model="query" clearable class="search-keyword" @keyup.enter="openHistory(query)">
              <template #prefix><el-icon><Search /></el-icon></template>
            </el-input>
          </div>
        </div>
        <div class="search-actions">
          <el-button type="primary" :icon="Search" :disabled="!query.trim()" @click="openHistory(query)">
            {{ t('auctionBids.viewBids') }}
          </el-button>
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="list-card" v-loading="loading">
      <el-table :data="items" :empty-text="t('auctionBids.noItems')">
        <el-table-column :label="t('auctionBids.item')" min-width="260">
          <template #default="{ row }">
            <div class="item-cell">
              <el-image :src="mercariImageUrl(row.thumbnail)" fit="cover" lazy class="item-thumb" />
              <div class="item-text">
                <div class="item-name">{{ row.name }}</div>
                <a :href="itemUrl(row.item_id)" target="_blank" rel="noopener noreferrer" class="link">{{ row.item_id }}</a>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('auctionBids.account')" prop="account_name" min-width="110" />
        <el-table-column :label="t('auctionBids.initialPrice')" min-width="100" align="right">
          <template #default="{ row }">{{ yen(row.initial_price) }}</template>
        </el-table-column>
        <el-table-column :label="t('auctionBids.deadline')" min-width="160">
          <template #default="{ row }">{{ formatUnixSecLocal(row.deadline) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.ended ? 'info' : 'success'" size="small">
              {{ row.ended ? t('auctionBids.ended') : t('auctionBids.onSale') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.operate')" width="110" align="center" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" plain @click="openHistory(row.item_id)">
              {{ t('auctionBids.viewBids') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="pagination">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          background
          size="small"
          @change="loadItems"
        />
      </div>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="t('auctionBids.title')"
      :width="isMobile ? '96vw' : '960px'"
      top="5vh"
      destroy-on-close
    >
      <div v-loading="historyLoading" class="history">
        <template v-if="history">
          <div class="item-cell">
            <el-image :src="mercariImageUrl(history.thumbnail)" fit="cover" class="item-thumb" />
            <div class="item-text">
              <div class="item-name">{{ history.name }}</div>
              <a :href="historyUrl" target="_blank" rel="noopener noreferrer" class="link">{{ history.item_id }}</a>
            </div>
            <el-button class="refresh" :icon="Refresh" @click="openHistory(history.item_id)">
              {{ t('common.refresh') }}
            </el-button>
          </div>
          <el-descriptions :column="isMobile ? 1 : 3" border size="small">
            <el-descriptions-item :label="t('common.status')">{{ stateText }}</el-descriptions-item>
            <el-descriptions-item :label="t('auctionBids.initialPrice')">{{ yen(history.initial_price) }}</el-descriptions-item>
            <el-descriptions-item :label="t('auctionBids.highestPrice')">{{ yen(history.highest_price) }}</el-descriptions-item>
            <el-descriptions-item :label="t('auctionBids.bidCount')">{{ history.total_bids }}</el-descriptions-item>
            <el-descriptions-item :label="t('auctionBids.startedAt')">{{ formatUnixSecLocal(history.started_at) }}</el-descriptions-item>
            <el-descriptions-item :label="t('auctionBids.deadline')">{{ formatUnixSecLocal(history.finished_at) }}</el-descriptions-item>
          </el-descriptions>

          <el-tabs v-model="tab">
            <el-tab-pane :label="`${t('auctionBids.bidders')} (${history.bidders.length})`" name="bidders">
              <el-table :data="history.bidders" max-height="50vh" :empty-text="t('auctionBids.noBids')">
                <el-table-column :label="t('auctionBids.bidder')" min-width="200">
                  <template #default="{ row }">
                    <div class="bidder-cell">
                      <el-avatar :size="32" :src="mercariImageUrl(row.avatar)" />
                      <a :href="profileUrl(row.bidder_id)" target="_blank" rel="noopener noreferrer" class="link">
                        {{ row.name || row.masked_name }}
                      </a>
                      <el-tag v-if="row.is_winner" type="warning" size="small">{{ t('auctionBids.winner') }}</el-tag>
                      <el-tag v-if="row.profile_status === 'missing'" type="danger" size="small">
                        {{ t('auctionBids.profileMissing') }}
                      </el-tag>
                      <el-tag v-else-if="row.profile_status === 'error'" type="info" size="small">
                        {{ t('auctionBids.profileError') }}
                      </el-tag>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.good')" width="80" align="right">
                  <template #default="{ row }">{{ row.good ?? '-' }}</template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.bad')" width="80" align="right">
                  <template #default="{ row }">
                    <!-- 新标签页打开，出价弹窗不丢 -->
                    <router-link
                      v-if="row.bad > 0 && $can('system/user-reviews')"
                      :to="{ path: '/system/user-reviews', query: { user_id: row.bidder_id } }"
                      target="_blank"
                      class="is-bad"
                    >{{ row.bad }}</router-link>
                    <span v-else :class="{ 'is-bad': row.bad > 0 }">{{ row.bad ?? '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.sellCount')" width="80" align="right">
                  <template #default="{ row }">{{ row.num_sell_items ?? '-' }}</template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.registeredAt')" width="110">
                  <template #default="{ row }">{{ formatUnixSecLocal(row.registered_at).slice(0, 10) }}</template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.bidCount')" prop="bid_count" width="90" align="right" />
                <el-table-column :label="t('auctionBids.highestPrice')" width="120" align="right">
                  <template #default="{ row }">{{ yen(row.highest_price) }}</template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.lastBidAt')" width="165">
                  <template #default="{ row }">{{ formatUnixSecLocal(row.last_bid_at) }}</template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane :label="`${t('auctionBids.bids')} (${history.bids.length})`" name="bids">
              <el-table :data="history.bids" max-height="50vh" :empty-text="t('auctionBids.noBids')">
                <el-table-column :label="t('auctionBids.price')" min-width="120" align="right">
                  <template #default="{ row }">{{ yen(row.price) }}</template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.bidder')" min-width="200">
                  <template #default="{ row }">
                    <div class="bidder-cell">
                      <el-avatar :size="24" :src="mercariImageUrl(row.avatar)" />
                      <a :href="profileUrl(row.bidder_id)" target="_blank" rel="noopener noreferrer" class="link">
                        {{ bidderNames[row.bidder_id] || row.masked_name }}
                      </a>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column :label="t('auctionBids.bidAt')" min-width="165">
                  <template #default="{ row }">{{ formatUnixSecLocal(row.created_at) }}</template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
          </el-tabs>
        </template>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { Refresh, Search } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import { auctionBidsApi } from '@/api/index.js'
import { useIsMobile } from '@/composables/useIsMobile.js'
import { useLatest } from '@/composables/useLatest.js'
import { mercariImageUrl } from '@/utils/mercariImage.js'
import { formatUnixSecLocal } from '@/utils/timeDisplay.js'

const { t, te } = useI18n()
const isMobile = useIsMobile()

const query = ref('')
const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

const dialogVisible = ref(false)
const historyLoading = ref(false)
const history = ref(null)
const tab = ref('bidders')

const latestItems = useLatest()
const latestHistory = useLatest()

const MERCARI = 'https://jp.mercari.com'
const itemUrl = (id) => `${MERCARI}/item/${id}`
const profileUrl = (id) => `${MERCARI}/user/profile/${id}`
const historyUrl = computed(() => `${MERCARI}/auction/${history.value.item_id}/${history.value.auction_id}/history`)
const yen = (v) => (v == null ? '-' : `¥${Number(v).toLocaleString()}`)

const stateText = computed(() => {
  const key = `auctionBids.state.${history.value.state}`
  return te(key) ? t(key) : history.value.state || '-'
})
const bidderNames = computed(() =>
  Object.fromEntries(history.value.bidders.map((b) => [b.bidder_id, b.name]))
)

async function loadItems() {
  const isLatest = latestItems()
  loading.value = true
  try {
    const res = await auctionBidsApi.items({ page: page.value, page_size: pageSize.value })
    if (!isLatest()) return
    items.value = res?.items || []
    total.value = res?.total || 0
  } finally {
    if (isLatest()) loading.value = false
  }
}

async function openHistory(q) {
  const text = String(q || '').trim()
  if (!text) return
  const isLatest = latestHistory()
  history.value = null
  tab.value = 'bidders'
  dialogVisible.value = true
  historyLoading.value = true
  try {
    const res = await auctionBidsApi.history(text)
    if (isLatest()) history.value = res
  } catch {
    // 原因已由 http 拦截器弹出，这里只收起空弹窗
    if (isLatest()) dialogVisible.value = false
  } finally {
    if (isLatest()) historyLoading.value = false
  }
}

onMounted(loadItems)
</script>

<style scoped>
.list-card {
  border-radius: 8px;
}
.item-cell,
.bidder-cell {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.el-avatar {
  flex-shrink: 0;
}
.item-thumb {
  flex: 0 0 48px;
  width: 48px;
  height: 48px;
  border-radius: 6px;
}
.item-text {
  min-width: 0;
}
.item-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.link {
  color: var(--el-color-primary);
  text-decoration: none;
}
.link:hover {
  text-decoration: underline;
}
.refresh {
  margin-left: auto;
}
.pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.history {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 200px;
}
.is-bad {
  color: var(--el-color-danger);
  font-weight: 600;
}
</style>
