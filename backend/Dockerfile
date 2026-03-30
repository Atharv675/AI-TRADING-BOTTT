# ─────────────────────────────────────────────────────────────────────────────
# Backend Dockerfile
# Multi-stage build: builder → runtime (non-root, minimal surface)
#
# Security decisions:
#  • Non-root user (appuser) — principle of least privilege.
#  • No dev dependencies in final image.
#  • Read-only filesystem mounted in docker-compose.
#  • No secrets baked into image — loaded from env at runtime.
# ─────────────────────────────────────────────────────────────────────────────

# ── Stage 1: Builder ──────────────────────────────────────────────────────────
FROM python:3.11-slim AS builder

WORKDIR /build

# Install build tools
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl \
    && rm -rf /var/lib/apt/lists/*

# Install poetry
RUN pip install --no-cache-dir poetry==1.8.2

# Copy dependency files first for layer caching
COPY pyproject.toml poetry.lock* ./

# Export requirements without dev dependencies
RUN poetry export -f requirements.txt --output requirements.txt --without-hashes --without dev


# ── Stage 2: Runtime ─────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# Create non-root user (OWASP / Docker best practice)
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

WORKDIR /app

# Install runtime dependencies only
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /build/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code (no .env files, no test files)
COPY --chown=appuser:appgroup . .

# Switch to non-root user
USER appuser

# Expose application port (Nginx handles external TLS)
EXPOSE 8000

# Health check for Docker compose dependency resolution
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

# Start Uvicorn with production settings
CMD ["uvicorn", "api.app:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1", \
     "--loop", "uvloop", \
     "--http", "httptools", \
     "--log-level", "info", \
     "--no-access-log"]
