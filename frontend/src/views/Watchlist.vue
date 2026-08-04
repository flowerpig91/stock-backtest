<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api'
import {
  money, percent, label, ZONE_LABEL, ZONE_TAG,
  SIGNAL_TYPE_LABEL, SIGNAL_LEVEL_LABEL, signalLevelTag,
} from '@/utils/format'

const loading = ref(true)
const submitting = ref(false)
const initializingCode = ref('')
const watchlist = ref<any[]>([])

async function load() {
  loading.value = true
  try {
    watchlist.value = await api.watchlist()
  } finally {
    loading.value = false
  }
}

const dlg = ref(false)
const editing = ref(false)
const form = reactive({
  code: '', name: '', region: 'cn', qdii: false,
  market: 'A股', type: '', index_name: '', currency: 'CNY',
})

function openAdd() {
  editing.value = false
  Object.assign(form, { code: '', name: '', region: 'cn', qdii: false,
    market: 'A股', type: '', index_name: '', currency: 'CNY' })
  dlg.value = true
}

function openEdit(row: any) {
  editing.value = true
  Object.assign(form, {
    code: row.code, name: row.name, region: row.region, qdii: row.qdii,
    market: row.market || 'A股', type: row.type || '',
    index_name: row.index_name || '', currency: row.currency || 'CNY',
  })
  dlg.value = true
}

