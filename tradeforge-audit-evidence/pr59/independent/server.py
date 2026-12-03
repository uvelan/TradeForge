"""Run the normal application on loopback using a new market catalog and browser-test proxy."""
from pathlib import Path
from datetime import date
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root))
out = root/"tradeforge-audit-evidence/pr59/independent"
with tempfile.TemporaryDirectory(prefix="tradeforge-chart-audit-") as work:
    os.environ.update(TRADEFORGE_STORAGE=work, TRADEFORGE_DATA_DIR=str(Path(work)/"research"),
                      TRADEFORGE_E2E_API_PORT="8508", TRADEFORGE_E2E_UI_PORT="4508")
    from research_backend.app.db import initialize
    from research_backend.app.historical_csv import import_csv
    initialize()
    inventory = json.loads((root/"docs/implementation/evidence/TF-I08E/data-quality.json").read_text())
    sources = [r["source"] for r in inventory if r["source"]["price_basis"]=="BID"]
    imports=[]
    for s in sources:
        p=root/f"storage/tf-i08e-source/{s['symbol']}_{s['day']}_M1_BID.csv"
        imports.append(import_csv(p.read_bytes(),s["symbol"],date.fromisoformat(s["day"]),s["original_name"],side="BID"))
    if "--record-imports" in sys.argv:
        (out/"imports.json").write_text(json.dumps(imports,indent=2))
    api = subprocess.Popen([sys.executable,"-m","uvicorn","tradeforge.api:app","--port","8508","--host","127.0.0.1"],cwd=root)
    vite = subprocess.Popen([shutil.which("node"),"node_modules/vite/bin/vite.js","--host","127.0.0.1","--strictPort","--port","4508","--config","e2e/vite.config.ts"],cwd=root/"frontend")
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen("http://127.0.0.1:4508/research/api/health") as r:
                    assert json.load(r)["execution_enabled"] is False
                break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError("audit app failed to start")
        print("Audit chart application ready on 4508",flush=True)
        while not (out/"server.finished").exists() and api.poll() is None and vite.poll() is None:
            time.sleep(1)
    finally:
        for proc in (vite,api):
            if proc.poll() is None:
                proc.terminate()
            proc.wait()


