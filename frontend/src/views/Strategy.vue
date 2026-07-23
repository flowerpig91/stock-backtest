<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { money } from '@/utils/format'

const loading = ref(true)
const submitting = ref(false)
const config = ref<Record<string, Record<string, number>>>({})
const cashPlan = ref<any>(null)
const investmentBudget = ref<any>(null)
const sysConfig = ref<Record<string, string>>({})
const currentPeriod = new Date().toISOString().slice(0, 7)

/** 策略组与参数的中文说明。库里存的是英文键，界面必须讲人话。 */
const GROUP_META: Record<string, { title: string; desc: string }> = {
  premium: { title: 'QDII 溢价', desc: '场内价高于净值多少算危险。跨境 ETF 高溢价时买入等于溢价接盘。单位 %' },
  drawdown: { title: '回撤分区', desc: '距 52 周高点多少进入关注/机会/极端区，决定定投是否加码。单位 %（负数）' },
  cash: { title: '现金防线', desc: '现金占总资产的比例分档，过低意味着遇到机会没有弹药。单位 %' },
  discipline: { title: '追高与恐慌', desc: '识别"接近高点还追"和"深跌且超卖"两种行为信号' },
  allocation: { title: '资产配置进度', desc: '结构偏离只影响补仓优先级；最终目标金额完成率决定是否真正达到或超过目标' },
  investment_rule: { title: '定投增强规则', desc: '不同回撤状态对应的基础定投倍率，首页投资指南和今日定投共用' },
  wealth: { title: '财富规划收益率', desc: '三档年化收益率假设，仅用于复利推演，不构成收益承诺。小数（0.07 = 7%）' },
}

const PARAM_LABEL: Record<string, string> = {
  green_max: '正常上限', yellow_max: '注意上限', red_max: '高风险上限',
  lookback_days: '历史窗口(天)', min_sample_count: '最少样本数',
  relative_low_percentile: '历史低位分位', relative_elevated_percentile: '偏高分位',
  relative_high_percentile: '历史高位分位', relative_extreme_percentile: '极端分位',
  absolute_warning: '绝对提醒线', absolute_high: '绝对高风险线',
  absolute_extreme: '绝对极端线', invalid_abs_rate: '异常绝对值',
  allow_base_at_historical_high: '高位保留基础定投',
  watch: '关注区', opportunity: '机会区', extreme: '极端区',
  red: '红线', yellow: '黄线', green: '充足线',
  chase_gap: '距高点内(追高)', chase_rsi: 'RSI 过热线',
  panic_drop: '跌幅超过(恐慌)', panic_rsi: 'RSI 超卖线',
  over_band: '结构偏离容忍带', cash_target_weight: '现金目标(%)',
  completion_far_below: '明显不足完成率', completion_below: '低于目标完成率',
  completion_reached: '达到目标完成率', completion_above: '超过目标上限完成率',
  normal_multiplier: '正常区倍率', watch_multiplier: '关注区倍率',
  opportunity_multiplier: '机会区倍率', extreme_multiplier: '极端区倍率',
  far_below_ratio: '严重低配界线', near_upper_ratio: '接近上限界线',
  far_below_position_multiplier: '严重低配系数',
  below_position_multiplier: '低配系数', within_position_multiplier: '区间内系数',
  max_final_multiplier: '最终倍率上限',
  return_conservative: '保守', return_normal: '中性', return_optimistic: '乐观',
}

async function load() {
  loading.value = true
  try {
    const [c, cp, sc, budget] = await Promise.all([
      api.strategyConfig(), api.cashPlan(), api.systemConfig(),
      api.investmentBudget(currentPeriod),
    ])
    config.value = c
    cashPlan.value = cp
    sysConfig.value = sc
    investmentBudget.value = budget
    Object.assign(planForm, cp.plan ?? {
      min_cash: 0, monthly_invest_amount: cp.suggested_monthly, emergency_months: 6,
    })
    Object.assign(budgetForm, budget.budget ?? {
      period: currentPeriod, planned_amount: 0, status: 'active', note: '',
    })
  } finally {
    loading.value = false
  }
}

/* 月度投资预算：由用户确认，系统只给历史能力参考。 */
const budgetForm = reactive({
  period: currentPeriod, planned_amount: 0, status: 'active', note: '',
})

