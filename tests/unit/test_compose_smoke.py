"""Regression checks for the Docker-only smoke test's entry point and deadline."""

import subprocess
from unittest.mock import Mock, call

import pytest

from tests.integration import test_compose as smoke


def test_host_pytest_runs_the_docker_only_smoke_command(monkeypatch):
    monkeypatch.delenv("INVENTORY_COMPOSE_SMOKE_RUNNER", raising=False)
    monkeypatch.setattr(smoke.shutil, "which", lambda name: f"/usr/bin/{name}")
    docker = Mock(return_value="1 passed")
    monkeypatch.setattr(smoke, "docker", docker)

    smoke.test_compose_starts_healthy_services_and_runs_tests()

    docker.assert_called_once_with(
        "compose", "-f", "docker/compose-smoke.yaml", "run", "--build", "--rm", "smoke",
        timeout=600,
    )


def test_smoke_rejects_cached_images_before_starting_services(monkeypatch):
    monkeypatch.setenv("INVENTORY_COMPOSE_SMOKE_RUNNER", "1")
    docker = Mock(return_value="cached-image")
    monkeypatch.setattr(smoke, "docker", docker)

    with pytest.raises(AssertionError, match="empty image cache"):
        smoke.test_compose_starts_healthy_services_and_runs_tests()

    docker.assert_called_once_with("image", "ls", "-aq")


def test_smoke_bounds_the_full_up_command_and_cleans_up_on_timeout(monkeypatch):
    monkeypatch.setenv("INVENTORY_COMPOSE_SMOKE_RUNNER", "1")
    monkeypatch.setattr(smoke, "uuid4", lambda: Mock(hex="123456789abc"))
    docker = Mock(side_effect=["", subprocess.TimeoutExpired("docker compose up", 120), ""])
    monkeypatch.setattr(smoke, "docker", docker)

    with pytest.raises(pytest.fail.Exception, match="Cold Compose startup exceeded 120s"):
        smoke.test_compose_starts_healthy_services_and_runs_tests()

    project = ("compose", "-p", "inventory-smoke-123456789abc")
    assert docker.call_args_list == [
        call("image", "ls", "-aq"),
        call(*project, "up", "--wait", "--wait-timeout", "120", timeout=120),
        call(*project, "down", "--volumes", "--remove-orphans", timeout=60),
    ]
