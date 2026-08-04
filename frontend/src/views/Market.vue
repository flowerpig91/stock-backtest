<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { LineChart, BarChart } from 'echarts/charts'
import {
  GridComponent, TooltipComponent, LegendComponent, MarkLineComponent, DataZoomComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { api } from '@/api'
import {
  money, percent, label, ZONE_LABEL, ZONE_TAG, VALUATION_LABEL, VALUATION_TAG,
  ATTENTION_LABEL, SIGNAL_TYPE_LABEL, SIGNAL_LEVEL_LABEL, signalLevelTag,
  MARKET_STATE_LABEL, MARKET_STATE_TAG,
} from '@/utils/format'

use([LineChart, BarChart, GridComponent, TooltipComponent, LegendComponent,
     MarkLineComponent, DataZoomComponent, CanvasRenderer])

const loading = ref(true)
const tab = ref('report')
const reports = ref<any[]>([])
const signals = ref<any[]>([])
const marketState = ref<any>(null)
const watchlist = ref<any[]>([])
const review = ref<any>(null)
const reviewTrades = ref<any[]>([])
const reviewLoading = ref(false)
const now = new Date()
const reviewMonth = ref(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`)

const selectedCode = ref('')
const rangeMetrics = ref<any[]>([])
const premium = ref<any>(null)
const premiumBackfilling = ref(false)
const selectedWatch = computed(() => watchlist.value.find((w: any) => w.code === selectedCode.value))
const selectedIsQdii = computed(() => !!selectedWatch.value?.qdii)

const RANGE_TYPES = [
  { value: '60d', label: '60天（短期情绪）' },
  { value: '120d', label: '120天（中期趋势）' },
  { value: '250d', label: '250天（长期位置）' },
  { value: '52w', label: '52周（长期锚点）' },
]

const PREMIUM_STATUS_TEXT: Record<string, string> = {
  insufficient_data: '历史样本不足', historical_low: '历史低位', normal: '正常区间',
  elevated: '相对偏高', historical_high: '历史高位', extreme: '极端溢价',
  discount: '场内折价', premium_data_invalid: '数据异常',
}

const CASH_SOURCE_LABEL: Record<string, string> = {
  historical_cash: '期初结转',
  deposit: '入金',
  income: '收入',
  transfer_in: '账户转入',
}

async function load() {
  loading.value = true
  try {
    const [r, s, m, w, rv, trades] = await Promise.all([
      api.dailyReport(30), api.signals(100), api.marketState(),
      api.watchlist(), api.monthlyReview(now.getFullYear(), now.getMonth() + 1), api.trades(),
    ])
    reports.value = r
    signals.value = s
    marketState.value = m
    watchlist.value = w
    review.value = rv
    reviewTrades.value = trades
    if (!selectedCode.value && w.length) selectedCode.value = w[0].code
  } finally {
    loading.value = false
  }
}

async function loadReview(value: string | null) {
  if (!value) return
  const [year, month] = value.split('-').map(Number)
  reviewLoading.value = true
  try {
    const [monthly, trades] = await Promise.all([api.monthlyReview(year, month), api.trades()])
    review.value = monthly
    reviewTrades.value = trades
  } finally {
    reviewLoading.value = false
  }
}

const disableFutureMonth = (d: Date) =>
  d.getFullYear() > now.getFullYear()
  || (d.getFullYear() === now.getFullYear() && d.getMonth() > now.getMonth())

const monthlyBehavior = computed(() => {
  const month = reviewMonth.value
  const rows = reviewTrades.value.filter((row: any) => row.date?.startsWith(month))
  const scheduledPlans = new Set(
    rows.filter((row: any) => row.execution_type === 'scheduled_dca' && row.plan_execution_id)
      .map((row: any) => row.plan_execution_id),
  )
  return {
    scheduled: scheduledPlans.size,
    manual: rows.filter((row: any) => row.execution_type === 'manual_buy').length,
    rebalance: rows.filter((row: any) => row.execution_type === 'rebalance').length,
  }
})

const capacityTag = computed(() => ({
  healthy: 'success',
  attention: 'warning',
  insufficient: 'danger',
  unconfigured: 'info',
}[review.value?.investment_capacity?.status] ?? 'info'))

function signedCash(value: number | null | undefined) {
  if (value == null) return '—'
  return `${value >= 0 ? '+' : '-'}${money(Math.abs(value))}`
}

async function loadDetail(code: string) {
  if (!code) return
  const [rm, pm] = await Promise.all([
    api.rangeMetrics(code),
    api.premiumHistory(code, 365).catch(() => null),
  ])
  rangeMetrics.value = rm
  premium.value = pm
}

async function backfillPremium(days = 183) {
  if (!selectedCode.value) return
  premiumBackfilling.value = true
  try {
    const result = await api.backfillPremium(selectedCode.value, days)
    ElMessage.success(selectedIsQdii.value
      ? `已回补 ${result.written} 个溢价和净值样本`
      : `已回补 ${result.written} 个单位净值样本`)
    await loadDetail(selectedCode.value)
  } finally {
    premiumBackfilling.value = false
  }
}

watch(selectedCode, (c) => loadDetail(c))

/** 今日各周期位置对比：同一只标的在不同时间尺度上的位置往往差别很大 */
const latestByType = computed(() => {
  const out: Record<string, any> = {}
  for (const r of rangeMetrics.value) {
    if (!out[r.range_type] || r.date > out[r.range_type].date) out[r.range_type] = r
  }
  return out
})

const positionOption = computed(() => {
  const types = RANGE_TYPES.map((t) => t.value)
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => v + '%' },
    grid: { left: 60, right: 30, top: 20, bottom: 40 },
    xAxis: { type: 'category', data: RANGE_TYPES.map((t) => t.value) },
    yAxis: { type: 'value', min: 0, max: 100, name: '区间位置',
      axisLabel: { formatter: '{value}%' } },
    series: [{
      type: 'bar', barWidth: '45%',
      data: types.map((t) => latestByType.value[t]?.position_pct ?? null),
      itemStyle: {
        color: (p: any) => (p.value >= 70 ? '#f56c6c' : p.value >= 40 ? '#409eff'
          : p.value >= 15 ? '#e6a23c' : '#67c23a'),
      },
      label: { show: true, position: 'top', formatter: '{c}%' },
    }],
  }
})

const premiumOption = computed(() => {
  const h = premium.value?.history ?? []
  const isQdii = selectedIsQdii.value
  const nav = h.map((x: any) => x.nav_reference ?? x.unit_nav ?? x.iopv ?? null)
  const navSeriesName = isQdii ? '净值参考' : '单位净值'
  return {
    tooltip: {
      trigger: 'axis',
      formatter: (items: any[]) => {
        if (!items?.length) return ''
        const lines = [items[0].axisValue]
        for (const item of items) {
          if (item.value == null) continue
          const row = h[item.dataIndex]
          const name = item.seriesName === navSeriesName
            ? (row?.nav_reference_label ?? navSeriesName)
            : item.seriesName
          lines.push(`${item.marker}${name}：${Number(item.value).toFixed(item.seriesName === '溢价率' ? 2 : 4)}${item.seriesName === '溢价率' ? '%' : ''}`)
        }
        return lines.join('<br/>')
      },
    },
    legend: { data: isQdii ? ['溢价率', navSeriesName] : [navSeriesName], top: 0 },
    grid: { left: 60, right: 62, top: 42, bottom: 50 },
    xAxis: { type: 'category', data: h.map((x: any) => x.date) },
    yAxis: isQdii ? [
      { type: 'value', name: '溢价率', axisLabel: { formatter: '{value}%' } },
      { type: 'value', name: '净值参考', scale: true, axisLabel: { formatter: '{value}' } },
    ] : [{ type: 'value', name: '单位净值', scale: true, axisLabel: { formatter: '{value}' } }],
    dataZoom: [{ type: 'inside' }],
    series: isQdii ? [
      {
        name: '溢价率', type: 'line', smooth: true, yAxisIndex: 0,
        showSymbol: h.length <= 1, symbolSize: h.length <= 1 ? 9 : 4,
        data: h.map((x: any) => x.premium_pct),
        markLine: premium.value?.avg_pct != null ? {
          silent: true, symbol: 'none',
          data: [{ yAxis: premium.value.avg_pct, name: '近一年均值',
            label: { formatter: `均值 ${premium.value.avg_pct}%` } }],
        } : undefined,
      },
      {
        name: navSeriesName, type: 'line', smooth: true, yAxisIndex: 1,
        showSymbol: h.length <= 1, symbolSize: h.length <= 1 ? 9 : 3,
        data: nav, connectNulls: false,
        lineStyle: { color: '#67c23a' }, itemStyle: { color: '#67c23a' },
      },
    ] : [{
      name: navSeriesName, type: 'line', smooth: true, yAxisIndex: 0,
      showSymbol: h.length <= 1, symbolSize: h.length <= 1 ? 9 : 3,
      data: nav, lineStyle: { color: '#67c23a' }, itemStyle: { color: '#67c23a' },
    }],
  }
})

async function markRead(id: number) {
  await api.ackSignal(id, false)
  ElMessage.success('已读')
  signals.value = await api.signals(100)
}

onMounted(async () => {
  await load()
  await loadDetail(selectedCode.value)
})
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">市场监控</h2>
      <el-tag v-if="marketState" :type="MARKET_STATE_TAG[marketState.market_state]" effect="dark">
        市场：{{ MARKET_STATE_LABEL[marketState.market_state] }}
      </el-tag>
      <span v-if="marketState?.note" class="muted">{{ marketState.note }}</span>
    </div>

    <el-tabs v-model="tab">
      <!-- 每日位置报表 -->
      <el-tab-pane label="每日位置报表" name="report">
        <el-table :data="reports" size="small" max-height="560" empty-text="暂无数据">
          <el-table-column prop="date" label="日期" width="110" fixed />
          <el-table-column prop="code" label="代码" width="90" />
          <el-table-column prop="name" label="名称" min-width="130" />
          <el-table-column label="当日价" width="95" align="right">
            <template #default="{ row }">
              <span v-if="row.price_status === 'ok'">{{ row.current_price?.toFixed(4) }}</span>
              <el-tag v-else type="info" size="small">缺价</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="短期位置" width="105" align="right">
            <template #default="{ row }">
              {{ row.pct_from_high_60d != null ? row.pct_from_high_60d + '%' : '—' }}
            </template>
          </el-table-column>
          <el-table-column label="中期位置" width="105" align="right">
            <template #default="{ row }">
              {{ row.pct_from_high_120d != null ? row.pct_from_high_120d + '%' : '—' }}
            </template>
          </el-table-column>
          <el-table-column label="长期位置" width="105" align="right">
            <template #default="{ row }">
              {{ row.pct_from_high_250d != null ? row.pct_from_high_250d + '%' : '—' }}
            </template>
          </el-table-column>
          <el-table-column label="52周参考" width="105" align="right">
            <template #default="{ row }">
              {{ row.pct_from_high_52w != null ? row.pct_from_high_52w + '%' : '—' }}
            </template>
          </el-table-column>
          <el-table-column label="价格位置" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="ZONE_TAG[row.position_zone] ?? 'info'">
                {{ label(ZONE_LABEL, row.position_zone) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="关注度" width="90">
            <template #default="{ row }">{{ label(ATTENTION_LABEL, row.attention_level) }}</template>
          </el-table-column>
          <el-table-column label="估值" width="110">
            <template #default="{ row }">
              <el-tooltip v-if="row.valuation_status === 'unavailable'" :content="row.valuation_note">
                <el-tag size="small" type="info">不可用</el-tag>
              </el-tooltip>
              <el-tag v-else size="small" :type="VALUATION_TAG[row.valuation_status] ?? 'info'">
                {{ label(VALUATION_LABEL, row.valuation_status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="signal_reason" label="说明" min-width="280" />
          <el-table-column prop="strategy_version" label="规则版本" width="95" />
        </el-table>
        <div class="disclaimer" style="margin-top: 10px">
          「缺价」表示当天没取到价格，此行的所有百分比一律留空——绝不会把缺失当成 0 去算，
          那会产出 -100% 这种看起来像暴跌的脏数据。
        </div>
      </el-tab-pane>

      <!-- 多周期位置 + 溢价 -->
      <el-tab-pane label="多周期与溢价" name="detail">
        <el-select v-model="selectedCode" style="width: 240px; margin-bottom: 16px">
          <el-option v-for="w in watchlist" :key="w.code" :value="w.code"
                     :label="`${w.code} ${w.name}`" />
        </el-select>

        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never" style="height: 100%">
              <template #header>
                <span>价格位置 · 各周期区间位置</span>
                <span class="muted">　同一标的在不同尺度上的位置常常差别很大</span>
              </template>
              <div v-if="rangeMetrics.length" class="metric-explanation">
                <b>上方图表 · 区间位置：</b>
                同时参考该周期的最高价和最低价。0% 表示接近周期低点，100% 表示接近周期高点。
              </div>
              <v-chart v-if="rangeMetrics.length" :option="positionOption" autoresize
                       style="height: 280px" />
              <el-empty v-else description="暂无数据（跑一次扫描后生成）" :image-size="70" />

              <div v-if="rangeMetrics.length" class="metric-explanation table-explanation">
                <b>市场压力 · 距周期高点回撤：</b>
                只比较当前价与该周期最高价，表示从高点回撤了多少，不受周期最低价影响。
              </div>
              <el-table v-if="rangeMetrics.length" :data="RANGE_TYPES.map(t => ({
                ...t, ...(latestByType[t.value] ?? {}),
              }))" size="small">
                <el-table-column prop="label" label="周期" min-width="150" />
                <el-table-column label="高点" width="90" align="right">
                  <template #default="{ row }">{{ row.high?.toFixed(3) ?? '—' }}</template>
                </el-table-column>
                <el-table-column label="高点日期" width="110" align="center">
                  <template #default="{ row }">{{ row.high_date ?? '—' }}</template>
                </el-table-column>
                <el-table-column label="低点" width="90" align="right">
                  <template #default="{ row }">{{ row.low?.toFixed(3) ?? '—' }}</template>
                </el-table-column>
                <el-table-column label="距高点回撤" width="110" align="right">
                  <template #default="{ row }">
                    <span :class="row.pct_from_high < 0 ? 'pnl-down' : ''">
                      {{ row.pct_from_high != null ? row.pct_from_high + '%' : '—' }}
                    </span>
                  </template>
                </el-table-column>
              </el-table>
              <div v-if="rangeMetrics.length" class="disclaimer" style="margin-top: 10px">
                60/120/250 天按交易日计算，52 周按自然周计算。若多个周期的最高价和
                高点日期相同，则“距周期高点”相同是正常结果，并非重复数据。
              </div>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card shadow="never" style="height: 100%">
              <template #header>
                <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
                  <span>{{ selectedIsQdii ? 'QDII 场内溢价与净值参考' : 'ETF 单位净值' }}</span>
                  <span v-if="selectedIsQdii && premium?.anomaly" class="muted">
                    当前 {{ premium.anomaly.current_pct ?? '—' }}% ·
                    近一年均值 {{ premium.anomaly.avg_pct ?? '—' }}% ·
                    异常程度 {{ premium.anomaly.anomaly }}
                  </span>
                  <div style="flex: 1" />
                  <el-button size="small" plain
                             :loading="premiumBackfilling"
                             @click="backfillPremium(183)">
                    {{ selectedIsQdii ? '获取近半年溢价和净值' : '获取近半年净值' }}
                  </el-button>
                  <el-button size="small" type="primary" plain
                             :loading="premiumBackfilling"
                             @click="backfillPremium(365)">
                    {{ selectedIsQdii ? '获取近一年溢价和净值' : '获取近一年净值' }}
                  </el-button>
                </div>
              </template>
              <v-chart v-if="premium?.history?.length" :option="premiumOption" autoresize
                       style="height: 280px" />
              <el-empty v-else :image-size="70"
                        :description="selectedIsQdii ? '该标的尚未采集溢价和净值' : '该标的尚未采集单位净值'" />
              <div v-if="selectedIsQdii && premium?.history?.length" class="disclaimer" style="margin-top: 10px">
                纳指、标普这类标的常年存在溢价，单看"现在 5%"判断不出是常态还是异常，
                所以要放进近一年均值的语境里看。实时值按场内价/IOPV计算；历史回补值按
                未复权收盘价/同日单位净值计算，具体来源记录在每行 source 字段。
                已公布日期展示官方单位净值；当日官方净值尚未公布时，展示定时扫描取得的
                实时IOPV参考净值。净值参考与溢价率使用左右两个纵轴同时展示。
                这里只判断场内价格相对净值的偏离，不代表指数本身低估。
              </div>
              <div v-else-if="premium?.history?.length" class="disclaimer" style="margin-top: 10px">
                普通ETF只展示历史单位净值，不计算QDII场内溢价。
              </div>
              <el-descriptions v-if="selectedIsQdii && premium?.analysis" :column="3" border size="small"
                               style="margin-top: 12px">
                <el-descriptions-item label="综合状态">
                  {{ PREMIUM_STATUS_TEXT[premium.analysis.final_status] ?? premium.analysis.final_status }}
                </el-descriptions-item>
                <el-descriptions-item label="绝对溢价">
                  {{ premium.analysis.current_rate ?? '—' }}% · {{ premium.analysis.absolute_label }}
                </el-descriptions-item>
                <el-descriptions-item label="综合评分">
                  {{ premium.analysis.premium_score ?? '—' }}
                </el-descriptions-item>
                <el-descriptions-item label="180日分位">
                  {{ premium.analysis.percentile != null ? premium.analysis.percentile + '%' : '—' }}
                  · {{ premium.analysis.historical_label }}
                </el-descriptions-item>
                <el-descriptions-item label="有效样本">
                  {{ premium.analysis.sample_count }}
                </el-descriptions-item>
                <el-descriptions-item label="中位数">{{ premium.analysis.median ?? '—' }}%</el-descriptions-item>
                <el-descriptions-item label="P75">{{ premium.analysis.p75 ?? '—' }}%</el-descriptions-item>
                <el-descriptions-item label="P90">{{ premium.analysis.p90 ?? '—' }}%</el-descriptions-item>
                <el-descriptions-item label="判断说明" :span="3">
                  {{ premium.analysis.explanation }}
                </el-descriptions-item>
              </el-descriptions>
            </el-card>
          </el-col>
        </el-row>
      </el-tab-pane>

      <!-- 信号历史 -->
      <el-tab-pane label="信号历史" name="signals">
        <el-table :data="signals" size="small" max-height="560" empty-text="暂无信号">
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
          <el-table-column prop="reason" label="综合判断与建议" min-width="440">
            <template #default="{ row }">
              <span class="signal-reason">{{ row.reason }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="strategy_version" label="规则版本" width="95" />
          <el-table-column label="阅读" width="100">
            <template #default="{ row }">
              <el-tag v-if="row.viewed_at || row.handled_at" type="info" size="small">已读</el-tag>
              <el-button v-else link type="primary" size="small" @click="markRead(row.id)">
                标记已读
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- 月度复盘 -->
      <el-tab-pane label="月度复盘" name="review">
        <div class="review-toolbar">
          <span>复盘月份</span>
          <el-date-picker v-model="reviewMonth" type="month" value-format="YYYY-MM"
                          format="YYYY年MM月" :clearable="false"
                          :disabled-date="disableFutureMonth" @change="loadReview" />
        </div>
        <template v-if="review">
          <h3 class="review-section-title">1. 投资习惯</h3>
          <el-row :gutter="16" class="mb16 review-stats" v-loading="reviewLoading">
            <el-col :span="6" class="review-stat-col">
              <el-card shadow="never" class="review-stat-card">
                <el-statistic :title="`${review.month}月投入`" :value="review.invested" :precision="0" />
                <div class="muted">当月实际买入，含手续费</div>
              </el-card>
            </el-col>
            <el-col :span="6" class="review-stat-col">
              <el-card shadow="never" class="review-stat-card">
                <el-statistic title="月末资产" :value="review.asset_end ?? 0" :precision="0" />
                <div class="muted">
                  截至 {{ review.asset_end_date ?? '月末' }} · 月初 {{ money(review.asset_start) }}
                </div>
              </el-card>
            </el-col>
            <el-col :span="6" class="review-stat-col">
              <el-card shadow="never" class="review-stat-card">
                <div class="el-statistic">
                  <div class="el-statistic__head">本月收益</div>
                  <div class="el-statistic__content">
                    <span class="el-statistic__number"
                          :class="(review.profit ?? 0) >= 0 ? 'pnl-up' : 'pnl-down'">
                      {{ review.profit != null
                        ? (review.profit >= 0 ? '+' : '') + money(review.profit) : '—' }}
                    </span>
                  </div>
                </div>
                <div class="muted">{{ review.profit_note }}</div>
              </el-card>
            </el-col>
            <el-col :span="6" class="review-stat-col">
              <el-card shadow="never" class="review-stat-card">
                <div class="el-statistic">
                  <div class="el-statistic__head">计划执行</div>
                  <div class="el-statistic__content">
                    <span class="el-statistic__number">
                      {{ review.discipline?.total?.completed_count ?? 0 }}/
                      {{ review.discipline?.total?.scheduled_count ?? 0 }}
                    </span>
                  </div>
                </div>
                <div class="muted">
                  等待 {{ review.discipline?.total?.waited ?? 0 }} ·
                  错过 {{ review.discipline?.total?.missed ?? 0 }}
                </div>
              </el-card>
            </el-col>
          </el-row>

          <el-row :gutter="16" class="mb16" v-loading="reviewLoading">
            <el-col :span="8">
              <el-card shadow="never">
                <template #header>计划执行</template>
                <el-descriptions :column="2" border size="small">
                  <el-descriptions-item label="应执行">
                    {{ review.discipline?.total?.scheduled_count ?? 0 }} 次
                  </el-descriptions-item>
                  <el-descriptions-item label="已完成">
                    {{ review.discipline?.total?.completed_count ?? 0 }} 次
                  </el-descriptions-item>
                  <el-descriptions-item label="等待">
                    {{ review.discipline?.total?.waited ?? 0 }} 次
                  </el-descriptions-item>
                  <el-descriptions-item label="错过">
                    {{ review.discipline?.total?.missed ?? 0 }} 次
                  </el-descriptions-item>
                </el-descriptions>
              </el-card>
            </el-col>
            <el-col :span="8">
              <el-card shadow="never">
                <template #header>资金投入</template>
                <el-descriptions :column="1" border size="small">
                  <el-descriptions-item label="计划">
                    {{ money(review.discipline?.total?.planned_amount ?? 0) }}
                  </el-descriptions-item>
                  <el-descriptions-item label="实际">
                    {{ money(review.discipline?.total?.actual_amount ?? 0) }}
                  </el-descriptions-item>
                </el-descriptions>
              </el-card>
            </el-col>
            <el-col :span="8">
              <el-card shadow="never">
                <template #header>交易行为</template>
                <el-descriptions :column="1" border size="small">
                  <el-descriptions-item label="完成基础定投">
                    {{ monthlyBehavior.scheduled }} 次计划
                  </el-descriptions-item>
                  <el-descriptions-item label="自主买入">
                    {{ monthlyBehavior.manual }} 次
                  </el-descriptions-item>
                  <el-descriptions-item label="调仓">
                    {{ monthlyBehavior.rebalance }} 次
                  </el-descriptions-item>
                </el-descriptions>
              </el-card>
            </el-col>
          </el-row>

          <el-card shadow="never" class="mb16" v-loading="reviewLoading">
            <template #header>
              <span>投资账户入金复盘</span>
              <span class="muted">　记录计划入金与实际外部入金，不限制ETF买入</span>
            </template>
            <template v-if="review.investment_budget">
              <el-row :gutter="16">
                <el-col :span="6"><div class="cash-flow-item">
                  <span class="muted">计划入金</span>
                  <b class="cash-flow-value">{{ money(review.investment_budget.planned_amount) }}</b>
                </div></el-col>
                <el-col :span="6"><div class="cash-flow-item">
                  <span class="muted">实际外部入金</span>
                  <b class="cash-flow-value">{{ money(review.investment_budget.actual_amount) }}</b>
                  <small class="muted">
                    完成 {{ review.investment_budget.completion_rate != null
                      ? percent(review.investment_budget.completion_rate) : '—' }}
                  </small>
                </div></el-col>
                <el-col :span="6"><div class="cash-flow-item">
                  <span class="muted">基础定投（参考）</span>
                  <b class="cash-flow-value">{{ money(review.investment_budget.base_actual_amount) }}</b>
                </div></el-col>
                <el-col :span="6"><div class="cash-flow-item">
                  <span class="muted">规则增强（参考）</span>
                  <b class="cash-flow-value">{{ money(review.investment_budget.enhanced_actual_amount) }}</b>
                  <small class="muted">待入金 {{ money(review.investment_budget.remaining_amount) }}</small>
                </div></el-col>
              </el-row>
            </template>
            <el-empty v-else description="该月尚未配置入金计划" :image-size="56" />
            <el-divider content-position="left">过去12个月实际投入能力</el-divider>
            <el-table :data="review.investment_capacity_trend ?? []" size="small"
                      max-height="260" empty-text="暂无历史投入记录">
              <el-table-column prop="period" label="月份" width="110" />
              <el-table-column label="计划类投入" align="right">
                <template #default="{ row }">{{ money(row.actual_investment) }}</template>
              </el-table-column>
              <el-table-column label="外部资金流入" align="right">
                <template #default="{ row }">{{ money(row.external_inflow) }}</template>
              </el-table-column>
              <el-table-column label="其他支出" align="right">
                <template #default="{ row }">{{ money(row.other_outflow) }}</template>
              </el-table-column>
            </el-table>
          </el-card>

          <el-card shadow="never" class="mb16" v-loading="reviewLoading">
            <template #header>
              <span>投资建议反馈</span>
              <span class="muted">　建议与执行只做事实对照，不评分</span>
            </template>
            <el-row :gutter="16">
              <el-col :span="6"><div class="cash-flow-item">
                <span class="muted">基础计划</span>
                <b class="cash-flow-value">
                  {{ money(review.recommendation_feedback?.planned_amount ?? 0) }}
                </b>
              </div></el-col>
              <el-col :span="6"><div class="cash-flow-item">
                <span class="muted">规则建议</span>
                <b class="cash-flow-value">
                  {{ money(review.recommendation_feedback?.rule_suggested_amount ?? 0) }}
                </b>
              </div></el-col>
              <el-col :span="6"><div class="cash-flow-item">
                <span class="muted">最终建议</span>
                <b class="cash-flow-value">
                  {{ money(review.recommendation_feedback?.suggested_amount ?? 0) }}
                </b>
              </div></el-col>
              <el-col :span="6"><div class="cash-flow-item">
                <span class="muted">实际执行</span>
                <b class="cash-flow-value">
                  {{ money(review.recommendation_feedback?.actual_amount ?? 0) }}
                </b>
                <small class="muted">
                  建议执行率
                  {{ review.recommendation_feedback?.suggested_execution_rate != null
                    ? percent(review.recommendation_feedback.suggested_execution_rate) : '—' }}
                  · 额外投入 {{ money(review.recommendation_feedback?.extra_amount ?? 0) }}
                </small>
              </div></el-col>
            </el-row>
            <div v-if="!review.recommendation_feedback?.snapshot_available"
                 class="muted capacity-note">
              本月历史执行实例没有建议快照，暂不使用当前规则反推历史建议。
            </div>
          </el-card>

          <h3 class="review-section-title">2. 资金流</h3>
          <el-card shadow="never" class="mb16 cash-flow-card" v-loading="reviewLoading">
            <template #header>
              <div class="cash-flow-header">
                <div>
                  <b>本月资金流</b>
                  <span class="muted">　钱如何进入现金池、投入市场，以及还可支持多久</span>
                </div>
                <el-tag :type="capacityTag">
                  {{ review.investment_capacity?.label ?? '暂无数据' }}
                </el-tag>
              </div>
            </template>
            <el-row :gutter="16">
              <el-col :span="6">
                <div class="cash-flow-item">
                  <span class="muted">现金流入</span>
                  <b class="cash-flow-value pnl-up">
                    {{ signedCash(review.cash_flow?.income) }}
                  </b>
                  <small class="muted">本月新增资金</small>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="cash-flow-item">
                  <span class="muted">投资投入</span>
                  <b class="cash-flow-value pnl-down">
                    -{{ money(review.cash_flow?.investment_outflow ?? 0) }}
                  </b>
                  <small class="muted">ETF 买入实际支出</small>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="cash-flow-item">
                  <span class="muted">现金变化</span>
                  <b class="cash-flow-value"
                     :class="(review.cash_flow?.change ?? 0) >= 0 ? 'pnl-up' : 'pnl-down'">
                    {{ signedCash(review.cash_flow?.change) }}
                  </b>
                  <small class="muted">
                    期初 {{ money(review.cash_flow?.begin_cash ?? 0) }}
                  </small>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="cash-flow-item">
                  <span class="muted">期末现金</span>
                  <b class="cash-flow-value">{{ money(review.cash_flow?.end_cash ?? 0) }}</b>
                  <small class="muted">截至 {{ review.cash_flow?.end }}</small>
                </div>
              </el-col>
            </el-row>

            <el-divider />
            <div class="capacity-row">
              <div>
                <span class="muted">现金覆盖能力</span>
                <div class="capacity-value">
                  <b>
                    {{ review.investment_capacity?.coverage_month != null
                      ? `${review.investment_capacity.coverage_month} 个月`
                      : '暂无计划' }}
                  </b>
                  <span class="muted">
                    　当前现金 {{ money(review.investment_capacity?.cash ?? 0) }} ·
                    未来{{ review.investment_capacity?.horizon_months ?? 6 }}个月基础计划
                    {{ money(review.investment_capacity?.future_plan ?? 0) }}
                  </span>
                </div>
              </div>
              <el-tag :type="capacityTag" effect="light" size="large">
                {{ review.investment_capacity?.label }}
              </el-tag>
            </div>
            <div class="muted capacity-note">
              覆盖月数 = 当前现金 ÷ 未来月平均基础计划投入。现金代表安全垫和未来投入能力，
              不是越少越好。
            </div>
            <div class="cash-equation">
              <span>期初 {{ money(review.cash_flow?.begin_cash ?? 0) }}</span>
              <b>+</b><span>新增资金 {{ money(review.cash_flow?.income ?? 0) }}</span>
              <b>+</b><span>卖出回款 {{ money(review.cash_flow?.sale_proceeds ?? 0) }}</span>
              <b>-</b><span>投资支出 {{ money(review.cash_flow?.investment_outflow ?? 0) }}</span>
              <b>-</b><span>其他支出 {{ money(review.cash_flow?.other_outflow ?? 0) }}</span>
              <b>=</b><span>期末 {{ money(review.cash_flow?.end_cash ?? 0) }}</span>
            </div>

            <el-collapse class="cash-source-collapse">
              <el-collapse-item name="sources">
                <template #title>
                  <b>资金来源明细</b>
                  <span class="muted">
                    　{{ review.cash_flow?.sources?.length ?? 0 }} 类来源
                  </span>
                </template>
                <el-table :data="review.cash_flow?.sources ?? []" size="small"
                          empty-text="本月没有新增现金流入">
                  <el-table-column prop="name" label="资金来源" min-width="180" />
                  <el-table-column label="台账类型" width="130">
                    <template #default="{ row }">
                      {{ CASH_SOURCE_LABEL[row.type] ?? '其他入金' }}
                    </template>
                  </el-table-column>
                  <el-table-column label="金额" width="150" align="right">
                    <template #default="{ row }">
                      <span class="pnl-up">+{{ money(row.amount, 2) }}</span>
                    </template>
                  </el-table-column>
                </el-table>
                <div v-if="review.cash_flow?.other_change" class="muted other-change">
                  其他现金变化 {{ signedCash(review.cash_flow.other_change) }}：
                  可能来自卖出、出金、分红或历史台账差异，不计入“新增资金”和“ETF买入”。
                </div>
              </el-collapse-item>
            </el-collapse>
          </el-card>

          <h3 class="review-section-title">3. 市场环境与持仓变化</h3>
          <el-row :gutter="16" v-loading="reviewLoading">
            <el-col :span="12">
              <el-card shadow="never" style="height: 100%">
                <template #header>{{ review.year }}年{{ review.month }}月操作</template>
                <el-table :data="review.trades" size="small" empty-text="本月无交易">
                  <el-table-column prop="name" label="标的" min-width="140" />
                  <el-table-column label="买入" width="120" align="right">
                    <template #default="{ row }">{{ money(row.buy_amount, 2) }}</template>
                  </el-table-column>
                  <el-table-column label="卖出" width="120" align="right">
                    <template #default="{ row }">{{ money(row.sell_amount, 2) }}</template>
                  </el-table-column>
                </el-table>
              </el-card>
            </el-col>
            <el-col :span="12">
              <el-card shadow="never" style="height: 100%">
                <template #header>
                  <span>收益归因</span>
                  <span class="muted">　按月初持仓和当月逐笔买卖计算</span>
                </template>
                <el-table :data="review.attribution" size="small" empty-text="暂无数据">
                  <el-table-column prop="name" label="标的" min-width="130" />
                  <el-table-column label="涨跌" width="100" align="right">
                    <template #default="{ row }">
                      <span :class="(row.change_pct ?? 0) >= 0 ? 'pnl-up' : 'pnl-down'">
                        {{ row.change_pct != null ? row.change_pct + '%' : '—' }}
                      </span>
                    </template>
                  </el-table-column>
                  <el-table-column label="贡献" width="120" align="right">
                    <template #default="{ row }">
                      <span :class="(row.contribution ?? 0) >= 0 ? 'pnl-up' : 'pnl-down'">
                        {{ row.contribution != null
                          ? (row.contribution >= 0 ? '+' : '') + money(row.contribution) : '—' }}
                      </span>
                    </template>
                  </el-table-column>
                </el-table>
                <div v-if="review.best" style="margin-top: 10px; font-size: 13px">
                  最大贡献：<b>{{ review.best.name }}</b>
                  <span v-if="review.worst && review.worst.code !== review.best.code">
                    　最大拖累：<b>{{ review.worst.name }}</b>
                  </span>
                </div>
              </el-card>
            </el-col>
          </el-row>
        </template>
        <el-empty v-else description="暂无复盘数据" />
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.signal-reason {
  white-space: pre-line;
  line-height: 1.65;
}

.metric-explanation {
  padding: 9px 12px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
  line-height: 1.55;
  background: var(--el-fill-color-light);
  border-radius: 6px;
}

.metric-explanation b {
  color: var(--el-text-color-regular);
}

.table-explanation {
  margin: 4px 0 10px;
}
</style>

<style scoped>
.review-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  color: var(--el-text-color-regular);
}

.review-section-title {
  margin: 20px 0 12px;
  font-size: 17px;
}

.cash-flow-header,
.capacity-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.cash-flow-item {
  min-height: 86px;
  padding: 4px 14px;
  border-right: 1px solid var(--el-border-color-lighter);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cash-flow-value {
  font-size: 24px;
  line-height: 1.15;
}

.capacity-value {
  margin-top: 7px;
  font-size: 16px;
}

.capacity-note,
.other-change {
  margin-top: 10px;
}

.cash-source-collapse {
  margin-top: 14px;
}

.cash-equation {
  margin-top: 14px;
  padding: 12px;
  background: var(--el-fill-color-light);
  border-radius: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.review-stat-col {
  display: flex;
}

.review-stat-card {
  width: 100%;
  min-height: 118px;
}

.review-stat-card :deep(.el-card__body) {
  height: 100%;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
</style>
