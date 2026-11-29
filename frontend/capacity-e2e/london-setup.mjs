import assert from 'node:assert/strict';
import {chromium,expect} from '@playwright/test';

const detailsFor=page=>page.locator('details').filter({has:page.locator('summary').filter({hasText:'London CISD v1 · EURUSD'})}).last();

export async function verifyLondon(origin,{start,pins},restart,counts,importQuoteControl){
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
    const filtered=await (await page.request.get('/research/api/journal/page?setup=london-cisd&session=LONDON&decision=Pass')).json();
    assert.equal(filtered.matching,1);assert.equal(filtered.items[0].id,entry.id);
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
    // Keep the pass and its zero economic events as a separate result.
    await detailsFor(page).locator('summary').first().click();
    await button('Review eligible plan or pass').click();
    const newShot=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/chart-snapshots'));
    await button('Attach chart capture').click();
    const tradeShot=await (await newShot).json();
    await button('Create trade plan').click();
    for(const field of ['Observation','Evidence','Hypothesis','Trigger','Invalidation','Management plan'])
      await page.getByRole('textbox',{name:new RegExp(field+'$')}).fill('Controlled London retest '+field);
    for(const [label,v] of [['Entry','1.10125'],['Stop','1.10025'],['Target','1.10325']])
      await page.getByLabel(label,{exact:true}).fill(v);
    const posted=async(path,action)=>{
      const received=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith(path));
      await action();return await received;
    };
    const tradeResponse=await posted('/trades',()=>button('Save plan').click());
    assert.ok(tradeResponse.ok(),await tradeResponse.text());
    const trade=await tradeResponse.json();
    assert.equal(trade.plan.snapshot_id,tradeShot.id);
    assert.deepEqual(trade.plan.signal_reference,session.request.london_origin.signal_reference);
    await page.getByRole('row').filter({hasText:trade.id}).getByRole('button',{name:'Versions'}).click();
    const review=page.getByRole('region',{name:'Paper trade review'});
    const buy=()=>review.getByRole('button',{name:'Submit paper buy'}).click();
    assert.equal((await posted('/actions',buy)).status(),409);
    await expect(review.getByRole('alert')).toContainText('unresolved');
    assert.equal(counts().plan_paper_events,0);
    const quoteSource=importQuoteControl();
    const entryResponse=await posted('/actions',buy);
    assert.ok(entryResponse.ok(),await entryResponse.text());
    const fill=await entryResponse.json();
    assert.equal(fill.event.price_units,110125);
    const closed=await posted('/actions',()=>review.getByRole('button',{name:'Close remaining paper position'}).click());
    assert.ok(closed.ok(),await closed.text());
    const exit=await closed.json();
    assert.equal(exit.realized_usd_units,53000);
    await expect(review).toContainText('0.530 R');
    await button('Record plan lesson').click();
    await page.getByLabel('Title',{exact:true}).fill('Controlled London paper execution');
    await page.getByLabel('Observation / explanation').fill('Compared the recorded planned risk and the two simulated quote receipts.');
    const lesson=await (await posted('/journal',()=>button('Append to journal').click())).json();
    const finalCounts=counts();
    assert.equal(finalCounts.journal_entries,2);assert.equal(finalCounts.plan_paper_events,2);
    await browser.close();await restart();browser=await chromium.launch();await launch();
    await button('Learning Journal').click();
    await page.locator('.journal-item').filter({hasText:lesson.id}).getByRole('button',{name:'Reopen decision replay'}).click();
    await expect(page.getByLabel('Replay timeline')).toHaveValue(String(pos));
    const reopened=await (await page.request.get('/research/api/chart-snapshots/'+tradeShot.id)).json();
    assert.deepEqual(reopened.decision_replay,tradeShot.decision_replay);
    assert.deepEqual(reopened.lanes.map(l=>l.partitions),read.lanes.map(l=>l.partitions));
    return {source:'controlled London CISD rows and controlled BI5 quotes',session:session.id,cutoff:shot.cutoff,
      bookmark:read.decision_replay,snapshot:shot.id,journal:entry.id,pins,passCounts:n,counts:finalCounts,
      trade:{id:trade.id,snapshot:tradeShot.id,lesson:lesson.id,quoteSource,entry:fill.fill_id,exit:exit.fill_id,
        realizedUsd:'0.53000',originalRiskUsd:'1.00000',netR:'0.530'}};

  }finally{await browser.close();}
}
