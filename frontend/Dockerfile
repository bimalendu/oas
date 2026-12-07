# syntax=docker/dockerfile:1
# Build from the repo root: docker build -f frontend/Dockerfile .
FROM node:24.23-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.30-alpine AS runtime
# The image renders templates with envsubst into conf.d at start.
ENV OAS_DNS_RESOLVER=127.0.0.11
COPY frontend/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD ["wget", "-qO-", "http://127.0.0.1:8080/healthz"]
