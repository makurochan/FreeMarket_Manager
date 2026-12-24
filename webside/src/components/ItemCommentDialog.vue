<template>
  <el-dialog
    :model-value="visible"
    @update:model-value="onVisibleChange"
    :title="dialogTitle"
    width="640px"
    align-center
    destroy-on-close
    class="item-comment-dialog"
  >
    <div v-loading="loading" :element-loading-text="commentOverlay.state.label || t('dialogs.itemComment.loadingCapture')">
      <template v-if="item">
        <div class="item-card">
          <el-image
            v-if="item.thumbnail"
            :src="item.thumbnail"
            :preview-src-list="[item.thumbnail]"
            :preview-teleported="true"
            fit="cover"
            class="item-thumb"
            referrerpolicy="no-referrer"
          />
          <div class="item-meta">
            <div class="item-name">{{ item.name || '-' }}</div>
            <div class="item-sub">
              <span class="amount">¥{{ formatYen(item.price) }}</span>
              <el-tag
                :type="item.status === 'on_sale' ? 'success' : 'info'"
                size="small"
                effect="light"
                class="status-tag"
              >
                {{ itemStatusLabel(item.status) }}
              </el-tag>
            </div>
            <div v-if="itemUrl" class="item-link">
              <a :href="itemUrl" target="_blank" rel="noopener">{{ itemId }}</a>
            </div>
          </div>
        </div>

        <div class="section-title">
          {{ t('dialogs.itemComment.commentsTitle', { count: comments.length }) }}
        </div>
        <div v-if="comments.length === 0" class="empty">
          <el-empty :description="t('dialogs.itemComment.noComments')" :image-size="80" />
        </div>
        <div v-else class="comments">
          <div
            v-for="c in commentsAsc"
            :key="c.id"
            :class="['comment-row', isOwn(c) ? 'comment-own' : 'comment-other']"
          >
            <el-avatar :src="c.user_photo" :size="36" class="comment-avatar">
              {{ (c.user_name || '?').slice(0, 1) }}
            </el-avatar>
            <div class="comment-body">
              <div class="comment-head">
                <span class="comment-user">{{ c.user_name || c.user_id || '-' }}</span>
                <span class="comment-time">{{ displayTs(c.created_ms) }}</span>
                <button
                  v-if="c.user_name && c.message && $can('notifications:comment')"
                  type="button"
                  class="comment-trans-toggle comment-delete"
                  :disabled="deletingId === c.id"
                  @click="onDeleteComment(c)"
                >{{ t('dialogs.itemComment.delete') }}</button>
              </div>
              <div class="comment-text">{{ commentDisplayText(c) }}</div>
              <div v-if="!isOwn(c) && c.message" class="comment-trans">
                <button
                  v-if="c.message_zh"
                  type="button"
                  class="comment-trans-toggle"
                  @click="toggleOriginal(c)"
                >{{ isShowingOriginal(c) ? t('dialogs.itemComment.showTranslation') : t('dialogs.itemComment.showOriginal') }}</button>
                <button
                  v-else
                  type="button"
                  class="comment-trans-toggle"
                  :disabled="isTranslating(c)"
                  @click="onTranslate(c)"
                >{{ isTranslating(c) ? t('dialogs.itemComment.translating') : t('dialogs.itemComment.translate') }}</button>
              </div>
            </div>
          </div>
        </div>

        <div class="section-title reply-title">{{ t('dialogs.itemComment.replyTitle') }}</div>
        <el-input
          v-model="replyText"
          type="textarea"
          :rows="3"
          maxlength="1000"
          show-word-limit
          :disabled="posting"
        />
      </template>
      <template v-else-if="!loading">
        <el-empty :description="t('dialogs.itemComment.noData')" />
      </template>
    </div>

    <template #footer>
      <div class="dialog-footer">
        <el-button @click="onVisibleChange(false)">{{ t('common.close') }}</el-button>
        <el-button
          v-if="item"
          :loading="syncing"
          :disabled="posting"
          @click="runSync"
        >
          {{ t('dialogs.itemComment.refreshComments') }}
        </el-button>
        <el-button
          v-if="item && $can('notifications:comment')"
          type="primary"
          :loading="posting"
          :disabled="!canSubmit"
          @click="onSubmit"
        >
          {{ t('dialogs.itemComment.submitComment') }}
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { ElMessage } from '@/utils/notify'
import { ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { notificationsApi, TASK_TYPES } from '@/api'
import { submitTask } from '@/utils/taskSubmit.js'
import { useSyncOverlay } from '@/composables/useSyncOverlay'

const { t } = useI18n()
const commentOverlay = useSyncOverlay()

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  itemId: { type: String, default: '' },
  itemName: { type: String, default: '' },
  accountId: { type: [Number, String], default: null },
})

