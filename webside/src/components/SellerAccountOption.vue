<template>
  <span class="seller-opt">
    <el-tag size="small" effect="dark" :type="isYahoo ? 'warning' : 'danger'">
      {{ isYahoo ? t('onSaleItems.platformYahoo') : t('onSaleItems.platformMercari') }}
    </el-tag>
    <span class="seller-opt-name">{{ seller.label }}</span>
    <span
      v-if="seller.onSaleCount != null"
      class="seller-opt-count"
      :class="{ 'is-full': seller.onSaleCount >= limit }"
    >{{ seller.onSaleCount }}/{{ limit }}</span>
  </span>
</template>

<script setup>
/** 出售账号筛选下拉的一行：平台标签 + 账号名 + 在售数/上限（满额标红）。
 *  已不在账号列表里的历史卖家没有 onSaleCount，只显示标签与名称。 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useMercariAccountStore } from '@/stores/mercariAccount.js'

const props = defineProps({
  /** { label, platform, onSaleCount? } */
  seller: { type: Object, required: true }
})
const { t } = useI18n()
const store = useMercariAccountStore()
const isYahoo = computed(() => props.seller.platform === 'yahoo')
/** 与库存页出品账号下拉同口径：雅虎固定 100，煤炉按系统配置 */
const limit = computed(() => (isYahoo.value ? 100 : store.mercariListingLimit))
</script>

<style scoped>
.seller-opt {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 100%;
}
.seller-opt-name {
  flex: 1 1 auto;
}
.seller-opt-count {
  margin-left: 12px;
  color: #909399;
  font-size: 12px;
  font-weight: 400;
}
.seller-opt-count.is-full {
  color: #f56c6c;
  font-weight: 600;
}
</style>
