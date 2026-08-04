<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { routes } from '@/router'
import { api, getStoredUser } from '@/api'
import { ElMessage } from 'element-plus'

const route = useRoute()
const router = useRouter()
const menuItems = routes.filter((r) => r.meta?.title)
const blankLayout = computed(() => route.meta?.layout === 'blank')
const currentUser = computed(() => getStoredUser())
const passwordOpen = ref(false)
const passwordLoading = ref(false)
const passwordForm = reactive({ current: '', next: '', confirm: '' })
const activeMenu = computed(
  () => (route.meta?.parent as string | undefined) ?? route.path,
)
async function logout() {
  await api.logout()
  await router.replace('/login')
}
async function changePassword() {
  if (passwordForm.next.length < 8) {
    ElMessage.warning('新密码至少需要8个字符')
    return
  }
  if (passwordForm.next !== passwordForm.confirm) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  passwordLoading.value = true
  try {
    await api.changePassword(passwordForm.current, passwordForm.next)
    ElMessage.success('密码已修改，请重新登录')
    passwordOpen.value = false
    await logout()
  } finally {
    passwordLoading.value = false
  }
}
</script>

<template>
  <router-view v-if="blankLayout" />
  <el-container v-else style="height: 100vh">
    <el-aside width="200px" style="border-right: 1px solid var(--el-border-color-light)">
      <div style="padding: 18px 16px; font-weight: 600; font-size: 16px">
        📈 ETF Keep
        <div class="muted" style="font-weight: 400">长期投资陪伴</div>
      </div>
      <el-menu :default-active="activeMenu" router>
        <el-menu-item v-for="m in menuItems" :key="m.path" :index="m.path">
          <el-icon><component :is="m.meta!.icon" /></el-icon>
          <span>{{ m.meta!.title }}</span>
        </el-menu-item>
      </el-menu>
      <div class="muted" style="padding: 16px; line-height: 1.7">
        券商负责买卖与扣款，<br />这里负责计划、陪伴、<br />资金安排与长期记录。
      </div>
      <div style="margin: auto 16px 16px; border-top: 1px solid var(--el-border-color-light); padding-top: 14px">
        <div style="font-size: 13px; margin-bottom: 8px">{{ currentUser?.display_name || currentUser?.username }}</div>
        <el-button text type="primary" style="padding: 0" @click="passwordOpen = true">修改密码</el-button>
        <el-button text type="primary" style="padding: 0" @click="logout">退出登录</el-button>
      </div>
    </el-aside>

    <el-main style="padding: 0; overflow: auto">
      <router-view v-slot="{ Component }">
        <keep-alive><component :is="Component" /></keep-alive>
      </router-view>
    </el-main>
  </el-container>

  <el-dialog v-model="passwordOpen" title="修改登录密码" width="420px">
    <el-form label-position="top">
      <el-form-item label="当前密码"><el-input v-model="passwordForm.current" type="password" show-password /></el-form-item>
      <el-form-item label="新密码"><el-input v-model="passwordForm.next" type="password" show-password /></el-form-item>
      <el-form-item label="确认新密码"><el-input v-model="passwordForm.confirm" type="password" show-password /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="passwordOpen = false">取消</el-button>
      <el-button type="primary" :loading="passwordLoading" @click="changePassword">确认修改</el-button>
    </template>
  </el-dialog>
</template>
