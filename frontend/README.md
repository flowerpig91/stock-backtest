# ETF Keep Web

ETF Keep 的 Web 客户端，使用 Vue 3 + TypeScript + Vite 构建。它和 iOS 客户端复用后端 `/api/v1`，业务口径由后端统一计算。

## 技术栈

- Vue 3
- TypeScript
- Vite 6
- Vue Router
- Element Plus
- ECharts / vue-echarts
- Axios

## 开发

要求 Node.js 20+、npm 10+，并先在 `127.0.0.1:8000` 启动 ETF Keep 后端。

```bash
npm ci
npm run dev
```

打开 <http://127.0.0.1:5173>。Vite 会把 `/api` 代理到 `http://127.0.0.1:8000`，无需单独配置 CORS。

## 登录

Web 使用邮箱验证码注册/登录：

1. `POST /api/v1/auth/email/code`
2. `POST /api/v1/auth/email/register` 或 `/auth/email/login`
3. 后续请求携带 Bearer access token
4. access token 过期后通过 refresh token 自动刷新

当前后端验证码仍是 MVP 固定验证码实现。生产发布前需要接入真实邮件服务，详见仓库根 [README](../README.md)。

## 构建

```bash
npm run build
```

产物写入 `frontend/dist/`。FastAPI 启动时会自动托管该目录，并处理 Vue Router history fallback。

本地预览构建产物：

```bash
npm run preview
```

## 目录

```text
src/api/       API 客户端、令牌刷新
src/router/    页面路由和登录守卫
src/views/     功能页面
src/App.vue    主布局与导航
```

## 开发约定

- 不在 Web 端重复实现盈亏、计划执行或纪律统计算法
- 不绕过后端直接读取数据库
- 新增用户接口必须依赖当前登录用户，禁止跨用户聚合
- 金额、状态和字段名称尽量复用后端已有定义
- 提交前至少运行 `npm run build`
