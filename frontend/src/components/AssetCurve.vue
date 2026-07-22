<script setup lang="ts">
/** 资产曲线 + 最大回撤。用 vue-echarts 按需注册模块，不整包引入 echarts。 */
import { computed } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import {
  GridComponent, TooltipComponent, LegendComponent, DataZoomComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([LineChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, CanvasRenderer])

const props = defineProps<{ snapshots: any[] }>()

const option = computed(() => {
  const dates = props.snapshots.map((s) => s.date)

  // 回撤恒为 <=0。固定 max=0，min 取实际最深回撤再留一点余量；
  // 全为 0（还没经历过回撤）时给个 -5% 的下限，否则 echarts 会把这条恒零线
  // 摊成 0~100% 的怪异刻度。
  const dd = props.snapshots
    .map((s) => s.max_drawdown)
    .filter((v): v is number => typeof v === 'number')
  const ddMin = dd.length ? Math.min(...dd) : 0
  const ddAxisMin = ddMin < 0 ? Math.floor(ddMin * 12) / 10 : -0.05

  return {
    tooltip: {
      trigger: 'axis',
      valueFormatter: (v: number) =>
        v === null || v === undefined ? '—' : v.toLocaleString('zh-CN'),
    },
    legend: { data: ['总资产', '股票市值', '现金', '最大回撤'], bottom: 0 },
    grid: { left: 60, right: 60, top: 24, bottom: 56 },
    xAxis: { type: 'category', data: dates, boundaryGap: false },
    yAxis: [
      { type: 'value', name: '金额', axisLabel: { formatter: (v: number) => (v / 10000).toFixed(0) + '万' } },
      { type: 'value', name: '回撤', max: 0, min: ddAxisMin, splitLine: { show: false },
        axisLabel: { formatter: (v: number) => (v * 100).toFixed(0) + '%' } },
    ],
    dataZoom: [{ type: 'inside' }],
    series: [
      { name: '总资产', type: 'line', smooth: true, showSymbol: false,
        data: props.snapshots.map((s) => s.total_asset) },
      { name: '股票市值', type: 'line', smooth: true, showSymbol: false,
        data: props.snapshots.map((s) => s.stock_value) },
      { name: '现金', type: 'line', smooth: true, showSymbol: false,
        data: props.snapshots.map((s) => s.cash) },
      { name: '最大回撤', type: 'line', yAxisIndex: 1, smooth: true, showSymbol: false,
        areaStyle: { opacity: 0.15 }, itemStyle: { color: '#d03050' },
        data: props.snapshots.map((s) => s.max_drawdown) },
    ],
  }
})
</script>

<template>
  <v-chart v-if="snapshots.length" :option="option" autoresize style="height: 320px" />
  <el-empty v-else description="暂无资产快照（跑一次扫描后生成）" :image-size="80" />
</template>
