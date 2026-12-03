import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import { readFileSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const mode = process.argv[2];
const browser = await chromium.launch();
const page = await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});
page.setDefaultTimeout(13000);
const button = (name, scope=page) => scope.getByRole('button',{name,exact:true});
const replay = page.getByRole('region',{name:'Historical replay'});
const receiptPath = new URL('./archived-pass.json',import.meta.url);
const body = response => response.json();
const api = fragment => page.waitForResponse(r=>r.url().includes('/research/api/'+fragment));
const writes = [];
page.on('request',r=>{
  if (r.method()!=='GET' && r.url().includes('/paper/')) writes.push([r.method(),r.url()]);
});
const choice = (name,value) => page.getByRole('combobox',{name,exact:true}).selectOption(value);
try {
  await page.goto('http://127.0.0.1:4379/');
  if (await button('Open navigation').isVisible()) await button('Open navigation').click();
  if (mode==='save') {
    await button('Market Terminal').click();
    await choice('Market data source','DUKASCOPY_SAVED');
    await button('M1').first().click();
    await choice('SMT comparison','GBPUSD');
    for (const [label,value] of Object.entries({'From UTC':'2026-11-13','From time (UTC)':'00:00','Until UTC (exclusive)':'2026-11-13','Until time (UTC)':'10:30'})) {
      await page.getByLabel(label,{exact:true}).fill(value);
    }
    await button('Load saved range').click();
    const sessionResponse=api('replay/sessions');
    await button('Freeze range for replay').click();
    const created=await body(await sessionResponse);
    await replay.locator('output').waitFor();
    await replay.getByLabel('Jump to UTC',{exact:true}).fill('2026-11-13T10:15');
    await button('Seek',replay).click();
    await replay.locator('output').getByText('2026-11-13T10:15',{exact:false}).waitFor();
    await page.getByRole('navigation',{name:'Inspector views'}).getByRole('button',{name:'Provenance',exact:true}).click();

    await page.getByText('London CISD v1 · EURUSD',{exact:true}).click();
    await page.getByText('Backtest London dates on this frozen archive',{exact:true}).click();
    const pendingRange=page.waitForResponse(r=>r.url().includes('/london-range'));
    await button('Evaluate closed windows').click();
    const range=await body(await pendingRange);
    writeFileSync(receiptPath,JSON.stringify({createdKeys:Object.keys(created),range,writes},null,2));
    assert.equal(range.days[0].state,'NO_SETUP');
    assert.deepEqual(range.days[0].missing,{EURUSD:[],GBPUSD:[]});
    await button('Record decision').click();
    const drawer=page.getByRole('dialog',{name:'Record decision'});
    const snapshotResponse=api('chart-snapshots');
    await button('Attach chart capture',drawer).click();
    const snapshot=await body(await snapshotResponse);
    await drawer.getByLabel('Reason to pass').fill('Independent audit: no eligible London setup on paired recorded BID candles.');
    const journalResponse=page.waitForResponse(r=>r.url().endsWith('/journal') && r.request().method()==='POST');
    await button('Save pass to journal',drawer).click();
    const entry=await body(await journalResponse);
    await drawer.getByText('Pass saved to journal',{exact:true}).waitFor();
    assert.equal(entry.snapshot_id,snapshot.id);
    assert.deepEqual(writes,[]);
    writeFileSync(receiptPath,JSON.stringify({range,snapshot,entry,writes},null,2));
    await page.screenshot({path:new URL('./pass-saved.png',import.meta.url).pathname.replace(/^\/([A-Z]:)/i,'$1')});
  } else {
    const receipt=JSON.parse(readFileSync(receiptPath));
    await button('Learning Journal').click();
    const entry=page.locator('.journal-item').filter({hasText:'Independent audit: no eligible London setup'});
    await entry.waitFor();
    const snapshotResponse=api('chart-snapshots/'+receipt.snapshot.id);
    await button('Reopen decision replay',entry).click();
    const reopened=await body(await snapshotResponse);
    await replay.locator('output').getByText('2026-11-13T10:15',{exact:false}).waitFor();
    assert.equal(reopened.decision_replay.session_id,receipt.range.session);
    assert.deepEqual(reopened.decision_replay,receipt.snapshot.decision_replay);
    assert.equal(reopened.decision_replay.time,Date.parse('2026-11-13T10:14:00Z')/1000);
    assert.deepEqual(writes,[]);
    receipt.afterRestart={reopened,displayedCutoff:await replay.locator('output').innerText(),writes};
    writeFileSync(receiptPath,JSON.stringify(receipt,null,2));
  }
} finally {
  await browser.close();
}
