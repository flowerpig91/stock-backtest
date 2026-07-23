<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { api } from '@/api'
import { money, percent } from '@/utils/format'

use([BarChart, LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const loading = ref(true)
const historyMonths = ref(12)
const archive = ref<any>(null)

async function load() {
  loading.value = true
  try {
    archive.value = await api.wealthArchive(historyMonths.value)
  } finally {
    loading.value = false
  }
}

watch(historyMonths, load)
onMounted(load)

const assetOption = computed(() => {
  const rows = archive.value?.asset_history ?? []
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => money(v) },
    legend: { data: ['总资产', '投资资产', '现金'], bottom: 0 },
    grid: { left: 74, right: 24, top: 24, bottom: 52 },
    xAxis: {
      type: 'category',
      data: rows.map((row: any) => row.period),
    },
    yAxis: {
      type: 'value',
      axisLabel: { formatter: (v: number) => `${(v / 10000).toFixed(0)}万` },
    },
    series: [
      { name: '总资产', type: 'line', smooth: true, data: rows.map((r: any) => r.total_asset) },
      { name: '投资资产', type: 'line', smooth: true, data: rows.map((r: any) => r.stock_value) },
      { name: '现金', type: 'line', smooth: true, data: rows.map((r: any) => r.cash) },
    ],
  }
})

const investmentOption = computed(() => {
  const rows = archive.value?.investment_accumulation?.monthly_trend ?? []
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => money(v) },
    legend: { data: ['基础定投', '增强投入', '自主买入'], bottom: 0 },
    grid: { left: 74, right: 24, top: 24, bottom: 52 },
    xAxis: { type: 'category', data: rows.map((row: any) => row.period) },
    yAxis: {
      type: 'value',
      axisLabel: { formatter: (v: number) => `${(v / 10000).toFixed(1)}万` },
    },
    series: [
      {
        name: '基础定投', type: 'bar', stack: 'investment',
        data: rows.map((r: any) => r.scheduled_dca),
      },
      {
        name: '增强投入', type: 'bar', stack: 'investment',
        data: rows.map((r: any) => r.enhanced_dca),
      },
      {
        name: '自主买入', type: 'bar', stack: 'investment',
        data: rows.map((r: any) => r.manual_buy),
      },
    ],
  }
})

