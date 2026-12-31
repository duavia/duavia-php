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
FROM golang:1.26-bookworm AS native-build
ARG CONNECTOR
RUN apt-get update && apt-get install -y --no-install-recommends unixodbc-dev libmariadb-dev libjson-c-dev zlib1g-dev libzstd-dev libcurl4-openssl-dev libssl-dev pkg-config
COPY --from=ui /usr/local/ /usr/local/
WORKDIR /src
COPY runtime/native/ runtime/native/
COPY runtime/duavia/portal/ runtime/duavia/portal/
COPY runtime/sql/ runtime/sql/
COPY contracts/ contracts/
COPY connector/ connector/
COPY deploy/native/build.sh deploy/native/
RUN --mount=type=cache,target=/root/.npm --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build sh deploy/native/build.sh "$CONNECTOR" /app
FROM debian:bookworm-slim AS native-engine
RUN apt-get update && apt-get install -y --no-install-recommends nginx ca-certificates unixodbc libmariadb3 libjson-c5 libzstd1 zlib1g libcurl4 libssl3 libxml2-utils && rm -rf /var/lib/apt/lists/* && useradd --uid 10001 --user-group --no-create-home duavia
WORKDIR /app
COPY --from=ui /usr/local/bin/node /usr/local/bin/node
COPY --from=native-build /app/ /app/
COPY --from=ui /app/admin/dist duavia/static
ENV PATH="/app/bin:/app/tools/node_modules/.bin:${PATH}" DUAVIA_BIND=0.0.0.0
EXPOSE 8080
ENTRYPOINT ["/app/bin/duavia-service"]
FROM python:3.13-slim-bookworm AS engine
RUN apt-get update && apt-get install -y --no-install-recommends nginx ca-certificates unixodbc libmariadb3 libjson-c5 libzstd1 zlib1g libcurl4 libssl3 && rm -rf /var/lib/apt/lists/*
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
FROM native-engine AS native-php
COPY runtime/duavia/web/ duavia/web/
RUN apt-get update && apt-get install -y --no-install-recommends php-fpm php-mysql && rm -rf /var/lib/apt/lists/*
COPY --from=phpdeps /app/vendor duavia/web/vendor
USER 10001:10001
FROM engine AS php
COPY runtime/duavia/web_runtime.py duavia/
COPY runtime/duavia/web/ duavia/web/
RUN apt-get update && apt-get install -y --no-install-recommends php-fpm php-mysql && rm -rf /var/lib/apt/lists/*
COPY --from=phpdeps /app/vendor duavia/web/vendor
USER 10001:10001
