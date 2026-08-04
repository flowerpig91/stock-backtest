<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import {
  money, percent, label,
  ZONE_LABEL, ZONE_TAG, VALUATION_LABEL, VALUATION_TAG,
  CONFIDENCE_LABEL, MARKET_STATE_LABEL, MARKET_STATE_TAG,
  SIGNAL_TYPE_LABEL, SIGNAL_LEVEL_LABEL, signalLevelTag,
} from '@/utils/format'

const loading = ref(true)
const scanning = ref(false)
const d = ref<any>(null)
const habits = ref<any>(null)
const executions = ref<any[]>([])

const ACTION_LABEL: Record<string, string> = {
  no_action: '今日不操作', keep_base_dca: '执行基础定投', increase_dca: '执行增强定投',
  reduce_dca: '降低投入金额', pause_extra_purchase: '暂停额外加仓',
  pause_purchase: '暂停买入', wait_for_premium: '等待溢价回落',
  consider_otc_fund: '考虑场外基金', rebalance_needed: '停止新增并检查配置',
  reduce_priority: '保留基础定投，降低优先级', target_reached: '最终目标已达到',
}

const POSITION_TAG: Record<string, string> = {
  far_below_target: 'success', below_target: 'success', within_target: 'primary',
  near_upper_limit: 'warning', above_target: 'danger', not_configured: 'info', unknown: 'info',
  far_below_target_amount: 'success', below_target_amount: 'success',
  near_target_amount: 'warning', target_reached: 'primary',
  above_target_amount: 'danger', target_unavailable: 'info',
}

const PREMIUM_STATUS_LABEL: Record<string, string> = {
  insufficient_data: '历史样本不足', historical_low: '历史低位', normal: '正常',
  elevated: '相对偏高', historical_high: '历史高位', extreme: '极端溢价',
  discount: '场内折价', premium_data_invalid: '数据异常',
}

const PLAN_FUNDING_LABEL: Record<string, string> = {
  no_active_plan: '暂无 Active 计划',
  cash_supported: '现有现金可覆盖',
  cash_attention: '现有现金覆盖需关注',
}

function fundingTag(status?: string) {
  if (status === 'healthy' || status === 'cash_supported') return 'success'
  if (status === 'attention' || status === 'cash_attention') return 'warning'
  if (status === 'tight' || status === 'protected' || status === 'overspent') return 'danger'
  return 'info'
}

function ratioText(value: number | null | undefined) {
  return value == null ? '—' : `${(value * 100).toFixed(1)}%`
}

const habitTotal = computed(() => habits.value?.total ?? {})
const executionRate = computed(() => {
  const total = habitTotal.value.scheduled_count ?? 0
  return total ? (habitTotal.value.completed_count ?? 0) / total : null
})
const consecutiveCycles = computed(() => {
  const settled = [...executions.value]
    .filter((row) => row.lifecycle_status !== 'not_started' && row.status !== 'pending')
    .sort((a, b) => b.scheduled_date.localeCompare(a.scheduled_date))
  let count = 0
  for (const row of settled) {
    if (row.status === 'completed' || row.status === 'waited') count += 1
    else break
  }
  return count
})
const currentMonthStatus = computed(() => {
  const month = d.value?.as_of?.slice(0, 7)
  const rows = executions.value.filter((row) => row.scheduled_date.startsWith(month ?? ''))
  if (rows.some((row) => row.status === 'missed')) return '有计划错过'
  if (rows.some((row) => row.status === 'pending')) return '本期待执行'
  if (rows.some((row) => row.status === 'completed')) return '按计划执行'
  if (rows.some((row) => row.status === 'waited')) return '按规则等待'
  return '本月暂无到期计划'
})

async function load() {
  loading.value = true
  try {
    const [dash, discipline, planExecutions] = await Promise.all([
      api.dashboard(), api.discipline('ytd'), api.planExecutions(),
    ])
    d.value = dash
    habits.value = discipline
    executions.value = planExecutions
  } finally {
    loading.value = false
  }
}

