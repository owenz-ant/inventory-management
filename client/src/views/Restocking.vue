<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="lastOrder" class="success-banner" role="status">
      <span>
        {{ t('restocking.orderSuccess', { orderNumber: lastOrder.order_number, days: lastOrder.lead_time_days }) }}
      </span>
      <router-link to="/orders" class="banner-link">{{ t('restocking.viewOrders') }}</router-link>
    </div>

    <div class="card budget-card">
      <div class="card-header">
        <h3 class="card-title">{{ t('restocking.budgetLabel') }}</h3>
        <span class="budget-hint">{{ t('restocking.budgetHint') }}</span>
      </div>
      <div class="budget-controls">
        <input
          type="range"
          class="budget-slider"
          :min="BUDGET_MIN"
          :max="BUDGET_MAX"
          :step="BUDGET_STEP"
          v-model.number="budget"
          :aria-label="t('restocking.budgetLabel')"
        />
        <div class="budget-input-wrap">
          <span class="budget-currency">{{ currencySymbol }}</span>
          <input
            type="number"
            class="budget-input"
            :min="BUDGET_MIN"
            :max="BUDGET_MAX"
            :step="BUDGET_STEP"
            :value="budget"
            @change="onBudgetInput"
            :aria-label="t('restocking.budgetLabel')"
          />
        </div>
      </div>
      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.stats.budget') }}</div>
          <div class="stat-value">{{ formatMoney(budget) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.stats.plannedSpend') }}</div>
          <div class="stat-value">{{ formatMoney(totalCost) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.stats.remaining') }}</div>
          <div class="stat-value">{{ formatMoney(remainingBudget) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.stats.itemsCount') }}</div>
          <div class="stat-value">{{ items.length }}</div>
        </div>
      </div>
    </div>

    <div v-if="loading && !recommendations" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendationsTitle') }} ({{ items.length }})</h3>
        </div>
        <div class="table-container">
          <table class="restock-table">
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.onHand') }}</th>
                <th class="num">{{ t('restocking.table.forecast') }}</th>
                <th class="num">{{ t('restocking.table.shortage') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.qtyToOrder') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.coverage') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="items.length === 0">
                <td colspan="10" class="empty-row">{{ t('restocking.noRecommendations') }}</td>
              </tr>
              <tr v-for="item in items" :key="item.sku">
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ translateProductName(item.name) }}</td>
                <td><span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span></td>
                <td class="num">{{ item.quantity_on_hand.toLocaleString() }}</td>
                <td class="num">{{ item.forecasted_demand.toLocaleString() }}</td>
                <td class="num">{{ item.shortage.toLocaleString() }}</td>
                <td class="num">{{ formatMoneyExact(item.unit_cost) }}</td>
                <td class="num"><strong>{{ item.recommended_quantity.toLocaleString() }}</strong></td>
                <td class="num">{{ formatMoneyExact(item.line_total) }}</td>
                <td>
                  <span :class="['badge', coverageClass(item)]">
                    {{ item.fully_covered ? t('restocking.coverage.full') : t('restocking.coverage.partial') }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="actions">
          <span v-if="submitError" class="submit-error">{{ submitError }}</span>
          <button class="order-button" :disabled="!canOrder" @click="placeOrder">
            {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
          </button>
        </div>
      </div>

      <div v-if="skipped.length > 0" class="card skipped-card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.skippedTitle') }} ({{ skipped.length }})</h3>
        </div>
        <ul class="skipped-list">
          <li v-for="entry in skipped" :key="entry.sku" class="skipped-item">
            <span class="skipped-sku">{{ entry.sku }}</span>
            <span class="skipped-name">{{ translateProductName(entry.name) }}</span>
            <span class="skipped-reason">{{ t(`restocking.skippedReasons.${entry.reason}`) }}</span>
          </li>
        </ul>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useFilters } from '../composables/useFilters'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

const BUDGET_MIN = 0
const BUDGET_MAX = 100000
const BUDGET_STEP = 1000
const BUDGET_DEFAULT = 25000
const DEBOUNCE_MS = 250

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()
    const { selectedLocation, selectedCategory, getCurrentFilters } = useFilters()

    // Reactive state
    const budget = ref(BUDGET_DEFAULT)
    const recommendations = ref(null)
    const loading = ref(true)
    const error = ref(null)
    const submitting = ref(false)
    const submitError = ref(null)
    const lastOrder = ref(null)
    let debounceTimer = null

    // Derived data
    const items = computed(() => recommendations.value?.items ?? [])
    const skipped = computed(() => recommendations.value?.skipped ?? [])
    const totalCost = computed(() => recommendations.value?.total_cost ?? 0)
    const remainingBudget = computed(() => recommendations.value?.remaining_budget ?? budget.value)
    const canOrder = computed(() => items.value.length > 0 && !submitting.value)
    const currencySymbol = computed(() => (currentCurrency.value === 'JPY' ? '¥' : '$'))

    const formatMoney = (value) => formatCurrency(value, currentCurrency.value)
    const formatMoneyExact = (value) => formatCurrencyWithDecimals(value, currentCurrency.value, 2)

    const coverageClass = (item) => (item.fully_covered ? 'success' : 'warning')

    // Data loading
    const loadRecommendations = async () => {
      try {
        loading.value = true
        error.value = null
        recommendations.value = await api.getRestockRecommendations(budget.value, getCurrentFilters())
      } catch (err) {
        error.value = t('restocking.errorLoad')
        console.error('Restock recommendations error:', err)
      } finally {
        loading.value = false
      }
    }

    const scheduleLoad = () => {
      clearTimeout(debounceTimer)
      debounceTimer = setTimeout(loadRecommendations, DEBOUNCE_MS)
    }

    const clampBudget = (value) => {
      const numeric = Number(value)
      if (Number.isNaN(numeric)) return BUDGET_DEFAULT
      return Math.min(BUDGET_MAX, Math.max(BUDGET_MIN, Math.round(numeric)))
    }

    const onBudgetInput = (event) => {
      budget.value = clampBudget(event.target.value)
      event.target.value = budget.value
    }

    const placeOrder = async () => {
      if (!canOrder.value) return
      try {
        submitting.value = true
        submitError.value = null
        const payload = {
          budget: budget.value,
          warehouse: selectedLocation.value,
          items: items.value.map(item => ({
            sku: item.sku,
            name: item.name,
            quantity: item.recommended_quantity,
            unit_price: item.unit_cost
          }))
        }
        lastOrder.value = await api.createRestockOrder(payload)
        await loadRecommendations()
      } catch (err) {
        submitError.value = t('restocking.errorSubmit')
        console.error('Restock order error:', err)
      } finally {
        submitting.value = false
      }
    }

    // Reload on budget change (debounced) and on global filter change
    watch(budget, scheduleLoad)
    watch([selectedLocation, selectedCategory], loadRecommendations)

    onMounted(loadRecommendations)
    onBeforeUnmount(() => clearTimeout(debounceTimer))

    return {
      BUDGET_MIN,
      BUDGET_MAX,
      BUDGET_STEP,
      t,
      translateProductName,
      budget,
      recommendations,
      loading,
      error,
      submitting,
      submitError,
      lastOrder,
      items,
      skipped,
      totalCost,
      remainingBudget,
      canOrder,
      currencySymbol,
      formatMoney,
      formatMoneyExact,
      coverageClass,
      onBudgetInput,
      placeOrder
    }
  }
}
</script>

<style scoped>
.success-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  background: #d1fae5;
  color: #065f46;
  border: 1px solid #a7f3d0;
  border-radius: 8px;
  padding: 0.75rem 1rem;
  margin-bottom: 1.5rem;
  font-size: 0.9rem;
}

.banner-link {
  color: #065f46;
  font-weight: 600;
  text-decoration: underline;
  white-space: nowrap;
}

.budget-card .card-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 1rem;
}

.budget-hint {
  color: #64748b;
  font-size: 0.813rem;
}

.budget-controls {
  display: grid;
  grid-template-columns: 1fr 160px;
  gap: 1.25rem;
  align-items: center;
  margin: 1rem 0 1.5rem;
}

.budget-slider {
  width: 100%;
  accent-color: #3b82f6;
  cursor: pointer;
}

.budget-input-wrap {
  display: flex;
  align-items: center;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #fff;
  overflow: hidden;
}

.budget-currency {
  padding: 0 0.5rem 0 0.75rem;
  color: #64748b;
  font-weight: 600;
}

.budget-input {
  width: 100%;
  border: none;
  padding: 0.5rem 0.75rem 0.5rem 0;
  font-size: 0.95rem;
  color: #0f172a;
  outline: none;
}

.budget-card .stats-grid {
  margin-bottom: 0;
}

.restock-table th.num,
.restock-table td.num {
  text-align: right;
}

.empty-row {
  text-align: center;
  color: #64748b;
  padding: 1.5rem 0.75rem;
}

.actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 1rem;
  padding-top: 1rem;
  border-top: 1px solid #e2e8f0;
  margin-top: 1rem;
}

.submit-error {
  color: #dc2626;
  font-size: 0.875rem;
}

.order-button {
  padding: 0.6rem 1.25rem;
  border: none;
  border-radius: 6px;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  background: #3b82f6;
  color: #fff;
  transition: all 0.2s ease;
  white-space: nowrap;
}

.order-button:hover:not(:disabled) {
  background: #2563eb;
  transform: translateY(-1px);
  box-shadow: 0 2px 4px rgba(59, 130, 246, 0.3);
}

.order-button:disabled {
  background: #94a3b8;
  cursor: not-allowed;
}

.skipped-card {
  margin-top: 1.5rem;
}

.skipped-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.skipped-item {
  display: grid;
  grid-template-columns: 110px 1fr auto;
  gap: 1rem;
  padding: 0.5rem 0;
  border-bottom: 1px solid #f1f5f9;
  font-size: 0.875rem;
}

.skipped-item:last-child {
  border-bottom: none;
}

.skipped-sku {
  font-weight: 600;
  color: #0f172a;
}

.skipped-name {
  color: #334155;
}

.skipped-reason {
  color: #64748b;
}

@media (max-width: 640px) {
  .budget-controls {
    grid-template-columns: 1fr;
  }
}
</style>
