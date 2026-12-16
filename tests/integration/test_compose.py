"""Exercise a clean Compose project in the existing integration test job."""

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_compose_starts_healthy_services_and_runs_tests():
    if shutil.which("docker") is None and os.environ.get("GITHUB_ACTIONS") != "true":
        pytest.skip("Compose smoke test requires Docker on the host")

    project = f"inventory-smoke-{uuid4().hex[:12]}"

    def compose(*args: str, timeout: int = 30) -> str:
        result = subprocess.run(
            ["docker", "compose", "-p", project, *args],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout.strip()

    try:
        compose("up", "--wait", "--wait-timeout", "120", timeout=120)
        with urlopen("http://127.0.0.1:8000/health", timeout=5) as response:
            assert response.status == 200
            assert json.load(response) == {"status": "ok"}

        credentials = base64.b64encode(b"inventory:local-rabbitmq").decode()
        request = Request(
            "http://127.0.0.1:15672/api/overview",
            headers={"Authorization": f"Basic {credentials}"},
        )
        with urlopen(request, timeout=5) as response:
            assert response.status == 200
            assert json.load(response)["rabbitmq_version"]

        for service in ("api", "worker", "postgres", "rabbitmq"):
            container_id = compose("ps", "-q", service)
            info = subprocess.check_output(
                ["docker", "inspect", container_id], text=True, timeout=10
            )
            [container] = json.loads(info)
            assert container["State"]["Health"]["Status"] == "healthy", service
            if service == "postgres":
                assert container["Config"]["Image"] == "postgres:18"
                assert any(
                    mount["Type"] == "volume" and mount["Destination"] == "/var/lib/postgresql"
                    for mount in container["Mounts"]
                )

        postgres_details = compose(
            "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "inventory", "-Atc",
            "SELECT current_setting('server_version_num'), current_setting('data_directory')",
        )
        server_version, data_directory = postgres_details.split("|")
        assert int(server_version) // 10000 == 18
        assert PurePosixPath("/var/lib/postgresql") in PurePosixPath(data_directory).parents

        revision = compose(
            "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "inventory", "-Atc",
            "SELECT version_num FROM alembic_version",
        )
        assert revision == "0001_inventory"

        for service, role, can_insert in (
            ("api", "inventory_app", True),
            ("worker", "inventory_worker", False),
        ):
            result = compose(
                "exec", "-T", service, "python", "-c",
                "import json, os; from sqlalchemy import create_engine; "
                "connection = create_engine(os.environ['DATABASE_URL']).connect(); "
                "connection.exec_driver_sql('SELECT sku, name, quantity_on_hand "
                "FROM inventory.products'); "
                "row = connection.exec_driver_sql(\"SELECT current_user, "
                "has_table_privilege(current_user, 'inventory.products', 'INSERT')\").one(); "
                "print(json.dumps(list(row)))",
            )
            assert json.loads(result) == [role, can_insert]

        # Same Docker-only command documented for developers. The test container
        # has no Docker CLI or socket, so it runs the suite without nesting Compose.
        compose("run", "--rm", "--no-deps", "api", "pytest", "-q", timeout=120)
    finally:
        compose("down", "--volumes", "--remove-orphans", timeout=60)
