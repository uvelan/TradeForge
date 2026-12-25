"""Run recorded-pair capture and reopen in separate API and browser processes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        raise SystemExit("npm is required")
    with tempfile.TemporaryDirectory(prefix="tradeforge-e2e-") as storage:
        receipts = Path(storage) / "receipts.json"
        env = {**os.environ, "TRADEFORGE_PAIR_STORAGE": storage,
               "TRADEFORGE_PAIR_RECEIPTS": str(receipts), "TRADEFORGE_COMPARISON_DAY": "2026-11-13"}
        env.setdefault("TRADEFORGE_E2E_PYTHON", sys.executable)
        env.setdefault("TRADEFORGE_E2E_API_PORT", "8537")
        env.setdefault("TRADEFORGE_E2E_UI_PORT", "4537")
        for phase,name in (("0","capture"),("1","reopen")):
            args=[npm,"run","e2e","--","--config","playwright.comparison.config.ts","--retries=0"]
            if folder:=env.get("TRADEFORGE_PRIVATE_EVIDENCE"):
                env["PLAYWRIGHT_JUNIT_OUTPUT_FILE"]=str(Path(folder)/(name+".xml"))
                args.extend(["--reporter=list,junit","--output",str(Path(folder)/name)])
            subprocess.run(args,cwd=frontend,env={**env,"TRADEFORGE_PAIR_REOPEN":phase},check=True)
        signal = json.loads(Path(str(receipts) + ".signal").read_text())
        print("Retrospective", signal["meta"]["id"], signal["meta"]["signal_transition_at"],
              signal["meta"]["chart_evidence_through"], signal["digest"])
        for item in json.loads(receipts.read_text()):
            meta = item["meta"]
            print(meta["id"], item["digest"], meta["cutoff"],
                  [(lane["role"], lane["symbol"], lane["last_bar"]["close"]) for lane in meta["lanes"]])


if __name__ == "__main__":
    main()
