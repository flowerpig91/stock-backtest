<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { money, percent, today } from '@/utils/format'

const loading = ref(true)
const submitting = ref(false)
const plans = ref<any[]>([])
const suggested = ref(0)
const discipline = ref<any>(null)
const executions = ref<any[]>([])

const WEEKDAYS = [
  { value: 'mon', label: '周一' }, { value: 'tue', label: '周二' },
  { value: 'wed', label: '周三' }, { value: 'thu', label: '周四' },
  { value: 'fri', label: '周五' },
]
const STATUS_META: Record<string, { label: string; tag: string }> = {
  active: { label: '启用', tag: 'success' },
  paused: { label: '暂停', tag: 'warning' },
  disabled: { label: '停用', tag: 'info' },
}
const EXECUTION_META: Record<string, { label: string; tag: string }> = {
  not_started: { label: '尚未开始', tag: 'info' },
  pending: { label: '待执行', tag: 'warning' },
  completed: { label: '已完成', tag: 'success' },
  waited: { label: '规则等待', tag: 'info' },
  missed: { label: '已错过', tag: 'danger' },
  skipped: { label: '主动跳过', tag: 'info' },
}

const habit = computed(() => discipline.value?.total ?? {})
const executionRate = computed(() => {
  const count = habit.value.scheduled_count ?? 0
  return count ? (habit.value.completed_count ?? 0) / count : null
})

function signedAmount(value: number | null | undefined) {
  if (value == null) return '—'
  return `${value >= 0 ? '+' : '-'}${money(Math.abs(value))}`
}
const displayedExecutions = computed(() =>
  executions.value
    .filter((row) => row.lifecycle_status !== 'not_started')
    .sort((a, b) => b.scheduled_date.localeCompare(a.scheduled_date)),
)

async function load() {
  loading.value = true
  try {
    const [p, d, e] = await Promise.all([
      api.plans(), api.discipline('ytd'), api.planExecutions(),
    ])
    plans.value = p.plans
    suggested.value = p.suggested_monthly
    discipline.value = d
    executions.value = e
  } finally {
    loading.value = false
  }
}

const dlg = ref(false)
const form = reactive({
  instrument_id: null as number | null, code: '', frequency: 'weekly', normal_amount: 0, boost_ratio: 1.5,
  weekday: 'mon', status: 'active', start_date: null as string | null,
})

function openEdit(row?: any) {
  Object.assign(form, row
    ? { ...row }
    : { instrument_id: null, code: '', frequency: 'weekly', normal_amount: 0, boost_ratio: 1.5,
        weekday: 'mon', status: 'active', start_date: today() })
  dlg.value = true
}

