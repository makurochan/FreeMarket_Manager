<template>
  <div>
    <el-card shadow="never" class="search-card">
      <div class="search-row">
        <div class="search-left-group">
          <div class="search-field">
            <span class="search-label">{{ t('userReviews.userId') }}</span>
            <el-input v-model="query" clearable class="search-keyword" @keyup.enter="openUser(query)">
              <template #prefix><el-icon><Search /></el-icon></template>
            </el-input>
          </div>
        </div>
        <div class="search-actions">
          <el-button type="primary" :icon="Search" :disabled="!query.trim()" @click="openUser(query)">
            {{ t('userReviews.viewReviews') }}
          </el-button>
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="list-card" v-loading="customers.loading">
      <div class="customers-head">
        <el-radio-group v-model="customers.onlyBad" @change="reloadCustomers">
          <el-radio-button :value="false">{{ t('userReviews.allCustomers') }} ({{ customers.total }})</el-radio-button>
          <el-radio-button :value="true">{{ t('userReviews.badCustomers') }} ({{ customers.badTotal }})</el-radio-button>
        </el-radio-group>
        <span v-if="customers.rated < customers.total" class="progress">
          {{ t('userReviews.progress', { done: customers.rated, total: customers.total }) }}
        </span>
      </div>
      <el-table
        :data="customers.items"
        :empty-text="t('common.noData')"
        :default-sort="{ prop: 'last_at', order: 'descending' }"
        @sort-change="onSortChange"
      >
        <el-table-column :label="t('userReviews.customer')" min-width="190">
          <template #default="{ row }">
            <div class="reviewer">
              <el-avatar :size="32" :src="mercariImageUrl(row.avatar)" />
              <div class="user-info">
                <a :href="profileUrl(row.user_id)" target="_blank" rel="noopener noreferrer" class="link">
                  {{ row.name || row.user_id }}
                </a>
                <div class="user-meta">ID {{ row.user_id }}</div>
              </div>
              <el-tag v-if="row.status === 'missing'" type="danger" size="small">{{ t('userReviews.missing') }}</el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('userReviews.good')" prop="good" width="95" align="right" sortable="custom">
          <template #default="{ row }">{{ row.good ?? '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('userReviews.bad')" prop="bad" width="95" align="right" sortable="custom">
          <template #default="{ row }">
            <span :class="{ 'is-bad': row.bad > 0 }">{{ row.bad ?? '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('userReviews.orderCount')" prop="order_count" width="95" align="right" sortable="custom" />
        <el-table-column :label="t('userReviews.lastOrderAt')" prop="last_at" width="125" sortable="custom">
          <template #default="{ row }">{{ formatUnixSecLocal(row.last_at).slice(0, 10) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.operate')" width="110" align="center" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" plain @click="openUser(row.user_id)">
              {{ t('userReviews.viewReviews') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="pagination">
        <el-pagination
          v-model:current-page="customers.page"
          v-model:page-size="customers.pageSize"
          :total="customers.onlyBad ? customers.badTotal : customers.total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          background
          size="small"
          @change="loadCustomers"
        />
      </div>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="t('userReviews.dialogTitle')"
      :width="isMobile ? '96vw' : '900px'"
      top="5vh"
      destroy-on-close
    >
      <div v-if="user" class="user-head">
        <el-avatar :size="56" :src="mercariImageUrl(user.avatar)" />
        <div class="user-info">
          <a :href="profileUrl(user.user_id)" target="_blank" rel="noopener noreferrer" class="link user-name">
            {{ user.name }}
          </a>
          <div class="user-meta">
            <span>ID {{ user.user_id }}</span>
            <span>{{ t('userReviews.sellCount') }} {{ user.num_sell_items ?? '-' }}</span>
            <span>{{ t('userReviews.registeredAt') }} {{ formatUnixSecLocal(user.registered_at).slice(0, 10) }}</span>
          </div>
        </div>
      </div>

      <el-tabs v-if="user" v-model="tab" @tab-change="onTabChange">
        <el-tab-pane :label="`${t('userReviews.bad')} (${user.bad ?? '-'})`" name="bad" />
        <el-tab-pane :label="`${t('userReviews.good')} (${user.good ?? '-'})`" name="good" />
      </el-tabs>
      <el-table v-loading="searching || current.loading" :data="current.items" :empty-text="emptyText" max-height="58vh">
        <el-table-column :label="t('userReviews.message')" min-width="280">
          <template #default="{ row }"><div class="message">{{ row.message || '-' }}</div></template>
        </el-table-column>
        <el-table-column :label="t('userReviews.role')" width="110" align="center">
          <template #default="{ row }">
            <el-tag :type="row.role === 'buyer' ? 'warning' : 'info'" size="small">
              {{ row.role === 'buyer' ? t('userReviews.asBuyer') : t('userReviews.asSeller') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('userReviews.reviewer')" min-width="180">
          <template #default="{ row }">
            <div class="reviewer">
              <el-avatar :size="28" :src="mercariImageUrl(row.reviewer_avatar)" />
              <a :href="profileUrl(row.reviewer_id)" target="_blank" rel="noopener noreferrer" class="link">
                {{ row.reviewer_name }}
              </a>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('userReviews.month')" prop="month" width="100" align="center" />
      </el-table>
      <div v-if="current.cursor" class="more">
        <el-button :loading="current.loading" @click="loadReviews(tab)">{{ t('userReviews.loadMore') }}</el-button>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Search } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import { userReviewsApi } from '@/api/index.js'
import { useIsMobile } from '@/composables/useIsMobile.js'
import { useLatest } from '@/composables/useLatest.js'
import { mercariImageUrl } from '@/utils/mercariImage.js'
import { formatUnixSecLocal } from '@/utils/timeDisplay.js'

const { t } = useI18n()
const route = useRoute()
const isMobile = useIsMobile()

const customers = reactive({
  items: [],
  total: 0,
  badTotal: 0,
  // 已读到好差评的客户数；后台每 3~5 分钟补一个，没补完之前「有差评」可能不全
  rated: 0,
  onlyBad: false,
  sortBy: 'last_at',
  sortOrder: 'desc',
  page: 1,
  pageSize: 20,
  loading: false,
})
const latestCustomers = useLatest()

async function loadCustomers() {
  const isLatest = latestCustomers()
  customers.loading = true
  try {
    const res = await userReviewsApi.customers({
      only_bad: customers.onlyBad,
      sort_by: customers.sortBy,
      sort_order: customers.sortOrder,
      page: customers.page,
      page_size: customers.pageSize,
    })
    if (!isLatest()) return
    customers.items = res?.items || []
    customers.total = res?.total || 0
    customers.badTotal = res?.bad_total || 0
    customers.rated = res?.rated || 0
  } finally {
    if (isLatest()) customers.loading = false
  }
}

function reloadCustomers() {
  customers.page = 1
  loadCustomers()
}

function onSortChange({ prop, order }) {
  customers.sortBy = order ? prop : 'last_at'
  customers.sortOrder = order === 'ascending' ? 'asc' : 'desc'
  reloadCustomers()
}

const query = ref('')
const dialogVisible = ref(false)
const searching = ref(false)
const user = ref(null)
const tab = ref('bad')

const emptyList = () => ({ items: [], cursor: null, loaded: false, loading: false })
const lists = reactive({ bad: emptyList(), good: emptyList() })
const current = computed(() => lists[tab.value])
// 没读成功之前不能写「没有差评」
const emptyText = computed(() => {
  if (!current.value.loaded) return ' '
  return tab.value === 'bad' ? t('userReviews.noBad') : t('userReviews.noGood')
})

const latestSearch = useLatest()
const profileUrl = (id) => `https://jp.mercari.com/user/profile/${id}`

async function openUser(q) {
  const text = String(q || '').trim()
  if (!text) return
  const isLatest = latestSearch()
  user.value = null
  lists.bad = emptyList()
  lists.good = emptyList()
  tab.value = 'bad'
  dialogVisible.value = true
  searching.value = true
  try {
    const res = await userReviewsApi.profile(text)
    if (!isLatest()) return
    user.value = res
    loadReviews('bad')
  } catch {
    // 原因已由 http 拦截器弹出，这里只收起空弹窗
    if (isLatest()) dialogVisible.value = false
  } finally {
    if (isLatest()) searching.value = false
  }
}

async function loadReviews(fame) {
  // 换了用户时 lists[fame] 会整个换新，迟到的响应写进的是旧对象，不会串到新用户上
  const list = lists[fame]
  if (list.loading) return
  list.loading = true
  try {
    const params = { fame }
    if (list.cursor) params.cursor = list.cursor
    const res = await userReviewsApi.reviews(user.value.user_id, params)
    list.items.push(...(res?.items || []))
    list.cursor = res?.next_cursor || null
    list.loaded = true
  } catch {
    // 原因已由 http 拦截器弹出
  } finally {
    list.loading = false
  }
}

function onTabChange(name) {
  if (!lists[name].loaded) loadReviews(name)
}

// 从出价历史点差评数过来：带着 user_id 直接查
watch(
  () => route.query.user_id,
  (id) => {
    if (!id) return
    query.value = String(id)
    openUser(id)
  },
  { immediate: true }
)

onMounted(loadCustomers)
</script>

<style scoped>
.list-card {
  border-radius: 8px;
}
.user-head,
.reviewer {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.user-head {
  margin-bottom: 12px;
}
.el-avatar {
  flex-shrink: 0;
}
.user-info {
  min-width: 0;
}
.user-name {
  font-size: 16px;
  font-weight: 600;
}
.user-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  margin-top: 4px;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.link {
  color: var(--el-color-primary);
  text-decoration: none;
}
.link:hover {
  text-decoration: underline;
}
.customers-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 16px;
  margin-bottom: 12px;
}
.progress {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.is-bad {
  color: var(--el-color-danger);
  font-weight: 600;
}
.pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.message {
  white-space: pre-line;
  word-break: break-word;
}
.more {
  margin-top: 16px;
  text-align: center;
}
</style>
