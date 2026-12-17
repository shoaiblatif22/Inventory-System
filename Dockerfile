FROM python:3.13-slim
WORKDIR /workspace
COPY pyproject.toml ./
COPY app ./app
COPY ui ./ui
RUN python -m pip install --no-cache-dir '.[dev]'
