# === 前端构建阶段 ===
# Tailwind v4 / Vite 6 需要 Node 20+，alpine + pnpm 会按 lockfile 拉 musl native binary。
# BASE_REGISTRY 默认 docker.io，国内拉不到可换 daocloud / 阿里云镜像：
#   docker-compose build --build-arg BASE_REGISTRY=docker.m.daocloud.io
ARG BASE_REGISTRY=docker.io
FROM ${BASE_REGISTRY}/library/node:20-alpine AS builder

# 可由发布 workflow 从 git tag 注入，用于前端 About 页展示版本；未传时由 Vite 回退读取 tauri.conf.json。
ARG VITE_APP_VERSION=
ENV VITE_APP_VERSION=${VITE_APP_VERSION}

# pnpm pin 到 9.x：lockfile 是 v9 生成；pnpm 11 要求 Node 22+ 与 node:20 不兼容
RUN corepack enable && corepack prepare pnpm@9.15.0 --activate

WORKDIR /app

# 国内加速：npm 包从腾讯云 npm 镜像拉
# 注意：registry.npmmirror.com（淘宝源）在 Docker 容器内 ETIMEDOUT 不可达，已换腾讯云镜像（容器内验证可达）
RUN pnpm config set registry https://mirrors.cloud.tencent.com/npm/

# 复制前端源码（宿主机本地的 node_modules 已在 .dockerignore 排除，
# 避免把本地装坏过的依赖带进镜像造成 COPY 冲突）
# 注意：package.json 中 @ant-design/x 已钉死为 2.7.0，与仓库自带 lockfile 不一致，
# 故用 --no-frozen-lockfile 让其按当前 package.json 重新解析。
COPY ./BillNote_frontend/ ./
RUN pnpm install --no-frozen-lockfile
RUN pnpm run build

# --- 阶段2：使用 nginx 作为静态服务器 ---
# 重新声明 ARG —— buildkit 跨阶段不自动继承
ARG BASE_REGISTRY=docker.io
FROM ${BASE_REGISTRY}/library/nginx:1.25-alpine

RUN rm -rf /etc/nginx/conf.d/default.conf
COPY ./BillNote_frontend/deploy/default.conf /etc/nginx/conf.d/default.conf

# 拷贝构建产物
COPY --from=builder /app/dist /usr/share/nginx/html
