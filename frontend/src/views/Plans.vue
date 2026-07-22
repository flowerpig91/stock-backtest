<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/api'
import { money, today } from '@/utils/format'

const loading = ref(true)
const submitting = ref(false)
const plans = ref<any[]>([])
const suggested = ref(0)
const checkins = ref<any[]>([])
const discipline = ref<any>(null)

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
const checkablePlans = computed(() => plans.value.filter((p) => p.can_checkin_today))

async function load() {
  loading.value = true
  try {
    const [p, c, d] = await Promise.all([
      api.plans(), api.checkins(), api.discipline('ytd'),
    ])
    plans.value = p.plans
    suggested.value = p.suggested_monthly
    checkins.value = [...c].reverse()
    discipline.value = d
  } finally {
    loading.value = false
  }
}

const dlg = ref(false)
const form = reactive({
  code: '', frequency: 'weekly', normal_amount: 0, boost_ratio: 1.5,
  weekday: 'mon', status: 'active', start_date: null as string | null,
})

function openEdit(row?: any) {
  Object.assign(form, row
    ? { ...row }
    : { code: '', frequency: 'weekly', normal_amount: 0, boost_ratio: 1.5,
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
    await api.setPlan({ ...form })
    ElMessage.success('已保存')
    dlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

/* 打卡：模式B 用户用来弥补纪律统计精度 */
const ckDlg = ref(false)
const ckForm = reactive({ code: '', date: today(), status: 'DONE', note: '' })

function openCheckin(code = '') {
  const plan = plans.value.find((p) => p.code === code)
  if (code && !plan?.can_checkin_today) {
    ElMessage.warning('今天不是该标的的定投执行日，不能打卡')
    return
  }
  Object.assign(ckForm, { code, date: today(), status: 'DONE', note: '' })
  ckDlg.value = true
}

async function submitCheckin() {
  if (!ckForm.code) {
    ElMessage.warning('请选择标的')
    return
  }
  submitting.value = true
  try {
    await api.addCheckin({ ...ckForm })
    ElMessage.success('已打卡')
    ckDlg.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

const CK_META: Record<string, { label: string; tag: string }> = {
  DONE: { label: '已完成', tag: 'success' },
  SKIP: { label: '按建议跳过', tag: 'info' },
  UNKNOWN: { label: '未标记', tag: 'warning' },
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="mb16" style="display: flex; align-items: center; gap: 12px">
      <h2 style="margin: 0">定投计划</h2>
      <span class="muted">系统只做展示、记录与建议，不代替券商执行扣款</span>
      <div style="flex: 1" />
      <el-button :disabled="checkablePlans.length === 0" @click="openCheckin()">
        <el-icon><Check /></el-icon>&nbsp;定投打卡
      </el-button>
      <el-button type="primary" @click="openEdit()">
        <el-icon><Plus /></el-icon>&nbsp;新增计划
      </el-button>
    </div>

    <el-row :gutter="16" class="mb16">
      <el-col :span="16">
        <el-card shadow="never">
          <template #header>
            <span>计划配置</span>
            <span class="muted">　按当前计划折算月度投入约 {{ money(suggested) }}</span>
          </template>
          <el-table :data="plans" empty-text="暂无定投计划">
            <el-table-column prop="code" label="代码" width="90" />
            <el-table-column label="频率" width="90">
              <template #default="{ row }">{{ row.frequency === 'weekly' ? '每周' : '每月' }}</template>
            </el-table-column>
            <el-table-column label="执行日" width="90">
              <template #default="{ row }">
                {{ row.frequency === 'weekly'
                  ? (WEEKDAYS.find(w => w.value === row.weekday)?.label ?? '周一')
                  : `每月 ${Number(row.start_date?.slice(8, 10) ?? 1)} 日` }}
              </template>
            </el-table-column>
            <el-table-column label="常规金额" width="110" align="right">
              <template #default="{ row }">{{ money(row.normal_amount) }}</template>
            </el-table-column>
            <el-table-column label="加码倍数" width="100" align="right">
              <template #default="{ row }">×{{ row.boost_ratio }}</template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag size="small" :type="STATUS_META[row.status]?.tag ?? 'info'">
                  {{ STATUS_META[row.status]?.label ?? row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="生效起" width="115">
              <template #default="{ row }">
                <span class="muted">{{ row.start_date ?? '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
                <el-tooltip :disabled="row.can_checkin_today" content="今天不是该标的的定投执行日">
                  <span>
                    <el-button link size="small" :disabled="!row.can_checkin_today"
                               @click="openCheckin(row.code)">打卡</el-button>
                  </span>
                </el-tooltip>
              </template>
            </el-table-column>
          </el-table>
          <div class="disclaimer" style="margin-top: 10px">
            <b>状态</b>是你自己的长期安排：启用 / 暂停（先停一停，配置保留）/ 停用（不再定投，也不计入纪律统计）。
            这与仪表盘上"本次建议暂停（溢价过高）"是两回事——后者只是当天的提示，不会改动这里的设置。<br />
            <b>生效起</b>决定纪律统计的分母从哪天开始算，避免把建立计划之前的周次也算成"漏投"。
          </div>
        </el-card>
      </el-col>

      <el-col :span="8">
        <el-card shadow="never" style="height: 100%">
          <template #header>投资纪律（年初至今）</template>
          <template v-if="discipline?.total?.planned">
            <el-statistic title="执行率"
                          :value="(discipline.total.completion_rate ?? 0) * 100"
                          :precision="0" suffix="%" />
            <div style="margin: 10px 0">
              <el-tag :type="discipline.total.rating === '优秀' ? 'success'
                : discipline.total.rating === '需改进' ? 'danger' : 'warning'">
                {{ discipline.total.rating }}
              </el-tag>
              <span class="muted">
                　{{ discipline.total.done }} / {{ discipline.total.planned }} 次
              </span>
            </div>
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item label="按建议跳过">
                {{ discipline.total.skipped }} 次（已从分母扣除）
              </el-descriptions-item>
              <el-descriptions-item label="未标记">
                {{ discipline.total.unknown }} 次（待确认，不算失败）
              </el-descriptions-item>
            </el-descriptions>
            <div class="disclaimer" style="margin-top: 10px">
              长期投资失败大多不是策略问题，而是跌了不敢买、涨了追高、中途放弃。
              执行率比收益数字更值得盯。
            </div>
          </template>
          <el-empty v-else description="暂无有效计划" :image-size="70" />
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never">
      <template #header>
        <span>打卡记录</span>
        <span class="muted">　没有逐笔流水时，用打卡保证纪律统计仍然可信</span>
      </template>
      <el-table :data="checkins" size="small" max-height="360" empty-text="暂无打卡记录">
        <el-table-column prop="date" label="日期" width="120" />
        <el-table-column prop="code" label="代码" width="100" />
        <el-table-column label="状态" width="140">
          <template #default="{ row }">
            <el-tag size="small" :type="CK_META[row.status]?.tag ?? 'info'">
              {{ CK_META[row.status]?.label ?? row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="note" label="备注" min-width="220" />
      </el-table>
    </el-card>

    <el-dialog v-model="dlg" title="定投计划" width="460px">
      <el-form :model="form" label-width="96px">
        <el-form-item label="标的代码">
          <el-input v-model="form.code" placeholder="如 510300" />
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
        <el-form-item label="常规金额">
          <el-input-number v-model="form.normal_amount" :min="0" :step="500" style="width: 100%" />
        </el-form-item>
        <el-form-item label="加码倍数">
          <el-input-number v-model="form.boost_ratio" :min="1" :max="3" :step="0.1" :precision="1"
                           style="width: 100%" />
          <span class="muted">回撤进入机会区/极端区时按此倍数加码</span>
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio-button value="active">启用</el-radio-button>
            <el-radio-button value="paused">暂停</el-radio-button>
            <el-radio-button value="disabled">停用</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="生效起始日">
          <el-date-picker v-model="form.start_date" type="date" value-format="YYYY-MM-DD"
                          style="width: 100%" placeholder="留空则保留原值" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="ckDlg" title="定投打卡" width="420px">
      <el-form :model="ckForm" label-width="72px">
        <el-form-item label="标的">
          <el-select v-model="ckForm.code" filterable style="width: 100%" placeholder="选择标的">
            <el-option v-for="p in checkablePlans" :key="p.code" :value="p.code" :label="p.code" />
          </el-select>
        </el-form-item>
        <el-form-item label="日期">
          <el-date-picker v-model="ckForm.date" type="date" value-format="YYYY-MM-DD"
                          disabled style="width: 100%" />
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group v-model="ckForm.status">
            <el-radio-button value="DONE">已完成</el-radio-button>
            <el-radio-button value="SKIP">按建议跳过</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="ckForm.note" placeholder="如：溢价过高，改场外申购" />
        </el-form-item>
      </el-form>
      <div class="disclaimer">
        「按建议跳过」会从纪律统计的分母里扣除——那是主动决策，不是纪律问题。
      </div>
      <template #footer>
        <el-button @click="ckDlg = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCheckin">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>
