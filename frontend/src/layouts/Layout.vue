<!--
  后台主体布局框架 Layout.vue
  第 08 章升级：
  1. 顶部栏动态展示当前登录用户的真实姓名与角色标签（管理员 / 学生）
  2. 左侧菜单结合 v-if 做前端角色区分（管理员看管理菜单，学生不显示后台管理菜单）
  3. 点击「退出登录」真正清空 localStorage 中的 Token 与用户信息，再跳回 /login
-->
<template>
  <div>
    <!-- 仅在 GitHub Pages 纯前端演示构建（VITE_DEMO_MODE=true）下显示顶部透明说明条与重置按钮 -->
    <div v-if="isDemoMode" class="demo-banner">
      <span>
        🧪 当前为 <strong>GitHub Pages 在线交互演示版</strong>（数据保存在当前浏览器
        <code>localStorage</code>，AI 助手由本地规则模拟 SSE 与确认卡片）；完整 MySQL 并发锁与真实大模型部署请见
        <a
          href="https://github.com/2211825733p-debug/smart-lab-booking-agent"
          target="_blank"
          rel="noopener noreferrer"
        >
          GitHub 仓库
        </a>
      </span>
      <el-button size="small" type="warning" plain @click="handleResetDemo">
        重置示例数据
      </el-button>
    </div>

    <el-container :style="{ minHeight: isDemoMode ? 'calc(100vh - 38px)' : '100vh' }">
      <!-- 顶部导航栏 -->
      <el-header
        style="
          display: flex;
          align-items: center;
          border-bottom: 1px solid #ddd;
          background-color: #fff;
        "
      >
        <!-- 左侧：Logo 与系统名称 -->
        <div
          style="flex: 1; display: flex; align-items: center; font-size: 22px; font-weight: bold"
        >
          <img style="width: 36px" src="@/assets/imgs/logo.png" alt="logo" />
          <div style="margin-left: 8px">智能实验室预约系统</div>
        </div>

        <!-- 右侧：真实登录用户信息 + 角色徽章 + 下拉菜单 -->
        <div style="display: flex; align-items: center; gap: 12px">
          <el-tag :type="userInfo?.role === 'admin' ? 'danger' : 'success'" size="small">
            {{ userInfo?.role === 'admin' ? '管理员' : '学生' }}
          </el-tag>
          <el-dropdown @command="handleCommand">
            <div style="display: flex; align-items: center; cursor: pointer; outline: none">
              <el-avatar :size="30" :src="userInfo?.avatar" style="background-color: #409eff">
                {{ userInfo?.name?.slice(0, 1) || '用' }}
              </el-avatar>
              <div style="margin-left: 6px">{{ userInfo?.name || '未登录' }}</div>
              <el-icon style="margin-left: 4px"><ArrowDown /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">个人信息</el-dropdown-item>
                <el-dropdown-item command="password">修改密码</el-dropdown-item>
                <el-dropdown-item divided command="logout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <!-- 下半部分：左侧菜单 + 右侧二级路由内容区 -->
      <el-container>
        <el-aside width="220px" style="background-color: #fff; border-right: 1px solid #eee">
          <el-menu router :default-active="route.path" style="height: 100%; border-right: none">
            <el-menu-item index="/manager/home">
              <el-icon><IconMenu /></el-icon>
              <span>系统首页</span>
            </el-menu-item>

            <!-- 学生端只读浏览实验室入口（第 17 章新增；管理员也可点或用下方管理页） -->
            <el-menu-item index="/manager/lablist" v-if="userInfo?.role === 'student'">
              <el-icon><OfficeBuilding /></el-icon>
              <span>实验室列表</span>
            </el-menu-item>

            <!-- 仅管理员可见的管理菜单（注意：前端隐藏只是体验优化，真正权限安全由后端 get_current_admin 兜底） -->
            <el-menu-item index="/manager/lab" v-if="userInfo?.role === 'admin'">
              <el-icon><House /></el-icon>
              <span>实验室管理</span>
            </el-menu-item>
            <el-menu-item index="/manager/equipment" v-if="userInfo?.role === 'admin'">
              <el-icon><Setting /></el-icon>
              <span>设备列表管理</span>
            </el-menu-item>
            <el-menu-item index="/manager/reservation-audit" v-if="userInfo?.role === 'admin'">
              <el-icon><Checked /></el-icon>
              <span>预约审核管理</span>
            </el-menu-item>
            <el-menu-item index="/manager/user" v-if="userInfo?.role === 'admin'">
              <el-icon><User /></el-icon>
              <span>用户管理</span>
            </el-menu-item>

            <!-- 所有已登录用户可见菜单 -->
            <el-menu-item index="/manager/my-reservation">
              <el-icon><Tickets /></el-icon>
              <span>我的预约</span>
            </el-menu-item>
            <el-menu-item index="/manager/ai-chat">
              <el-icon><ChatDotRound /></el-icon>
              <span>AI 智能助手</span>
            </el-menu-item>
          </el-menu>
        </el-aside>

        <el-main>
          <router-view />
        </el-main>
      </el-container>
    </el-container>
  </div>
</template>

<script setup>
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Menu as IconMenu } from '@element-plus/icons-vue'
import { logoutApi } from '@/api/auth'
import { useUser } from '@/utils/user'

const route = useRoute()
const router = useRouter()
// 引入全局响应式登录用户状态，登录/改资料/退登时顶部栏会自动同步更新
const { userInfo, clearLoginData } = useUser()
// 是否处于 GitHub Pages 纯前端交互演示模式
const isDemoMode = import.meta.env.VITE_DEMO_MODE === 'true'

/** 重置演示模式下的浏览器 localStorage 数据库并刷新页面 */
const handleResetDemo = async () => {
  if (!isDemoMode) return
  const { resetDemoDatabase } = await import('@/demo/mockServer')
  resetDemoDatabase()
  ElMessage.success('演示数据已恢复为初始状态')
  window.location.reload()
}

/**
 * 处理右上角用户下拉菜单点击事件
 * @param {string} command 菜单标识：profile | password | logout
 */
const handleCommand = async (command) => {
  if (command === 'profile') {
    router.push('/manager/profile')
  } else if (command === 'password') {
    router.push('/manager/password')
  } else if (command === 'logout') {
    // 先通知后端递增 token_version 真正吊销当前 JWT（即使后端暂时不可达，也不阻塞前端本地清缓存）
    try {
      await logoutApi()
    } catch {
      // 忽略网络或已过期异常，确保用户一定能退出
    }
    clearLoginData()
    ElMessage.success('已退出登录')
    router.push('/login')
  }
}
</script>

<style scoped>
.demo-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 18px;
  min-height: 38px;
  box-sizing: border-box;
  background-color: #fff7e6;
  border-bottom: 1px solid #ffd591;
  color: #873800;
  font-size: 13px;
}

.demo-banner a {
  color: #1677ff;
  font-weight: 500;
  text-decoration: underline;
}
</style>
