# syntax=docker/dockerfile:1

FROM node:22-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html tsconfig.json vite.config.ts ./
COPY src ./src

ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

RUN npm run build


FROM nginx:1.27-alpine AS runtime

ENV API_UPSTREAM=http://api:8000 \
    CSP_S3_CONNECT_SRC="http://127.0.0.1:4566 http://localhost:4566 https://*.s3.ap-south-1.amazonaws.com https://*.s3.amazonaws.com" \
    CSP_S3_IMG_SRC="http://127.0.0.1:4566 http://localhost:4566 https://*.s3.ap-south-1.amazonaws.com https://*.s3.amazonaws.com"

COPY --from=builder /app/dist /usr/share/nginx/html
COPY docker/nginx/99-security-headers.conf /etc/nginx/snippets/99-security-headers.conf
COPY docker/nginx/default.conf.template /etc/nginx/templates/default.conf.template

EXPOSE 80

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
    CMD wget -q -O /dev/null http://127.0.0.1/nginx-healthz || exit 1
