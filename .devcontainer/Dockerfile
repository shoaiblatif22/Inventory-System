# Development container: Python 3.14 on Debian trixie, with git and the PostgreSQL client.
FROM python:3.14-slim-trixie

RUN apt-get update \
 && apt-get install -y --no-install-recommends git postgresql-client \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 1000 vscode \
 && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash vscode

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# No USER here: the container starts as root so the docker-outside-of-docker
# entrypoint can give the docker group the host socket's GID (the image has no
# sudo). VS Code still connects as vscode through "remoteUser".
