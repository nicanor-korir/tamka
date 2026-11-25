# Tamka web image (M7-04): Next.js standalone server. Build from the repo root:
#   docker build -f apps/web/Dockerfile --build-arg API_ORIGIN=http://api:8000 -t tamka-web .
# API_ORIGIN is baked in at build time: Next serialises the /api/* rewrite into the build.
FROM node:22-bookworm-slim AS build
RUN corepack enable
WORKDIR /repo
COPY . .
RUN pnpm install --frozen-lockfile --filter "web..."
ARG API_ORIGIN=http://api:8000
# M7-03: the deployed git sha, stamped on browser error reports (lib/observability). Optional.
ARG RELEASE=dev
ENV API_ORIGIN=$API_ORIGIN NEXT_OUTPUT=standalone NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_RELEASE=$RELEASE
RUN pnpm --filter web build

FROM node:22-bookworm-slim
WORKDIR /srv
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
COPY --from=build --chown=node:node /repo/apps/web/.next/standalone ./
COPY --from=build --chown=node:node /repo/apps/web/.next/static ./apps/web/.next/static
COPY --from=build --chown=node:node /repo/apps/web/public ./apps/web/public
USER node
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
