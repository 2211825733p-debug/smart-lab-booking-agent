<!--
  根组件 App.vue
  作用：作为整个单页应用（SPA）的最外层容器，所有一级路由（如 /login 登录页、/manager 后台框架）都会渲染到 <router-view /> 中
-->
<script setup></script>

<template>
  <!-- 一级路由出口：根据当前浏览器网址自动渲染对应的页面组件 -->
  <router-view />
</template>

<style scoped></style>
