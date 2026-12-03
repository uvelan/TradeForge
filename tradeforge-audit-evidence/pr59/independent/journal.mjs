import assert from 'node:assert/strict';
import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { readFileSync, writeFileSync } from 'node:fs';

const [phase, mode] = process.argv.slice(2);
const here = filename => new URL(filename, import.meta.url);
const browser = await chromium.launch();
const page = await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});
page.setDefaultTimeout(12000);
const api = '/research/api';
const base = 'http://127.0.0.1:4508';
const fixture = here('journal-'+mode+'-fixture.json');
const evidence = here('journal-'+mode+'.json');
const iso = time => new Date(time*1000).toISOString();
const button = (name, scope=page) => scope.getByRole('button',{name,exact:true});
const source = page.getByRole('combobox',{name:'Market data source',exact:true}).first();
const table = page.getByRole('table',{name:'Trade decision logs'});
const row = name => table.getByRole('row').filter({hasText:name});
const transport = page.getByRole('region',{name:'Historical replay'});
const requests = [];
page.on('request', request => {
  if (request.url().includes(api)) requests.push({method:request.method(), url:request.url()});
});
async function post(path,data) {
  const response=await page.request.post(base+api+path,{data});
  const result=await response.json();
  assert(response.ok(),JSON.stringify(result));
  return result;
}

