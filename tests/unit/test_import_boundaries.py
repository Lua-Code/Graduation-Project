"""Prove that import-linter sees every drsim module and enforces the contracts in .importlinter.

Forbidden imports are only ever added to a temporary copy of the source tree. String-based
dynamic imports (``importlib.import_module("...")``) are outside what static analysis detects.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

SIMULATION = "Simulation cannot depend on higher-level layers"
SHARED = "Shared contracts cannot depend on other drsim layers"
TRANSPORT = "Simulation and shared contracts cannot depend on HTTP or WebSocket frameworks"
CONTRACTS = {SIMULATION, SHARED, TRANSPORT}

# Both scripts first print where drsim resolves, so a test cannot check the wrong source tree.
PRINT_ORIGIN = "import importlib.util as u; print(u.find_spec('drsim').origin, flush=True);"
LINT = PRINT_ORIGIN + "from importlinter.cli import lint_imports_command as c; c()"
GRAPH = (
    PRINT_ORIGIN + "import grimp, json;"
    "g = grimp.build_graph('drsim', include_external_packages=True, cache_dir=None);"
    "print(json.dumps({m: sorted(g.find_modules_directly_imported_by(m)) for m in g.modules}))"
)


def run_python(src: Path, code: str, *args: str) -> tuple[int, str, str]:
    """Run code against the drsim package in src; return (exit code, stdout, all output)."""
    env = {name: value for name, value in os.environ.items() if name != "FORCE_COLOR"}
    # Plain, wide UTF-8 output keeps the linter's report parseable on every platform.
    env |= {"PYTHONPATH": str(src), "PYTHONUTF8": "1", "NO_COLOR": "1", "COLUMNS": "200"}
    result = subprocess.run(
        [sys.executable, "-B", "-c", code, *args],
        cwd=src,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )
    output = result.stdout + result.stderr
    origin, _, stdout = result.stdout.partition("\n")
    assert Path(origin.strip()).resolve() == (src / "drsim" / "__init__.py").resolve(), output
    return result.returncode, stdout, output


def lint(src: Path) -> tuple[int, set[str], str]:
    """Run the project's real contracts on src; return (exit code, broken contracts, output)."""
    config = str(ROOT / ".importlinter")
    exit_code, stdout, output = run_python(src, LINT, "--no-cache", "--config", config)
    # A usage, configuration or missing-module error never reports a status for every contract.
    statuses = dict(re.findall(r"^(.+) (KEPT|BROKEN)\s*$", stdout, re.MULTILINE))
    assert set(statuses) == CONTRACTS, output
    return exit_code, {name for name, status in statuses.items() if status == "BROKEN"}, output


def import_graph(src: Path) -> dict[str, list[str]]:
    exit_code, stdout, output = run_python(src, GRAPH)
    assert exit_code == 0, output
    return json.loads(stdout)


