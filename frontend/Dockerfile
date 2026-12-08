# ==============================================================================
# Multi-Agent Orchestration Platform - Frontend Production Dockerfile
# Node Baseline: 24-slim (multi-stage standalone Next.js build, non-root UID 10001)
# ==============================================================================

FROM node:24-slim AS base

ENV NEXT_TELEMETRY_DISABLED=1 \
    PNPM_HOME="/pnpm" \
    PATH="/pnpm:$PATH"

RUN npm install -g pnpm@10

WORKDIR /app


FROM base AS deps

COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile


FROM base AS builder

ENV NODE_ENV=production

COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Ensure /app/public exists even if no static public assets are tracked yet
RUN mkdir -p /app/public && pnpm run build


FROM node:24-slim AS runner

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME="0.0.0.0"

WORKDIR /app

# Create deterministic non-root user matching backend UID/GID conventions
RUN groupadd --gid 10001 nodejs \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/nextjs --shell /bin/bash nextjs

# Copy only standalone Next.js output and static/public assets (no devDependencies or .env*)
COPY --from=builder --chown=10001:10001 /app/.next/standalone ./
COPY --from=builder --chown=10001:10001 /app/.next/static ./.next/static
COPY --from=builder --chown=10001:10001 /app/public ./public

USER 10001:10001

EXPOSE 3000

STOPSIGNAL SIGTERM

# Verify the running Next.js App Router server responds cleanly on port 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:3000/api/auth/session').then((r) => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"

CMD ["node", "server.js"]
