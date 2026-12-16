# syntax=docker/dockerfile:1.7
FROM node:24-alpine

ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:${PATH}

WORKDIR /workspace/frontend

RUN corepack enable \
    && addgroup -S -g 10001 app \
    && adduser -S -u 10001 -G app app \
    && mkdir -p /pnpm \
    && chown app:app /workspace/frontend /pnpm

COPY --chown=app:app frontend/package.json frontend/pnpm-lock.yaml ./
USER app
RUN pnpm install --frozen-lockfile

COPY --chown=app:app frontend ./

ARG VITE_API_BASE_URL=/api/v1
ARG VITE_WS_URL
ARG VITE_AUTH_MODE=demo
ARG VITE_OIDC_ISSUER
ARG VITE_OIDC_CLIENT_ID=last-mile-web
ARG VITE_OIDC_API_AUDIENCE=last-mile-api
ARG VITE_OIDC_API_CLIENT_ID=last-mile-api
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_WS_URL=${VITE_WS_URL} \
    VITE_AUTH_MODE=${VITE_AUTH_MODE} \
    VITE_OIDC_ISSUER=${VITE_OIDC_ISSUER} \
    VITE_OIDC_CLIENT_ID=${VITE_OIDC_CLIENT_ID} \
    VITE_OIDC_API_AUDIENCE=${VITE_OIDC_API_AUDIENCE} \
    VITE_OIDC_API_CLIENT_ID=${VITE_OIDC_API_CLIENT_ID}

RUN pnpm build

EXPOSE 5173

CMD ["node", "./node_modules/vite/bin/vite.js", "preview", "--host", "0.0.0.0", "--port", "5173"]
