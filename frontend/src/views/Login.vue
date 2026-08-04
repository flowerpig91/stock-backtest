<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const router = useRouter()
const route = useRoute()
const loading = ref(false)
const form = reactive({ username: '', password: '' })

async function submit() {
  if (!form.username.trim() || !form.password) {
    ElMessage.warning('请输入账号和密码')
    return
  }
  loading.value = true
  try {
    await api.login(form.username.trim(), form.password)
    ElMessage.success('登录成功')
    await router.replace(String(route.query.redirect || '/today'))
  } catch (error: any) {
    ElMessage.error(error.response?.data?.detail || '登录失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <el-card class="login-card" shadow="always">
      <div class="brand">📈 ETF Keep</div>
      <h1>欢迎回来</h1>
      <p class="muted">登录后查看你的投资计划、资金安排与长期记录。</p>
      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="账号">
          <el-input v-model="form.username" size="large" autocomplete="username" autofocus />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="form.password" size="large" type="password"
            show-password autocomplete="current-password" @keyup.enter="submit"
          />
        </el-form-item>
        <el-button type="primary" size="large" :loading="loading" class="submit" @click="submit">
          登录
        </el-button>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.login-page { min-height: 100vh; display: grid; place-items: center; padding: 24px;
  background: linear-gradient(145deg, #edf5ff 0%, #f7f9fc 50%, #eef8f1 100%); }
.login-card { width: min(420px, 100%); border-radius: 14px; }
.brand { color: var(--el-color-primary); font-size: 18px; font-weight: 700; }
h1 { margin: 18px 0 8px; font-size: 28px; }
.muted { margin: 0 0 24px; line-height: 1.6; }
.submit { width: 100%; margin-top: 6px; }
</style>
