# syntax=docker/dockerfile:1
# Web image. Builds the Next.js standalone server, then runs it as the
# non-root `node` user with nothing but the built output.
# Build from the repository root:  docker build -f infra/docker/web.Dockerfile .

FROM node:26-slim AS build
ENV NEXT_TELEMETRY_DISABLED=1 \
    CI=1
WORKDIR /app
RUN npm install --global pnpm@12.18.0

# Dependencies first: this layer is reused until the lockfile changes.
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

COPY apps/web/ ./
RUN pnpm build


FROM node:26-slim AS runtime
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
WORKDIR /app
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
