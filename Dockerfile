# --- Stage 1: Build Vue Frontend with pnpm ---
FROM node:22-slim AS frontend-builder

# Enable pnpm via Corepack
RUN corepack enable && corepack prepare pnpm@10.2.0 --activate

WORKDIR /frontend

# Copy lockfile first for better layer caching
COPY frontend/pnpm-lock.yaml frontend/package.json ./
RUN pnpm install --frozen-lockfile

COPY frontend/ ./
RUN pnpm run build

# --- Stage 2: Install Python and the backend dependencies ---
FROM ghcr.io/astral-sh/uv:alpine3.22 AS backend-builder
ENV UV_NO_DEV=1
# Copied to the final image, so it has to be outside of /root
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
# The app can't write to /app at runtime, so compile the dependencies here
ENV UV_COMPILE_BYTECODE=1

RUN apk add --no-cache git

WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./

RUN uv sync --locked

# pip isn't needed at runtime and bundles outdated libraries
RUN cd /opt/uv-python/cpython-*/ && \
    rm -rf bin/pip* lib/python3*/ensurepip lib/python3*/site-packages/pip lib/python3*/site-packages/pip-*

# --- Stage 3: Final image, without uv, git and the build caches ---
FROM alpine:3.24

# Security fixes released after the base image was built
RUN apk upgrade --no-cache

# Bind mounts (labels, FinTS state) have to be writable for this uid/gid
RUN addgroup -g 1000 franking && adduser -D -u 1000 -G franking franking

WORKDIR /app

COPY --from=backend-builder /opt/uv-python /opt/uv-python
COPY --from=backend-builder /app/.venv ./.venv
COPY backend/ .

# Copy the static assets from the pnpm builder
COPY --from=frontend-builder /frontend/dist ./static

USER 1000:1000

EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
