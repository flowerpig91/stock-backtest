<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { LineChart, PieChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { api } from '@/api'
import { money, percent } from '@/utils/format'

use([LineChart, PieChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])

const loading = ref(true)
const years = ref(10)
const w = ref<any>(null)

async function load() {
  loading.value = true
  try {
    w.value = await api.wealthPlanning(years.value)
  } finally {
    loading.value = false
  }
}

watch(years, load)

const SCENARIOS = [
  { key: 'conservative', label: '保守', color: '#67c23a' },
  { key: 'normal', label: '中性', color: '#409eff' },
  { key: 'optimistic', label: '乐观', color: '#e6a23c' },
]

const curveOption = computed(() => {
  const p = w.value?.projection
  if (!p) return {}
  const xs = p.scenarios.normal.map((d: any) => d.year)
  return {
    tooltip: {
      trigger: 'axis',
      valueFormatter: (v: number) => (v / 10000).toFixed(1) + '万',
    },
    legend: { data: SCENARIOS.map((s) => s.label), bottom: 0 },
    grid: { left: 70, right: 30, top: 24, bottom: 50 },
    xAxis: { type: 'category', data: xs },
    yAxis: { type: 'value', axisLabel: { formatter: (v: number) => (v / 10000).toFixed(0) + '万' } },
    series: SCENARIOS.map((s) => ({
      name: s.label, type: 'line', smooth: true, showSymbol: false,
      itemStyle: { color: s.color },
      data: p.scenarios[s.key].map((d: any) => d.amount),
    })),
  }
})

const splitOption = computed(() => {
  const g = w.value?.principal_vs_growth
  if (!g) return {}
  return {
    tooltip: { trigger: 'item', formatter: (x: any) => `${x.name}<br/>${money(x.value)}（${x.percent}%）` },
    legend: { bottom: 0 },
    series: [{
      type: 'pie', radius: ['48%', '70%'], center: ['50%', '44%'],
      label: { formatter: '{b}\n{d}%' },
      data: [
        { name: '本金投入', value: g.principal, itemStyle: { color: '#909399' } },
        { name: '投资收益', value: Math.max(g.growth, 0), itemStyle: { color: '#409eff' } },
      ],
    }],
  }
})

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">财富规划</h2>
      <span class="muted">数学推演，不是市场预测</span>
      <div style="flex: 1" />
      <span class="muted">预测年限</span>
      <el-radio-group v-model="years" size="small">
        <el-radio-button :value="5">5年</el-radio-button>
        <el-radio-button :value="10">10年</el-radio-button>
        <el-radio-button :value="20">20年</el-radio-button>
        <el-radio-button :value="30">30年</el-radio-button>
      </el-radio-group>
    </div>

    <el-alert class="mb16" type="warning" :closable="false" show-icon
              title="这一页的用途是帮你在下跌时坚持住，不是告诉你能赚多少">
      <div class="disclaimer">
        {{ w?.disclaimer }}
        三档年化收益率是历史长期平均区间的参考值，可在「策略参数」页调整。
        真实市场不会按任何一条平滑曲线走——所以下面还有一块熊市模拟，
        建议在行情好的时候先看一眼。
      </div>
    </el-alert>

    <template v-if="w">
      <el-row :gutter="16" class="mb16">
        <el-col :span="6">
          <el-card shadow="never">
            <el-statistic title="当前资产" :value="w.projection.current_asset" :precision="0" />
          </el-card>
        </el-col>
        <el-col :span="6">
          <el-card shadow="never">
            <el-statistic title="每月计划投入" :value="w.projection.monthly_invest" :precision="0" />
          </el-card>
        </el-col>
        <el-col v-for="s in SCENARIOS.slice(1, 2)" :key="s.key" :span="12">
          <el-card shadow="never">
            <div class="muted" style="margin-bottom: 6px">{{ years }} 年后（三档情景）</div>
            <el-space :size="24">
              <div v-for="sc in SCENARIOS" :key="sc.key">
                <div class="muted">
                  {{ sc.label }}（{{ percent(w.projection.returns[sc.key], 0) }}）
                </div>
                <div style="font-size: 20px; font-weight: 600" :style="{ color: sc.color }">
                  {{ money(w.projection.scenarios[sc.key].at(-1).amount) }}
                </div>
              </div>
            </el-space>
          </el-card>
        </el-col>
      </el-row>

      <el-card shadow="never" class="mb16">
        <template #header>复利曲线</template>
        <v-chart :option="curveOption" autoresize style="height: 340px" />
      </el-card>

      <el-row :gutter="16" class="mb16">
        <el-col :span="12">
          <el-card shadow="never" style="height: 100%">
            <template #header>
              <span>财富里程碑</span>
              <span class="muted">　按中性情景推算</span>
            </template>
            <el-timeline>
              <el-timeline-item
                v-for="m in w.milestones" :key="m.target"
                :type="m.reached ? 'success' : m.year ? 'primary' : 'info'"
                :hollow="!m.reached"
                :timestamp="m.reached ? '已达成' : m.year ? `${m.year} 年` : '超出计算年限'"
                placement="top"
              >
                <b style="font-size: 15px">{{ m.target / 10000 }} 万</b>
                <span v-if="!m.reached && m.years_from_now" class="muted">
                  　约 {{ m.years_from_now }} 年后
                </span>
              </el-timeline-item>
            </el-timeline>
          </el-card>
        </el-col>

        <el-col :span="12">
          <el-card shadow="never" style="height: 100%">
            <template #header>
              <span>{{ years }} 年后构成：本金 vs 复利</span>
            </template>
            <v-chart :option="splitOption" autoresize style="height: 260px" />
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item label="总资产">
                {{ money(w.principal_vs_growth.total) }}
              </el-descriptions-item>
              <el-descriptions-item label="本金投入">
                {{ money(w.principal_vs_growth.principal) }}
              </el-descriptions-item>
              <el-descriptions-item label="投资收益">
                {{ money(w.principal_vs_growth.growth) }}
                （占 {{ percent(w.principal_vs_growth.growth_ratio, 0) }}）
              </el-descriptions-item>
            </el-descriptions>
            <div class="disclaimer" style="margin-top: 10px">
              复利占比会随时间明显抬升——前十年主要靠本金堆，越往后越靠钱生钱。
              这正是"不该半途而废"的数学依据。
            </div>
          </el-card>
        </el-col>
      </el-row>

      <el-card shadow="never">
        <template #header>
          <span>熊市心理模拟</span>
          <span class="muted">　{{ w.bear_market.purpose }}</span>
        </template>
        <el-row :gutter="16">
          <el-col v-for="s in w.bear_market.scenarios" :key="s.drawdown_pct" :span="8">
            <el-card shadow="hover" style="height: 100%">
              <div style="font-size: 15px; margin-bottom: 8px">
                若下跌 <b class="pnl-down">{{ s.drawdown_pct }}%</b>
              </div>
              <div style="font-size: 24px; font-weight: 600; margin-bottom: 4px">
                {{ money(s.asset_after) }}
              </div>
              <div class="pnl-down" style="margin-bottom: 10px">{{ money(s.loss) }}</div>
              <el-divider style="margin: 10px 0" />
              <div class="muted" style="line-height: 1.7">
                历史参考 · {{ s.reference_event }}<br />{{ s.reference_note }}
              </div>
            </el-card>
          </el-col>
        </el-row>
        <div class="disclaimer" style="margin-top: 12px">
          历史恢复周期是静态参考信息，不代表未来会以同样速度恢复。
          放在这里的目的只有一个：在真正遇到大跌之前先在数字上适应一次，
          减少真跌下来时慌乱操作的概率。
        </div>
      </el-card>
    </template>
  </div>
</template>
