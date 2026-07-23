<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import AssetCurve from '@/components/AssetCurve.vue'
import {
  money, signedMoney, percent, signedPercent, pnlClass, label,
  ZONE_LABEL, ZONE_TAG, VALUATION_LABEL, VALUATION_TAG,
  CONFIDENCE_LABEL, MARKET_STATE_LABEL, MARKET_STATE_TAG,
  SIGNAL_TYPE_LABEL, SIGNAL_LEVEL_LABEL, signalLevelTag,
} from '@/utils/format'

const loading = ref(true)
const scanning = ref(false)
const d = ref<any>(null)
const snapshots = ref<any[]>([])

const STATUS_DIMS = [
  { key: 'cash_safety', label: '资金安全' },
  { key: 'discipline', label: '执行纪律' },
  { key: 'risk_exposure', label: '风险暴露' },
  { key: 'allocation_fit', label: '配置合理' },
]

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

function ratioText(value: number | null | undefined) {
  return value == null ? '—' : `${(value * 100).toFixed(1)}%`
}

async function load() {
  loading.value = true
  try {
    const [dash, snaps] = await Promise.all([api.dashboard(), api.snapshots(180)])
    d.value = dash
    snapshots.value = snaps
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

async function ack(id: number, handled: boolean) {
  await api.ackSignal(id, handled)
  ElMessage.success(handled ? '已标记处理' : '已标记查看')
  await load()
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">仪表盘</h2>
      <span class="muted">{{ d?.as_of }}</span>
      <el-tag v-if="d?.market_state" :type="MARKET_STATE_TAG[d.market_state.market_state]" effect="dark">
        市场：{{ MARKET_STATE_LABEL[d.market_state.market_state] }}
      </el-tag>
      <span v-if="d?.market_state?.note" class="muted">{{ d.market_state.note }}</span>
      <div style="flex: 1" />
      <el-button :loading="scanning" type="primary" @click="runScan">
        <el-icon><Refresh /></el-icon>&nbsp;立即扫描
      </el-button>
    </div>

    <template v-if="d">
      <!-- 资产总览 -->
      <el-row :gutter="16" class="mb16">
        <el-col :span="6" class="asset-col">
          <el-card shadow="never" class="asset-card">
            <el-statistic title="总资产" :value="d.asset.total_asset" :precision="0" />
          </el-card>
        </el-col>
        <el-col :span="6" class="asset-col">
          <el-card shadow="never" class="asset-card">
            <el-statistic title="股票市值" :value="d.asset.stock_value" :precision="0" />
            <div class="muted">总资产权益占比 {{ percent(d.asset.equity_ratio) }}</div>
          </el-card>
        </el-col>
        <el-col :span="6" class="asset-col">
          <el-card shadow="never" class="asset-card">
            <el-statistic title="现金" :value="d.asset.cash" :precision="0" />
            <div class="muted">{{ d.cash.emoji }} {{ d.cash.label }}</div>
          </el-card>
        </el-col>
        <el-col :span="6" class="asset-col">
          <el-card shadow="never" class="asset-card">
            <div class="el-statistic">
              <div class="el-statistic__head">浮动盈亏</div>
              <div class="el-statistic__content">
                <span class="el-statistic__number" :class="pnlClass(d.asset.total_profit_loss)">
                  {{ signedMoney(d.asset.total_profit_loss) }}
                </span>
              </div>
            </div>
            <div class="muted" :class="pnlClass(d.asset.total_profit_rate)">
              {{ signedPercent(d.asset.total_profit_rate) }}
            </div>
          </el-card>
        </el-col>
      </el-row>

      <!-- 现金流计划 -->
      <el-alert
        v-if="d.cash_plan?.status && d.cash_plan.status !== 'unconfigured'"
        class="mb16"
        :closable="false"
        :type="d.cash_plan.status === 'sufficient' ? 'success'
          : d.cash_plan.status === 'tight' ? 'warning' : 'error'"
        :title="`现金流计划：${d.cash_plan.label}`"
        :description="d.cash_plan.action"
        show-icon
      />
      <el-alert
        v-else
        class="mb16" type="info" :closable="false" show-icon
        title="尚未配置现金流计划"
        description="设置安全垫下限 / 月度投入 / 前瞻月数后，可提前知道按当前节奏投下去安全垫还能撑多久。"
      />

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
                  {{ ACTION_LABEL[item.action] ?? item.action }}
                  <template v-if="item.suggested_amount > 0"> {{ money(item.suggested_amount) }}</template>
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
        <!-- 投资状态四维 -->
        <el-col :span="8">
          <el-card shadow="never" style="height: 100%">
            <template #header>
              <span>投资状态</span>
              <span class="muted">　四个维度独立展示，不做总分</span>
            </template>
            <div v-for="dim in STATUS_DIMS" :key="dim.key"
                 style="display: flex; align-items: center; margin-bottom: 10px">
              <span style="width: 76px">{{ dim.label }}</span>
              <el-rate :model-value="d.investment_status[dim.key]" disabled size="small" />
            </div>
            <el-divider style="margin: 12px 0" />
            <div class="disclaimer">
              {{ d.wealth_glance.disclaimer }}<br />
              按当前节奏 10 年后约 <b>{{ money(d.wealth_glance.ten_year) }}</b>
              <template v-if="d.wealth_glance.next_milestone">
                ，下一里程碑
                {{ d.wealth_glance.next_milestone.target / 10000 }}万 预计
                {{ d.wealth_glance.next_milestone.year }} 年
              </template>
            </div>
          </el-card>
        </el-col>

        <!-- 今日定投计划 -->
        <el-col :span="16">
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
                  <el-tag :type="row.status === '待执行' ? 'success' : 'warning'" size="small">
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

      <!-- 资产曲线 -->
      <el-card shadow="never" class="mb16">
        <template #header>资产曲线与最大回撤</template>
        <AssetCurve :snapshots="snapshots" />
      </el-card>

      <!-- 最近信号 -->
      <el-card shadow="never">
        <template #header>
          <span>最近信号</span>
          <span class="muted">　标记"已处理"后，复盘时才知道这条提醒有没有落实</span>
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
          <el-table-column label="确认" width="150">
            <template #default="{ row }">
              <el-tag v-if="row.handled_at" type="success" size="small">已处理</el-tag>
              <template v-else>
                <el-button link size="small" @click="ack(row.id, false)"
                           :disabled="!!row.viewed_at">
                  {{ row.viewed_at ? '已查看' : '标记查看' }}
                </el-button>
                <el-button link type="primary" size="small" @click="ack(row.id, true)">
                  标记处理
                </el-button>
              </template>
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
