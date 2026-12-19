# syntax=docker/dockerfile:1

# ---- builder: installs the app and its dependencies into a virtualenv ----
FROM python:3.13-slim AS builder
WORKDIR /build
COPY pyproject.toml ./
COPY app ./app
COPY ui ./ui
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --upgrade pip \
 && /opt/venv/bin/pip install --no-cache-dir .

# ---- production: the virtualenv only, run by an unprivileged user ----
FROM python:3.13-slim AS production
WORKDIR /app

# Copy essential files first for better layer caching
COPY --from=builder /opt/venv /opt/venv
COPY docker-entrypoint.sh ./docker-entrypoint.sh

# Set environment variables before switching users
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Create and configure the non-root user
RUN groupadd --gid 1000 user \
 && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin user \
 && chown -R 1000:1000 /app

# Copy application code and set ownership
COPY app ./app
COPY ui ./ui
RUN chown -R 1000:1000 /app

# Remove unnecessary tools to reduce attack surface
RUN rm -rf /usr/local/lib/python3.13/ensurepip \
 && rm -rf /var/lib/apt/lists/*

# Switch to non-root user before exposing ports
USER 1000:1000

# Expose application port
EXPOSE 8000

# Use entrypoint script for additional validation
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["python", "-m", "app"]