def source_modules(src: Path) -> set[str]:
    modules = set()
    for path in (src / "drsim").rglob("*.py"):
        parts = path.relative_to(src).with_suffix("").parts
        modules.add(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return modules


def unanalyzed_modules(src: Path) -> set[str]:
    return source_modules(src) - import_graph(src).keys()


@pytest.fixture(scope="module")
def clean_copy(tmp_path_factory):
    """A temporary copy of src/drsim that is proven to pass before any test changes it."""
    src = tmp_path_factory.mktemp("import_boundaries") / "src"
    shutil.copytree(SRC / "drsim", src / "drsim", ignore=shutil.ignore_patterns("__pycache__"))
    exit_code, broken, output = lint(src)
    assert (exit_code, broken) == (0, set()), output
    return src


@pytest.fixture
def source_copy(clean_copy):
    """The clean copy, restored byte for byte after each test."""
    package = clean_copy / "drsim"
    original = {path: path.read_bytes() for path in package.rglob("*.py")}
    yield clean_copy
    for path in package.rglob("*.py"):
        if path not in original:
            path.unlink()
    for path, content in original.items():
        path.write_bytes(content)


def append_code(src: Path, module_path: str, code: str) -> None:
    with (src / "drsim" / module_path).open("a", encoding="utf-8") as file:
        file.write(f"\n{code}\n")


# ---------- graph completeness ----------


def test_every_source_module_is_analyzed():
    missing = unanalyzed_modules(SRC)
    assert not missing, f"Not analyzed (missing __init__.py in a parent folder?): {sorted(missing)}"


@pytest.mark.parametrize("package", ["entities", "world"])
def test_missing_package_marker_is_detected(source_copy, package):
    (source_copy / "drsim" / "simulation" / package / "__init__.py").unlink()

    missing = unanalyzed_modules(source_copy)

    prefix = f"drsim.simulation.{package}."
    assert missing
    assert missing == {name for name in source_modules(source_copy) if name.startswith(prefix)}


# ---------- permitted dependencies ----------


def test_source_tree_keeps_every_contract():
    exit_code, broken, output = lint(SRC)
    assert (exit_code, broken) == (0, set()), output


def test_permitted_dependencies_keep_every_contract(source_copy):
    permitted = [
        ("backend/config.py", "drsim.backend.config", "drsim.shared.schemas"),
        ("backend/config.py", "drsim.backend.config", "drsim.simulation.state"),
        ("simulation/state.py", "drsim.simulation.state", "drsim.shared.schemas"),
        ("simulation/state.py", "drsim.simulation.state", "pydantic"),
        ("shared/schemas.py", "drsim.shared.schemas", "drsim.shared.enums"),
        ("ai/strategies/base.py", "drsim.ai.strategies.base", "drsim.simulation.world.graph"),
        ("ai/strategies/base.py", "drsim.ai.strategies.base", "drsim.shared.schemas"),
        ("evaluation/__init__.py", "drsim.evaluation", "drsim.simulation.state"),
        ("evaluation/__init__.py", "drsim.evaluation", "drsim.ai.strategies.base"),
    ]
    for path, _, imported in permitted:
        append_code(source_copy, path, f"import {imported}")

    graph = import_graph(source_copy)
    for _, importer, imported in permitted:
        assert imported in graph[importer]
    exit_code, broken, output = lint(source_copy)
    assert (exit_code, broken) == (0, set()), output


# ---------- forbidden dependencies ----------


def assert_violation(src: Path, contract: str, *edges: str) -> None:
    exit_code, broken, output = lint(src)
    assert exit_code == 1, output
    assert contract in broken, output
    for edge in edges:
        assert edge in output, output


@pytest.mark.parametrize(
    ("path", "imported", "contract"),
    [
        ("simulation/entities/units.py", "drsim.backend", SIMULATION),
        ("simulation/world/loader.py", "drsim.ai", SIMULATION),
        ("simulation/state.py", "drsim.evaluation", SIMULATION),
        ("simulation/world/graph.py", "fastapi", TRANSPORT),
        ("simulation/world/hazards/road_damage.py", "starlette.websockets", TRANSPORT),
        ("simulation/engine/tick.py", "uvicorn", TRANSPORT),
        ("shared/schemas.py", "drsim.backend", SHARED),
        ("shared/schemas.py", "drsim.simulation", SHARED),
        ("shared/schemas.py", "drsim.ai", SHARED),
        ("shared/schemas.py", "drsim.evaluation", SHARED),
        ("shared/enums.py", "fastapi", TRANSPORT),
    ],
)
def test_forbidden_import_breaks_contract(source_copy, path, imported, contract):
    append_code(source_copy, path, f"import {imported}")

    importer = "drsim." + path.removesuffix(".py").replace("/", ".")
    # External packages appear in the graph under their top-level name only.
    target = imported if imported.startswith("drsim.") else imported.split(".")[0]
    assert_violation(source_copy, contract, f"{importer} -> {target}")


@pytest.mark.parametrize(
    "code",
    [
        "def load():\n    import fastapi",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import fastapi",
    ],
    ids=["function-local", "type-checking"],
)
def test_nested_forbidden_import_breaks_contract(source_copy, code):
    append_code(source_copy, "simulation/state.py", code)
    assert_violation(source_copy, TRANSPORT, "drsim.simulation.state -> fastapi")


@pytest.mark.parametrize(
    ("imported", "contract"), [("fastapi", TRANSPORT), ("drsim.backend", SIMULATION)]
)
def test_transitive_forbidden_import_breaks_contract(source_copy, imported, contract):
    # drsim.bridge belongs to no protected layer, so only the indirect path is forbidden.
    (source_copy / "drsim" / "bridge.py").write_text(f"import {imported}\n", encoding="utf-8")
    append_code(source_copy, "simulation/state.py", "import drsim.bridge")
    assert_violation(
        source_copy,
        contract,
        "drsim.simulation.state -> drsim.bridge",
        f"drsim.bridge -> {imported}",
    )
