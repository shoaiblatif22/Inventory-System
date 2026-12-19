"""Exercise the real import contract in the existing CI unit-test job."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FEATURES = ("catalogue", "stock")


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
    for package in ("app", "ui"):
        shutil.copytree(ROOT / package, tmp_path / package, ignore=shutil.ignore_patterns(
            "__pycache__"
        ))
    shutil.copyfile(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    return tmp_path


def test_repository_import_contracts_pass():
    result = lint_imports(ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_another_feature_can_use_stock_service(checkout: Path):
    (checkout / "app/modules/catalogue/_demo.py").write_text(
        "from app.modules.stock.service import ProductService\n", encoding="utf-8"
    )

    result = lint_imports(checkout)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("feature", FEATURES)
def test_cross_feature_internal_import_fails(checkout: Path, feature: str):
    target = "repository"
    if feature != "stock":
        (checkout / "app/modules" / feature / f"{target}.py").write_text(
            "# Private implementation\n", encoding="utf-8"
        )
    importer = "stock" if feature == "catalogue" else "catalogue"
    (checkout / "app/modules" / importer / "_demo.py").write_text(
        f"from app.modules.{feature} import {target}\n", encoding="utf-8"
    )

    result = lint_imports(checkout)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert f"app.modules.{importer}._demo" in output
    assert f"app.modules.{feature}.{target}" in output
    assert "BROKEN" in output


def test_another_feature_writing_stock_directly_fails(checkout: Path):
    """Only the stock module may write stock_levels and stock_movements (#27)."""
    (checkout / "app/modules/catalogue/_sell.py").write_text(
        "from app.modules.stock.repository import StockRepository\n", encoding="utf-8"
    )

    result = lint_imports(checkout)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "app.modules.catalogue._sell -> app.modules.stock.repository" in output


STOCK_TABLES = re.compile(r"\bstock_(levels|movements)\b")


def test_only_the_stock_module_names_the_stock_tables():
    """SQL can't be import-linted, so check that no other code mentions the stock tables."""
    offenders = [
        str(path.relative_to(ROOT))
        for package in ("app", "ui")
        for path in (ROOT / package).rglob("*.py")
        if STOCK_TABLES.search(path.read_text(encoding="utf-8"))
        and not path.is_relative_to(ROOT / "app/modules/stock")
        and not path.is_relative_to(ROOT / "app/tests")
    ]
    assert offenders == []
