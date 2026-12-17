"""Helpers for tests against disposable module databases migrated by Flyway."""

import os
import shlex
import subprocess
from pathlib import Path

import psycopg
import pytest

DATABASE = Path(__file__).resolve().parents[2] / "database"


def connect(url, **kwargs):
    return psycopg.connect(
        **url.translate_connect_args(username="user", database="dbname"), **url.query, **kwargs
    )


def migrate(url, module):
    """Run the module's Flyway migrations on `url`. `FLYWAY_COMMAND` names the Flyway CLI
    (default `flyway`); CI points it at the downloaded CLI."""
    command = shlex.split(os.environ.get("FLYWAY_COMMAND", "flyway")) + [
        f"-url=jdbc:postgresql://{url.host}:{url.port or 5432}/{url.database}",
        f"-user={url.username}", f"-password={url.password}",
        f"-locations=filesystem:{DATABASE / module}",
        "migrate",
    ]
    result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr


def required_url(name: str, purpose: str) -> str:
    url = os.environ.get(name)
    if not url:
        if os.environ.get("SCHEMA_TEST_REQUIRED") == "1":
            pytest.fail(f"{name} is required (SCHEMA_TEST_REQUIRED=1)")
        pytest.skip(f"Set {name} to {purpose}")
    return url
