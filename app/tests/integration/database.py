"""Helpers for tests against a disposable PostgreSQL 18 database at Alembic head."""

import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[3]


def config():
    return Config(toml_file=str(ROOT / "pyproject.toml"))


def connect(url, **kwargs):
    return psycopg.connect(
        **url.translate_connect_args(username="user", database="dbname"), **url.query, **kwargs
    )


def upgrade_head():
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, check=False, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def required_url(name: str, purpose: str) -> str:
    url = os.environ.get(name)
    if not url:
        if os.environ.get("SCHEMA_TEST_REQUIRED") == "1":
            pytest.fail(f"{name} is required (SCHEMA_TEST_REQUIRED=1)")
        pytest.skip(f"Set {name} to {purpose}")
    return url
