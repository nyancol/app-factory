# ── Build stage ────────────────────────────────────────────────────────────────
# The template is dependency-free, so "build" is the smoke gate: the image
# does not get built unless the healthz/backup-contract tests pass. Pin the
# exact base image digest-style (no floating tags in prod — the platform
# convention), matching the node version the tests ran on.
FROM node:26.12.1-slim AS build
WORKDIR /app
COPY package.json server.mjs ./
COPY lib ./lib
COPY test ./test
RUN node --test

# ── Runtime stage ──────────────────────────────────────────────────────────────
FROM node:26.12.1-slim AS runtime
WORKDIR /app

# Production defaults; everything is overridable at runtime via the compose
# environment / the Arcane-managed env. PORT is env-driven and never
# hardcoded: the healthcheck, Caddy upstream and zerobyte webhook origin all
# derive from it (places prod runs PORT=5173 against the same 3000 default).
ENV NODE_ENV=production \
    PORT=3000 \
    HOST=0.0.0.0 \
    DATABASE_PATH=/data/app.db \
    SNAPSHOT_PATH=/data/app-backup.db \
    COOKIE_SECURE=true \
    OIDC_MODE=auto \
    BAO_ADDR=http://openbao:8200 \
    VAULT_KV_MOUNT=secret \
    VAULT_PREFIX=hello/prod

# Non-root runtime user (the platform convention). /data is the named volume
# the app owns — database, WAL sidecars and the backup snapshot all live there.
RUN groupadd -r app && useradd -r -g app app \
  && mkdir -p /data && chown -R app:app /data /app
COPY package.json server.mjs ./
COPY lib ./lib
# Prod boot loader: OpenBao AppRole login → fetch → revoke → exec.
# Without the BAO_ROLE_ID/BAO_SECRET_ID pair it passes through (dev path).
COPY docker/prod-entrypoint.mjs ./docker/prod-entrypoint.mjs
USER app
EXPOSE 3000
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:'+(process.env.PORT||3000)+'/api/healthz').then(r=>{if(!r.ok)process.exit(1)}).catch(()=>process.exit(1))"
ENTRYPOINT ["node", "/app/docker/prod-entrypoint.mjs"]
CMD ["node", "server.mjs"]
