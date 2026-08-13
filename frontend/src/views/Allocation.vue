<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { PieChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { api } from '@/api'
import { money, percent, signedPercent } from '@/utils/format'

use([PieChart, BarChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])

const loading = ref(true)
const submitting = ref(false)
const data = ref<any>(null)
const watchlist = ref<any[]>([])
const cashDlg = ref(false)
const cashSubmitting = ref(false)
const cashTargetPercent = ref(0)

async function load() {
  loading.value = true
  try {
    const [a, w] = await Promise.all([api.allocation(), api.watchlist()])
    data.value = a
    watchlist.value = w
    cashTargetPercent.value = (a.allocation_summary?.cash_target_weight ?? 0) * 100
  } finally {
    loading.value = false
  }
}

/** 大类饼图：现金单列一类，否则各类占比之和不等于 100%，看起来像算错了 */
const pieOption = computed(() => ({
  tooltip: {
    trigger: 'item',
    formatter: (p: any) => `${p.name}<br/>${money(p.value)}（${p.percent}%）`,
  },
  legend: { bottom: 0 },
  series: [{
    type: 'pie', radius: ['45%', '68%'], center: ['50%', '45%'],
    label: { formatter: '{b}\n{d}%' },
    data: (data.value?.by_category ?? [])
      .filter((c: any) => c.market_value > 0)
      .map((c: any) => ({ name: c.category, value: c.market_value })),
  }],
}))

/** 最终总资产目标 vs 当前总资产占比；与最终目标金额使用同一口径。 */
const barOption = computed(() => {
  const rows = data.value?.deviations ?? []
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' },
      valueFormatter: (v: number) => v + '%' },
    legend: { data: ['最终目标仓位', '当前总资产占比'], bottom: 0 },
    grid: { left: 90, right: 30, top: 20, bottom: 50 },
    xAxis: { type: 'value', axisLabel: { formatter: '{value}%' } },
    yAxis: { type: 'category', data: rows.map((r: any) => r.name) },
    series: [
      { name: '最终目标仓位', type: 'bar',
        data: rows.map((r: any) => +(finalTargetRatio(r) * 100).toFixed(1)),
        itemStyle: { color: '#c0c4cc' } },
      { name: '当前总资产占比', type: 'bar',
        data: rows.map((r: any) => +(r.current_total_ratio * 100).toFixed(1)),
        itemStyle: { color: '#409eff' } },
    ],
  }
})

const dlg = ref(false)
const form = reactive({
  code: '', category: '', target_weight: 0,
})

function openEdit(row?: any) {
  Object.assign(form, {
    code: row?.code ?? '',
    category: row?.category ?? '',
    // 后端用 0~1 的小数，界面用百分数——只在这一层换算，避免两套单位混着传
    target_weight: row ? row.target_weight * 100 : 0,
  })
  dlg.value = true
}

const allocationRows = computed(() => {
  return data.value?.deviations ?? []
})

function finalTargetRatio(row: any) {
  return row.target_total_asset_ratio
    ?? (data.value?.portfolio_summary?.target_equity_ratio ?? 0) * (row.target_equity_ratio ?? 0)
}

function finalTargetDeviation(row: any) {
  return row.target_total_asset_deviation
    ?? (row.current_total_ratio ?? 0) - finalTargetRatio(row)
}

async function submitCashTarget() {
  cashSubmitting.value = true
  try {
    await saveWholePortfolio(undefined, cashTargetPercent.value / 100)
    ElMessage.success('现金目标仓位已保存')
    cashDlg.value = false
    await load()
  } finally {
    cashSubmitting.value = false
  }
}

