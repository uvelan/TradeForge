from pathlib import Path
from datetime import date
from contextlib import closing
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request

root = Path(__file__).resolve().parents[2]
out = Path(__file__).resolve().parent
mode = sys.argv[1]
def stop(process):
    if process is None or process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill","/F","/T","/PID",str(process.pid)],capture_output=True)
    else:
        process.terminate()
    process.wait(timeout=10)

with tempfile.TemporaryDirectory(prefix="tradeforge-pr59-journal-") as work:
    research = Path(work)/"research"
    os.environ.update(TRADEFORGE_STORAGE=work, TRADEFORGE_DATA_DIR=str(research),
                      TRADEFORGE_E2E_API_PORT="8503", TRADEFORGE_E2E_UI_PORT="4503")
    from research_backend.app.db import initialize
    from research_backend.app.historical_csv import import_csv
    initialize()
    imports = []
    day = date(2026,11,13)
    for symbol in ("EURUSD","GBPUSD"):
        path = root/f"storage/tf-i08e-source/{symbol}_{day}_M1_BID.csv"
        name = f"{symbol[:3]}-{symbol[3:]}_1Minute_BID_{day}_00_00-23_59_Etc_UTC.csv"
        imports.append(import_csv(path.read_bytes(),symbol,day,name,side="BID"))
    (out/"journal-imports.json").write_text(json.dumps(imports,indent=2))
    node = shutil.which("node")
    vite = subprocess.Popen([node,"node_modules/vite/bin/vite.js","--host","127.0.0.1","--strictPort",
                             "--port","4503","--config","e2e/vite.config.ts"],cwd=root/"frontend")
    api = None
    try:
        for phase in ("setup", mode):
            api = subprocess.Popen([sys.executable,"-m","uvicorn","tradeforge.api:app","--port","8503",
                                    "--host","127.0.0.1"],cwd=root)
            for _ in range(100):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:4503/research/api/health") as reply:
                        assert json.load(reply)["execution_enabled"] is False
                    break
                except OSError:
                    time.sleep(.3)
            else:
                raise RuntimeError("isolated app did not start")
            subprocess.run([node,str(out/"journal-browser.mjs"),phase,mode],cwd=root,check=True)
            stop(api)
            if phase == "setup":
                ids = json.loads((out/f"journal-{mode}-fixture.json").read_text())
                with closing(sqlite3.connect(research/"tradeforge.sqlite3")) as db, db:
                    if mode != "baseline":
                        db.execute("DROP TRIGGER protect_chart_snapshots_update")
                        db.execute("UPDATE chart_snapshots SET png=? WHERE id=?",(b"damaged",ids["damagedSnapshot"]))
                    if mode == "corrected":
                        db.execute("DROP TRIGGER protect_chart_snapshots_delete")
                        db.execute("DELETE FROM chart_snapshots WHERE id=?",(ids["missingSnapshot"],))
                    assert db.execute("SELECT count(*) FROM plan_paper_events").fetchone()[0] == 0
        with closing(sqlite3.connect(research/"tradeforge.sqlite3")) as db, db:
            assert db.execute("SELECT count(*) FROM plan_paper_events").fetchone()[0] == 0
    finally:
        for proc in (vite,api):
            stop(proc)


