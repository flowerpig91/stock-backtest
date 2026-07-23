<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/api'
import { money, percent } from '@/utils/format'

const loading = ref(true)
const data = ref<any>(null)
const router = useRouter()

const PLAN_STATUS: Record<string, string> = {
  unconfigured: '预算未配置',
  no_active_plan: '暂无生效计划',
  scaled: '按预算调整',
  fully_funded: '计划需求已满足',
  surplus: '预算有结余',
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
            <span class="muted">月度预算</span>
            <b>{{ data.funding_status.monthly_budget.configured
              ? `${money(data.funding_status.monthly_budget.planned_amount)} / 月`
              : '未配置' }}</b>
          </div>
          <div class="metric">
            <span class="muted">静态覆盖</span>
            <b>{{ data.funding_status.cash_reserve.static_coverage_months != null
              ? `${data.funding_status.cash_reserve.static_coverage_months} 个月`
              : '—' }}</b>
          </div>
        </div>
        <div class="note muted">
          {{ data.funding_status.cash_reserve.description }}
          该指标仅衡量当前现金储备。
        </div>
      </el-card>

      <el-card shadow="never" class="mb16">
        <template #header><b>本月资金计划</b></template>
        <div class="metric-grid four">
          <div class="metric">
            <span class="muted">本月预算</span>
            <b>{{ data.funding_status.monthly_budget.configured
              ? money(data.funding_status.monthly_budget.planned_amount) : '未配置' }}</b>
          </div>
          <div class="metric">
            <span class="muted">计划理论需求</span>
            <b>{{ money(data.funding_status.plan_demand.monthly_amount) }}</b>
          </div>
          <div class="metric">
            <span class="muted">预算满足比例</span>
            <b>{{ percent(data.funding_status.plan_demand.funding_ratio) }}</b>
          </div>
          <div class="metric">
            <span class="muted">当前状态</span>
            <b>{{ PLAN_STATUS[data.funding_status.plan_demand.plan_funding_status]
              ?? data.funding_status.plan_demand.plan_funding_status }}</b>
          </div>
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
              <span class="muted">保持当前投入节奏，不考虑市场收益</span>
              <div>
                新增投资 {{ money(data.funding_status.cash_reserve
                  .asset_allocation_projection.continuous_investment_simulation
                  .additional_investment) }}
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
