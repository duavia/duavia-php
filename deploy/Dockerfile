# syntax=docker/dockerfile:1.19
ARG CONNECTOR=go
FROM debian:bookworm-slim AS ui
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl
WORKDIR /src
COPY deploy/native/admin.sh deploy/native/download.sh deploy/native/
COPY admin/ admin/
COPY locales/admin/ locales/admin/
RUN --mount=type=cache,target=/root/.cache/duavia-admin sh deploy/native/admin.sh /out/static
FROM composer:2 AS phpdeps
WORKDIR /app
COPY runtime/duavia/web/composer.json ./
RUN --mount=type=cache,target=/tmp/cache composer install --no-dev --no-interaction --prefer-dist --no-progress --ignore-platform-req=ext-pdo_mysql
FROM golang:1.26-bookworm AS go-toolchain
RUN apt-get update && apt-get install -y --no-install-recommends unixodbc-dev
WORKDIR /src
COPY runtime/native/ runtime/native/
COPY connector/go/ connector/go/
FROM debian:bookworm-slim AS c-toolchain
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates build-essential pkg-config unixodbc-dev libmariadb-dev libjson-c-dev zlib1g-dev libzstd-dev libcurl4-openssl-dev libssl-dev libarchive-dev libxml2-dev libpcre2-dev libpq-dev libsqlite3-dev libgmp-dev
WORKDIR /src
COPY runtime/c/ runtime/c/
COPY connector/c/ connector/c/
FROM ${CONNECTOR}-toolchain AS native-build
ARG CONNECTOR
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl unzip
COPY runtime/duavia/portal/ runtime/duavia/portal/
COPY runtime/sql/ runtime/sql/
COPY contracts/ contracts/
COPY deploy/native/build.sh deploy/native/web-odbc.c deploy/native/saxon.sh deploy/native/download.sh deploy/native/
RUN --mount=type=cache,target=/root/.cache/duavia-saxon --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build sh deploy/native/build.sh "$CONNECTOR" /app
FROM debian:bookworm-slim AS native-engine
RUN apt-get update && apt-get install -y --no-install-recommends nginx ca-certificates unixodbc libmariadb3 libjson-c5 libzstd1 zlib1g libcurl4 libssl3 libxml2-utils libpq5 libsqlite3-0 libarchive13 libgmp10 libpcre2-8-0 && rm -rf /var/lib/apt/lists/* && useradd --uid 10001 --user-group --no-create-home duavia
WORKDIR /app
COPY --from=native-build /app/ /app/
COPY --from=ui /out/static duavia/static
ENV PATH="/app/bin:${PATH}" DUAVIA_BIND=0.0.0.0
EXPOSE 8080
ENTRYPOINT ["/app/bin/duavia-service"]
FROM c-toolchain AS odbc-build
COPY deploy/native/web-odbc.c .
RUN cc -O2 web-odbc.c -o web-odbc -lodbc
FROM python:3.13-slim-bookworm AS engine
COPY --from=odbc-build /src/web-odbc /app/duavia/web-odbc
RUN apt-get update && apt-get install -y --no-install-recommends nginx ca-certificates unixodbc libmariadb3 libjson-c5 libzstd1 zlib1g libcurl4 libssl3 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY runtime/pyproject.toml ./
COPY deploy/standards*.py deploy/
RUN --mount=type=cache,target=/root/.cache/pip pip install saxonche==13.1.1 && python deploy/standards.py duavia/standards
COPY --exclude=web --exclude=web_runtime.py runtime/duavia/ duavia/
COPY runtime/sql duavia/sql
COPY contracts duavia/contracts
COPY --from=ui /out/static duavia/static
RUN --mount=type=cache,target=/root/.cache/pip pip install . && useradd --uid 10001 --user-group --no-create-home duavia
ENV PYTHONDONTWRITEBYTECODE=1 DUAVIA_BIND=0.0.0.0
EXPOSE 8080
ENTRYPOINT ["python","-m","duavia"]
FROM native-engine AS native-php
COPY runtime/duavia/web/ duavia/web/
RUN apt-get update && apt-get install -y --no-install-recommends php-fpm php-mysql php-odbc && rm -rf /var/lib/apt/lists/*
COPY --from=phpdeps /app/vendor duavia/web/vendor
USER 10001:10001
FROM engine AS php
COPY runtime/duavia/web_runtime.py duavia/
COPY runtime/duavia/web/ duavia/web/
RUN apt-get update && apt-get install -y --no-install-recommends php-fpm php-mysql php-odbc && rm -rf /var/lib/apt/lists/*
COPY --from=phpdeps /app/vendor duavia/web/vendor
USER 10001:10001