const emit = defineEmits(['update:modelValue', 'done'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const loading = ref(false)
const syncing = ref(false)
const posting = ref(false)

const item = ref(null)
const comments = ref([])
const sellerId = ref(null)
const replyText = ref('')

const canSubmit = computed(() => !!replyText.value.trim() && !posting.value)

const itemId = computed(() => props.itemId || item.value?.id || '')
const itemUrl = computed(() =>
  itemId.value ? `https://jp.mercari.com/item/${itemId.value}` : '',
)

const dialogTitle = computed(() => {
  const prefix = t('dialogs.itemComment.title')
  if (props.itemName) return `${prefix} · ${props.itemName}`
  if (item.value?.name) return `${prefix} · ${item.value.name}`
  return `${prefix} · ${itemId.value || ''}`
})

const commentsAsc = computed(() => {
  // 后端可能按 created 倒序返回（新→旧）;聊天 UI 习惯按时间正序展示
  const arr = Array.isArray(comments.value) ? [...comments.value] : []
  arr.sort((a, b) => Number(a.created_ms || 0) - Number(b.created_ms || 0))
  return arr
})

function isOwn(c) {
  // 当前账号 (= seller) 自己发的评论
  return sellerId.value && Number(c.user_id) === Number(sellerId.value)
}

// 按需翻译：仅对方(买家)留言可译，译文存到 c.message_zh(不入库)，可切换原文/译文
const msgOriginalKeys = reactive(new Set())
const msgTranslatingKeys = reactive(new Set())
function commentKey(c) {
  return c && c.id ? `id:${c.id}` : `t:${c?.created_ms || ''}`
}
function isShowingOriginal(c) {
  return msgOriginalKeys.has(commentKey(c))
}
function toggleOriginal(c) {
  const k = commentKey(c)
  if (msgOriginalKeys.has(k)) msgOriginalKeys.delete(k)
  else msgOriginalKeys.add(k)
}
function commentDisplayText(c) {
  if (c && c.message_zh && !isShowingOriginal(c)) return c.message_zh
  return (c && c.message) || ''
}
function isTranslating(c) {
  return msgTranslatingKeys.has(commentKey(c))
}
async function onTranslate(c) {
  if (!c || !c.message || isTranslating(c)) return
  const k = commentKey(c)
  msgTranslatingKeys.add(k)
  try {
    const res = await notificationsApi.itemCommentTranslate({ text: c.message })
    if (res && res.text_zh) {
      c.message_zh = res.text_zh // 反应式：按钮切换为「原文/译文」并默认显示中文
    } else {
      ElMessage.info(t('dialogs.itemComment.translateUnavailable'))
    }
  } catch {
    ElMessage.info(t('dialogs.itemComment.translateUnavailable'))
  } finally {
    msgTranslatingKeys.delete(k)
  }
}

function itemStatusLabel(s) {
  const m = {
    on_sale: t('dialogs.itemComment.status.onSale'),
    trading: t('dialogs.itemComment.status.trading'),
    sold_out: t('dialogs.itemComment.status.soldOut'),
    stop: t('dialogs.itemComment.status.stop'),
  }
  return m[s] || s || '-'
}

function formatYen(n) {
  const v = Number(n || 0)
  if (!v) return '0'
  return v.toLocaleString('ja-JP')
}

function displayTs(ms) {
  const n = Number(ms || 0)
  if (!n) return '-'
  const d = new Date(n)
  if (Number.isNaN(d.getTime())) return '-'
  const pad = (x) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function resetState() {
  item.value = null
  comments.value = []
  sellerId.value = null
  replyText.value = ''
  msgOriginalKeys.clear()
  msgTranslatingKeys.clear()
}

// 卖家删除评论：开商品页按原文定位那一条、点删除并确认（后端 item_comment_delete.py）
const deletingId = ref(null)
async function onDeleteComment(c) {
  if (!c?.id || deletingId.value) return
  try {
    await ElMessageBox.confirm(t('dialogs.itemComment.deleteConfirm'), t('dialogs.itemComment.delete'), {
      type: 'warning', confirmButtonText: t('common.confirm'), cancelButtonText: t('common.cancel'),
    })
  } catch {
    return
  }
  deletingId.value = c.id
  try {
    await submitTask(
      TASK_TYPES.NOTIFICATIONS_COMMENT_DELETE,
      { item_id: props.itemId, comment_id: String(c.id), message: c.message, account_id: props.accountId || null },
      { t },
    )
  } finally {
    deletingId.value = null
  }
}

function applyResponse(res) {
  if (!res) return
  item.value = res.item || null
  comments.value = Array.isArray(res.comments) ? res.comments : []
  sellerId.value = res.item?.seller_id || null
}

// 抓取不锁页面，途中可以关掉弹窗换一件再开：每次打开 / 抓取推进代次，过期的结果直接丢弃
let syncSeq = 0

async function runSync() {
  if (!props.itemId) return
  const seq = ++syncSeq
  syncing.value = true
  loading.value = true
  // sync 会启动浏览器并保持开启,直到弹窗关闭/页面离开
  browserOpened.value = true
  try {
    const res = await commentOverlay.run({
      title: t('dialogs.itemComment.fetchingComments'),
      consoleTag: '[评论同步]',
      pollFn: (jobId) => notificationsApi.getSyncProgress(jobId),
      actionFn: (jobId) =>
        notificationsApi.itemCommentSync({
          item_id: props.itemId,
          account_id: props.accountId || null,
          progress_job_id: jobId,
        }),
    })
    if (seq === syncSeq && props.modelValue) applyResponse(res)
  } catch (e) {
    if (seq !== syncSeq || !props.modelValue) return
    ElMessage.error(e?.response?.data?.detail || e?.message || t('dialogs.itemComment.syncFailed'))
  } finally {
    if (seq === syncSeq) {
      syncing.value = false
      loading.value = false
    }
  }
}

async function onSubmit() {
  const msg = replyText.value.trim()
  if (!msg) return
  posting.value = true
  try {
    const task = await submitTask(
      TASK_TYPES.NOTIFICATIONS_COMMENT_POST,
      { item_id: props.itemId, account_id: props.accountId || null, message: msg },
      { t },
    )
    if (task) {
      emit('done', task)
      onVisibleChange(false)
    }
  } finally {
    posting.value = false
  }
}

// 跟踪本对话框是否打开过浏览器:仅当打开过才调用 close
const browserOpened = ref(false)

async function closeBrowserSilently() {
  if (!browserOpened.value) return
  browserOpened.value = false
  try {
    await notificationsApi.itemCommentClose({
      account_id: props.accountId || null,
    })
  } catch {
    // 忽略;前端只关 UI,后端关浏览器是 best-effort
  }
}

function onVisibleChange(v) {
  emit('update:modelValue', v)
  if (!v) {
    // 用户点 X / 「关闭」时触发后端关闭主 profile 浏览器(fire-and-forget)
    closeBrowserSilently()
    resetState()
  }
}

// 用户离开 /notifications 页面(切路由/关 Tab 时父组件卸载)→
// 弹窗一起卸载,这里兜底关一次浏览器。
onBeforeUnmount(() => {
  closeBrowserSilently()
  commentOverlay.dispose()
})

watch(
  () => [props.modelValue, props.itemId],
  async ([open, iid]) => {
    if (!open || !iid) return
    await runSync()
  },
  { immediate: false },
)
</script>

<style scoped>
.item-card {
  display: flex;
  gap: 12px;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: var(--el-bg-color-page);
}
.item-thumb {
  width: 72px;
  height: 72px;
  border-radius: 6px;
  flex-shrink: 0;
}
.item-meta {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.item-name {
  font-weight: 600;
  color: var(--el-text-color-primary);
  word-break: break-all;
  line-height: 1.4;
}
.item-sub {
  display: flex;
  align-items: center;
  gap: 8px;
}
.amount {
  font-weight: 600;
  color: var(--el-color-danger);
}
.status-tag {
  flex-shrink: 0;
}
.item-link {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.section-title {
  margin: 16px 0 8px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}
.reply-title {
  margin-top: 18px;
}
.empty {
  padding: 8px 0;
}
.comments {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 320px;
  overflow-y: auto;
  padding: 4px 2px;
}
.comment-row {
  display: flex;
  gap: 8px;
  align-items: flex-start;
}
.comment-own {
  flex-direction: row-reverse;
}
.comment-avatar {
  flex-shrink: 0;
}
.comment-body {
  max-width: 78%;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.comment-own .comment-body {
  align-items: flex-end;
}
.comment-head {
  display: flex;
  gap: 8px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.comment-user {
  font-weight: 500;
}
.comment-time {
  color: var(--el-text-color-placeholder);
}
.comment-text {
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-primary);
  font-size: 13px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}
.comment-own .comment-text {
  background: var(--el-color-primary-light-8);
}
.comment-trans {
  margin-top: 2px;
}
.comment-trans-toggle {
  border: none;
  background: transparent;
  padding: 0;
  font-size: 12px;
  color: var(--el-color-primary);
  cursor: pointer;
  line-height: 1.4;
}
.comment-trans-toggle:disabled {
  color: var(--el-text-color-placeholder);
  cursor: default;
}
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
