"""Exercise a clean Compose project in the existing integration test job."""

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from time import monotonic
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[2]
STARTUP_BUDGET = 120


def docker(*args: str, timeout: int = 30) -> str:
    result = subprocess.run(
        ["docker", *args], cwd=ROOT, check=False, capture_output=True, text=True, timeout=timeout
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def test_compose_starts_healthy_services_and_runs_tests():
    if os.environ.get("INVENTORY_COMPOSE_SMOKE_RUNNER") != "1":
        if shutil.which("docker") is None and os.environ.get("GITHUB_ACTIONS") != "true":
            pytest.skip("Compose smoke test requires Docker")
        # Use the same Docker-only entry point as a developer following the README.
        print(docker(
            "compose", "-f", "docker/compose-smoke.yaml", "run", "--build", "--rm", "smoke",
            timeout=600,
        ))
        return

    assert not docker("image", "ls", "-aq"), "the smoke test requires an empty image cache"
    project = f"inventory-smoke-{uuid4().hex[:12]}"

    def compose(*args: str, timeout: int = 30) -> str:
        return docker("compose", "-p", project, *args, timeout=timeout)

    try:
        started = monotonic()
        try:
            compose("up", "--wait", "--wait-timeout", str(STARTUP_BUDGET), timeout=STARTUP_BUDGET)
        except subprocess.TimeoutExpired as exc:
            output = ((exc.stdout or b"") + (exc.stderr or b"")).decode(errors="replace")
            pytest.fail(f"Cold Compose startup exceeded {STARTUP_BUDGET}s:\n{output}")
        elapsed = monotonic() - started
        assert elapsed <= STARTUP_BUDGET, f"Cold Compose startup took {elapsed:.1f}s"
        print(f"Cold Compose startup (including pulls and build): {elapsed:.1f}s")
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
            info = docker("inspect", container_id, timeout=10)
            [container] = json.loads(info)
            assert container["State"]["Health"]["Status"] == "healthy", service
            if service == "postgres":
                assert container["Config"]["Image"] == "postgres:18"
                assert any(
                    mount["Type"] == "volume" and mount["Destination"] == "/var/lib/postgresql"
                    for mount in container["Mounts"]
                )

        # Verify the worker has an actual AMQP session, not just a fresh heartbeat file.
        connections = compose(
            "exec", "-T", "rabbitmq", "rabbitmqctl", "list_connections",
            "user", "vhost", "--formatter", "json",
        )
        assert any(
            connection["user"] == "inventory" and connection["vhost"] == "/"
            for connection in json.loads(connections)
        ), connections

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
        expected_head = compose(
            "exec", "-T", "api", "python", "-c",
            "from alembic.config import Config; from alembic.script import ScriptDirectory; "
            "print(ScriptDirectory.from_config(Config('alembic.ini')).get_current_head())",
        )
        assert revision == expected_head

        for service, login, role, other_role in (
            ("api", "inventory_api", "inventory_app", "inventory_worker"),
            ("worker", "inventory_worker_login", "inventory_worker", "inventory_app"),
        ):
            result = compose(
                "exec", "-T", service, "python", "-c",
                "import json, os; from sqlalchemy import create_engine; "
                "connection = create_engine(os.environ['DATABASE_URL']).connect(); "
                "connection.exec_driver_sql('SELECT sku, name, quantity_on_hand "
                "FROM public.products'); "
                "row = connection.exec_driver_sql(\"SELECT current_user, "
                f"pg_has_role(current_user, '{role}', 'USAGE'), "
                f"pg_has_role(current_user, '{other_role}', 'MEMBER'), "
                "has_table_privilege(current_user, 'public.products', 'INSERT'), "
                "row_security_active('public.products')\").one(); "
                "print(json.dumps(list(row)))",
            )
            assert json.loads(result) == [login, True, False, True, True]

        # Roles live on the cluster, so bootstrapping via another database must preserve them.
        roles_query = (
            "SELECT rolname, oid, rolcanlogin FROM pg_roles "
            "WHERE rolname IN ('inventory_app', 'inventory_worker') ORDER BY rolname"
        )
        psql = ("exec", "-T", "postgres", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1")
        before = compose(*psql, "-d", "inventory", "-Atc", roles_query)
        assert [(row.split("|")[0], row.split("|")[2]) for row in before.splitlines()] == [
            ("inventory_app", "f"), ("inventory_worker", "f"),
        ]
        compose(*psql, "-d", "postgres", "-f", "/docker-entrypoint-initdb.d/10-roles.sql")
        assert compose(*psql, "-d", "inventory", "-Atc", roles_query) == before

        # Exercise the running API, its Compose-provided login and development setting.
        org_a, org_b = uuid4(), uuid4()
        compose(
            *psql, "-d", "inventory", "-c",
            "INSERT INTO public.organisations (id, name) VALUES "
            f"('{org_a}', 'Shop A'), ('{org_b}', 'Shop B')",
        )
        products_url = "http://127.0.0.1:8000/products"
        products = {
            org_a: {"sku": "SMOKE-1", "name": "Shop A widget", "quantity": 1},
            org_b: {"sku": "SMOKE-1", "name": "Shop B widget", "quantity": 2},
        }
        for org, product in products.items():
            shop_header = {"X-Organisation-ID": str(org)}
            request = Request(
                products_url, data=json.dumps(product).encode(),
                headers={**shop_header, "Content-Type": "application/json"},
            )
            with urlopen(request, timeout=5) as response:
                assert response.status == 201
                assert json.load(response) == product
        for org, product in products.items():
            request = Request(products_url, headers={"X-Organisation-ID": str(org)})
            with urlopen(request, timeout=5) as response:
                assert json.load(response) == [product]
        with urlopen(products_url, timeout=5) as response:
            assert json.load(response) == []
        assert compose(
            *psql, "-d", "inventory", "-Atc",
            "SELECT quantity_on_hand FROM public.products "
            "WHERE sku = 'SMOKE-1' ORDER BY quantity_on_hand",
        ).splitlines() == ["1", "2"]

        # Exercise keyed POSTs over HTTP and cleanup through the deployed worker command.
        compose("stop", "worker")
        for org, product in products.items():
            adjustment = Request(
                f"{products_url}/SMOKE-1/stock", data=b'{"delta": 1}',
                headers={
                    "X-Organisation-ID": str(org),
                    "Content-Type": "application/json",
                    "Idempotency-Key": "smoke-adjustment",
                },
            )
            expected = {**product, "quantity": product["quantity"] + 1}
            for _ in range(2):
                with urlopen(adjustment, timeout=5) as response:
                    assert response.status == 200
                    assert json.load(response) == expected

        def key_shops():
            return compose(
                *psql, "-d", "inventory", "-Atc",
                "SELECT organisation_id FROM public.idempotency_keys "
                "WHERE key = 'smoke-adjustment' ORDER BY organisation_id",
            ).splitlines()

        assert set(key_shops()) == {str(org_a), str(org_b)}
        compose(
            *psql, "-d", "inventory", "-c",
            "UPDATE public.idempotency_keys SET created_at = now() - interval '25 hours', "
            "expires_at = now() - interval '1 hour' "
            f"WHERE organisation_id = '{org_a}' AND key = 'smoke-adjustment'",
        )
        compose("up", "--wait", "--wait-timeout", "30", "worker", timeout=45)
        assert key_shops() == [str(org_b)]
        assert compose(
            *psql, "-d", "inventory", "-Atc",
            "SELECT quantity_on_hand FROM public.products "
            "WHERE sku = 'SMOKE-1' ORDER BY quantity_on_hand",
        ).splitlines() == ["2", "3"]

        # The existing CI integration job reaches the PostgreSQL tests through this runner.
        print(compose(
            "run", "--rm", "--no-deps",
            "-e", "SCHEMA_TEST_REQUIRED=1",
            "-e", "SCHEMA_TEST_DATABASE_URL=postgresql+psycopg://postgres:local-postgres"
            "@postgres/inventory",
            "api", "pytest", "-q", "--ignore=tests/integration/test_compose.py", timeout=120,
        ))
    finally:
        compose("down", "--volumes", "--remove-orphans", timeout=60)
