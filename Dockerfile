# syntax=docker/dockerfile:1

# ---- builder: installs the app and its dependencies into a virtualenv ----
FROM python:3.13-slim AS builder
WORKDIR /build
COPY pyproject.toml ./
COPY app ./app
COPY ui ./ui
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir . \
 && /opt/venv/bin/python -m pip uninstall -y pip

# ---- production: the virtualenv only, run by an unprivileged user ----
FROM python:3.13-slim AS production

# The one user the image runs as: "user", uid and gid 1000.
RUN groupadd --gid 1000 user \
 && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin user

# Remove pip and sudo as the last root step, then check they are gone.
RUN python -m pip uninstall -y pip setuptools wheel \
 && rm -rf /usr/local/lib/python3.13/ensurepip \
 && if dpkg -s sudo > /dev/null 2>&1; then apt-get purge -y --auto-remove sudo; fi \
 && rm -rf /var/lib/apt/lists/* \
 && ! command -v pip \
 && ! command -v sudo \
 && ! python -c "import pip" 2> /dev/null

COPY --from=builder /opt/venv /opt/venv
COPY --chmod=0755 docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Run as user:user. The entrypoint also refuses to start if the container is forced to run as root.
USER 1000:1000
EXPOSE 8000
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "-m", "app"]
