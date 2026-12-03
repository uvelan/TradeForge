"""Exercise native drawing on four genuine archive panes in disposable stores."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
os.chdir(root)
from scripts.verify_native_replay import verify_genuine_csv

with tempfile.TemporaryDirectory(prefix="tradeforge-e2e-native-audit-") as scratch:
    base = Path(scratch)
    os.environ.update(TRADEFORGE_STORAGE=scratch, TRADEFORGE_DATA_DIR=str(base/"research"),
                      TRADEFORGE_E2E_API_PORT="8373", TRADEFORGE_E2E_UI_PORT="4373",
                      TRADEFORGE_NATIVE_STORAGE=scratch, TRADEFORGE_NATIVE_FIXTURE=str(base/"fixture.json"))
    from fastapi.testclient import TestClient
    from research_backend.app.main import app
    with TestClient(app) as client:
        receipt = verify_genuine_csv(client, root/"storage/tf-i08e-source", base)
    (base/"fixture.json").write_text(json.dumps(receipt), encoding="utf8")
    print(json.dumps({k:v for k,v in receipt.items() if k != "panes"}), flush=True)
    subprocess.run([shutil.which("npm.cmd"),"run","e2e","--","--config","playwright.native-drawing.config.ts",
                    "--output",str(base/"results"),"--reporter=list"],cwd=root/"frontend",check=True)
