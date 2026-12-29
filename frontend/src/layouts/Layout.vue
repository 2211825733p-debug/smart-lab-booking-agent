<!--
  后台主体布局框架 Layout.vue
  包含：
  1. 演示模式顶部说明栏（仅 VITE_DEMO_MODE=true）
  2. 响应式顶部栏 + 左侧固定导航（桌面端） / 抽屉菜单（移动端 < 768px）
  3. 管理员/学生角色菜单区分（前端隐藏仅作体验优化，真正权限由后端实时鉴权兜底）
-->
<template>
  <div>
    <!-- 仅在 GitHub Pages 纯前端演示构建（VITE_DEMO_MODE=true）下显示顶部透明说明条与重置按钮 -->
    <div v-if="isDemoMode" class="demo-banner">
      <span>
        <strong>在线演示</strong> · 数据仅保存在本机，助手使用本地规则。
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
      <el-header class="layout-header">
        <!-- 左侧：移动端汉堡按钮 + Logo 与系统名称 -->
        <div class="header-brand">
          <el-button
            class="mobile-menu-btn"
            text
            :icon="MenuIcon"
            aria-label="展开导航菜单"
            @click="mobileMenuOpen = true"
          />
          <img class="brand-logo" src="@/assets/imgs/logo.png" alt="logo" />
          <div class="brand-title">智能实验室预约系统</div>
        </div>

        <!-- 右侧：真实登录用户信息 + 角色徽章 + 下拉菜单 -->
        <div class="header-user">
          <el-tag :type="userInfo?.role === 'admin' ? 'danger' : 'success'" size="small">
            {{ userInfo?.role === 'admin' ? '管理员' : '学生' }}
          </el-tag>
          <el-dropdown @command="handleCommand">
            <div style="display: flex; align-items: center; cursor: pointer; outline: none">
              <el-avatar :size="30" :src="userInfo?.avatar" style="background-color: #409eff">
                {{ userInfo?.name?.slice(0, 1) || '用' }}
              </el-avatar>
              <div class="header-username">{{ userInfo?.name || '未登录' }}</div>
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

      <!-- 下半部分：左侧菜单（桌面端） + 抽屉菜单（移动端） + 右侧二级路由内容区 -->
      <el-container>
        <el-aside width="220px" class="desktop-aside">
          <el-menu router :default-active="route.path" style="height: 100%; border-right: none">
            <el-menu-item index="/manager/home">
              <el-icon><MenuIcon /></el-icon>
              <span>系统首页</span>
            </el-menu-item>

            <el-menu-item index="/manager/lablist" v-if="userInfo?.role === 'student'">
              <el-icon><OfficeBuilding /></el-icon>
              <span>实验室列表</span>
            </el-menu-item>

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
            <el-menu-item
              index="/manager/ai-usage"
              v-if="!isDemoMode && userInfo?.role === 'admin'"
            >
              <el-icon><DataAnalysis /></el-icon>
              <span>AI 用量统计</span>
            </el-menu-item>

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

        <!-- 移动端导航抽屉 -->
        <el-drawer
          v-model="mobileMenuOpen"
          title="导航菜单"
          direction="ltr"
          size="230px"
          :with-header="true"
        >
          <el-menu
            router
            :default-active="route.path"
            style="border-right: none"
            @select="mobileMenuOpen = false"
          >
            <el-menu-item index="/manager/home">
              <el-icon><MenuIcon /></el-icon>
              <span>系统首页</span>
            </el-menu-item>
            <el-menu-item index="/manager/lablist" v-if="userInfo?.role === 'student'">
              <el-icon><OfficeBuilding /></el-icon>
              <span>实验室列表</span>
            </el-menu-item>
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
            <el-menu-item
              index="/manager/ai-usage"
              v-if="!isDemoMode && userInfo?.role === 'admin'"
            >
              <el-icon><DataAnalysis /></el-icon>
              <span>AI 用量统计</span>
            </el-menu-item>
            <el-menu-item index="/manager/my-reservation">
              <el-icon><Tickets /></el-icon>
              <span>我的预约</span>
            </el-menu-item>
            <el-menu-item index="/manager/ai-chat">
              <el-icon><ChatDotRound /></el-icon>
              <span>AI 智能助手</span>
            </el-menu-item>
          </el-menu>
        </el-drawer>

        <el-main class="layout-main">
          <router-view />
        </el-main>
      </el-container>
    </el-container>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Menu as MenuIcon } from '@element-plus/icons-vue'
import { logoutApi } from '@/api/auth'
import { useUser } from '@/utils/user'

const route = useRoute()
const router = useRouter()
const mobileMenuOpen = ref(false)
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
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 6px 16px;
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

.layout-header {
  display: flex;
  align-items: center;
  border-bottom: 1px solid #ddd;
  background-color: #fff;
  padding: 0 16px;
}

.header-brand {
  flex: 1;
  display: flex;
  align-items: center;
  min-width: 0;
}

.mobile-menu-btn {
  display: none;
  margin-right: 4px;
  padding: 6px;
  font-size: 20px;
}

.brand-logo {
  width: 34px;
  flex-shrink: 0;
}

.brand-title {
  margin-left: 8px;
  font-size: 20px;
  font-weight: bold;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.header-user {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.header-username {
  margin-left: 6px;
}

.desktop-aside {
  background-color: #fff;
  border-right: 1px solid #eee;
}

.layout-main {
  padding: 16px;
  min-width: 0;
}

@media (max-width: 768px) {
  .mobile-menu-btn {
    display: inline-flex;
  }
  .desktop-aside {
    display: none;
  }
  .brand-title {
    font-size: 16px;
  }
  .header-username {
    display: none;
  }
  .layout-main {
    padding: 12px;
  }
}
</style>
