FROM node:24-alpine@sha256:06d7adf3e0ef61a13f1d28682726366f97a15aa1888c934d3ecec86c33918b53 AS base

WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

COPY package.json package-lock.json* ./
RUN npm ci

COPY . .

# Local development (docker-compose.yml builds this stage): hot-reloading
# dev server against the bind-mounted source.
FROM base AS dev
CMD ["npm", "run", "dev"]

# Production (the default, last stage; what Railway builds). NEXT_PUBLIC_*
# values are inlined into the browser bundle at build time, so the API
# address must be passed as a build argument, not only at runtime.
FROM base AS prod
ARG NEXT_PUBLIC_API_URL
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
ENV NODE_ENV=production
RUN npm run build
# next start reads PORT, which Railway sets; 3000 otherwise.
CMD ["npm", "start"]