async function saveBudget() {
  submitting.value = true
  try {
    await api.setInvestmentBudget({ ...budgetForm })
    ElMessage.success(`${budgetForm.period} 投资预算已保存`)
    await load()
  } finally {
    submitting.value = false
  }
}

async function saveParam(group: string, name: string, value: number) {
  await api.setStrategyParam({ strategy_name: group, param_name: name, param_value: value })
  ElMessage.success(`${GROUP_META[group]?.title ?? group} · ${PARAM_LABEL[name] ?? name} 已保存`)
  await load()
}

/* 现金流计划 */
const planForm = reactive({ min_cash: 0, monthly_invest_amount: 0, emergency_months: 6 })

async function saveCashPlan() {
  submitting.value = true
  try {
    const r = await api.setCashPlan({ ...planForm })
    ElMessage.success(`已保存：${r.evaluation.label}`)
    await load()
  } finally {
    submitting.value = false
  }
}

/* 非敏感系统设置 */
const cfgForm = reactive({ key: '', value: '' })
const CONFIG_KEYS = [
  { key: 'telegram_chat_id', label: 'Telegram Chat ID', hint: '收件地址，不是密钥' },
  { key: 'timezone', label: '时区', hint: '如 Asia/Shanghai' },
  { key: 'currency', label: '默认币种', hint: '如 CNY' },
  { key: 'nickname', label: '昵称', hint: '仅用于界面显示' },
]

