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
  money, label, ZONE_LABEL, ZONE_TAG, VALUATION_LABEL, VALUATION_TAG,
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

async function load() {
  loading.value = true
  try {
    const [r, s, m, w, rv] = await Promise.all([
      api.dailyReport(30), api.signals(100), api.marketState(),
      api.watchlist(), api.monthlyReview(now.getFullYear(), now.getMonth() + 1),
    ])
    reports.value = r
    signals.value = s
    marketState.value = m
    watchlist.value = w
    review.value = rv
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
    review.value = await api.monthlyReview(year, month)
  } finally {
    reviewLoading.value = false
  }
}

const disableFutureMonth = (d: Date) =>
  d.getFullYear() > now.getFullYear()
  || (d.getFullYear() === now.getFullYear() && d.getMonth() > now.getMonth())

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
  const nav = h.map((x: any) => x.unit_nav
    ?? (x.source === 'akshare_close_unit_nav' ? x.iopv : null))
  return {
    tooltip: {
      trigger: 'axis',
      formatter: (items: any[]) => {
        if (!items?.length) return ''
        const lines = [items[0].axisValue]
        for (const item of items) {
          if (item.value == null) continue
          lines.push(`${item.marker}${item.seriesName}：${Number(item.value).toFixed(2)}${item.seriesName === '溢价率' ? '%' : ''}`)
        }
        return lines.join('<br/>')
      },
    },
    legend: { data: isQdii ? ['溢价率', '单位净值'] : ['单位净值'], top: 0 },
    grid: { left: 60, right: 62, top: 42, bottom: 50 },
    xAxis: { type: 'category', data: h.map((x: any) => x.date) },
    yAxis: isQdii ? [
      { type: 'value', name: '溢价率', axisLabel: { formatter: '{value}%' } },
      { type: 'value', name: '单位净值', scale: true, axisLabel: { formatter: '{value}' } },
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
        name: '单位净值', type: 'line', smooth: true, yAxisIndex: 1,
        showSymbol: h.length <= 1, symbolSize: h.length <= 1 ? 9 : 3,
        data: nav, connectNulls: false,
        lineStyle: { color: '#67c23a' }, itemStyle: { color: '#67c23a' },
      },
    ] : [{
      name: '单位净值', type: 'line', smooth: true, yAxisIndex: 0,
      showSymbol: h.length <= 1, symbolSize: h.length <= 1 ? 9 : 3,
      data: nav, lineStyle: { color: '#67c23a' }, itemStyle: { color: '#67c23a' },
    }],
  }
})

async function ack(id: number, handled: boolean) {
  await api.ackSignal(id, handled)
  ElMessage.success(handled ? '已标记处理' : '已标记查看')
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
                <span>各周期区间位置</span>
                <span class="muted">　同一标的在不同尺度上的位置常常差别很大</span>
              </template>
              <v-chart v-if="rangeMetrics.length" :option="positionOption" autoresize
                       style="height: 280px" />
              <el-empty v-else description="暂无数据（跑一次扫描后生成）" :image-size="70" />

              <el-table v-if="rangeMetrics.length" :data="RANGE_TYPES.map(t => ({
                ...t, ...(latestByType[t.value] ?? {}),
              }))" size="small" style="margin-top: 12px">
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
                <el-table-column label="距周期高点" width="110" align="right">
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
                  <span>{{ selectedIsQdii ? 'QDII 场内溢价与单位净值' : 'ETF 单位净值' }}</span>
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
                单位净值与溢价率使用左右两个纵轴同时展示。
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
          <el-table-column label="确认" width="160">
            <template #default="{ row }">
              <el-tag v-if="row.handled_at" type="success" size="small">已处理</el-tag>
              <template v-else>
                <el-button link size="small" :disabled="!!row.viewed_at"
                           @click="ack(row.id, false)">
                  {{ row.viewed_at ? '已查看' : '标记查看' }}
                </el-button>
                <el-button link type="primary" size="small" @click="ack(row.id, true)">
                  标记处理
                </el-button>
              </template>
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
                  <div class="el-statistic__head">纪律完成度</div>
                  <div class="el-statistic__content">
                    <span class="el-statistic__number">
                      {{ review.discipline?.total?.done ?? 0 }}/{{ review.discipline?.total?.planned ?? 0 }}
                    </span>
                  </div>
                </div>
                <div class="muted">{{ review.discipline?.total?.rating ?? '—' }}</div>
              </el-card>
            </el-col>
          </el-row>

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
</style>

<style scoped>
.review-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  color: var(--el-text-color-regular);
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
