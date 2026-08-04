<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/api'
import { money, percent } from '@/utils/format'

const loading = ref(true)
const data = ref<any>(null)
const router = useRouter()

const PLAN_STATUS: Record<string, string> = {
  no_active_plan: '暂无生效计划',
  cash_supported: '现有现金可覆盖',
  cash_attention: '现有现金覆盖需关注',
}

async function load() {
  loading.value = true
  try {
    data.value = await api.dashboard()
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-header mb16">
      <div>
        <h2>我的资金能力</h2>
        <span class="muted">管理投资账户现金、月度预算和当前计划需求</span>
      </div>
      <el-button @click="router.push('/positions')">查看资金与交易记录</el-button>
    </div>

    <template v-if="data?.funding_status">
      <el-alert
        class="mb16"
        type="info"
        :closable="false"
        title="这里只评估投资账户的资金安排，不代表家庭完整收入和支出。"
      />

      <el-card shadow="never" class="mb16">
        <template #header><b>现金储备</b></template>
        <div class="metric-grid">
          <div class="metric">
            <span class="muted">当前现金</span>
            <b>{{ money(data.funding_status.cash_reserve.current_cash) }}</b>
          </div>
          <div class="metric">
            <span class="muted">安全垫</span>
            <b>{{ money(data.funding_status.cash_reserve.min_cash) }}</b>
          </div>
          <div class="metric">
            <span class="muted">可投资现金</span>
            <b>{{ money(data.funding_status.cash_reserve.available_cash) }}</b>
          </div>
          <div class="metric">
            <span class="muted">投资计划月需求</span>
            <b>{{ data.funding_status.cash_reserve.monthly_investment_demand != null
              ? `${money(data.funding_status.cash_reserve.monthly_investment_demand)} / 月`
              : '暂无计划' }}</b>
          </div>
          <div class="metric">
            <span class="muted">静态覆盖</span>
            <b>{{ data.funding_status.cash_reserve.static_coverage_months != null
              ? `${data.funding_status.cash_reserve.static_coverage_months} 个月`
              : '—' }}</b>
          </div>
        </div>
        <div class="note muted">
          <div>
            不计未来入金：当前现金可覆盖约
            {{ data.funding_status.cash_reserve.coverage_without_inflow_months ?? '—' }}个月。
          </div>
          <div v-if="data.funding_status.cash_reserve.planned_monthly_inflow > 0">
            计入每月计划入金
            {{ money(data.funding_status.cash_reserve.planned_monthly_inflow) }}：
            <template v-if="data.funding_status.cash_reserve.planned_inflow_covers_demand">
              可覆盖月度投资需求，现有可投资现金原则上不被消耗。
            </template>
            <template v-else>
              月净消耗 {{ money(data.funding_status.cash_reserve.net_monthly_cash_use) }}，
              可覆盖约 {{ data.funding_status.cash_reserve.coverage_with_inflow_months }}个月。
            </template>
          </div>
          <div v-else>计入计划入金：尚未配置有效入金计划。</div>
        </div>
      </el-card>

      <el-card shadow="never" class="mb16">
        <template #header><b>本月资金安排</b></template>
        <div class="metric-grid four">
          <div class="metric">
            <span class="muted">计划入金</span>
            <b>{{ data.funding_status.monthly_budget.configured
              ? money(data.funding_status.monthly_budget.planned_amount) : '未配置' }}</b>
          </div>
          <div class="metric">
            <span class="muted">计划理论需求</span>
            <b>{{ money(data.funding_status.plan_demand.monthly_amount) }}</b>
          </div>
          <div class="metric">
            <span class="muted">现有现金覆盖</span>
            <b>{{ percent(data.funding_status.plan_demand.funding_ratio) }}</b>
          </div>
          <div class="metric">
            <span class="muted">当前状态</span>
            <b>{{ PLAN_STATUS[data.funding_status.plan_demand.plan_funding_status]
              ?? data.funding_status.plan_demand.plan_funding_status }}</b>
          </div>
        </div>
        <div class="note muted">
          入金计划是向投资账户补充的资金，不是ETF投资上限。
        </div>
      </el-card>

      <el-collapse>
        <el-collapse-item name="analysis">
          <template #title>
            <div class="analysis-title">
              <b>资金分析</b>
              <span class="muted">查看现金压力测试和持续投入模拟</span>
            </div>
          </template>
          <div
            v-if="data.funding_status.cash_reserve.asset_allocation_projection"
            class="simulation-grid"
          >
            <div class="simulation">
              <b>当前现金模拟</b>
              <span class="muted">无新增资金，仅使用当前现金投入</span>
              <div>
                现金 {{ money(data.funding_status.cash_reserve
                  .asset_allocation_projection.cash_only_simulation.cash_after_period) }}
              </div>
              <div>
                投资资产 {{ money(data.funding_status.cash_reserve
                  .asset_allocation_projection.cash_only_simulation.investment_after_period) }}
              </div>
            </div>
            <div class="simulation">
              <b>持续投入模拟</b>
              <span class="muted">按固定观察周期计算，不考虑市场收益</span>
              <div>
                观察周期 {{ data.funding_status.cash_reserve
                  .asset_allocation_projection.continuous_investment_simulation
                  .months }} 个月
              </div>
              <div>
                新增投资 {{ money(data.funding_status.cash_reserve
                  .asset_allocation_projection.continuous_investment_simulation
                  .additional_investment) }}
              </div>
              <div>
                计划入金 {{ money(data.funding_status.cash_reserve
                  .asset_allocation_projection.continuous_investment_simulation
                  .planned_inflow) }}
              </div>
              <div>
                总资产 {{ money(data.funding_status.cash_reserve
                  .asset_allocation_projection.continuous_investment_simulation.total_assets) }}
              </div>
            </div>
          </div>
        </el-collapse-item>
      </el-collapse>
    </template>
  </div>
</template>

<style scoped>
.page-header,
.analysis-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.page-header h2 {
  margin: 0 0 4px;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 16px;
}

.metric-grid.four {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

.metric {
  min-height: 58px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.metric b {
  font-size: 18px;
}

.note {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color-lighter);
  font-size: 12px;
}

.analysis-title {
  justify-content: flex-start;
}

.simulation-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.simulation {
  padding: 14px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

@media (max-width: 767px) {
  .page-header {
    align-items: flex-start;
    flex-direction: column;
  }

  .metric-grid,
  .metric-grid.four,
  .simulation-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