async function openJournal(){
  await page.getByRole('tab',{name:'Trade Journal & Analytics',exact:true}).click();
  await table.waitFor();
}
const screenshot = name => page.screenshot({path:decodeURIComponent(here(name).pathname).replace(/^\/([A-Z]:)/i,'$1')});
try {
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','overview');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
  });
  await page.goto(base);
  if(phase==='setup'){
    await button('Market Terminal').click();
    await source.selectOption('DUKASCOPY_SAVED');
    await button('M1').first().click();
    await page.getByRole('combobox',{name:'SMT comparison',exact:true}).selectOption('GBPUSD');
    for(const [name,value] of [['From UTC','2026-11-13'],['From time (UTC)','10:00'],['Until UTC (exclusive)','2026-11-13'],['Until time (UTC)','11:00']])
      await page.getByLabel(name,{exact:true}).fill(value);
    await button('Load saved range').click();
    await button('Freeze range for replay').click();
    await transport.locator('output').waitFor();
    await transport.getByLabel('Jump to UTC',{exact:true}).fill('2026-11-13T10:36');
    await button('Seek',transport).click();
    const inspection=page.getByRole('combobox',{name:'Inspection pane'});
    await inspection.selectOption('comparison');
    const slider=page.getByRole('slider',{name:'Inspect candle',exact:true});
    await slider.fill('17');
    await button('Record decision').click();
    const drawer=page.getByRole('dialog',{name:'Record decision'});
    const capturePending=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
    await button('Attach chart capture',drawer).click();
    const capturedResponse=await capturePending;
    const capturedBody=await capturedResponse.json();
    assert.equal(capturedResponse.status(),201,JSON.stringify(capturedBody));
    const snapshot=capturedBody, decision=snapshot.decision_replay, cutoff=snapshot.cutoff;
    assert.equal(decision.view,'comparison');
    assert.equal(iso(decision.time),'2026-11-13T10:17:00.000Z');
    assert.equal(iso(cutoff),'2026-11-13T10:36:00.000Z');
    await button('Create trade plan',drawer).click();
    const planner=page.getByRole('dialog',{name:'Trade plan builder'});
    await planner.getByRole('link',{name:'Open linked chart capture'}).waitFor();
    assert.equal(await planner.getByText('Instrument',{exact:true}).locator('..').locator('select').inputValue(),'GBPUSD');
    assert.equal(await planner.getByText('Timeframe',{exact:true}).locator('..').locator('select').inputValue(),'M1');
    await button('Fill example wording (edit before saving)',planner).click();
    for(const [name,value] of [['Strategy / model','Genuine paired journal plan'],['Entry','1.30'],['Stop','1.29'],['Target','1.32']])
      await planner.getByLabel(name,{exact:true}).fill(value);
    const savePlan=page.waitForResponse(r=>r.url().endsWith('/trades')&&r.request().method()==='POST');
    await button('Save plan',planner).click();
    const planResponse=await savePlan, captured=await planResponse.json();
    assert.equal(planResponse.status(),201,JSON.stringify(captured));

    const png=await page.evaluate(()=>{
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=32;
      return canvas.toDataURL('image/png').split(',')[1];
    });
    const damagedSnapshot=await post('/chart-snapshots',{symbol:'EURUSD',source:'DUKASCOPY_SAVED',timeframe:'M1',cutoff,
      decision_replay:decision,replay_lanes:['primary','comparison'],png});
    const plan={symbol:'GBPUSD',timeframe:'M1',direction:'BUY',session:'LONDON',context:'Archived pair read',
      observation:'Comparison candle kept',evidence:'Verified frozen archive',hypothesis:'Retain selected decision',
      setup:'Frozen decision setup',trigger:'Review comparison first',invalidation:'Coverage absent',
      management:'Audit only',entry:'1.30',stop:'1.29',target:'1.32',equity_usd:'10000',
      risk_percent:'0.5',pip_value_per_lot_usd:'10'};
    const legacy=await post('/trades',{...plan,symbol:'USDJPY',timeframe:'M15',strategy:'Legacy journal plan'});
    await post('/trades',{...plan,symbol:'EURUSD',strategy:'Legacy same instrument'});

    const damaged=await post('/trades',{...plan,strategy:'Damaged journal plan',snapshot_id:damagedSnapshot.id});
    writeFileSync(fixture,JSON.stringify({legacy:legacy.id,captured:captured.id,damaged:damaged.id,
      snapshot,damagedSnapshot:damagedSnapshot.id,decision,cutoff},null,2));
  } else {
    const saved=JSON.parse(readFileSync(fixture));
    await button('Market Terminal').click();
    await source.waitFor();
    assert.equal(await source.inputValue(),'DEMO');
    await openJournal();
    const search=page.getByRole('searchbox',{name:'Search decision logs'});
    const sorted=await table.getByRole('row').allTextContents();
    assert(sorted.some(text=>text.includes('Damaged journal plan')) && sorted.some(text=>text.includes('Genuine paired journal plan')));
    await page.getByLabel('Filter by instrument').selectOption('GBPUSD');
    await page.getByLabel('Filter by outcome').selectOption('PLANNED');
    await search.fill('Genuine paired');
    const target=row('Genuine paired journal plan');
    await target.waitFor();
    assert.equal(await table.getByRole('row').count(),2);
    if(phase==='baseline') {
      await target.click();
      await source.waitFor();
      assert.equal(await source.inputValue(),'DEMO');
      assert.equal(await transport.count(),0);
      writeFileSync(evidence,JSON.stringify({source:await source.inputValue(),saved:saved.decision,
        cutoff:saved.cutoff,replayVisible:false,snapshotReads:requests.filter(r=>r.url.includes('/chart-snapshots/'))},null,2));
      await screenshot('journal-baseline.png');
    } else {
      await button('Return to decision candle',target).click();
      await transport.locator('output').waitFor();
      assert.equal(await source.inputValue(),'DUKASCOPY_SAVED');
      assert((await transport.locator('output').innerText()).includes(iso(saved.cutoff)));
      const inspection=page.getByRole('combobox',{name:'Inspection pane'});
      await inspection.waitFor();
      assert.equal(await inspection.inputValue(),'comparison');
      assert((await inspection.locator('option:checked').innerText()).includes('GBPUSD M1'));
      assert((await page.getByRole('region',{name:'Primary chart'}).innerText()).includes('EURUSD · M1'));
      const candle=page.getByRole('region',{name:'Selected candle',exact:true}).locator('time').first();
      assert.equal(await candle.getAttribute('datetime'),iso(saved.decision.time));
      await screenshot('journal-reopened.png');

      await openJournal();
      await button('Open instrument chart',row('Legacy same instrument')).click();
      const primary=page.getByRole('region',{name:'Primary chart'});
      await primary.waitFor();
      assert((await primary.innerText()).includes('EURUSD · M1'));
      assert.equal(await transport.count(),0);

      await openJournal();
      const broken=row('Damaged journal plan');
      await button('Return to decision candle',broken).click();
      const alert=broken.getByRole('alert');
      await alert.waitFor();
      assert((await alert.innerText()).includes('Chart snapshot checksum mismatch'));
      await screenshot('journal-damaged.png');
      await button('Open instrument chart',broken).click();
      await source.waitFor();
      assert.equal(await transport.count(),0);
      await openJournal();
      const legacyRow=row('Legacy journal plan');
      assert.equal(await button('Return to decision candle',legacyRow).count(),0);
      await button('Open instrument chart',legacyRow).click();
      await source.waitFor();
      assert.equal(await transport.count(),0);
      const writes=requests.filter(r=>r.method==='POST'&&/\/(paper|trades|journal)\b/.test(r.url));
      assert.deepEqual(writes,[]);
      writeFileSync(evidence,JSON.stringify({decision:saved.decision,cutoff:saved.cutoff,
        verifiedSource:'DUKASCOPY_SAVED',selected:iso(saved.decision.time),requests,writes},null,2));
    }
  }
} finally {
  await browser.close();
}



