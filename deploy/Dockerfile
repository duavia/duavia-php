# syntax=docker/dockerfile:1.19
FROM node:22-bookworm-slim AS ui
WORKDIR /app/admin
COPY admin/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm install --prefer-offline --no-fund --no-audit
COPY admin/ ./
COPY locales/admin /app/locales/admin
RUN npm run build
FROM composer:2 AS phpdeps
WORKDIR /app
COPY runtime/duavia/web/composer.json ./
RUN --mount=type=cache,target=/tmp/cache composer install --no-dev --no-interaction --prefer-dist --no-progress --ignore-platform-req=ext-pdo_mysql
FROM --platform=$BUILDPLATFORM golang:1.26-bookworm AS go-binlog
ARG TARGETARCH
WORKDIR /src
COPY connector/go/ ./
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build CGO_ENABLED=0 GOARCH=$TARGETARCH go build -mod=readonly -trimpath -o /duavia-cdc-go .
FROM debian:bookworm-slim AS c-binlog
RUN apt-get update && apt-get install -y --no-install-recommends build-essential pkg-config libmariadb-dev libjson-c-dev zlib1g-dev libzstd-dev libcurl4-openssl-dev libssl-dev
WORKDIR /src
COPY connector/c/ ./
RUN make duavia-cdc-c
FROM python:3.13-slim-bookworm AS engine
RUN apt-get update && apt-get install -y --no-install-recommends nginx ca-certificates unixodbc libmariadb3 libjson-c5 libzstd1 zlib1g libcurl4 libssl3 && rm -rf /var/lib/apt/lists/*
COPY --from=go-binlog /duavia-cdc-go /usr/local/bin/
COPY --from=c-binlog /src/duavia-cdc-c /usr/local/bin/
WORKDIR /app
COPY runtime/pyproject.toml ./
COPY deploy/standards*.py deploy/
RUN --mount=type=cache,target=/root/.cache/pip pip install saxonche==13.1.1 && python deploy/standards.py duavia/standards
COPY --exclude=web --exclude=web_runtime.py runtime/duavia/ duavia/
COPY runtime/sql duavia/sql
COPY contracts duavia/contracts
COPY --from=ui /app/admin/dist duavia/static
RUN --mount=type=cache,target=/root/.cache/pip pip install . && useradd --uid 10001 --user-group --no-create-home duavia
ENV PYTHONDONTWRITEBYTECODE=1 DUAVIA_BIND=0.0.0.0
EXPOSE 8080
ENTRYPOINT ["python","-m","duavia"]
FROM engine AS php
COPY runtime/duavia/web_runtime.py duavia/
COPY runtime/duavia/web/ duavia/web/
RUN apt-get update && apt-get install -y --no-install-recommends php-fpm php-mysql && rm -rf /var/lib/apt/lists/*
COPY --from=phpdeps /app/vendor duavia/web/vendor
USER 10001:10001
