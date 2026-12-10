# syntax=docker/dockerfile:1

# ---------- stage 1: build ----------
# Vite 8 uses Rolldown + lightningcss, both distributed as prebuilt Rust
# binaries. Building inside node:24-alpine (musl) on aarch64 lets npm resolve
# @rolldown/binding-linux-arm64-musl and lightningcss-linux-arm64-musl
# natively - no QEMU or cross-compilation required.
FROM node:24-alpine AS build
WORKDIR /app

# Copy manifests first so the dependency layer is cached across source edits.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .
RUN npm run build

# ---------- stage 2: serve ----------
FROM nginx:stable-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

# The nmap scan output is bind-mounted read-only at /usr/share/nginx/nmap at
# runtime (see compose). It is intentionally not baked into the image.

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1/ >/dev/null 2>&1 || exit 1

CMD ["nginx", "-g", "daemon off;"]
