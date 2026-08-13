<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from '@/api'

const router = useRouter()
const route = useRoute()
const loading = ref(false)
const form = reactive({ email: '', code: '', displayName: '', registering: false })
const codeLoading = ref(false)

async function requestCode() {
  if (!form.email.includes('@')) return ElMessage.warning('请输入有效邮箱')
  codeLoading.value = true
  try {
    await api.requestEmailCode(form.email.trim(), form.registering ? 'register' : 'login')
    ElMessage.success('验证码已发送')
  } finally { codeLoading.value = false }
}

async function submit() {
  if (!form.email.trim() || !form.code) {
    ElMessage.warning('请输入邮箱和验证码')
    return
  }
  loading.value = true
  try {
    await api.emailAuth(form.email.trim(), form.code, form.registering, form.displayName)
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
      <p class="muted">使用邮箱验证码注册或登录。</p>
      <el-radio-group v-model="form.registering" class="mode">
        <el-radio-button :value="false">登录</el-radio-button>
        <el-radio-button :value="true">注册</el-radio-button>
      </el-radio-group>
      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="邮箱">
          <el-input v-model="form.email" size="large" autocomplete="email" autofocus />
        </el-form-item>
        <el-form-item v-if="form.registering" label="显示名称（可选）">
          <el-input v-model="form.displayName" size="large" />
        </el-form-item>
        <el-form-item label="验证码">
          <el-input v-model="form.code" size="large" autocomplete="one-time-code" @keyup.enter="submit">
            <template #append><el-button :loading="codeLoading" @click="requestCode">获取验证码</el-button></template>
          </el-input>
        </el-form-item>
        <el-button type="primary" size="large" :loading="loading" class="submit" @click="submit">
          {{ form.registering ? '注册并登录' : '登录' }}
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
.mode { width: 100%; margin: 12px 0 18px; }
h1 { margin: 18px 0 8px; font-size: 28px; }
.muted { margin: 0 0 24px; line-height: 1.6; }
.submit { width: 100%; margin-top: 6px; }
</style>
