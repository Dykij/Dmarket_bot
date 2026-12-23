# ============================================================================
# DMarket Quantitative Engine — Production Dockerfile (v15.5)
# Multi-stage build: keeps final image slim.
# Works on x86_64, aarch64 (Raspberry Pi 4/5), and ARM64 mini-PCs.
#
# v15.5 improvements:
#   - BuildKit cache mounts for pip (faster rebuilds)
#   - STOPSIGNAL SIGTERM for graceful trading bot shutdown
#   - Deeper health check (DB + API + last cycle)
# ============================================================================

# syntax=docker/dockerfile:1

# ── Stage 1: Builder ───────────────────────────────────────────────────────
FROM python:3.13-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# System deps: build tools for Python C-extensions
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    pkg-config \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy and install Python deps first (layer caching)
# v15.5: BuildKit cache mount — skip re-downloading on rebuild
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip setuptools wheel \
    && pip install -r requirements.txt

COPY src/ src/
COPY pyproject.toml .

# ── Stage 2: Runtime ───────────────────────────────────────────────────────
FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Minimal runtime deps (curl for health check, tini for signal handling)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    tini \
    && rm -rf /var/lib/apt/lists/*

# Copy the entire Python environment from builder (no compiled Rust: src/rust_core untracked; signer removed in 7f2bc37)
COPY --from=builder /usr/local/lib/python3.13/site-packages/ /usr/local/lib/python3.13/site-packages/
COPY --from=builder /usr/local/bin/ /usr/local/bin/

# Copy application source
WORKDIR /app
COPY --from=builder /app/src/ /app/src/
COPY --from=builder /app/pyproject.toml /app/

# Create non-root user
RUN groupadd --gid 1000 bot \
    && useradd --uid 1000 --gid 1000 -m bot \
    && mkdir -p /app/data /app/logs \
    && chown -R bot:bot /app

USER bot

# v15.5: Graceful shutdown — SIGTERM lets the bot close positions/orders
STOPSIGNAL SIGTERM

# /healthz only tells that the process answers and is not shutting down. It does not check
# the DB, the API keys or the age of the last cycle; halted buys are on /readyz.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -sf http://127.0.0.1:9091/healthz || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "src"]
