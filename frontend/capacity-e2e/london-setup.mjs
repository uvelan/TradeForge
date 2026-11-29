import assert from 'node:assert/strict';
import {chromium,expect} from '@playwright/test';

export async function verifyLondon(origin,{start,pins},restart,counts){
  let browser=await chromium.launch(),page;
  const button=name=>page.getByRole('button',{name,exact:true});
  async function launch(){
    page=await browser.newPage({baseURL:origin});
    await page.addInitScript(()=>{localStorage.setItem('tradeforge.workspace.source','DUKASCOPY_SAVED');localStorage.setItem('tradeforge.workspace.timeframe','M1');});
    await page.goto('/');
  }
  try{
    await launch();
    await button('Signal Explorer').click();
    await button('Confirmed SMT').click();
    await page.getByLabel('Scan name').fill('London confirmations');
    await button('Save scan').click();
    await page.getByLabel('Saved scans').selectOption('London confirmations');
    await page.locator('.signal-results .signal-row').first().click();
    await expect(page.getByRole('heading',{name:'Why it matched'})).toBeVisible();
    await button('Open exact replay').click();
    const opened=page.waitForResponse(r=>r.url().endsWith('/london-workspace'));
    await button('Inspect London setup on M1').click();
    const response=await opened;assert.ok(response.ok(),await response.text());
    const location=await response.json();
    const session=await (await page.request.get('/research/api/replay/sessions/'+location.session_id)).json();
    assert.equal(session.request.london_origin.cutoff,start);
    const timeline=page.getByLabel('Replay timeline');
    const pos=session.market.replay_cutoffs.indexOf(start+180);
    await timeline.fill(String(pos));
    const details=page.locator('details').filter({has:page.locator('summary').filter({hasText:'London CISD v1 · EURUSD'})}).last();
    await details.locator('summary').first().click();
    await expect(details).toContainText('1.10080 – 1.10110');
    const eligible=details.getByRole('button',{name:'Review eligible plan or pass'});
    await expect(eligible).toBeVisible();
    await timeline.fill(String(session.market.replay_cutoffs.indexOf(start)));
    await expect(details).toContainText('No CISD candidate confirmed by this cutoff.');
    await expect(eligible).toHaveCount(0);
    await timeline.fill(String(pos));
    await eligible.click();
    const saved=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/chart-snapshots'));
    await button('Attach chart capture').click();const shot=await (await saved).json();
    await expect(page.getByLabel('Reason to pass')).toHaveValue(/London CISD v1.*MATCHED/);
    await page.getByLabel('Reason to pass').fill('London CISD v1: eligible bullish tag; pass without verified execution quotes.');
    const journal=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/journal'));
    await button('Save pass to journal').click();const entry=await (await journal).json();
    assert.equal(shot.decision_replay.time,start+120);assert.equal(shot.cutoff,start+180);
    assert.equal(shot.decision_replay.session_id,session.id);assert.equal(shot.decision_replay.view,'primary');
    await browser.close();await restart();browser=await chromium.launch();await launch();
    await button('Learning Journal').click();
    const row=page.locator('.journal-item').filter({hasText:entry.id});
    await row.getByText('Chart capture details',{exact:true}).click();await row.getByRole('button',{name:'Return to decision candle'}).click();
    await expect(page.getByLabel('Replay timeline')).toHaveValue(String(pos));
    await expect(page.getByLabel('Selected candle',{exact:true}).locator('time').first()).toHaveAttribute('datetime',new Date((start+120)*1000).toISOString());
    const read=await (await page.request.get('/research/api/chart-snapshots/'+shot.id)).json();
    assert.deepEqual(read.decision_replay,shot.decision_replay);
    assert.deepEqual(read.lanes.map(l=>l.partitions),[[pins.EURUSD],[pins.GBPUSD]]);
    const n=counts();assert.equal(n.journal_entries,1);assert.equal(n.plan_paper_events,0);
    return {source:'controlled London CISD v1',session:session.id,cutoff:shot.cutoff,bookmark:read.decision_replay,snapshot:shot.id,journal:entry.id,pins,counts:n};
  }finally{await browser.close();}
}