async function submit() {
  if (!form.code || !form.name) {
    ElMessage.warning('请填写代码和名称')
    return
  }
  submitting.value = true
  try {
    await api.addWatchlist({ ...form })
    ElMessage.success(editing.value ? '已更新监控标的' : '已加入关注列表，可点击“同步数据”补齐历史行情')
    dlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

async function initialize(row: any) {
  initializingCode.value = row.code
  try {
    const result = await api.initializeWatchlist(row.code, 365)
    if (result.status === 'completed') {
      ElMessage.success(`${row.name} 数据同步完成`)
    } else {
      const historyError = result.steps?.history?.error
      const scanError = result.steps?.market_scan?.error
      ElMessage.warning(`部分数据同步完成：${historyError || scanError || '请稍后重试'}`)
    }
    await load()
  } finally {
    initializingCode.value = ''
  }
}

const PLAN_STATUS: Record<string, string> = {
  active: '启用', paused: '暂停', disabled: '停用',
}
const PREMIUM_LEVEL: Record<string, string> = {
  green: '正常', yellow: '注意', red: '高风险', strong: '强提醒', unknown: '无数据',
}
const premiumTag = (level?: string) =>
  level === 'red' || level === 'strong' ? 'danger' : level === 'yellow' ? 'warning' : 'success'

const drawdownTag = (key?: string) => ({
  normal_volatility: 'success', medium_adjustment: 'warning',
  low_opportunity: 'warning', deep_drawdown: 'danger', unknown: 'info',
}[key ?? 'unknown'] ?? 'info')

async function remove(row: any) {
  // 取关只是停止日常监控，历史数据不删——先把这点说清楚再让用户确认
  await ElMessageBox.confirm(
    `将 ${row.name}（${row.code}）移出关注列表？该标的的持仓、交易与历史信号都会保留，只是不再每日监控。`,
    '确认移出', { type: 'warning', confirmButtonText: '移出', cancelButtonText: '取消' },
  )
  await api.removeWatchlist(row.code)
  ElMessage.success('已移出，历史数据已保留')
  await load()
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">关注列表</h2>
      <span class="muted">每日扫描的标的范围</span>
      <div style="flex: 1" />
      <el-button type="primary" @click="openAdd">
        <el-icon><Plus /></el-icon>&nbsp;添加标的
      </el-button>
    </div>

    <el-alert class="mb16" type="info" :closable="false" show-icon
              title="改关注列表不需要改代码、不需要重启">
      <div class="disclaimer">
        标记为 QDII 的标的会额外监控场内溢价——纳指、标普、日经这类跨境 ETF 常年存在溢价，
        高溢价时场内追买等于用高于净值的价格接盘，是长期投资者最容易踩的坑。
        新增标的后可在操作栏点击“同步数据”，单独回补该标的近一年数据并刷新多周期位置。
      </div>
    </el-alert>

    <el-card shadow="never">
      <template #header>
        <span>监控中（{{ watchlist.length }}）</span>
        <span class="muted">　价格、持仓、计划与风险状态汇总</span>
      </template>
      <el-table :data="watchlist" empty-text="关注列表为空" size="small">
        <el-table-column label="标的" min-width="170" fixed="left">
          <template #default="{ row }">
            <b>{{ row.name }}</b>
            <div class="muted">{{ row.code }} · {{ row.index_name || row.type || row.market || '未补充资料' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="区域" width="95">
          <template #default="{ row }">
            <el-tag size="small" :type="row.region === 'us' ? 'warning' : 'success'">
              {{ row.region === 'us' ? '美国资产' : '中国资产' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最新价格" width="115" align="right">
          <template #default="{ row }">
            <b>{{ row.latest_price == null ? '—' : money(row.latest_price, 3) }}</b>
            <div class="muted">{{ row.price_date || '暂无行情' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="持仓" min-width="125" align="right">
          <template #default="{ row }">
            <template v-if="row.position">
              <b>{{ money(row.position.market_value) }}</b>
              <div class="muted">{{ money(row.position.shares) }} 份</div>
            </template>
            <span v-else class="muted">未持仓</span>
          </template>
        </el-table-column>
        <el-table-column label="定投计划" min-width="120">
          <template #default="{ row }">
            <template v-if="row.plan">
              <el-tag size="small" :type="row.plan.status === 'active' ? 'success' : 'info'">
                {{ PLAN_STATUS[row.plan.status] ?? row.plan.status }}
              </el-tag>
              <div class="muted">{{ row.plan.frequency === 'weekly' ? '每周' : '每月' }} {{ money(row.plan.normal_amount) }}</div>
            </template>
            <span v-else class="muted">未配置</span>
          </template>
        </el-table-column>
        <el-table-column label="52周区间" min-width="130">
          <template #default="{ row }">
            <el-tag v-if="row.position_zone" size="small" :type="ZONE_TAG[row.position_zone]">
              {{ label(ZONE_LABEL, row.position_zone) }}
            </el-tag>
            <div v-if="row.position_52w_pct != null" class="muted">
              区间 {{ percent(row.position_52w_pct, 1, false) }}
            </div>
            <span v-if="!row.position_zone && row.position_52w_pct == null" class="muted">暂无数据</span>
          </template>
        </el-table-column>
        <el-table-column label="52周回撤" min-width="135">
          <template #default="{ row }">
            <template v-if="row.pct_from_high != null">
              <el-tag size="small" :type="drawdownTag(row.drawdown_52w_status?.key)">
                {{ row.drawdown_52w_status?.label ?? '数据不足' }}
                {{ row.drawdown_52w_status?.stars ?? '' }}
              </el-tag>
              <div class="muted">距高点 {{ percent(row.pct_from_high, 1, false) }}</div>
            </template>
            <span v-else class="muted">暂无数据</span>
          </template>
        </el-table-column>
        <el-table-column label="60天位置" min-width="125">
          <template #default="{ row }">
            <template v-if="row.position_60d_pct != null || row.pct_from_60d_high != null">
              <b v-if="row.position_60d_pct != null">
                区间 {{ percent(row.position_60d_pct, 1, false) }}
              </b>
              <div v-if="row.pct_from_60d_high != null" class="muted">
                距高点 {{ percent(row.pct_from_60d_high, 1, false) }}
              </div>
            </template>
            <span v-else class="muted">暂无数据</span>
          </template>
        </el-table-column>
        <el-table-column label="QDII溢价" min-width="125">
          <template #default="{ row }">
            <template v-if="row.qdii">
              <el-tag v-if="row.premium" size="small" :type="premiumTag(row.premium.level)">
                {{ PREMIUM_LEVEL[row.premium.level] ?? row.premium.level }}
              </el-tag>
              <div v-if="row.premium?.premium_pct != null" class="muted">
                {{ percent(row.premium.premium_pct, 2, false) }}
              </div>
              <span v-if="!row.premium" class="muted">等待扫描</span>
            </template>
            <span v-else class="muted">非 QDII</span>
          </template>
        </el-table-column>
        <el-table-column label="最近信号" min-width="150">
          <template #default="{ row }">
            <template v-if="row.latest_signal">
              <el-tag size="small" :type="signalLevelTag(row.latest_signal.level)">
                {{ label(SIGNAL_TYPE_LABEL, row.latest_signal.signal_type) }} ·
                {{ label(SIGNAL_LEVEL_LABEL, row.latest_signal.level) }}
              </el-tag>
              <div class="muted">{{ row.latest_signal.ts }}</div>
            </template>
            <span v-else class="muted">暂无信号</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button link type="success" size="small"
                       :loading="initializingCode === row.code"
                       @click="initialize(row)">同步数据</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">移出</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dlg" :title="editing ? '编辑监控标的' : '添加监控标的'" width="500px">
      <el-form :model="form" label-width="88px">
        <el-form-item label="代码">
          <el-input v-model="form.code" :disabled="editing" placeholder="如 513500" />
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="form.name" placeholder="如 标普500ETF" />
        </el-form-item>
        <el-form-item label="区域">
          <el-radio-group v-model="form.region">
            <el-radio-button value="cn">中国资产</el-radio-button>
            <el-radio-button value="us">美国资产</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="跨境QDII">
          <el-switch v-model="form.qdii" />
          <span class="muted">　开启后每日监控场内溢价</span>
        </el-form-item>
        <el-divider content-position="left">基础信息</el-divider>
        <el-form-item label="市场">
          <el-input v-model="form.market" placeholder="如 A股 / QDII" />
        </el-form-item>
        <el-form-item label="资产类型">
          <el-input v-model="form.type" placeholder="如 宽基 / 成长 / 互联网" />
        </el-form-item>
        <el-form-item label="跟踪指数">
          <el-input v-model="form.index_name" placeholder="如 CSI300 / NASDAQ100" />
        </el-form-item>
        <el-form-item label="币种">
          <el-select v-model="form.currency" style="width: 100%">
            <el-option value="CNY" label="人民币 CNY" />
            <el-option value="USD" label="美元 USD" />
            <el-option value="HKD" label="港币 HKD" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">
          {{ editing ? '保存' : '添加' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>
