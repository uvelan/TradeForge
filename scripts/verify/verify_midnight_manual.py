"""Drive manual chart orders, restart the backend on the same journal, then reopen in a fresh browser."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import httpx

from verify_midnight_operator import count, free_port, server


def verify(repo, data, out, mode, calendar=False):
    driver = Path(__file__).resolve().parents[2] / "frontend"
    api_port, ui_port = free_port(), free_port()
    url = f"http://127.0.0.1:{ui_port}"
    env = dict(os.environ, TRADEFORGE_E2E_API_PORT=str(api_port), TRADEFORGE_E2E_UI_PORT=str(ui_port),
               MIDNIGHT_BROWSER_MODE=mode, MIDNIGHT_BROWSER_EVIDENCE=str(out), MIDNIGHT_BROWSER_URL=url)
    frontend=repo/"frontend"
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        storage=Path(tmp)
        with (out/"vite.log").open("w") as log:
            vite=subprocess.Popen(["node",str(driver/"node_modules/vite/bin/vite.js"),"--config","e2e/vite.config.ts","--host","127.0.0.1",
                                   "--port",str(ui_port),"--strictPort"],cwd=frontend,env=env,stdout=log,stderr=log)
            try:
                for _ in range(300):
                    if vite.poll() is not None:
                        raise RuntimeError((out/"vite.log").read_text(errors="replace"))
                    try:
                        if httpx.get(url,trust_env=False).is_success: break
                    except httpx.ConnectError:
                        pass
                    time.sleep(.1)
                else: raise RuntimeError("Vite did not start")
                for phase in (("calendar",) if calendar else ("save","review")):
                    logs=out/phase
                    logs.mkdir()
                    with server(repo,data,storage,api_port,logs=logs):
                        before=count(storage)
                        specs=["manual.spec.ts"]
                        if calendar:
                            specs=["calendar.capture.ts"] if mode=="before" else ["calendar.capture.ts","calendar.spec.ts"]
                        child=dict(env,MIDNIGHT_BROWSER_PHASE=phase)
                        reporter="line"
                        if folder:=child.get("TRADEFORGE_PRIVATE_EVIDENCE"):
                            reporter="line,junit"
                            child["PLAYWRIGHT_JUNIT_OUTPUT_FILE"]=str(Path(folder)/(phase+".xml"))
                        subprocess.run(["node","node_modules/@playwright/test/cli.js","test",*specs,"--config",
                            "playwright.midnight-remote.config.ts","--retries=0","--reporter="+reporter,"--output",str(logs/"browser")],
                            cwd=driver,env=child,check=True)
                        after=count(storage)
                        if calendar: assert not any(after.values())
                        else: assert after==dict(midnight_operator_decisions=2,journal_entries=2,plan_paper_events=0)
                        if phase in ("review","calendar"): assert before==after
                        (out/(phase+"-writes.json")).write_text(json.dumps(dict(before=before,after=after),indent=2)+"\n")
            finally:
                vite.terminate()
                (out/"vite-exit.txt").write_text(str(vite.wait(timeout=20)))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("repo","data","out"): p.add_argument("--"+key,required=True,type=Path)
    p.add_argument("--mode",required=True,choices=("before","after"))
    p.add_argument("--calendar",action="store_true",help="Capture the historic January GDP calendar panel instead")
    args=p.parse_args()
    verify(args.repo.resolve(),args.data.resolve(),args.out.resolve(),args.mode,args.calendar)
