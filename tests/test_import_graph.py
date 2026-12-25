"""Import-graph, cycle, provenance, and compatibility-shim invariants (W4-A)."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRADEFORGE_DIR = ROOT / "tradeforge"


def _imports_in_file(path: Path, *, top_level_only: bool = False) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    nodes = tree.body if top_level_only else ast.walk(tree)
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                found.add(node.module)
            elif node.level == 1 and node.module:
                found.add(f"tradeforge.{node.module}")
            elif node.level == 1 and node.module is None:
                for alias in node.names:
                    found.add(f"tradeforge.{alias.name}")
    return found


def _find_cycles(modules: set[str], *, top_level_only: bool) -> list[list[str]]:
    graph: dict[str, set[str]] = {}
    for mod in sorted(modules):
        deps = set()
        for target in _imports_in_file(TRADEFORGE_DIR / f"{mod}.py", top_level_only=top_level_only):
            if target.startswith("tradeforge."):
                name = target.split(".")[1]
                if name in modules and name != mod:
                    deps.add(name)
        graph[mod] = deps

    state: dict[str, int] = {}
    cycles: list[list[str]] = []

    def dfs(node: str, stack: list[str]) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph[node]):
            st = state.get(nxt, 0)
            if st == 0:
                dfs(nxt, stack)
            elif st == 1:
                idx = stack.index(nxt)
                cycles.append([*stack[idx:], nxt])
        stack.pop()
        state[node] = 2

    for node in sorted(modules):
        if state.get(node, 0) == 0:
            dfs(node, [])
    return cycles


def test_only_api_entry_point_imports_research_backend():
    offenders: dict[str, list[str]] = {}
    for py_file in sorted(TRADEFORGE_DIR.rglob("*.py")):
        if py_file == TRADEFORGE_DIR / "api.py":
            continue
        bad = sorted(
            mod
            for mod in _imports_in_file(py_file)
            if mod == "research_backend" or mod.startswith("research_backend.")
        )
        if bad:
            offenders[py_file.name] = bad
    assert offenders == {}, f"Unexpected reverse imports into research_backend: {offenders}"


def test_tradeforge_package_has_no_top_level_import_cycles():
    modules = {p.stem for p in TRADEFORGE_DIR.glob("*.py") if p.stem != "__init__"}
    assert _find_cycles(modules, top_level_only=True) == []
    # Pre-existing lazy function-body cycles inside catalog.py are pinned so no new cycle appears.
    lazy_cycles = _find_cycles(modules, top_level_only=False)
    allowed_lazy = {
        ("catalog", "publication", "catalog"),
        ("catalog", "shadow_reads", "catalog"),
        ("catalog", "shadow_reads", "shadow_manifest", "catalog"),
    }
    assert {tuple(c) for c in lazy_cycles} <= allowed_lazy, f"New lazy import cycles: {lazy_cycles}"


def test_provenance_reexport_and_module_shims():
    from research_backend.app import (
        archive_provenance,
        demo_market,
        market,
        paper_ledger,
        paper_pool_ledger,
        strategy_compat,
    )
    from tradeforge import provenance

    assert archive_provenance.SYNTHETIC_PARTITIONS == provenance.SYNTHETIC_PARTITIONS
    assert archive_provenance.SYNTHETIC_SESSIONS == provenance.SYNTHETIC_SESSIONS
    assert archive_provenance.SYNTHETIC_MANIFESTS == provenance.SYNTHETIC_MANIFESTS
    assert market is demo_market
    assert paper_ledger is paper_pool_ledger
    assert "paper_pool_ledger" in strategy_compat.ENGINES["baseline"].split()
    assert "paper_ledger" not in strategy_compat.ENGINES["baseline"].split()
    # Shims must parse cleanly as BOM-free UTF-8.
    for shim in ("market.py", "paper_ledger.py"):
        raw = (ROOT / "research_backend" / "app" / shim).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), shim
        ast.parse(raw.decode("utf-8"), filename=shim)