function milestoneTitle(row: any) {
  return row.type === 'investment_cycle'
    ? `完成 ${row.target_value} 个计划周期`
    : `累计计划投入 ${money(row.target_value)}`
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-header mb16">
      <div>
        <h2>长期投资档案</h2>
        <span class="muted">记录你已经坚持多久、投入了多少，以及资产结构如何变化</span>
      </div>
      <div class="history-switch">
        <span class="muted">历史范围</span>
        <el-radio-group v-model="historyMonths" size="small">
          <el-radio-button :value="12">12个月</el-radio-button>
          <el-radio-button :value="24">24个月</el-radio-button>
          <el-radio-button :value="60">5年</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <template v-if="archive">
      <el-alert
        class="mb16"
        type="info"
        :closable="false"
        title="这里只记录已经发生的投资事实，不预测未来收益或资产增长。"
      />

      <el-card shadow="never" class="mb16 archive-summary">
        <template #header>
          <b>长期投资摘要</b>
        </template>
        <div class="summary-grid">
          <div class="summary-item">
            <span class="muted">投资开始时间</span>
            <b>{{ archive.summary.start_date ?? '尚未开始计划投资' }}</b>
          </div>
          <div class="summary-item">
            <span class="muted">坚持时间</span>
            <b>{{ archive.summary.investment_duration_months }} 个月</b>
          </div>
          <div class="summary-item">
            <span class="muted">已执行周期</span>
            <b>{{ archive.summary.completed_plan_cycles }}</b>
          </div>
          <div class="summary-item">
            <span class="muted">累计计划投入</span>
            <b>{{ money(archive.summary.cumulative_planned_investment) }}</b>
          </div>
          <div class="summary-item">
            <span class="muted">当前投资资产</span>
            <b>{{ money(archive.summary.current_investment_asset) }}</b>
          </div>
          <div class="summary-item">
            <span class="muted">当前总资产</span>
            <b>{{ money(archive.summary.current_total_asset) }}</b>
          </div>
        </div>
        <div class="allocation-summary muted">
          当前资产结构：现金 {{ percent(archive.summary.cash_ratio) }} ·
          投资资产 {{ percent(archive.summary.investment_ratio) }}
        </div>
      </el-card>

      <el-card shadow="never" class="mb16">
        <template #header>
          <div>
            <b>资产轨迹</b>
            <span class="muted">　{{ archive.asset_history_note }}</span>
          </div>
        </template>
        <v-chart
          v-if="archive.asset_history.length"
          :option="assetOption"
          autoresize
          class="archive-chart"
        />
        <el-empty v-else description="暂无历史资产快照" />
      </el-card>

      <el-card shadow="never" class="mb16">
        <template #header>
          <div class="section-header">
            <div>
              <b>投资积累</b>
              <span class="muted">　分别记录计划行为和自主交易</span>
            </div>
            <span class="muted">
              连续投资 {{ archive.investment_accumulation.continuous_months }} 个月
            </span>
          </div>
        </template>
        <div class="accumulation-grid">
          <div class="metric-box">
            <span class="muted">基础定投</span>
            <b>{{ money(archive.investment_accumulation.scheduled_dca_amount) }}</b>
          </div>
          <div class="metric-box">
            <span class="muted">增强投入</span>
            <b>{{ money(archive.investment_accumulation.enhanced_dca_amount) }}</b>
          </div>
          <div class="metric-box">
            <span class="muted">自主买入</span>
            <b>{{ money(archive.investment_accumulation.manual_buy_amount) }}</b>
          </div>
          <div class="metric-box">
            <span class="muted">完成计划周期</span>
            <b>{{ archive.investment_accumulation.completed_cycles }}</b>
          </div>
        </div>
        <v-chart :option="investmentOption" autoresize class="archive-chart trend-chart" />
      </el-card>

      <el-card shadow="never" class="mb16">
        <template #header>
          <div>
            <b>投资账户现金管理</b>
            <span class="muted">　{{ archive.cash_management.description }}</span>
          </div>
        </template>
        <div class="cash-grid">
          <div class="metric-box">
            <span class="muted">当前现金</span>
            <b>{{ money(archive.cash_management.current_cash) }}</b>
          </div>
          <div class="metric-box">
            <span class="muted">安全垫</span>
            <b>{{ money(archive.cash_management.min_cash) }}</b>
          </div>
          <div class="metric-box">
            <span class="muted">可投资现金</span>
            <b>{{ money(archive.cash_management.available_cash) }}</b>
          </div>
          <div class="metric-box">
            <span class="muted">静态覆盖</span>
            <b>
              {{ archive.cash_management.static_coverage_months != null
                ? `${archive.cash_management.static_coverage_months} 个月`
                : '未配置有效月度预算' }}
            </b>
          </div>
        </div>
      </el-card>

      <el-card shadow="never" class="mb16">
        <template #header>
          <div>
            <b>投资账户资金记录</b>
            <span class="muted">　{{ archive.cash_flow_note }}</span>
          </div>
        </template>
        <el-table :data="archive.cash_flow_history" size="small">
          <el-table-column prop="period" label="月份" width="110" />
          <el-table-column label="外部入金" align="right">
            <template #default="{ row }">{{ money(row.external_inflow) }}</template>
          </el-table-column>
          <el-table-column label="投资支出" align="right">
            <template #default="{ row }">{{ money(row.investment_outflow) }}</template>
          </el-table-column>
          <el-table-column label="卖出回款" align="right">
            <template #default="{ row }">{{ money(row.sell_return) }}</template>
          </el-table-column>
          <el-table-column label="现金变化" align="right">
            <template #default="{ row }">
              <span :class="{ positive: row.cash_change > 0, negative: row.cash_change < 0 }">
                {{ row.cash_change > 0 ? '+' : '' }}{{ money(row.cash_change) }}
              </span>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never">
        <template #header>
          <div>
            <b>事实里程碑</b>
            <span class="muted">　只记录已经完成的事实，不预计完成时间</span>
          </div>
        </template>
        <div class="milestone-grid">
          <div
            v-for="row in archive.milestones"
            :key="`${row.type}-${row.target_value}`"
            class="milestone-item"
            :class="{ completed: row.completed }"
          >
            <el-tag :type="row.completed ? 'success' : 'info'" size="small">
              {{ row.completed ? '已完成' : '进行中' }}
            </el-tag>
            <b>{{ milestoneTitle(row) }}</b>
            <small class="muted">
              当前 {{ row.type === 'investment_cycle'
                ? `${row.current_value} 个周期`
                : money(row.current_value) }}
              <template v-if="row.completed_date"> · {{ row.completed_date }}</template>
            </small>
          </div>
        </div>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.page-header,
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.page-header h2 {
  margin: 0 0 4px;
}

.history-switch {
  display: flex;
  align-items: center;
  gap: 10px;
}

.archive-summary {
  border-color: var(--el-color-primary-light-7);
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
}

.summary-item {
  min-height: 66px;
  padding: 4px 14px;
  border-right: 1px solid var(--el-border-color-lighter);
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.summary-item:last-child {
  border-right: 0;
}

.summary-item b,
.metric-box b {
  font-size: 19px;
}

.allocation-summary {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color-lighter);
}

.archive-chart {
  height: 340px;
}

.trend-chart {
  margin-top: 18px;
}

.accumulation-grid,
.cash-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.metric-box {
  padding: 14px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.milestone-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.milestone-item {
  padding: 14px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.milestone-item.completed {
  border-color: var(--el-color-success-light-5);
  background: var(--el-color-success-light-9);
}

.positive {
  color: var(--el-color-danger);
}

.negative {
  color: var(--el-color-success);
}

@media (max-width: 1199px) {
  .summary-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .milestone-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .page-header,
  .section-header {
    align-items: flex-start;
    flex-direction: column;
  }

  .summary-grid,
  .accumulation-grid,
  .cash-grid,
  .milestone-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
