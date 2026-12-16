"""Exercise the real import contract in the existing CI unit-test job."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FEATURES = ("catalogue", "stock", "till", "stocktake", "manual_entry", "integrations")


def lint_imports(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports())",
            "--no-cache",
        ],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    for package in ("app", "worker"):
        shutil.copytree(ROOT / package, tmp_path / package, ignore=shutil.ignore_patterns(
            "__pycache__"
        ))
    shutil.copyfile(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    return tmp_path


def test_repository_layout():
    for directory in ("app/platform", "worker", "migrations", "tests"):
        assert (ROOT / directory).is_dir()
    for feature in FEATURES:
        assert (ROOT / "app/modules" / feature / "__init__.py").is_file()
    assert (ROOT / "docs/adr/0001-modular-monolith.md").is_file()


@pytest.mark.parametrize(
    ("heading", "points"),
    [
        pytest.param(
            "Context",
            ("does not yet need independent deployments", "deployment overhead"),
            id="why-not-microservices-yet",
        ),
        pytest.param(
            "When to revisit",
            ("independent scaling or failure isolation", "deployments repeatedly block delivery"),
            id="when-to-revisit-microservices",
        ),
    ],
)
def test_architecture_decision_documents_rationale_and_triggers(
    heading: str, points: tuple[str, ...]
):
    adr = (ROOT / "docs/adr/0001-modular-monolith.md").read_text(encoding="utf-8")
    _, found, remainder = adr.partition(f"\n## {heading}\n")
    assert found, f"ADR is missing its {heading!r} section"
    section = " ".join(remainder.split("\n## ", maxsplit=1)[0].split())
    for point in points:
        assert point in section, f"ADR section {heading!r} should explain {point!r}"


def test_repository_import_contracts_pass():
    result = lint_imports(ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_another_feature_can_use_stock_service(checkout: Path):
    (checkout / "app/modules/till/_demo.py").write_text(
        "from app.modules.stock.service import ProductRepository\n", encoding="utf-8"
    )

    result = lint_imports(checkout)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("feature", FEATURES)
def test_cross_feature_internal_import_fails(checkout: Path, feature: str):
    target = "_inventory" if feature == "stock" else "repository"
    if feature != "stock":
        (checkout / "app/modules" / feature / f"{target}.py").write_text(
            "# Private implementation\n", encoding="utf-8"
        )
    importer = "catalogue" if feature == "till" else "till"
    (checkout / "app/modules" / importer / "_demo.py").write_text(
        f"from app.modules.{feature} import {target}\n", encoding="utf-8"
    )

    result = lint_imports(checkout)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert f"app.modules.{importer}._demo" in output
    assert f"app.modules.{feature}.{target}" in output
    assert "BROKEN" in output