async function submit() {
  if (!form.code) {
    ElMessage.warning('请填写标的代码')
    return
  }
  submitting.value = true
  try {
    const instrumentId = form.instrument_id ?? (await api.etf(form.code)).instrument_id
    const { code: _code, ...payload } = form
    await api.setPlan({ ...payload, instrument_id: instrumentId })
    ElMessage.success('已保存')
    dlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">定投计划</h2>
      <span class="muted">看计划是否真实执行；拆成多笔买入仍只完成一次计划</span>
      <div style="flex: 1" />
      <el-button type="primary" @click="openEdit()">
        <el-icon><Plus /></el-icon>&nbsp;新增计划
      </el-button>
    </div>

    <el-card shadow="never" class="mb16">
      <template #header>
        <b>投资习惯 · 年初至今</b>
      </template>
      <el-row :gutter="16">
        <el-col :span="6">
          <el-statistic title="定投执行" :value="habit.completed_count ?? 0"
                        :suffix="` / ${habit.scheduled_count ?? 0}`" />
          <div class="muted">
            {{ executionRate == null ? '待形成记录' : percent(executionRate) }} · 统计从首次执行开始
          </div>
        </el-col>
        <el-col :span="6">
          <el-statistic title="实际投入" :value="habit.actual_amount ?? 0" :precision="0" />
          <div class="muted">计划 {{ money(habit.planned_amount ?? 0) }}</div>
        </el-col>
        <el-col :span="6">
          <el-statistic title="待执行" :value="habit.pending ?? 0" suffix=" 次" />
          <div class="muted">仍在执行窗口内</div>
        </el-col>
        <el-col :span="6">
          <el-statistic title="已错过" :value="habit.missed ?? 0" suffix=" 次" />
          <div class="muted">只按计划实例统计</div>
        </el-col>
      </el-row>
    </el-card>

    <el-card shadow="never" class="mb16">
      <template #header>
        <span>本期执行</span>
        <span class="muted">　每一行是一次计划，不是一笔交易</span>
      </template>
      <el-table :data="displayedExecutions" empty-text="暂无计划执行实例">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="execution-detail">
              <div class="execution-summary">
                <span>基础计划 <b>{{ money(row.planned_amount) }}</b></span>
                <span>市场/仓位调整 <b>{{ signedAmount(row.rule_adjustment_amount) }}</b></span>
                <span>规则建议 <b>{{ money(row.rule_suggested_amount ?? row.suggested_amount) }}</b></span>
                <span>资金预算 <b>{{ money(row.funding_budget_amount ?? row.suggested_amount) }}</b></span>
                <span>资金限制 <b>{{ signedAmount(row.funding_limit_amount) }}</b></span>
                <span>最终建议 <b>{{ money(row.suggested_amount) }}</b></span>
                <span>实际执行 <b>{{ money(row.actual_amount) }}</b></span>
                <span>额外投入 <b>{{ money(row.total_extra_amount) }}</b></span>
                <span>执行窗口 {{ row.scheduled_date }} ～ {{ row.window_end }}</span>
              </div>
              <el-alert v-if="row.advice_generated_at" type="info" :closable="false"
                        class="execution-advice">
                <div>
                  <b>本次建议金额来源</b>　{{ row.advice_reason || '按当前规则生成' }}<br />
                  当时可投资现金 {{ money(row.available_cash_snapshot) }}，
                  安全垫 {{ money(row.min_cash_snapshot) }}，
                  未来计划覆盖
                  {{ row.coverage_month_snapshot != null
                    ? `${row.coverage_month_snapshot}个月` : '—' }}。
                </div>
              </el-alert>
              <div v-else class="muted execution-advice">历史建议快照不可用</div>
              <el-table :data="row.trades" size="small" empty-text="尚未关联交易">
                <el-table-column prop="date" label="交易日期" width="120" />
                <el-table-column label="买入金额" width="140" align="right">
                  <template #default="{ row: trade }">{{ money(trade.net_amount, 2) }}</template>
                </el-table-column>
                <el-table-column label="交易类型" width="130">
                  <template #default="{ row: trade }">
                    {{ trade.execution_type === 'scheduled_dca' ? '基础定投'
                      : trade.execution_type === 'enhanced_dca' ? '规则增强'
                      : trade.execution_type === 'manual_buy' ? '自主买入'
                      : trade.execution_type }}
                  </template>
                </el-table-column>
                <el-table-column prop="note" label="备注" />
              </el-table>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="scheduled_date" label="计划日期" width="120" />
        <el-table-column label="标的" min-width="180">
          <template #default="{ row }">
            <b>{{ row.name }}</b><span class="muted">　{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column label="计划金额" width="120" align="right">
          <template #default="{ row }">{{ money(row.planned_amount) }}</template>
        </el-table-column>
        <el-table-column label="最终建议" width="120" align="right">
          <template #default="{ row }">{{ money(row.suggested_amount) }}</template>
        </el-table-column>
        <el-table-column label="实际执行" width="120" align="right">
          <template #default="{ row }">{{ money(row.actual_amount) }}</template>
        </el-table-column>
        <el-table-column label="额外投入" width="110" align="right">
          <template #default="{ row }">{{ money(row.total_extra_amount) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="EXECUTION_META[row.status]?.tag ?? 'info'" size="small">
              {{ EXECUTION_META[row.status]?.label ?? row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="完成度" width="100" align="right">
          <template #default="{ row }">{{ percent(row.completion_ratio) }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card shadow="never">
      <template #header>
        <span>计划配置</span>
        <span class="muted">　按当前计划折算月度投入约 {{ money(suggested) }}</span>
      </template>
      <el-table :data="plans" empty-text="暂无定投计划">
        <el-table-column prop="code" label="代码" width="100" />
        <el-table-column label="频率" width="90">
          <template #default="{ row }">{{ row.frequency === 'weekly' ? '每周' : '每月' }}</template>
        </el-table-column>
        <el-table-column label="执行日" width="100">
          <template #default="{ row }">
            {{ row.frequency === 'weekly'
              ? (WEEKDAYS.find(w => w.value === row.weekday)?.label ?? '周一')
              : `每月 ${Number(row.start_date?.slice(8, 10) ?? 1)} 日` }}
          </template>
        </el-table-column>
        <el-table-column label="基础金额" width="120" align="right">
          <template #default="{ row }">{{ money(row.normal_amount) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="STATUS_META[row.status]?.tag ?? 'info'">
              {{ STATUS_META[row.status]?.label ?? row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="start_date" label="生效日期" width="120" />
        <el-table-column label="正式开始" min-width="170">
          <template #default="{ row }">
            <template v-if="row.first_execution_date">
              正式投资开始：{{ row.first_execution_date }}
            </template>
            <span v-else class="muted">计划已创建，尚未开始执行</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dlg" title="定投计划" width="460px">
      <el-form :model="form" label-width="96px">
        <el-form-item label="标的代码">
          <el-input v-model="form.code" :disabled="Boolean(form.instrument_id)" placeholder="如 510300" />
        </el-form-item>
        <el-form-item label="频率">
          <el-radio-group v-model="form.frequency">
            <el-radio-button value="weekly">每周</el-radio-button>
            <el-radio-button value="monthly">每月</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.frequency === 'weekly'" label="执行日">
          <el-select v-model="form.weekday" style="width: 100%">
            <el-option v-for="w in WEEKDAYS" :key="w.value" :value="w.value" :label="w.label" />
          </el-select>
        </el-form-item>
        <el-form-item label="基础金额">
          <el-input-number v-model="form.normal_amount" :min="0" :step="500" style="width: 100%" />
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio-button value="active">启用</el-radio-button>
            <el-radio-button value="paused">暂停</el-radio-button>
            <el-radio-button value="disabled">停用</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="生效日期">
          <el-date-picker v-model="form.start_date" type="date" value-format="YYYY-MM-DD"
                          style="width: 100%" />
        </el-form-item>
      </el-form>
      <div class="disclaimer">
        修改当前配置不会改写已经生成的历史执行实例。
      </div>
      <template #footer>
        <el-button @click="dlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.execution-advice {
  margin: 12px 0;
}
</style>

<style scoped>
.execution-detail {
  padding: 8px 28px 18px;
}

.execution-summary {
  display: flex;
  gap: 28px;
  margin-bottom: 12px;
  color: #606266;
}
</style>
