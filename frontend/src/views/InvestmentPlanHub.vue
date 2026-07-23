<script setup lang="ts">
import { useRouter } from 'vue-router'

const router = useRouter()

const sections = [
  {
    path: '/allocation',
    icon: 'PieChart',
    title: '目标配置',
    question: '长期希望资金如何分配？',
    description: '设置现金目标和权益内部配置，查看当前结构与最终目标金额。',
  },
  {
    path: '/plans',
    icon: 'Calendar',
    title: '定投计划',
    question: '每个标的何时投入多少？',
    description: '管理执行频率、日期、基础金额和每一期计划完成情况。',
  },
  {
    path: '/positions',
    icon: 'Wallet',
    title: '持仓与交易',
    question: '当前实际持有什么？',
    description: '查看持仓、成本、交易流水，并把交易关联到对应计划。',
  },
  {
    path: '/watchlist',
    icon: 'Star',
    title: '候选标的',
    question: '哪些ETF值得持续观察？',
    description: '记录候选ETF，查看多周期位置和QDII溢价状态。',
  },
  {
    path: '/strategy',
    icon: 'Setting',
    title: '投资规则',
    question: '市场变化时如何调整？',
    description: '管理回撤增强、溢价限制、现金安全垫和其他高级规则。',
  },
]
</script>

<template>
  <div class="page">
    <div class="page-title mb16">
      <div>
        <h2>我的投资计划</h2>
        <span class="muted">把标的、目标配置、基础投入和增强规则放在同一个长期框架里</span>
      </div>
    </div>

    <el-alert
      class="mb16"
      type="info"
      :closable="false"
      title="这里回答“我要怎么投”；今天是否需要操作，请前往「今日陪伴」。"
    />

    <div class="plan-grid">
      <el-card
        v-for="section in sections"
        :key="section.path"
        shadow="hover"
        class="plan-entry"
        @click="router.push(section.path)"
      >
        <div class="entry-header">
          <el-icon size="24"><component :is="section.icon" /></el-icon>
          <b>{{ section.title }}</b>
          <el-icon class="entry-arrow"><ArrowRight /></el-icon>
        </div>
        <div class="entry-question">{{ section.question }}</div>
        <div class="muted entry-description">{{ section.description }}</div>
      </el-card>
    </div>
  </div>
</template>

<style scoped>
.page-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.page-title h2 {
  margin: 0 0 4px;
}

.plan-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.plan-entry {
  cursor: pointer;
  transition: transform 0.15s ease;
}

.plan-entry:hover {
  transform: translateY(-2px);
}

.entry-header {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--el-color-primary);
}

.entry-header b {
  color: var(--el-text-color-primary);
  font-size: 17px;
}

.entry-arrow {
  margin-left: auto;
}

.entry-question {
  margin-top: 18px;
  font-weight: 600;
}

.entry-description {
  margin-top: 8px;
  line-height: 1.7;
}

@media (max-width: 767px) {
  .plan-grid {
    grid-template-columns: 1fr;
  }
}
</style>
