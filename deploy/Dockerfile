FROM node:22-bookworm-slim AS ui
WORKDIR /app/admin
COPY admin/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm install --prefer-offline --no-fund --no-audit
COPY admin/ ./
COPY locales/admin /app/locales/admin
RUN npm run build
FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends nginx php-fpm php-mysql ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY runtime/pyproject.toml ./
COPY deploy/standards*.py deploy/
RUN --mount=type=cache,target=/root/.cache/pip pip install saxonche==13.1.1 && python deploy/standards.py duavia/standards
COPY runtime/duavia duavia/
COPY runtime/sql duavia/sql
COPY contracts duavia/contracts
COPY --from=ui /app/admin/dist duavia/static
RUN --mount=type=cache,target=/root/.cache/pip pip install . && useradd --uid 10001 --user-group --no-create-home duavia
ENV PYTHONDONTWRITEBYTECODE=1 DUAVIA_BIND=0.0.0.0
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["python","-m","duavia"]
