# ETF Keep 前端

Vue3 + Vite + TypeScript + Element Plus + ECharts。UI 组件一律用 Element Plus，
图表用 ECharts（经 vue-echarts 封装），不自己造轮子——项目里只写业务组装和展示格式化。

## 开发

```bash
npm install
npm run dev          # 前端 5173，/api 自动代理到后端 127.0.0.1:8000
```

后端另开一个终端：

```bash
cd .. && uvicorn web.main:app --reload --port 8000
```

本地配置 `monitor/config.py` 中默认关闭 WAL，方便同时用 Navicat 打开 SQLite
数据库：

```python
SQLITE_WAL_ENABLED = False
```

线上环境建议改为 `True`。修改后需重启后端进程，且不要同时运行另一个仍启用 WAL
的后端进程。

## 构建

```bash
npm run build        # 产物到 frontend/dist
```

`web/main.py` 会自动挂载 `frontend/dist`，构建完直接访问后端端口即可，
不需要单独起前端服务、也不需要 Nginx。

## 页面（8 个，全部已实现）

| 页面 | 路径 | 内容 |
|---|---|---|
| 仪表盘 | `/dashboard` | 资产总览、现金流计划、投资状态四维星级、今日定投计划、今日状态卡、资产曲线+最大回撤、最近信号（可标记已查看/已处理） |
| 持仓管理 | `/positions` | 持仓明细、记一笔（模式A）、快速同步（模式B）、出入金、交易流水、现金台账 |
| 资产配置 | `/allocation` | 大类饼图（含现金）、目标 vs 实际条形图、偏离明细、目标/上下限编辑 |
| 关注列表 | `/watchlist` | 关注标的增删、ETF 基础信息 |
| 定投计划 | `/plans` | 计划配置（频率/执行日/金额/加码/状态/生效起）、定投打卡、投资纪律卡片 |
| 策略参数 | `/strategy` | 六组策略阈值在线编辑、现金流计划、非敏感系统设置 |
| 市场监控 | `/market` | 每日位置报表、多周期区间位置、QDII 溢价历史（带均值线）、信号历史、月度复盘 |
| 财富规划 | `/wealth` | 三档情景复利曲线、财富里程碑时间线、本金 vs 复利拆解、熊市心理模拟 |

## 约定

- **所有内部枚举都要翻成中文再展示**：`red`/`opportunity`/`extreme` 这类是库里的标识，
  不要直接透给界面。映射表统一放 `src/utils/format.ts`。
- **涨红跌绿**：`pnlClass()` 统一处理，不要在组件里各写一套颜色判断。
- **金额/百分比格式化**走 `format.ts`，不在模板里手写 `toFixed`。
- 页面只做展示与录入，任何"该买多少"的计算都来自后端——前端不重新实现业务规则。

## 访问令牌

后端绑 `127.0.0.1` 且未设 `ETF_ACCESS_TOKEN` 时无需令牌。部署到服务器后，
首次请求返回 401，页面会弹框让你输入令牌并存进 localStorage。
