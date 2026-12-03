"""Run the normal application on loopback using a new market catalog and browser-test proxy."""
from pathlib import Path
from datetime import date
import json
import os
import shutil
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import time
import urllib.request

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root))
out = root/"tradeforge-audit-evidence/workflow/policy-settings"
with tempfile.TemporaryDirectory(prefix="tradeforge-policy-audit-", ignore_cleanup_errors=True) as work:
    os.environ.update(TRADEFORGE_STORAGE=work, TRADEFORGE_DATA_DIR=str(Path(work)/"research"),
                      TRADEFORGE_E2E_API_PORT="8397", TRADEFORGE_E2E_UI_PORT="4397")
    api = subprocess.Popen([sys.executable,"-m","uvicorn","tradeforge.api:app","--port","8397","--host","127.0.0.1"],cwd=root)
    vite = subprocess.Popen([shutil.which("node"),"node_modules/vite/bin/vite.js","--host","127.0.0.1","--strictPort","--port","4397","--config","e2e/vite.config.ts"],cwd=root/"frontend")
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen("http://127.0.0.1:4397/research/api/health") as r:
                    assert json.load(r)["execution_enabled"] is False
                break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError("audit app failed to start")
        subprocess.run([shutil.which("node"), str(out/"settings.mjs")],cwd=root,check=True)
    finally:
        for proc in (vite,api):
            if proc.poll() is None:
                proc.terminate()
            proc.wait()
