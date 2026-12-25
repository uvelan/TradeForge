// Disposable loopback fixture, no application stores. Run from the repository root.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {createInterface} = require('node:readline');
const {join,resolve} = require('node:path');
const repoRoot = resolve(__dirname, '../..');

const fixture = String.raw`
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from threading import Thread
from scripts.service_health import server
from scripts.supervisor import Watchdog
from tradeforge import service_health as health, supervisor_lock as lock

with TemporaryDirectory() as tmp, lock.exclusive(Path(tmp), "watchdog"), server(Path(tmp)) as svc:
    root = Path(tmp)
    watch = Watchdog(root, lock.set_intent(root, "RUNNING", 18080))
    watch.generation = "synthetic"
    health.host_metrics = lambda root: dict(free_bytes=18*1024**3, available_bytes=6*1024**3, desktop=True)
    watch.publish("STARTING", "Starting")
    health.startup_failure(root, watch.generation, ConnectionError())
    watch.publish("DEGRADED", "API exited", (health.now()+timedelta(seconds=5)).isoformat())
    watch.publish("READY", "Ready")
    Thread(target=svc.serve_forever, daemon=True).start()
    print(f"http://127.0.0.1:{svc.server_port}/", flush=True)
    for line in sys.stdin:
        at = health.now().isoformat()
        event = dict(venue="NSE", state="DEGRADED", reason="UNKNOWN_CALENDAR", at=at)
        lock.write_json(root, "venue-status.json", dict(version=1,generation="synthetic", heartbeat=at,
            venues=[event,dict(venue="BSE",state="CLOSED",reason="SESSION_CLOSED"),
                    dict(venue="FX",state="READY",reason="SESSION_OPEN",queue_depth=0,lag_ms=0,data_age_ms=400)],
            events=[event]))
        watch.publish("READY", "Ready")
        print("updated", flush=True)
    svc.shutdown()
`;

async function run() {
  const browser = await chromium.launch();
  const child = spawn(process.env.TRADEFORGE_TEST_PYTHON || 'python', ['-B', '-u', '-c', fixture],
    {cwd: repoRoot, stdio: ['pipe','pipe','inherit']});
  const lines = createInterface({input: child.stdout})[Symbol.asyncIterator]();
  const errors = [];
  try {
    const url = (await lines.next()).value;
    assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/$/);
    const before = await browser.newPage();
    await before.goto(url);
    await before.getByText('Database unavailable', {exact:true}).waitFor();
    await before.close();
    child.stdin.write('venue transition\n');
    assert.equal((await lines.next()).value, 'updated');
    for (const width of [1440,390]) {
      const page = await browser.newPage({viewport:{width,height:940}});
      page.on('pageerror', e => errors.push(e.message));
      await page.route('**/*', route => route.request().url().startsWith(url) ? route.continue() : route.abort());
      await page.goto(url);
      await page.getByRole('button',{name:/Unknown calendar/}).click();
      await page.getByRole('article').getByText(/Verify the dated venue calendar/).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      if (process.env.TRADEFORGE_PAGE_PREVIEWS)
        await page.screenshot({path:join(process.env.TRADEFORGE_PAGE_PREVIEWS,'health-'+width+'.png'),fullPage:true});
      await page.getByLabel('Show').selectOption('warnings');
      assert.equal(await page.locator('#events button').count(), 2);
      await page.getByRole('button',{name:/Database unavailable/}).click();
      await page.getByRole('article').getByText(/Check the local stores/).waitFor();
      await page.close();
    }
    assert.deepEqual(errors, []);
    console.log('Health dashboard passed browser reopen and desktop/mobile checks');
  } finally {
    child.stdin.end();
    await browser.close();
  }
}
run().catch(err => {console.error(err); process.exitCode = 1;});
