# Stage 1: Build Molsketch ClojureScript React bundle (Node 20 + Temurin Java 21)
FROM node:20-bookworm-slim AS molsketch-builder
COPY --from=eclipse-temurin:21-jre-jammy /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk
ENV PATH="${JAVA_HOME}/bin:${PATH}"

WORKDIR /src/molsketch-cljs
COPY molsketch-cljs/package.json molsketch-cljs/package-lock.json ./
RUN npm ci
COPY molsketch-cljs/ ./
RUN npm run build:react

# Stage 2: Build React + Vite frontend bundle
FROM oven/bun:1-slim AS frontend-builder
ARG MOLSKETCH_REV=unknown
ENV MOLSKETCH_REV=${MOLSKETCH_REV}

WORKDIR /src
COPY --from=molsketch-builder /src/molsketch-cljs/target/react ./molsketch-cljs/target/react
WORKDIR /src/frontend
COPY frontend/package.json frontend/bun.lock ./
RUN bun install --frozen-lockfile
COPY frontend/ ./
RUN bun run --bun build

# Stage 3: Slim Python runtime serving FastAPI backend + static frontend
FROM python:3.12-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN groupadd --gid 1000 labo \
  && useradd --uid 1000 --gid 1000 --home-dir /app --shell /usr/sbin/nologin labo

WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
# Keep editable install so app/main.py resolves ../frontend/dist -> /app/frontend/dist.
RUN uv sync --frozen --no-dev

COPY --from=frontend-builder /src/frontend/dist /app/frontend/dist
RUN mkdir -p /app/data && chown -R 1000:1000 /app

USER 1000:1000
ENV LABO_DATA_DIR=/app/data \
    PATH="/app/backend/.venv/bin:${PATH}"

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "2"]