async function submit() {
  if (!form.code) {
    ElMessage.warning('请选择标的')
    return
  }
  submitting.value = true
  try {
    await saveWholePortfolio({
      code: form.code, target_weight: form.target_weight / 100,
    })
    ElMessage.success('已保存')
    dlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

async function saveWholePortfolio(
  changed?: { code: string; target_weight: number },
  cashOverride?: number,
) {
  const targets = [...(data.value?.targets ?? [])].map((row: any) => ({ ...row }))
  if (changed) {
    const index = targets.findIndex((row: any) => row.code === changed.code)
    if (index >= 0) targets[index] = { ...targets[index], ...changed }
    else targets.push(changed)
  }
  const internalTotal = targets.reduce(
    (sum: number, row: any) => sum + Number(row.target_weight || 0), 0)
  if (Math.abs(internalTotal - 1) > 0.000001) {
    throw new Error(`ETF 权益内部目标必须合计 100%，当前为 ${(internalTotal * 100).toFixed(1)}%`)
  }
  const cashWeight = cashOverride
    ?? Number(data.value?.allocation_summary?.cash_target_weight || 0)
  const equityWeight = 1 - cashWeight
  const allocations = targets.map((row: any) => ({
    asset_type: 'etf', asset_key: row.code,
    target_weight: Number(row.target_weight || 0) * equityWeight,
    min_weight: null, max_weight: null,
  }))
  allocations.push({
    asset_type: 'cash', asset_key: 'cash', target_weight: cashWeight,
    min_weight: null, max_weight: null,
  })
  await api.replacePortfolioAllocations(allocations)
}

const STRUCTURE_LABEL: Record<string, string> = {
  structure_overweight: '当前已建仓结构偏高',
  structure_balanced: '当前已建仓结构均衡',
  structure_underweight: '当前已建仓结构偏低',
}
const PROGRESS_TAG: Record<string, string> = {
  far_below_target_amount: 'success', below_target_amount: 'warning',
  near_target_amount: 'primary', target_reached: 'success', above_target_amount: 'danger',
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">资产配置</h2>
      <span class="muted">总资产 {{ money(data?.total_asset) }}</span>
      <div style="flex: 1" />
      <el-button @click="cashDlg = true">设置现金仓位</el-button>
      <el-button type="primary" @click="openEdit()">
        <el-icon><Plus /></el-icon>&nbsp;设置目标权重
      </el-button>
    </div>

    <el-alert class="mb16" type="info" :closable="false" show-icon
              title="先有目标，才谈得上偏离">
      <div class="disclaimer">
        投资的核心不是判断某只 ETF 涨跌，而是"该维持多少仓位"。设定目标权重后，
        系统每天同时计算当前已建仓结构和最终目标金额完成度。结构偏高只会降低补仓优先级；
        只有当前市值超过最终目标金额上限，才会暂停主动新增。
        ETF 与现金统一保存为一套长期组合；界面仍用“ETF 权益内部比例”帮助编辑，
        提交时会转换为总资产比例并统一校验 100%。
      </div>
    </el-alert>

    <el-row :gutter="16" class="mb16 allocation-summary">
      <el-col :span="6">
        <el-card shadow="never">
          <el-statistic title="现金目标" :value="(data?.allocation_summary?.cash_target_weight ?? 0) * 100"
                        suffix="%" :precision="1" />
          <div class="muted">
            实际 {{ percent(data?.portfolio_summary?.cash_ratio) }} ·
            {{ data?.cash_deviation?.label ?? '—' }}
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <el-statistic title="整体权益目标" :value="(data?.portfolio_summary?.equity_target ?? 1) * 100"
                        suffix="%" :precision="1" />
          <div class="muted">实际 {{ percent(data?.portfolio_summary?.equity_ratio) }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <el-statistic title="ETF目标合计" :value="(data?.allocation_summary?.asset_target_total ?? 0) * 100"
                        suffix="%" :precision="1" />
          <div class="muted">所有标的目标仓位之和</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <el-statistic title="权益建仓完成率" :value="+((data?.portfolio_summary?.equity_completion_ratio ?? 0) * 100).toFixed(1)"
                        suffix="%" :precision="1" />
          <div class="muted">
            {{ money(data?.portfolio_summary?.current_equity_amount) }} /
            {{ money(data?.portfolio_summary?.target_equity_amount) }}
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" class="mb16">
      <template #header>
        最终目标金额完成度
        <div class="muted" style="font-size: 12px; margin-top: 4px">
          最终目标金额 = 总资产 × 整体权益目标 × ETF权益内部目标。完成率决定是否真正达到或超过目标。
        </div>
      </template>
      <div v-for="row in allocationRows" :key="row.code" style="margin: 14px 0">
        <div style="display: flex; justify-content: space-between; margin-bottom: 5px">
          <span><b>{{ row.name }}</b> <span class="muted">{{ row.code }}</span></span>
          <span>
            {{ money(row.current_market_value) }} / {{ money(row.target_total_amount) }}
            · {{ percent(row.target_completion_ratio) }}
          </span>
        </div>
        <el-progress :percentage="+Math.min(100, (row.target_completion_ratio ?? 0) * 100).toFixed(1)"
                     :show-text="false"
                     :status="row.target_completion_ratio > 1.1 ? 'exception' : undefined" />
      </div>
    </el-card>

    <el-alert v-if="data?.allocation_summary && !data.allocation_summary.is_balanced"
              class="mb16" type="warning" :closable="false" show-icon
              title="目标仓位尚未配平">
      ETF 目标表示权益资产内部比例，合计应等于 100%，与现金目标独立。
      当前尚有 {{ percent(data.allocation_summary.unallocated_weight) }} 未分配。
    </el-alert>

    <el-row :gutter="16" class="mb16">
      <el-col :span="10">
        <el-card shadow="never" style="height: 100%">
          <template #header>按大类分布（含现金）</template>
          <v-chart v-if="data?.by_category?.length" :option="pieOption" autoresize
                   style="height: 300px" />
          <el-empty v-else description="尚未设置分类" :image-size="80" />
        </el-card>
      </el-col>
      <el-col :span="14">
        <el-card shadow="never" style="height: 100%">
          <template #header>
            最终目标仓位：目标 vs 当前
            <div class="muted" style="font-size: 12px; margin-top: 4px">
              目标仓位 = 整体权益目标 × ETF内部目标；当前仓位按总资产计算，与最终目标金额使用同一口径。
              因此建仓未完成时，沪深300和中概仍会显示未达到目标。
            </div>
          </template>
          <v-chart v-if="data?.deviations?.length" :option="barOption" autoresize
                   style="height: 300px" />
          <el-empty v-else description="尚未设置目标权重" :image-size="80" />
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" class="mb16">
      <template #header>偏离明细</template>
      <el-table :data="allocationRows" empty-text="尚未设置目标权重">
        <el-table-column prop="code" label="代码" width="90" />
        <el-table-column prop="name" label="名称" min-width="140" />
        <el-table-column prop="category" label="大类" width="120">
          <template #default="{ row }">{{ row.category || '—' }}</template>
        </el-table-column>
        <el-table-column label="最终目标仓位" width="120" align="right">
          <template #default="{ row }">{{ percent(finalTargetRatio(row)) }}</template>
        </el-table-column>
        <el-table-column label="当前总资产占比" width="125" align="right">
          <template #default="{ row }">{{ percent(row.current_total_ratio) }}</template>
        </el-table-column>
        <el-table-column label="目标仓位偏离" width="115" align="right">
          <template #default="{ row }">
            <span :class="finalTargetDeviation(row) > 0 ? 'pnl-up' : 'pnl-down'">
              {{ signedPercent(finalTargetDeviation(row)) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="当前权益内部占比" width="140" align="right">
          <template #default="{ row }">{{ percent(row.current_equity_ratio) }}</template>
        </el-table-column>
        <el-table-column label="权益内部目标" width="115" align="right">
          <template #default="{ row }">{{ percent(row.target_equity_ratio) }}</template>
        </el-table-column>
        <el-table-column label="最终目标金额" width="125" align="right">
          <template #default="{ row }">{{ money(row.target_total_amount) }}</template>
        </el-table-column>
        <el-table-column label="当前市值" width="115" align="right">
          <template #default="{ row }">{{ money(row.current_market_value) }}</template>
        </el-table-column>
        <el-table-column label="完成率" width="90" align="right">
          <template #default="{ row }">{{ percent(row.target_completion_ratio) }}</template>
        </el-table-column>
        <el-table-column label="目标缺口" width="115" align="right">
          <template #default="{ row }">{{ money(row.target_amount_gap) }}</template>
        </el-table-column>
        <el-table-column label="当前结构状态" width="180">
          <template #default="{ row }">
            <el-tag type="info" size="small">{{ STRUCTURE_LABEL[row.structure_status] ?? row.structure_status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最终目标状态" width="160">
          <template #default="{ row }">
            <el-tag :type="PROGRESS_TAG[row.target_progress_status] ?? 'info'" size="small">
              {{ row.target_progress_label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="action" label="建议" min-width="220">
          <template #default="{ row }"><span class="muted">{{ row.action }}</span></template>
        </el-table-column>
        <el-table-column label="操作" width="80">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(
              data.targets.find((t: any) => t.code === row.code)
            )">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dlg" title="目标资产配置" width="460px">
      <el-form :model="form" label-width="96px">
        <el-form-item label="标的">
          <el-select v-model="form.code" filterable allow-create style="width: 100%"
                     placeholder="选择或输入代码">
            <el-option v-for="w in watchlist" :key="w.code" :value="w.code"
                       :label="`${w.code} ${w.name}`" />
          </el-select>
        </el-form-item>
        <el-form-item label="大类">
          <el-select v-model="form.category" filterable allow-create style="width: 100%"
                     placeholder="如 中国宽基 / 美股科技">
            <el-option v-for="c in ['中国宽基', '中国行业', '美股宽基', '美股科技', '港股', '债券']"
                       :key="c" :value="c" :label="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="权益内目标">
          <el-input-number v-model="form.target_weight" :min="0" :max="100" :step="5"
                           style="width: 100%" />
          <span class="muted">%</span>
        </el-form-item>
      </el-form>
      <div class="disclaimer">
        ETF 目标表示权益资产内部配置比例，不包含现金，所有 ETF 目标合计应为 100%。
      </div>
      <template #footer>
        <el-button @click="dlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="cashDlg" title="现金目标仓位" width="440px">
      <el-form label-width="110px">
        <el-form-item label="现金目标">
          <el-input-number v-model="cashTargetPercent" :min="0" :max="100" :step="5"
                           style="width: 100%" />
          <span class="muted">%</span>
        </el-form-item>
      </el-form>
      <div class="disclaimer">
        现金目标单独控制整体风险暴露。设置 {{ cashTargetPercent }}% 现金表示完全建仓后
        整体权益目标为 {{ 100 - cashTargetPercent }}%；ETF 内部配置仍独立合计为 100%。
      </div>
      <template #footer>
        <el-button @click="cashDlg = false">取消</el-button>
        <el-button type="primary" :loading="cashSubmitting" @click="submitCashTarget">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
