# Vue 3 + Vite 多阶段构建镜像（Node 22 构建 -> Nginx 静态托管与反向代理）
FROM node:22-alpine AS builder

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:1.27-alpine

# 替换支持 Vue History 路由、/api 转发与 SSE 禁缓冲的 Nginx 配置
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
