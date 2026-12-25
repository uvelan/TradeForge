// Offline operator demonstration. Run from the repository root with the project Python.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const assert=require('node:assert/strict');
const {resolve}=require('node:path');
const repoRoot=resolve(__dirname,'../..');

const simulation=String.raw`
import os, sys, time
from pathlib import Path
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory
from threading import Thread

sys.modules["MetaTrader5"] = sys.modules["yfinance"] = None
for key in list(os.environ):
    if key.startswith("TRADEFORGE_"):
        del os.environ[key]
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    os.environ.update(TRADEFORGE_STORAGE=tmp, TRADEFORGE_DATA_DIR=str(root/"research"), LOCALAPPDATA=tmp)
    from scripts import supervisor, service_health
    from tradeforge import supervisor_lock as lock, service_health as health
    from fastapi.testclient import TestClient
    from tradeforge.api import app
    from research_backend.app import venue_status

    class Simulated(datetime):
        instant = datetime.fromisoformat("2026-02-02T03:44:59+00:00")
        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    supervisor.datetime = venue_status.datetime = Simulated
    health.now = lambda: Simulated.instant
    # Speed up only the publication interval. The calendar and actual health checks run unchanged.
    venue_status.HEARTBEAT_SECONDS = 0.25
    with lock.exclusive(root, "watchdog"), service_health.server(root) as httpd:
        desired = lock.set_intent(root, "RUNNING", 18080)
        lock.arm("synthetic-clock", desired.revision)
        watch = supervisor.Watchdog(root, desired)
        watch.generation = lock.generation()
        def capture(state):
            deadline = time.monotonic()+10
            while time.monotonic() < deadline:
                probe = api.get("/api/health").json()
                assert probe["generation"] == watch.generation and probe["status"] == "ready"
                lock.acknowledge(time.monotonic()+5)
                rows = health.venues(root, watch.generation)["rows"]
                if any(r["scope"]=="NSE" and r["state"]==state for r in rows):
                    watch.publish("READY", "Both stores ready")
                    return
                time.sleep(0.1)
            raise AssertionError("Missing simulated transition")
        with TestClient(app, base_url="http://127.0.0.1") as api:
            capture("CLOSED")
            Thread(target=httpd.serve_forever, daemon=True).start()
            print(f"http://127.0.0.1:{httpd.server_port}/", flush=True)
            if sys.stdin.readline().strip()=="advance":
                Simulated.instant += timedelta(seconds=1)
                capture("READY")
                assert all(j["owner"]=="LEGACY" for j in api.get("/research/api/operations/jobs").json()["jobs"])
                print("opened", flush=True)
                sys.stdin.readline()
            httpd.shutdown()
`;

async function main(){
  let browser=await chromium.launch();
  const child=spawn(process.env.TRADEFORGE_TEST_PYTHON||'python',['-B','-u','-c',simulation],
    {cwd:repoRoot,stdio:['pipe','pipe','inherit']});
  const stream=createInterface({input:child.stdout})[Symbol.asyncIterator]();
  const finished=new Promise(resolve=>child.once('exit',resolve));
  try{
    const url=(await stream.next()).value;
    assert.match(url,/^http:\/\/127\.0\.0\.1:\d+\/$/);
    const before=await browser.newPage();
    await before.goto(url);
    await before.locator('#events button').filter({hasText:/NSE.*Session closed/}).waitFor({timeout:5000});
    await browser.close();
    child.stdin.write('advance\n');
    assert.equal((await stream.next()).value,'opened');
    browser=await chromium.launch();
    const after=await browser.newPage();
    await after.goto(url);
    const events=after.locator('#events button');
    await events.filter({hasText:/NSE.*Session open/}).waitFor({timeout:5000});
    await events.filter({hasText:/NSE.*Session closed/}).click();
    await after.getByRole('article').getByText(/No retrospective trade/).waitFor({timeout:5000});
    await events.filter({hasText:/BSE.*Unknown calendar/}).waitFor({timeout:5000});
    await after.close();
  }finally{
    child.stdin.end();
    await browser.close();
  }
  assert.equal(await finished,0);
  console.log('Passed closed-browser venue transition, prior wait reason and separate BSE uncertainty.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
