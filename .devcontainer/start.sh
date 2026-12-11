#!/usr/bin/env bash
# ==============================================================================
# GitHub Codespaces 自动启动脚本（.devcontainer/start.sh）
# 作用：在云端 Codespaces 启动后，等待 Docker-in-Docker 就绪并拉起全栈 Compose 服务
# 说明：
#   - 若访客未配置 LLM_API_KEY，传统预约/管理/看板功能仍可立即正常使用；
#   - 若访客已在 Codespaces Secrets 或终端设置了 LLM_API_KEY，会自动透传给后端容器。
# ==============================================================================
set -euo pipefail

# 1. 等待 Docker-in-Docker 守护进程就绪（最多等待 30 秒，防止刚开机时 daemon 尚未完成初始化）
echo "[Codespaces] 正在等待 Docker 服务就绪..."
for i in $(seq 1 30); do
  if docker info >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if ! docker info >/dev/null 2>&1; then
  echo "[Codespaces] Docker 守护进程未在预期时间内就绪，请稍后手动执行: docker compose up -d --build"
  exit 1
fi

# 2. 构建并启动 MySQL 8.0 + FastAPI + Vue/Nginx 全栈，等待后端健康检查通过
echo "[Codespaces] 正在启动智能实验室预约系统全栈（MySQL + FastAPI + Vue/Nginx）..."
docker compose up -d --build --wait --wait-timeout 240

echo "=================================================================="
echo " ✅ 全栈已就绪！请在浏览器打开转发的 5173 端口访问前端界面"
echo "    演示账号：管理员 admin / admin123 | 学生 student / 123456"
echo "    如需体验 AI 对话，可在终端注入你自己的 Key 并刷新后端容器："
echo "    export LLM_API_KEY=\"sk-your-key\" && docker compose up -d backend"
echo "=================================================================="
