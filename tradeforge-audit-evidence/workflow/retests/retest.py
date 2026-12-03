"""Retest two stock Playwright journeys in temporary frontend copies."""
from hashlib import sha256
import difflib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

EVIDENCE = Path(__file__).resolve().parent
ROOT = EVIDENCE.parents[2]
sys.path.insert(0, str(ROOT))
from scripts.verify_t10_chart import write_indicator_reference

kind = sys.argv[1]
source = ROOT / "frontend"
spec = {
    "mt5": Path("e2e/mt5-stream.spec.ts"),
    "indicators": Path("comparison-e2e/t10-indicators-checkpoint.spec.ts"),
}[kind]
original = (source / spec).read_text(encoding="utf8")

def insert_at(text, anchor, addition):
    assert text.count(anchor) == 1, anchor
    return text.replace(anchor, addition+anchor)

patch = original
if kind == "indicators":
    patch = insert_at(patch, "  const created = responseFor(page, '/replay/sessions', 'POST');",
        "  await select(page, 'SMT comparison').selectOption('none');\n")
else:
    patch = insert_at(patch, '    if (url.includes("/market/quote")) {', '''    if (url.includes("/market/mt5/depth")) {
      const symbol = new URL(url).searchParams.get("symbol") ?? "EURUSD";
      return route.fulfill({ json: { source: "MT5", symbol, supported: true, digits: 5,
        as_of: "2023-11-15T01:15:00Z", bids: [{ price: 1.0841, volume: 2 }],
        asks: [{ price: 1.0842, volume: 3 }] } });
    }
''')
    assert patch.count('ask: bid + 0.0001, stale: false') == 1
    patch = patch.replace("ask: bid + 0.0001, stale: false",
        'ask: bid + 0.0001, as_of: "2023-11-15T01:15:00Z", stale: false')
    if "--open-watchlist" in sys.argv:
        patch = insert_at(patch, '  await expect(page.locator(".market-watchlist")).toBeVisible();',
            '''  await page.getByRole("navigation", { name: "Inspector views" }).getByRole("button", { name: "Watchlist", exact: true }).click();
''')

diff = ''.join(difflib.unified_diff(original.splitlines(True),patch.splitlines(True),fromfile=str(spec),tofile='copied/'+str(spec)))
(EVIDENCE/(kind+'.patch')).write_text(diff,encoding='utf8')
print("Original spec SHA-256", sha256((source / spec).read_bytes()).hexdigest(), flush=True)

with tempfile.TemporaryDirectory(prefix=f"tradeforge-diagnostic-{kind}-",ignore_cleanup_errors=True) as directory:
    root = Path(directory)
    frontend = root / "frontend"
    shutil.copytree(source, frontend, ignore=shutil.ignore_patterns(
        "node_modules", "dist", "test-results", "playwright-report", ".git", "coverage"))
    dependencies = frontend/"node_modules"
    subprocess.run(["powershell", "-NoProfile", "-Command", (
        "New-Item -ItemType Junction -Path '" + str(dependencies) + "' -Target '" + str(source/"node_modules") + "' | Out-Null"
        )],check=True)
    try:
        (frontend / spec).write_text(patch, encoding="utf8")
        env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
            "TRADEFORGE_E2E_PYTHON": sys.executable,
            "TRADEFORGE_E2E_API_PORT": "8391" if kind == "mt5" else "8392",
            "TRADEFORGE_E2E_UI_PORT": "4391" if kind == "mt5" else "4392"}
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        common = [npm,"run","e2e","--","--retries=0","--reporter=list","--output",str(root/"results")]
        if kind == "mt5":
            subprocess.run([*common,str(spec).replace(chr(92),"/")],cwd=frontend,env=env,check=True)
        else:
            workspace_owner = tempfile.TemporaryDirectory(prefix="tradeforge-e2e-", ignore_cleanup_errors=True)
            workspace = Path(workspace_owner.name)
            write_indicator_reference(ROOT/"storage",workspace)
            env.update(TRADEFORGE_PAIR_STORAGE=str(workspace), TRADEFORGE_T10_CHART="1",
                TRADEFORGE_T10_CHART_OUTPUT=str(EVIDENCE), TRADEFORGE_COMPARISON_DAY="2026-11-13",
                TRADEFORGE_COMPARISON_SOURCE_DIR=str(ROOT/"storage/research"))
            for reopen in ("0","1"):
                print(f"Starting new API and browser processes, TRADEFORGE_PAIR_REOPEN={reopen}",flush=True)
                subprocess.run([*common,"--config","playwright.t10-indicators.config.ts"],cwd=frontend,
                    env={**env,"TRADEFORGE_PAIR_REOPEN":reopen},check=True)
    finally:
        # Remove the junction itself before cleanup can inspect the copy.
        os.rmdir(dependencies)
assert (source / spec).read_text(encoding="utf8")==original
