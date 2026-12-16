FROM python:3.13-slim
WORKDIR /workspace
COPY pyproject.toml ./
COPY app ./app
COPY worker ./worker
RUN python -m pip install --no-cache-dir '.[dev]'
COPY alembic.ini ./
COPY migrations ./migrations
COPY tests ./tests
COPY docs ./docs
