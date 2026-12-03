"""Run a repository verifier with Playwright scratch output in a new temp folder."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
os.chdir(root)
original_run = subprocess.run

with tempfile.TemporaryDirectory(prefix="tradeforge-audit-browser-results-") as scratch:
    def isolated_run(args, *pos, **kw):
        if isinstance(args, list) and args[1:4] == ["run", "e2e", "--"]:
            args = [*args, "--output", scratch]
        return original_run(args, *pos, **kw)

    subprocess.run = isolated_run
    module = sys.argv.pop(1)
    runpy.run_module(module, run_name="__main__")
