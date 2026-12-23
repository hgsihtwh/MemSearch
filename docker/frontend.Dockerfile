# Сайт: сборка Vite и раздача через Caddy, запросы /api идут в backend.
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
# На медленной сети Node бросает соединение через 250 мс (ETIMEDOUT) — даём больше времени.
ENV NODE_OPTIONS=--network-family-autoselection-attempt-timeout=5000
RUN npm ci --no-audit --no-fund --maxsockets 8
COPY frontend/ ./
ARG VITE_TELEGRAM_ENABLED=false
ENV VITE_TELEGRAM_ENABLED=$VITE_TELEGRAM_ENABLED
RUN npm run build

FROM caddy:2.10-alpine
COPY docker/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
