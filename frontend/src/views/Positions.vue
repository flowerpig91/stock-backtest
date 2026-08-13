<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import AssetCurve from '@/components/AssetCurve.vue'
import { money, signedMoney, percent, signedPercent, pnlClass, today } from '@/utils/format'

const loading = ref(true)
const asset = ref<any>(null)
const trades = ref<any[]>([])
const cashInfo = ref<any>({ balance: 0, records: [] })
const watchlist = ref<any[]>([])
const executions = ref<any[]>([])
const snapshots = ref<any[]>([])
const dashboard = ref<any>(null)
const tab = ref('trades')

const EXECUTION_TYPE_LABEL: Record<string, string> = {
  scheduled_dca: '定投执行',
  enhanced_dca: '规则增强',
  manual_buy: '自主买入',
  rebalance: '调仓',
  sell: '卖出',
  unclassified: '其他',
}

const codeOptions = computed(() => {
  const seen = new Map<string, string>()
  watchlist.value.forEach((w) => seen.set(w.code, w.name))
  asset.value?.positions?.forEach((p: any) => seen.set(p.code, p.name))
  return [...seen].map(([code, name]) => ({ code, name }))
})

async function load() {
  loading.value = true
  try {
    const [a, t, c, w, e, s, d] = await Promise.all([
      api.positions(), api.trades(), api.cash(), api.watchlist(), api.planExecutions(),
      api.snapshots(180), api.dashboard(),
    ])
    asset.value = a
    trades.value = t   // 后端已按交易日期、同日记录顺序倒序
    cashInfo.value = c
    watchlist.value = w
    executions.value = e
    snapshots.value = s
    dashboard.value = d
  } finally {
    loading.value = false
  }
}

/* ── 模式A：记一笔 ── */
const tradeDlg = ref(false)
const tradeForm = reactive({
  code: '', action: 'buy', shares: 0, price: 0, fee: 0, date: today(), note: '',
  execution_type: 'manual_buy', plan_execution_id: null as number | null,
  buy_reasons: [] as string[],
})
const submitting = ref(false)
const eligibleTradeExecutions = computed(() => executions.value.filter((row: any) =>
  tradeForm.action === 'buy'
  && row.code === tradeForm.code
  && ['pending', 'completed'].includes(row.status)
  && row.lifecycle_status !== 'not_started'
  && row.scheduled_date <= tradeForm.date
  && tradeForm.date <= row.window_end,
))
const suggestedExecution = computed(() =>
  eligibleTradeExecutions.value.find((row: any) => row.status === 'pending')
  ?? eligibleTradeExecutions.value[0]
  ?? null,
)
const selectedExecution = computed(() =>
  executions.value.find((row: any) => row.id === tradeForm.plan_execution_id) ?? null,
)
const strategyContext = computed(() =>
  dashboard.value?.investment_guide?.items?.find((row: any) => row.code === tradeForm.code)
  ?? null,
)
const calculatedAmount = computed(() =>
  tradeForm.shares > 0 && tradeForm.price > 0
    ? Number((tradeForm.shares * tradeForm.price).toFixed(2))
    : 0,
)

watch(
  () => [tradeForm.code, tradeForm.date, tradeForm.action],
  () => {
    if (!eligibleTradeExecutions.value.some(
      (row: any) => row.id === tradeForm.plan_execution_id,
    )) {
      tradeForm.plan_execution_id = null
      if (tradeForm.action === 'buy') tradeForm.execution_type = 'manual_buy'
    }
  },
)

watch(() => tradeForm.execution_type, (value) => {
  if (!['scheduled_dca', 'enhanced_dca'].includes(value)) {
    tradeForm.plan_execution_id = null
  }
})

function linkSuggestedExecution(type = 'scheduled_dca') {
  if (!suggestedExecution.value) return
  tradeForm.plan_execution_id = suggestedExecution.value.id
  tradeForm.execution_type = type
}

function keepManualBuy() {
  tradeForm.plan_execution_id = null
  tradeForm.execution_type = 'manual_buy'
}