async function runScan() {
  scanning.value = true
  try {
    // notify=false：手动点按钮不该顺带发 TG 推送，那是定时任务的职责
    const r = await api.scan(false)
    ElMessage.success(`扫描完成，触发 ${r.signal_count} 条信号`)
    await load()
  } finally {
    scanning.value = false
  }
}

async function markRead(id: number) {
  await api.ackSignal(id, false)
  ElMessage.success('已读')
  await load()
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">今日陪伴</h2>
      <span class="muted">{{ d?.as_of }}</span>
      <el-tag v-if="d?.market_state" :type="MARKET_STATE_TAG[d.market_state.market_state]" effect="dark">
        市场：{{ MARKET_STATE_LABEL[d.market_state.market_state] }}
      </el-tag>
      <span v-if="d?.market_state?.note" class="muted">{{ d.market_state.note }}</span>
      <div style="flex: 1" />
      <el-button @click="$router.push('/market')">市场详情</el-button>
      <el-button :loading="scanning" type="primary" @click="runScan">
        <el-icon><Refresh /></el-icon>&nbsp;立即扫描
      </el-button>
    </div>

    <template v-if="d">
      <!-- 首屏：5 秒内回答资产、现金、计划和是否需要调整 -->
      <el-card shadow="never" class="mb16 investment-summary">
        <template #header>
          <div class="summary-header">
            <div>
              <b>投资状态</b>
              <span class="muted">　先看长期计划是否稳健，再看市场细节</span>
            </div>
            <el-tag :type="d.investment_status.action_level" effect="light">
              {{ d.investment_status.current_action }}
            </el-tag>
          </div>
        </template>
        <el-row :gutter="16">
          <el-col :xs="12" :sm="8" :lg="4">
            <div class="summary-item">
              <span class="muted">总资产</span>
              <b class="summary-value">{{ money(d.asset.total_asset) }}</b>
            </div>
          </el-col>
          <el-col :xs="12" :sm="8" :lg="4">
            <div class="summary-item">
              <span class="muted">股票市值</span>
              <b class="summary-value">{{ money(d.asset.stock_value) }}</b>
              <small class="muted">占总资产 {{ percent(d.asset.equity_ratio) }}</small>
            </div>
          </el-col>
          <el-col :xs="12" :sm="8" :lg="4">
            <div class="summary-item">
              <span class="muted">现金</span>
              <b class="summary-value">{{ money(d.asset.cash) }}</b>
              <small class="muted">现金占比 {{ percent(d.asset.cash_ratio) }}</small>
            </div>
          </el-col>
          <el-col :xs="12" :sm="8" :lg="4">
            <div class="summary-item">
              <span class="muted">当前投资阶段</span>
              <b class="summary-value">{{ d.investment_status.stage }}</b>
              <small class="muted">
                {{ d.funding_status?.cash_reserve?.static_coverage_months != null
                  ? `现金覆盖约${d.funding_status.cash_reserve.static_coverage_months}个月`
                  : '尚未配置有效月度预算' }}
              </small>
            </div>
          </el-col>
          <el-col :xs="12" :sm="8" :lg="4">
            <div class="summary-item">
              <span class="muted">最近一次计划执行</span>
              <template v-if="d.investment_status.latest_execution">
                <b>{{ d.investment_status.latest_execution.name }}</b>
                <small class="muted">
                  {{ d.investment_status.latest_execution.date }} ·
                  {{ d.investment_status.latest_execution.status_label }}
                </small>
              </template>
              <b v-else class="summary-value">暂无记录</b>
            </div>
          </el-col>
          <el-col :xs="12" :sm="8" :lg="4">
            <div class="summary-item action-item">
              <span class="muted">当前建议动作</span>
              <b>{{ d.investment_status.current_action }}</b>
              <small class="muted">不预测涨跌，不自动执行交易</small>
            </div>
          </el-col>
        </el-row>
      </el-card>

      <el-card v-if="d.funding_status" shadow="never" class="mb16 funding-card">
        <template #header>
          <div class="summary-header">
            <div>
              <b>资金状态</b>
              <span class="muted">　现金储备、月度预算和计划需求分别展示</span>
            </div>
            <el-tag :type="fundingTag(d.funding_status.cash_reserve.cash_reserve_status)">
              {{ d.funding_status.cash_reserve.label }}
            </el-tag>
          </div>
        </template>
        <div class="funding-section">
          <div class="funding-section-title">现金储备</div>
          <div class="funding-metrics">
            <div class="funding-item">
              <span class="muted">当前现金</span>
              <b>{{ money(d.funding_status.cash_reserve.current_cash) }}</b>
            </div>
            <div class="funding-item">
              <span class="muted">安全垫</span>
              <b>{{ money(d.funding_status.cash_reserve.min_cash) }}</b>
            </div>
            <div class="funding-item">
              <span class="muted">可投资现金</span>
              <b>{{ money(d.funding_status.cash_reserve.available_cash) }}</b>
            </div>
            <div class="funding-item">
              <span class="muted">投资计划月需求</span>
              <b>{{ d.funding_status.cash_reserve.monthly_investment_demand != null
                ? `${money(d.funding_status.cash_reserve.monthly_investment_demand)} / 月`
                : '暂无计划' }}</b>
            </div>
            <div class="funding-item">
              <span class="muted">静态覆盖</span>
              <b>{{ d.funding_status.cash_reserve.static_coverage_months != null
                ? `${d.funding_status.cash_reserve.static_coverage_months} 个月` : '—' }}</b>
            </div>
          </div>
          <div class="funding-note muted">
            <template v-if="d.funding_status.cash_reserve.static_coverage_months != null">
              <div>
                不计未来入金：按当前active投资计划，可支持约
                {{ d.funding_status.cash_reserve.coverage_without_inflow_months }}个月。
              </div>
              <div v-if="d.funding_status.cash_reserve.planned_monthly_inflow > 0">
                计入每月计划入金
                {{ money(d.funding_status.cash_reserve.planned_monthly_inflow) }}：
                <template v-if="d.funding_status.cash_reserve.planned_inflow_covers_demand">
                  可覆盖月度投资需求，现有可投资现金原则上不被消耗。
                </template>
                <template v-else>
                  现金月净消耗约
                  {{ money(d.funding_status.cash_reserve.net_monthly_cash_use) }}，
                  可支持约
                  {{ d.funding_status.cash_reserve.coverage_with_inflow_months }}个月。
                </template>
              </div>
              <div v-else>计入计划入金：本月尚未配置有效入金计划。</div>
            </template>
            <template v-else>
              启用投资计划后，可计算当前现金储备的静态覆盖周期。
            </template>
          </div>
        </div>

        <div class="funding-section monthly-plan-section">
          <div class="funding-section-title">
            本月资金安排
            <el-tag size="small"
                    :type="fundingTag(d.funding_status.plan_demand.plan_funding_status)">
              {{ label(PLAN_FUNDING_LABEL, d.funding_status.plan_demand.plan_funding_status) }}
            </el-tag>
          </div>
          <div class="plan-metrics">
            <div class="funding-item">
              <span class="muted">计划入金</span>
              <b>{{ d.funding_status.monthly_budget.configured
                ? money(d.funding_status.monthly_budget.planned_amount) : '未配置' }}</b>
            </div>
            <div class="funding-item">
              <span class="muted">计划理论需求</span>
              <b>{{ money(d.funding_status.plan_demand.monthly_amount) }}</b>
            </div>
            <div class="funding-item">
              <span class="muted">现有现金覆盖</span>
              <b>{{ ratioText(d.funding_status.plan_demand.funding_ratio) }}</b>
            </div>
            <div class="funding-item">
              <span class="muted">资金状态</span>
              <b>{{ label(PLAN_FUNDING_LABEL, d.funding_status.plan_demand.plan_funding_status) }}</b>
            </div>
          </div>
          <div class="funding-note muted">
            入金计划表示向投资账户补充的资金，不是ETF投资上限；投资建议仍按计划、
            市场规则和账户现有现金生成。
          </div>
        </div>

        <el-collapse class="funding-analysis">
          <el-collapse-item name="funding-analysis">
            <template #title>
              <div class="analysis-title">
                <b>资金分析</b>
                <span class="muted">展开查看现金压力测试、投入路径模拟和历史投入参考</span>
              </div>
            </template>
            <div class="analysis-item">
              <b>当前资产配置</b>
              <span class="muted">
                现金 {{ percent(d.asset.cash_ratio) }} ·
                投资资产 {{ percent(d.asset.equity_ratio) }}
              </span>
            </div>
            <div v-if="d.funding_status.cash_reserve.asset_allocation_projection"
                 class="cash-projection">
              <div class="funding-section-title">资金路径模拟</div>
              <div class="simulation-grid">
                <div class="simulation-card">
                  <b>当前现金模拟</b>
                  <small class="muted">无新增资金，仅消耗当前现金</small>
                  <p class="simulation-assumption">
                    {{ d.funding_status.cash_reserve.asset_allocation_projection.cash_only_simulation.assumption }}
                  </p>
                  <div class="simulation-row">
                    <span class="muted">覆盖周期</span>
                    <b>{{ d.funding_status.cash_reserve.asset_allocation_projection.cash_only_simulation.months }}个月</b>
                  </div>
                  <div class="simulation-row">
                    <span class="muted">现金</span>
                    <b>{{ money(d.funding_status.cash_reserve.asset_allocation_projection.cash_only_simulation.cash_after_period) }}</b>
                  </div>
                  <div class="simulation-row">
                    <span class="muted">投资资产</span>
                    <b>{{ money(d.funding_status.cash_reserve.asset_allocation_projection.cash_only_simulation.investment_after_period) }}</b>
                  </div>
                  <div class="simulation-total muted">
                    总资产 {{ money(d.funding_status.cash_reserve.asset_allocation_projection.cash_only_simulation.total_assets) }}
                  </div>
                </div>
                <div class="simulation-card">
                  <b>持续投入模拟</b>
                  <small class="muted">按固定观察周期计算，预算变化会反映到新增投资</small>
                  <p class="simulation-assumption">
                    {{ d.funding_status.cash_reserve.asset_allocation_projection.continuous_investment_simulation.assumption }}
                  </p>
                  <div class="simulation-row">
                    <span class="muted">固定观察周期</span>
                    <b>{{ d.funding_status.cash_reserve.asset_allocation_projection.continuous_investment_simulation.months }}个月</b>
                  </div>
                  <div class="simulation-row">
                    <span class="muted">新增投资</span>
                    <b>{{ money(d.funding_status.cash_reserve.asset_allocation_projection.continuous_investment_simulation.additional_investment) }}</b>
                  </div>
                  <div class="simulation-row">
                    <span class="muted">计划入金</span>
                    <b>{{ money(d.funding_status.cash_reserve.asset_allocation_projection.continuous_investment_simulation.planned_inflow) }}</b>
                  </div>
                  <div class="simulation-row">
                    <span class="muted">现金</span>
                    <b>{{ money(d.funding_status.cash_reserve.asset_allocation_projection.continuous_investment_simulation.cash_after_period) }}</b>
                  </div>
                  <div class="simulation-row">
                    <span class="muted">投资资产</span>
                    <b>{{ money(d.funding_status.cash_reserve.asset_allocation_projection.continuous_investment_simulation.investment_after_period) }}</b>
                  </div>
                  <div class="simulation-total muted">
                    总资产 {{ money(d.funding_status.cash_reserve.asset_allocation_projection.continuous_investment_simulation.total_assets) }}
                  </div>
                </div>
              </div>
            </div>
            <div class="analysis-item">
              <b>历史投入参考</b>
              <span class="muted">
                近 {{ d.funding_status.historical_reference.months }} 个月平均实际计划投入
                {{ money(d.funding_status.historical_reference.average_actual_investment) }}
              </span>
            </div>
            <div class="analysis-item">
              <b>未来资金规划</b>
              <span class="muted">后续扩展</span>
            </div>
          </el-collapse-item>
        </el-collapse>
      </el-card>

      <!-- 投资习惯：先看长期执行，再看当日行情 -->
      <el-card shadow="never" class="mb16 habit-card">
        <template #header>
          <div>
            <b>投资习惯</b>
            <span class="muted">　关注长期执行事实，不按点击次数或交易笔数评分</span>
          </div>
        </template>
        <el-row :gutter="16">
          <el-col :span="6">
            <el-statistic title="定投执行"
                          :value="habitTotal.completed_count ?? 0"
                          :suffix="` / ${habitTotal.scheduled_count ?? 0}`" />
            <div class="muted">{{ executionRate == null ? '待形成记录' : percent(executionRate) }}</div>
          </el-col>
          <el-col :span="6">
            <el-statistic title="资金投入" :value="habitTotal.actual_amount ?? 0" :precision="0" />
            <div class="muted">
              计划 {{ money(habitTotal.planned_amount ?? 0) }} ·
              {{ percent(habitTotal.amount_completion_rate) }}
            </div>
          </el-col>
          <el-col :span="6">
            <el-statistic title="连续投资" :value="consecutiveCycles" suffix=" 个周期" />
            <div class="muted">规则等待不会中断连续记录</div>
          </el-col>
          <el-col :span="6">
            <div class="el-statistic">
              <div class="el-statistic__head">本月状态</div>
              <div class="el-statistic__content">
                <span class="el-statistic__number habit-status">{{ currentMonthStatus }}</span>
              </div>
            </div>
            <div class="muted">
              待执行 {{ habitTotal.pending ?? 0 }} · 错过 {{ habitTotal.missed ?? 0 }}
              · 统计从首次执行开始
            </div>
          </el-col>
        </el-row>
      </el-card>

      <!-- 今日投资指南：统一解释“为什么是这个动作” -->
      <el-card v-if="d.investment_guide" shadow="never" class="mb16 guide-card">
        <template #header>
          <div class="guide-header">
            <div>
              <b>今日投资指南</b>
              <span class="muted">　{{ d.investment_guide.date }}</span>
            </div>
            <el-tag type="warning" effect="light">🟡 {{ d.investment_guide.market_label }}</el-tag>
          </div>
        </template>

        <el-row :gutter="12" class="guide-summary">
          <el-col :span="6">
            <div class="guide-summary-item">
              <span class="muted">本期定投</span><b>{{ d.investment_guide.regular_action }}</b>
            </div>
          </el-col>
          <el-col :span="6">
            <div class="guide-summary-item">
              <span class="muted">定投增强</span><b>{{ d.investment_guide.extra_action }}</b>
            </div>
          </el-col>
          <el-col :span="6">
            <div class="guide-summary-item">
              <span class="muted">现金储备</span>
              <b>{{ d.investment_guide.cash_status }} · {{ percent(d.investment_guide.cash_ratio) }}</b>
            </div>
          </el-col>
          <el-col :span="6">
            <div class="guide-summary-item">
              <span class="muted">溢价风险</span><b>{{ d.investment_guide.premium_action }}</b>
            </div>
          </el-col>
        </el-row>

        <div class="guide-section-title">当前规则匹配</div>
        <el-collapse class="guide-rules">
          <el-collapse-item v-for="item in d.investment_guide.items" :key="item.code"
                            :name="item.code">
            <template #title>
              <div class="guide-rule-title">
                <b>{{ item.name }}</b><span class="muted">{{ item.code }}</span>
                <el-tag :type="ZONE_TAG[item.zone] ?? 'info'" size="small">
                  市场 · {{ item.zone_label }}
                </el-tag>
                <el-tag :type="POSITION_TAG[item.position_status] ?? 'info'" size="small" effect="plain">
                  仓位 · {{ item.position_status_label }}
                </el-tag>
                <span v-if="item.premium_analysis && item.premium_rate != null" class="muted">
                  溢价 {{ item.premium_rate }}% · {{ item.premium_analysis.absolute_label }} ·
                  历史{{ item.premium_analysis.percentile != null ? item.premium_analysis.percentile + '%分位' : '样本不足' }} ·
                  {{ PREMIUM_STATUS_LABEL[item.premium_analysis.final_status] ?? item.premium_analysis.final_status }}
                </span>
                <el-tag v-if="item.using_previous_report" size="small" type="info" effect="plain">
                  数据截至 {{ item.report_date }}
                </el-tag>
                <b class="guide-execution" :class="item.premium_paused ? 'pnl-down' : ''">
                  <template v-if="item.execution_status === '已执行'">
                    已完成 {{ money(item.actual_amount) }}
                  </template>
                  <template v-else-if="item.execution_status === '按规则等待'">
                    按规则等待
                  </template>
                  <template v-else>
                    {{ ACTION_LABEL[item.action] ?? item.action }}
                    <template v-if="item.suggested_amount > 0">
                      {{ money(item.suggested_amount) }}
                    </template>
                  </template>
                </b>
              </div>
            </template>
            <div class="guide-reasons">
              <el-row :gutter="12" class="guide-layers">
                <el-col :span="8">
                  <div class="guide-layer">
                    <span class="muted">第一层 · 市场状态</span>
                    <b>{{ item.zone_label }}</b>
                    <span>距52周高点 {{ item.pct_from_high != null ? item.pct_from_high + '%' : '—' }}</span>
                    <span>市场原始倍率 ×{{ item.market_multiplier }}</span>
                  </div>
                </el-col>
                <el-col :span="8">
                  <div class="guide-layer">
                    <span class="muted">第二层 · 权益内部配置</span>
                    <b>{{ item.position_status_label }}</b>
                    <span>权益内部当前 {{ ratioText(item.current_equity_ratio) }}</span>
                    <span>占总资产 {{ ratioText(item.current_total_ratio) }}</span>
                    <span v-if="item.target_completion_ratio != null">
                      最终目标完成率 {{ ratioText(item.target_completion_ratio) }}
                    </span>
                    <span v-if="item.target_total_amount != null">
                      当前 {{ money(item.current_market_value) }} / 目标 {{ money(item.target_total_amount) }}
                    </span>
                    <span v-if="item.position_status !== 'not_configured'">
                      目标 {{ ratioText(item.target_position_min) }}～{{ ratioText(item.target_position_max) }}
                    </span>
                    <span v-else>请在资产配置页设置目标上下限</span>
                  </div>
                </el-col>
                <el-col :span="8">
                  <div class="guide-layer guide-final">
                    <span class="muted">第三层 · 最终执行</span>
                    <b>{{ ACTION_LABEL[item.action] ?? item.action }}</b>
                    <span>最终倍率 ×{{ item.final_multiplier }}</span>
                    <span>建议金额 {{ money(item.suggested_amount) }}</span>
                  </div>
                </el-col>
              </el-row>
              <div class="muted" style="margin-top: 10px">今天为什么这样建议？</div>
              <div v-for="reason in item.reasons" :key="reason">✓ {{ reason }}</div>
              <div v-if="item.premium_analysis && item.premium_analysis.sample_count" class="guide-explanation">
                溢价详情：{{ item.premium_analysis.lookback_days }}日样本
                {{ item.premium_analysis.sample_count }} 个，
                中位数 {{ item.premium_analysis.median }}%，P75 {{ item.premium_analysis.p75 }}%，
                P90 {{ item.premium_analysis.p90 }}%。这里只判断场内价格相对净值的偏离，
                不代表指数本身低估。
              </div>
              <div v-if="item.premium_analysis" class="guide-explanation">
                溢价判断：{{ item.premium_analysis.explanation }}（绝对水平权重70%，历史位置权重30%）
              </div>
              <div class="guide-explanation">综合：{{ item.explanation }}</div>
              <div v-if="item.reason_codes?.length" class="muted">
                规则代码：{{ item.reason_codes.join(' · ') }}
              </div>
              <div class="guide-next">下一触发条件：{{ item.next_trigger }}</div>
            </div>
          </el-collapse-item>
        </el-collapse>
        <div class="disclaimer guide-disclaimer">
          指南只解释已配置规则的匹配结果，不预测涨跌，也不会自动执行交易。
        </div>
      </el-card>

      <el-row :gutter="16" class="mb16">
        <!-- 今日定投计划 -->
        <el-col :span="24">
          <el-card shadow="never" style="height: 100%">
            <template #header>
              <span>今日定投计划</span>
              <span class="muted">　系统只做展示与建议，不代替券商执行</span>
            </template>
            <el-table :data="d.today_plan" size="small" empty-text="今天没有启用的定投计划">
              <el-table-column prop="name" label="标的" min-width="130">
                <template #default="{ row }">
                  {{ row.name }}<span class="muted">　{{ row.code }}</span>
                </template>
              </el-table-column>
              <el-table-column label="计划金额" width="140" align="right">
                <template #default="{ row }">
                  <span v-if="row.boosted" class="muted" style="text-decoration: line-through">
                    {{ money(row.normal_amount) }}
                  </span>
                  <b>　{{ money(row.amount) }}</b>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="100">
                <template #default="{ row }">
                  <el-tag :type="row.status === '已执行' ? 'success'
                    : row.status === '待执行' ? 'warning' : 'info'" size="small">
                    {{ row.status }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="reason" label="说明" min-width="220">
                <template #default="{ row }">
                  <span class="muted">{{ row.reason || '—' }}</span>
                </template>
              </el-table-column>
            </el-table>
          </el-card>
        </el-col>
      </el-row>

      <!-- 今日状态卡 -->
      <el-card shadow="never" class="mb16">
        <template #header>
          <span>今日状态卡</span>
          <span class="muted">　描述当前环境是什么，不是"建议你做什么"</span>
        </template>
        <el-row :gutter="12">
          <el-col v-for="c in d.status_cards" :key="c.code" :span="6">
            <el-card shadow="hover" style="height: 100%">
              <div style="display: flex; align-items: center; gap: 6px; margin-bottom: 8px">
                <b>{{ c.name }}</b><span class="muted">{{ c.code }}</span>
              </div>
              <el-space wrap size="small" style="margin-bottom: 8px">
                <el-tag :type="ZONE_TAG[c.position_zone]" size="small">
                  {{ ZONE_LABEL[c.position_zone] }}
                </el-tag>
                <el-tooltip v-if="c.valuation_status === 'unavailable'" :content="c.valuation_note">
                  <el-tag type="info" size="small">估值不可用</el-tag>
                </el-tooltip>
                <el-tag v-else :type="VALUATION_TAG[c.valuation_status]" size="small">
                  估值{{ VALUATION_LABEL[c.valuation_status] }}
                </el-tag>
                <el-tag type="info" size="small" effect="plain">
                  置信度 {{ CONFIDENCE_LABEL[c.confidence] }}
                </el-tag>
              </el-space>
              <ul class="muted" style="margin: 0 0 8px; padding-left: 18px; line-height: 1.7">
                <li v-for="(r, i) in c.reason" :key="i">{{ r }}</li>
              </ul>
              <div style="font-size: 13px">参考：{{ c.reference }}</div>
            </el-card>
          </el-col>
        </el-row>
      </el-card>

      <!-- 最近信号 -->
      <el-card shadow="never">
        <template #header>
          <span>最近信号</span>
          <span class="muted">　市场事实仅供查看，不是每天必须处理的任务</span>
        </template>
        <el-table :data="d.signals" size="small" empty-text="暂无信号">
          <el-table-column prop="ts" label="时间" width="160" />
          <el-table-column prop="code" label="代码" width="90" />
          <el-table-column label="类型" width="90">
            <template #default="{ row }">{{ label(SIGNAL_TYPE_LABEL, row.signal_type) }}</template>
          </el-table-column>
          <el-table-column label="等级" width="100">
            <template #default="{ row }">
              <el-tag size="small" :type="signalLevelTag(row.level)">
                {{ label(SIGNAL_LEVEL_LABEL, row.level) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="signal_value" label="触发值" width="90" align="right">
            <template #default="{ row }">{{ row.signal_value ?? '—' }}</template>
          </el-table-column>
          <el-table-column prop="reason" label="原因" min-width="300" />
          <el-table-column label="阅读" width="100">
            <template #default="{ row }">
              <el-tag v-if="row.viewed_at || row.handled_at" type="info" size="small">已读</el-tag>
              <el-button v-else link type="primary" size="small" @click="markRead(row.id)">
                标记已读
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.asset-col {
  display: flex;
}

.asset-card {
  width: 100%;
}

.investment-summary {
  border-color: var(--el-color-primary-light-7);
}

.funding-card {
  border-color: var(--el-color-success-light-7);
}

.funding-item {
  min-height: 54px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.funding-metrics {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 16px;
}

.plan-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}

.funding-section + .funding-section {
  margin-top: 16px;
}

.funding-section-title {
  margin-bottom: 14px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 8px;
}

.funding-note {
  margin-top: 10px;
  font-size: 12px;
}

.monthly-plan-section {
  margin-top: 20px;
  padding-top: 18px;
  border-top: 1px solid var(--el-border-color-lighter);
}

.funding-analysis {
  margin-top: 18px;
  border-top: 1px solid var(--el-border-color-lighter);
}

.analysis-item {
  padding: 12px 2px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-top: 1px solid var(--el-border-color-lighter);
}

.analysis-title {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 12px;
}

.analysis-title .muted {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}

.cash-projection {
  margin-bottom: 14px;
  padding: 14px;
  border: 1px dashed var(--el-border-color);
  border-radius: 6px;
  background: var(--el-fill-color-lighter);
}

.cash-projection .funding-section-title {
  margin-bottom: 4px;
}

.simulation-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.simulation-card {
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  background: var(--el-bg-color);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.simulation-assumption {
  min-height: 36px;
  margin: 2px 0 6px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.simulation-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}

.simulation-total {
  margin-top: 4px;
  padding-top: 8px;
  border-top: 1px solid var(--el-border-color-lighter);
  font-size: 12px;
}

@media (max-width: 767px) {
  .funding-metrics,
  .plan-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .simulation-grid {
    grid-template-columns: 1fr;
  }
}

@media (min-width: 768px) and (max-width: 1199px) {
  .funding-metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

.summary-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.summary-item {
  min-height: 92px;
  padding: 4px 12px;
  border-right: 1px solid var(--el-border-color-lighter);
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.summary-value {
  font-size: 23px;
  line-height: 1.2;
}

.action-item {
  border-right: 0;
}

.habit-card {
  border-color: #d9ecff;
}

.habit-status {
  font-size: 24px;
}

.guide-header,
.guide-rule-title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.guide-header {
  justify-content: space-between;
}

.guide-summary {
  margin-bottom: 18px;
}

.guide-summary-item {
  min-height: 68px;
  padding: 12px 14px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  box-sizing: border-box;
}

.guide-section-title {
  font-weight: 600;
  margin-bottom: 6px;
}

.guide-rule-title {
  width: 100%;
  min-width: 0;
}

.guide-execution {
  margin-left: auto;
  margin-right: 12px;
  font-size: 13px;
}

.guide-reasons {
  padding: 2px 14px 10px;
  line-height: 1.9;
  font-size: 13px;
}

.guide-layers {
  margin-bottom: 12px;
}

.guide-layer {
  min-height: 104px;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  box-sizing: border-box;
}

.guide-final {
  background: var(--el-fill-color-light);
}

.guide-explanation {
  margin-top: 8px;
  padding: 8px 10px;
  border-left: 3px solid var(--el-color-primary);
  background: var(--el-fill-color-light);
}

.guide-next {
  margin-top: 6px;
  color: var(--el-color-primary);
}

.guide-disclaimer {
  margin-top: 12px;
}
</style>
