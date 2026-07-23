/** 统一的展示格式化：金额千分位、百分比、涨跌色。前端只做呈现，不做业务判断。 */

export const money = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined || Number.isNaN(v)
    ? '—'
    : v.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits })

export const signedMoney = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined ? '—' : (v >= 0 ? '+' : '') + money(v, digits)

/** 小数比率 → 百分比文本。ratio=true 表示入参是 0~1 的小数，false 表示已是百分数。 */
export const percent = (v: number | null | undefined, digits = 1, ratio = true) =>
  v === null || v === undefined ? '—' : `${(ratio ? v * 100 : v).toFixed(digits)}%`

export const signedPercent = (v: number | null | undefined, digits = 1, ratio = true) =>
  v === null || v === undefined ? '—' : (v >= 0 ? '+' : '') + percent(v, digits, ratio)

/** 涨跌配色：涨红跌绿（A股习惯），零值中性。 */
export const pnlClass = (v: number | null | undefined) =>
  v === null || v === undefined || v === 0 ? 'pnl-flat' : v > 0 ? 'pnl-up' : 'pnl-down'

export const today = () => new Date().toISOString().slice(0, 10)

/** 后端枚举 → 中文标签 + Element Plus tag 类型 */
export const ZONE_LABEL: Record<string, string> = {
  high: '高位区域', normal: '正常区域', low: '低位区域',
  extreme: '极端区域', unknown: '数据不足',
}
export const ZONE_TAG: Record<string, string> = {
  high: 'danger', normal: 'success', low: 'warning', extreme: 'danger', unknown: 'info',
}

export const VALUATION_LABEL: Record<string, string> = {
  cheap: '偏低', normal: '正常', expensive: '偏高', unavailable: '不可用',
}
export const VALUATION_TAG: Record<string, string> = {
  cheap: 'success', normal: 'info', expensive: 'warning', unavailable: 'info',
}

export const ATTENTION_LABEL: Record<string, string> = {
  low: '低', normal: '正常', high: '高',
}

export const CONFIDENCE_LABEL: Record<string, string> = {
  high: '高', medium: '中', low: '低',
}

export const MARKET_STATE_LABEL: Record<string, string> = {
  normal: '正常', cheap: '低估', expensive: '高估', panic: '恐慌',
}
export const MARKET_STATE_TAG: Record<string, string> = {
  normal: 'info', cheap: 'success', expensive: 'warning', panic: 'danger',
}

/** 信号类型/等级：库里存的是英文枚举，界面一律显示中文，不把内部标识透给用户 */
export const SIGNAL_TYPE_LABEL: Record<string, string> = {
  asset: '资产综合',
  premium: '溢价', drawdown: '回撤', discipline: '纪律',
  cash: '现金', cash_plan: '现金流', allocation: '仓位',
}

export const SIGNAL_LEVEL_LABEL: Record<string, string> = {
  opportunity_0: '保持定投', opportunity_1: '一级机会',
  opportunity_2: '二级机会', opportunity_3: '三级机会',
  strong: '强提醒', red: '高风险', yellow: '注意', green: '正常',
  opportunity: '机会区', extreme: '极端区', watch: '关注区',
  chase_high: '追高', panic_opportunity: '恐慌机会',
  over: '超配', under: '低配', insufficient: '不足', tight: '偏紧',
}

/** 需要红色（更紧急）的等级；其余用橙色 */
const DANGER_LEVELS = new Set(['strong', 'red', 'extreme', 'insufficient', 'chase_high'])
export const signalLevelTag = (level: string) =>
  DANGER_LEVELS.has(level) ? 'danger' : 'warning'

export const label = (map: Record<string, string>, key: string) => map[key] ?? key