function openTrade() {
  Object.assign(tradeForm, {
    code: '', action: 'buy', shares: 0, price: 0, fee: 0, date: today(), note: '',
    execution_type: 'manual_buy', plan_execution_id: null, buy_reasons: [],
  })
  tradeDlg.value = true
}

async function submitTrade() {
  if (!tradeForm.code || tradeForm.shares <= 0 || tradeForm.price <= 0) {
    ElMessage.warning('请填写标的、成交数量和成交价格')
    return
  }
  if (tradeForm.action === 'buy'
      && ['scheduled_dca', 'enhanced_dca'].includes(tradeForm.execution_type)
      && !tradeForm.plan_execution_id) {
    ElMessage.warning('定投执行或规则增强需要关联当前执行窗口内的计划')
    return
  }
  submitting.value = true
  try {
    const reasonText = tradeForm.action === 'buy' && tradeForm.buy_reasons.length
      ? `买入原因：${tradeForm.buy_reasons.join('、')}`
      : ''
    const note = [reasonText, tradeForm.note.trim()].filter(Boolean).join('；')
    const { buy_reasons: _buyReasons, ...payload } = tradeForm
    const r = await api.createTrade({
      ...payload,
      note,
      execution_type: tradeForm.action === 'sell' ? 'sell' : tradeForm.execution_type,
      plan_execution_id: (
        tradeForm.action === 'buy'
        && ['scheduled_dca', 'enhanced_dca'].includes(tradeForm.execution_type)
      ) ? tradeForm.plan_execution_id : null,
    })
    ElMessage.success(
      `已记录：持仓 ${r.position_shares} 份，成本 ${r.avg_cost}，现金 ${money(r.cash_balance)}`,
    )
    tradeDlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

/* ── 计划关联：只改元数据，不重算交易/现金/持仓 ── */
const linkDlg = ref(false)
const selectedTrade = ref<any>(null)
const linkForm = reactive({ plan_execution_id: null as number | null })
const pendingExecutions = computed(() => executions.value.filter(
  (row: any) =>
    row.code === selectedTrade.value?.code
    && ['pending', 'completed'].includes(row.status)
    && row.lifecycle_status !== 'not_started'
    && row.scheduled_date <= selectedTrade.value?.date
    && selectedTrade.value?.date <= row.window_end,
))

function openLink(row: any) {
  selectedTrade.value = row
  linkForm.plan_execution_id = row.plan_execution_id ?? null
  linkDlg.value = true
}

async function submitLink() {
  if (!selectedTrade.value) return
  submitting.value = true
  try {
    await api.linkTradePlan(selectedTrade.value.id, {
      plan_execution_id: linkForm.plan_execution_id,
      execution_type: linkForm.plan_execution_id ? 'scheduled_dca' : 'manual_buy',
    })
    ElMessage.success(linkForm.plan_execution_id ? '已关联计划' : '已取消计划关联')
    linkDlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

/* ── 模式B：快速同步 ── */
const syncDlg = ref(false)
const syncForm = reactive({ code: '', shares: 0, avg_cost: 0, date: today(), note: '月度校准' })

function openSync(code = '') {
  Object.assign(syncForm, { code, shares: 0, avg_cost: 0, date: today(), note: '月度校准' })
  const p = asset.value?.positions?.find((x: any) => x.code === code)
  if (p) {
    syncForm.shares = p.shares
    syncForm.avg_cost = p.avg_cost
  }
  syncDlg.value = true
}

async function submitSync() {
  if (!syncForm.code) {
    ElMessage.warning('请选择标的')
    return
  }
  submitting.value = true
  try {
    const { code, ...body } = syncForm
    const r = await api.syncPosition(code, body)
    ElMessage.success(`已同步：${r.shares} 份，成本 ${r.avg_cost}`)
    syncDlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

/* ── 出入金 ── */
const cashDlg = ref(false)
const cashForm = reactive({ action: 'deposit', amount: 0, date: today(), note: '' })

function openCash() {
  Object.assign(cashForm, { action: 'deposit', amount: 0, date: today(), note: '' })
  cashDlg.value = true
}

async function submitCash() {
  if (cashForm.amount <= 0) {
    ElMessage.warning('金额必须大于 0')
    return
  }
  submitting.value = true
  try {
    const r = await api.changeCash({ ...cashForm })
    ElMessage.success(`已记录，现金余额 ${money(r.balance)}`)
    cashDlg.value = false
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
      <h2 style="margin: 0">持仓管理</h2>
      <div style="flex: 1" />
      <el-button type="primary" @click="openTrade">
        <el-icon><EditPen /></el-icon>&nbsp;记一笔
      </el-button>
      <el-button @click="openSync()">
        <el-icon><RefreshRight /></el-icon>&nbsp;快速同步
      </el-button>
      <el-button @click="openCash">
        <el-icon><Money /></el-icon>&nbsp;出入金
      </el-button>
    </div>

    <el-alert class="mb16" type="info" :closable="false" show-icon
              title="两种录入模式，按习惯二选一，历史都完整保留">
      <div class="disclaimer">
        <b>记一笔</b>（流水模式）：逐笔记录买卖，成本精确，适合交易较多的情况。<br />
        <b>快速同步</b>（推荐）：每月对着券商 App 录一次持仓份额与成本，成本低；系统以最近一次同步为起点，
        再叠加之后的流水算出当前持仓——两种方式互不覆盖。
      </div>
    </el-alert>

    <!-- 持仓明细 -->
    <el-card shadow="never" class="mb16">
      <template #header>
        <span>持仓明细</span>
        <span class="muted">
          　总资产 {{ money(asset?.total_asset) }}
          权益 {{ money(asset?.stock_value) }}（占总资产 {{ percent(asset?.equity_ratio) }}）
          现金 {{ money(asset?.cash) }}
          累计盈亏 <span :class="pnlClass(asset?.total_profit)">{{ signedMoney(asset?.total_profit, 2) }}</span>
          浮动盈亏 <span :class="pnlClass(asset?.unrealized_profit)">{{ signedMoney(asset?.unrealized_profit, 2) }}</span>
        </span>
      </template>
      <el-table :data="asset?.positions ?? []" empty-text="暂无持仓">
        <el-table-column prop="code" label="代码" width="90" />
        <el-table-column prop="name" label="名称" min-width="140" />
        <el-table-column prop="shares" label="份额" width="110" align="right">
          <template #default="{ row }">{{ money(row.shares) }}</template>
        </el-table-column>
        <el-table-column prop="avg_cost" label="成本" width="100" align="right">
          <template #default="{ row }">{{ row.avg_cost.toFixed(4) }}</template>
        </el-table-column>
        <el-table-column prop="price" label="现价" width="100" align="right">
          <template #default="{ row }">{{ row.price.toFixed(4) }}</template>
        </el-table-column>
        <el-table-column prop="market_value" label="市值" width="120" align="right">
          <template #default="{ row }">{{ money(row.market_value, 2) }}</template>
        </el-table-column>
        <el-table-column label="总资产占比" width="110" align="right">
          <template #default="{ row }">{{ percent(row.current_total_ratio) }}</template>
        </el-table-column>
        <el-table-column label="权益内部占比" width="120" align="right">
          <template #default="{ row }">{{ percent(row.current_equity_ratio) }}</template>
        </el-table-column>
        <el-table-column label="盈亏" width="130" align="right">
          <template #default="{ row }">
            <span :class="pnlClass(row.profit_loss)">{{ signedMoney(row.profit_loss, 2) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="收益率" width="100" align="right">
          <template #default="{ row }">
            <span :class="pnlClass(row.profit_rate)">{{ signedPercent(row.profit_rate) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openSync(row.code)">同步</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="asset?.missing_prices?.length" class="muted" style="margin-top: 8px">
        ⚠️ 以下标的没有取到最新价格，已按成本价估值：{{ asset.missing_prices.join('、') }}
      </div>
    </el-card>

    <!-- 资产曲线属于资产详情，不占用首页的决策首屏 -->
    <el-card shadow="never" class="mb16">
      <template #header>
        <span>资产详情 · 历史曲线</span>
        <span class="muted">　用于长期复盘，不作为今日操作依据</span>
      </template>
      <AssetCurve :snapshots="snapshots" />
    </el-card>

    <!-- 流水 -->
    <el-card shadow="never">
      <el-tabs v-model="tab">
        <el-tab-pane label="交易流水" name="trades">
          <el-table :data="trades" size="small" max-height="420" empty-text="暂无交易记录">
            <el-table-column prop="date" label="日期" width="110" />
            <el-table-column prop="code" label="代码" width="90" />
            <el-table-column label="方向" width="80">
              <template #default="{ row }">
                <el-tag :type="row.action === 'buy' ? 'danger' : 'success'" size="small">
                  {{ row.action === 'buy' ? '买入' : '卖出' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="shares" label="份额" width="100" align="right" />
            <el-table-column prop="price" label="价格" width="90" align="right" />
            <el-table-column prop="gross_amount" label="成交金额" width="110" align="right">
              <template #default="{ row }">{{ money(row.gross_amount, 2) }}</template>
            </el-table-column>
            <el-table-column prop="fee" label="费用" width="80" align="right" />
            <el-table-column prop="net_amount" label="实际现金" width="110" align="right">
              <template #default="{ row }">{{ money(row.net_amount, 2) }}</template>
            </el-table-column>
            <el-table-column label="交易来源" width="110">
              <template #default="{ row }">
                <el-tag size="small" effect="plain">
                  {{ EXECUTION_TYPE_LABEL[row.execution_type] ?? row.execution_type }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="关联计划" min-width="190">
              <template #default="{ row }">
                <template v-if="row.plan_execution">
                  {{ row.plan_execution.name }} · {{ row.plan_execution.scheduled_date }}
                </template>
                <span v-else class="muted">未关联计划</span>
              </template>
            </el-table-column>
            <el-table-column prop="note" label="备注" min-width="120" />
            <el-table-column label="操作" width="90" fixed="right">
              <template #default="{ row }">
                <el-button v-if="row.action === 'buy'" link type="primary"
                           size="small" @click="openLink(row)">
                  关联计划
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane name="cash">
          <template #label>现金台账（余额 {{ money(cashInfo.balance) }}）</template>
          <el-table :data="[...cashInfo.records].reverse()" size="small" max-height="420"
                    empty-text="暂无现金记录">
            <el-table-column prop="date" label="日期" width="110" />
            <el-table-column prop="change_type" label="类型" width="100" />
            <el-table-column prop="source_type" label="来源" width="100">
              <template #default="{ row }">
                <el-tag size="small" effect="plain"
                        :type="row.source_type === 'trade' ? 'info' : 'primary'">
                  {{ row.source_type === 'trade' ? '交易联动' : row.source_type }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="金额" width="130" align="right">
              <template #default="{ row }">
                <span :class="pnlClass(row.amount)">{{ signedMoney(row.amount, 2) }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="balance" label="余额" width="130" align="right">
              <template #default="{ row }">{{ money(row.balance, 2) }}</template>
            </el-table-column>
            <el-table-column prop="note" label="备注" min-width="180" />
          </el-table>
          <div class="muted" style="margin-top: 8px">
            标记"交易联动"的记录由「记一笔」自动生成，不需要也不应该再手工记一次现金变动。
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <el-dialog v-model="linkDlg" title="关联定投计划" width="480px">
      <el-form label-width="88px">
        <el-form-item label="交易">
          <span>{{ selectedTrade?.date }} · {{ selectedTrade?.code }} ·
            {{ money(selectedTrade?.net_amount, 2) }}</span>
        </el-form-item>
        <el-form-item label="所属计划">
          <el-select v-model="linkForm.plan_execution_id" clearable
                     placeholder="选择该ETF待执行计划" style="width: 100%">
            <el-option v-for="row in pendingExecutions" :key="row.id" :value="row.id"
                       :label="`${row.scheduled_date} ${row.name} · ${row.status === 'completed' ? '已完成' : '待执行'} · 计划 ${money(row.suggested_amount)}`" />
          </el-select>
        </el-form-item>
      </el-form>
      <div class="disclaimer">
        这里只修改交易归属，不修改成交金额、现金、持仓和成本。多笔交易可以关联同一次计划。
      </div>
      <template #footer>
        <el-button @click="linkDlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitLink">
          保存关联
        </el-button>
      </template>
    </el-dialog>

    <!-- 记一笔 -->
    <el-dialog v-model="tradeDlg" title="记录一次投资行为" width="620px">
      <el-form :model="tradeForm" label-width="100px">
        <el-divider content-position="left">交易信息</el-divider>
        <el-form-item label="标的">
          <el-select v-model="tradeForm.code" filterable allow-create placeholder="选择或输入代码"
                     style="width: 100%">
            <el-option v-for="o in codeOptions" :key="o.code" :value="o.code"
                       :label="`${o.code} ${o.name}`" />
          </el-select>
        </el-form-item>
        <el-form-item label="方向">
          <el-radio-group v-model="tradeForm.action">
            <el-radio-button value="buy">买入</el-radio-button>
            <el-radio-button value="sell">卖出</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="成交数量">
          <el-input-number v-model="tradeForm.shares" :min="0" :step="100" :precision="0"
                           style="width: 100%" />
        </el-form-item>
        <el-form-item label="成交价">
          <el-input-number v-model="tradeForm.price" :min="0" :step="0.001" :precision="4"
                           style="width: 100%" />
        </el-form-item>
        <el-form-item label="手续费">
          <el-input-number v-model="tradeForm.fee" :min="0" :step="0.5" :precision="2"
                           style="width: 100%" />
        </el-form-item>
        <el-form-item label="成交金额">
          <span>{{ calculatedAmount ? money(calculatedAmount, 2) : '—' }}</span>
          <span class="muted">　按成交数量 × 成交价自动计算（不含手续费）</span>
        </el-form-item>
        <el-form-item label="日期">
          <el-date-picker v-model="tradeForm.date" type="date" value-format="YYYY-MM-DD"
                          style="width: 100%" />
        </el-form-item>
        <template v-if="tradeForm.action === 'buy'">
          <el-divider content-position="left">投资行为分类</el-divider>
          <el-alert v-if="suggestedExecution && !tradeForm.plan_execution_id"
                    title="检测到该标的在当前日期存在可关联计划"
                    type="info" :closable="false" show-icon style="margin-bottom: 16px">
            <template #default>
              <div>
                {{ suggestedExecution.name }} · {{ suggestedExecution.scheduled_date }} ·
                建议 {{ money(suggestedExecution.suggested_amount) }}
              </div>
              <div style="margin-top: 8px">
                <el-button size="small" type="primary"
                           @click="linkSuggestedExecution('scheduled_dca')">
                  关联定投计划
                </el-button>
                <el-button size="small" @click="keepManualBuy">保持自主买入</el-button>
              </div>
            </template>
          </el-alert>
          <el-form-item label="交易来源">
            <el-radio-group v-model="tradeForm.execution_type">
              <el-radio-button value="scheduled_dca">定投执行</el-radio-button>
              <el-radio-button value="enhanced_dca">规则增强</el-radio-button>
              <el-radio-button value="manual_buy">自主买入</el-radio-button>
              <el-radio-button value="rebalance">调仓</el-radio-button>
              <el-radio-button value="unclassified">其他</el-radio-button>
            </el-radio-group>
          </el-form-item>
        <el-form-item v-if="['scheduled_dca', 'enhanced_dca'].includes(tradeForm.execution_type)"
                      label="关联计划">
          <el-select v-model="tradeForm.plan_execution_id" clearable
                     placeholder="选择当前执行窗口内的计划" style="width: 100%">
            <el-option v-for="row in eligibleTradeExecutions" :key="row.id" :value="row.id"
                       :label="`${row.scheduled_date} ${row.name} · ${row.status === 'completed' ? '已完成，可追加关联' : '待执行'} · 建议 ${money(row.suggested_amount)}`" />
          </el-select>
          <span class="muted">仅显示同标的且交易日期处于执行窗口内的计划。</span>
        </el-form-item>
          <el-form-item v-if="tradeForm.execution_type === 'enhanced_dca'" label="规则上下文">
            <div class="behavior-context">
              <div>当前回撤：{{ strategyContext?.pct_from_high != null
                ? strategyContext.pct_from_high + '%' : '暂无数据' }}</div>
              <div>配置状态：{{ strategyContext?.allocation_status_label
                ?? strategyContext?.position_status ?? '暂无数据' }}</div>
              <div>现金状态：{{ dashboard?.investment_guide?.cash_status ?? '暂无数据' }}</div>
              <div>规则说明：{{ selectedExecution?.advice_reason
                ?? strategyContext?.explanation ?? '暂无规则说明' }}</div>
            </div>
          </el-form-item>
          <el-form-item v-if="tradeForm.execution_type === 'manual_buy'" label="买入原因">
            <el-checkbox-group v-model="tradeForm.buy_reasons">
              <el-checkbox value="市场回撤">市场回撤</el-checkbox>
              <el-checkbox value="配置不足">配置不足</el-checkbox>
              <el-checkbox value="估值机会">估值机会</el-checkbox>
              <el-checkbox value="个人判断">个人判断</el-checkbox>
              <el-checkbox value="其他">其他</el-checkbox>
            </el-checkbox-group>
            <div class="muted">可选；保存到备注，用于后续复盘。</div>
          </el-form-item>
        </template>
        <el-form-item label="备注">
          <el-input v-model="tradeForm.note" type="textarea" :rows="2"
                    placeholder="可选：记录这次投资行为的补充说明" />
        </el-form-item>
      </el-form>
      <div class="disclaimer">
        交易来源只用于计划执行与行为复盘。提交后仍按原流程更新交易流水、现金台账和持仓，
        现金不需要另记一笔。
      </div>
      <template #footer>
        <el-button @click="tradeDlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitTrade">提交</el-button>
      </template>
    </el-dialog>

    <!-- 快速同步 -->
    <el-dialog v-model="syncDlg" title="快速同步持仓（推荐）" width="480px">
      <el-form :model="syncForm" label-width="88px">
        <el-form-item label="标的">
          <el-select v-model="syncForm.code" filterable allow-create placeholder="选择或输入代码"
                     style="width: 100%">
            <el-option v-for="o in codeOptions" :key="o.code" :value="o.code"
                       :label="`${o.code} ${o.name}`" />
          </el-select>
        </el-form-item>
        <el-form-item label="实际份额">
          <el-input-number v-model="syncForm.shares" :min="0" :step="100" style="width: 100%" />
        </el-form-item>
        <el-form-item label="实际成本">
          <el-input-number v-model="syncForm.avg_cost" :min="0" :step="0.001" :precision="4"
                           style="width: 100%" />
        </el-form-item>
        <el-form-item label="同步日期">
          <el-date-picker v-model="syncForm.date" type="date" value-format="YYYY-MM-DD"
                          style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="syncForm.note" />
        </el-form-item>
      </el-form>
      <div class="disclaimer">
        对着券商 App 填当前真实的份额与成本即可。这条记录会成为持仓计算的新起点，
        之前的交易流水不会被删除或修改。
      </div>
      <template #footer>
        <el-button @click="syncDlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitSync">同步</el-button>
      </template>
    </el-dialog>

    <!-- 出入金 -->
    <el-dialog v-model="cashDlg" title="出入金" width="520px">
      <el-form :model="cashForm" label-width="72px">
        <el-form-item label="方向">
          <el-radio-group v-model="cashForm.action">
            <el-radio-button value="deposit">入金</el-radio-button>
            <el-radio-button value="income">收入</el-radio-button>
            <el-radio-button value="transfer_in">账户转入</el-radio-button>
            <el-radio-button value="withdraw">出金</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="金额">
          <el-input-number v-model="cashForm.amount" :min="0" :step="1000" style="width: 100%" />
        </el-form-item>
        <el-form-item label="日期">
          <el-date-picker v-model="cashForm.date" type="date" value-format="YYYY-MM-DD"
                          style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="cashForm.note" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="cashDlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCash">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.behavior-context {
  width: 100%;
  padding: 10px 12px;
  line-height: 1.8;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color-light);
  border-radius: 6px;
}
</style>
