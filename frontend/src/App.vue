<script setup lang="ts">
import { useRoute } from 'vue-router'
import { routes } from '@/router'

const route = useRoute()
const menuItems = routes.filter((r) => r.meta?.title)
</script>

<template>
  <el-container style="height: 100vh">
    <el-aside width="200px" style="border-right: 1px solid var(--el-border-color-light)">
      <div style="padding: 18px 16px; font-weight: 600; font-size: 16px">
        📈 ETF Keep
        <div class="muted" style="font-weight: 400">定投驾驶舱</div>
      </div>
      <el-menu :default-active="route.path" router>
        <el-menu-item v-for="m in menuItems" :key="m.path" :index="m.path">
          <el-icon><component :is="m.meta!.icon" /></el-icon>
          <span>{{ m.meta!.title }}</span>
        </el-menu-item>
      </el-menu>
      <div class="muted" style="padding: 16px; line-height: 1.7">
        券商负责买卖与扣款，<br />这里负责看全局、找风险、<br />提醒纪律、记录复盘。
      </div>
    </el-aside>

    <el-main style="padding: 0; overflow: auto">
      <router-view v-slot="{ Component }">
        <keep-alive><component :is="Component" /></keep-alive>
      </router-view>
    </el-main>
  </el-container>
</template>