async function saveConfig() {
  if (!cfgForm.key) {
    ElMessage.warning('请选择配置项')
    return
  }
  submitting.value = true
  try {
    await api.setSystemConfig({ ...cfgForm })
    ElMessage.success('已保存')
    cfgForm.value = ''
    await load()
  } finally {
    submitting.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <h2 class="mb16" style="margin: 0 0 16px">策略参数</h2>

    <el-alert class="mb16" type="warning" :closable="false" show-icon
              title="改这里等于改系统的判断标准">
      <div class="disclaimer">
        所有阈值都存在数据库里，改完立即生效、不用重启。但历史信号会保留当时生效的策略版本号，
        不会被新规则倒灌污染——以后回看某条提醒，仍然知道它当时是按哪套标准触发的。
      </div>
    </el-alert>

    <el-row :gutter="16" class="mb16">
      <el-col v-for="(params, group) in config" :key="group" :span="8" style="margin-bottom: 16px">
        <el-card shadow="never" style="height: 100%">
          <template #header>
            <div>{{ GROUP_META[group]?.title ?? group }}</div>
            <div class="muted" style="font-weight: 400; line-height: 1.6; margin-top: 4px">
              {{ GROUP_META[group]?.desc }}
            </div>
          </template>
          <div v-for="(val, name) in params" :key="name"
               style="display: flex; align-items: center; gap: 8px; margin-bottom: 10px">
            <span style="width: 128px; font-size: 13px">{{ PARAM_LABEL[name] ?? name }}</span>
            <el-input-number
              :model-value="val" size="small" controls-position="right"
              :step="group === 'wealth' ? 0.01 : 0.5"
              :precision="group === 'wealth' ? 2 : 1"
              @change="(v: number | undefined) => v != null && saveParam(group as string, name as string, v)"
              style="flex: 1"
            />
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" class="mb16">
      <template #header>
        <div>
          <b>本月投资预算</b>
          <span class="muted">　你确认本月准备投入多少，系统只负责分配和复盘</span>
        </div>
      </template>
      <el-row :gutter="20">
        <el-col :span="12">
          <el-form :model="budgetForm" label-width="100px">
            <el-form-item label="预算周期">
              <el-date-picker v-model="budgetForm.period" type="month"
                              value-format="YYYY-MM" style="width: 100%" />
            </el-form-item>
            <el-form-item label="计划投入">
              <el-input-number v-model="budgetForm.planned_amount" :min="0" :step="1000"
                               style="width: 100%" />
            </el-form-item>
            <el-form-item label="状态">
              <el-radio-group v-model="budgetForm.status">
                <el-radio-button value="active">执行中</el-radio-button>
                <el-radio-button value="closed">已关闭</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item label="备注">
              <el-input v-model="budgetForm.note" placeholder="例如：本月收入变化，主动降低投入" />
            </el-form-item>
          </el-form>
          <el-button type="primary" :loading="submitting" @click="saveBudget">保存预算</el-button>
        </el-col>
        <el-col :span="12">
          <el-descriptions :column="1" border>
            <el-descriptions-item label="过去6个月平均实际投入">
              {{ money(investmentBudget?.funding_capacity?.average_monthly_capacity ?? 0) }}
            </el-descriptions-item>
            <el-descriptions-item label="历史投入参考范围">
              {{ money(investmentBudget?.funding_capacity?.suggested_budget_min ?? 0) }}
              ～ {{ money(investmentBudget?.funding_capacity?.suggested_budget_max ?? 0) }}
            </el-descriptions-item>
            <el-descriptions-item label="当前可投资现金">
              {{ money(investmentBudget?.funding_capacity?.available_cash ?? 0) }}
            </el-descriptions-item>
            <el-descriptions-item label="本月实际预算投入">
              {{ money(investmentBudget?.budget?.actual_amount ?? 0) }}
            </el-descriptions-item>
          </el-descriptions>
          <div class="disclaimer" style="margin-top: 12px">
            历史区间只提供事实参考，系统不会自动替你确定预算，也不会因为预算低于原计划
            就判定“没有纪律”。预算修改只影响尚未生成的建议，不倒改历史执行快照。
          </div>
        </el-col>
      </el-row>
    </el-card>

    <el-row :gutter="16">
      <el-col :span="12">
        <el-card shadow="never" style="height: 100%">
          <template #header>现金流计划</template>
          <el-alert
            v-if="cashPlan?.evaluation?.status && cashPlan.evaluation.status !== 'unconfigured'"
            class="mb16" :closable="false" show-icon
            :type="cashPlan.evaluation.status === 'sufficient' ? 'success'
              : cashPlan.evaluation.status === 'tight' ? 'warning' : 'error'"
            :title="cashPlan.evaluation.label" :description="cashPlan.evaluation.action" />

          <el-form :model="planForm" label-width="120px">
            <el-form-item label="现金安全垫">
              <el-input-number v-model="planForm.min_cash" :min="0" :step="10000"
                               style="width: 100%" />
            </el-form-item>
            <el-form-item label="月均基础计划">
              <div>
                <strong>{{ money(cashPlan?.evaluation?.monthly_invest ?? cashPlan?.suggested_monthly) }}</strong>
                <div class="muted">根据所有启用中的定投计划自动计算</div>
              </div>
            </el-form-item>
            <el-form-item label="前瞻月数">
              <el-input-number v-model="planForm.emergency_months" :min="1" :max="60" :step="1"
                               style="width: 100%" />
            </el-form-item>
          </el-form>
          <el-button type="primary" :loading="submitting" @click="saveCashPlan">保存</el-button>
          <div class="disclaimer" style="margin-top: 12px">
            现金流计划只配置安全垫和评估周期；未来基础投入统一来自启用中的定投计划，
            不再维护第二套“每月计划投入”口径。市场增强金额会在每期建议中单独记录。
          </div>
        </el-card>
      </el-col>

      <el-col :span="12">
        <el-card shadow="never" style="height: 100%">
          <template #header>系统设置</template>
          <el-descriptions :column="1" border size="small" class="mb16">
            <el-descriptions-item v-for="k in CONFIG_KEYS" :key="k.key" :label="k.label">
              {{ sysConfig[k.key] ?? '—' }}
              <span class="muted">　{{ k.hint }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <el-form :model="cfgForm" label-width="80px">
            <el-form-item label="配置项">
              <el-select v-model="cfgForm.key" style="width: 100%" placeholder="选择">
                <el-option v-for="k in CONFIG_KEYS" :key="k.key" :value="k.key" :label="k.label" />
              </el-select>
            </el-form-item>
            <el-form-item label="值">
              <el-input v-model="cfgForm.value" />
            </el-form-item>
          </el-form>
          <el-button type="primary" :loading="submitting" @click="saveConfig">保存</el-button>

          <el-alert class="mb16" style="margin-top: 16px" type="info" :closable="false" show-icon
                    title="密钥不在这里配">
            <div class="disclaimer">
              Telegram Bot Token 和 Web 访问令牌只能通过服务器环境变量设置
              （可在 <code>monitor/config.py</code> 配置，环境变量也可覆盖），
              接口会拒绝写入这类键——密钥进数据库就等于进了备份文件和日志。
              Chat ID 不是密钥（只是个收件地址），所以可以在这里改。
            </div>
          </el-alert>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>
