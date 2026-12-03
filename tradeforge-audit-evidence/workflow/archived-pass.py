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

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
out = root/"tradeforge-audit-evidence/workflow"
with tempfile.TemporaryDirectory(prefix="tradeforge-workflow-audit-", ignore_cleanup_errors=True) as work:
    os.environ.update(TRADEFORGE_STORAGE=work, TRADEFORGE_DATA_DIR=str(Path(work)/"research"),
                      TRADEFORGE_E2E_API_PORT="8379", TRADEFORGE_E2E_UI_PORT="4379")
    from research_backend.app.db import initialize
    from research_backend.app.historical_csv import import_csv
    initialize()
    inventory = json.loads((root/"docs/implementation/evidence/TF-I08E/data-quality.json").read_text())
    sources = [r["source"] for r in inventory if r["source"]["price_basis"]=="BID"]
    imports=[]
    for s in sources:
        p=root/f"storage/tf-i08e-source/{s['symbol']}_{s['day']}_M1_BID.csv"
        imports.append(import_csv(p.read_bytes(),s["symbol"],date.fromisoformat(s["day"]),s["original_name"],side="BID"))
    (out/"imports.json").write_text(json.dumps(imports,indent=2))
    api = subprocess.Popen([sys.executable,"-m","uvicorn","tradeforge.api:app","--port","8379","--host","127.0.0.1"],cwd=root)
    vite = subprocess.Popen([shutil.which("node"),"node_modules/vite/bin/vite.js","--host","127.0.0.1","--strictPort","--port","4379","--config","e2e/vite.config.ts"],cwd=root/"frontend")
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen("http://127.0.0.1:4379/research/api/health") as r:
                    assert json.load(r)["execution_enabled"] is False
                break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError("audit app failed to start")
        for mode in ("save", "reopen"):
            if mode == "reopen":
                api.terminate()
                api.wait(timeout=10)
                api = subprocess.Popen([sys.executable,"-m","uvicorn","tradeforge.api:app","--port","8379","--host","127.0.0.1"],cwd=root)
                for attempt in range(100):
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:4379/research/api/health") as r:
                            assert json.load(r)["execution_enabled"] is False
                        break
                    except OSError:
                        time.sleep(0.5)
                else:
                    raise RuntimeError("restarted API not ready")
            subprocess.run([shutil.which("node"),str(out/"archived-pass.mjs"),mode],cwd=root,check=True)
        with closing(sqlite3.connect((Path(work)/"research/tradeforge.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            events = [json.loads(row[0]) for row in db.execute("SELECT payload FROM plan_paper_events")]
            assert not events
            path = out/"archived-pass.json"
            receipt = json.loads(path.read_text())
            receipt["persisted_plan_paper"] = {"orders": len(events), "fills": sum(bool(r.get("fill_id")) for r in events)}
            path.write_text(json.dumps(receipt,indent=2))
    finally:
        for proc in (vite,api):
            if proc.poll() is None:
                proc.terminate()
            proc.wait()
