# --- Stage 1: Build Vue Frontend with pnpm ---
FROM node:22-slim AS frontend-builder

# Enable pnpm via Corepack
RUN corepack enable && corepack prepare pnpm@10.2.0 --activate

WORKDIR /frontend

# Copy lockfile first for better layer caching
COPY frontend/pnpm-lock.yaml frontend/package.json ./
RUN pnpm install --no-frozen-lockfile

COPY frontend/ ./
RUN pnpm run build

# --- Stage 2: Setup FastAPI Backend ---
FROM ghcr.io/astral-sh/uv:alpine3.22
ENV UV_NO_DEV=1
# Outside of /root, so the unprivileged user can run the interpreter
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
# The app can't write to /app at runtime, so compile the dependencies here
ENV UV_COMPILE_BYTECODE=1

RUN apk add --no-cache git

# Bind mounts (labels, FinTS state) have to be writable for this uid/gid
RUN addgroup -g 1000 franking && adduser -D -u 1000 -G franking franking

WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./

RUN uv sync --locked
COPY backend/ .

# # Copy the static assets from the pnpm builder
COPY --from=frontend-builder /frontend/dist ./static

# RUN mkdir -p ./static/assets

USER 1000:1000

EXPOSE 8000
# Not via "uv run", which would try to sync the root owned venv on start
CMD ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

