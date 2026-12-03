import assert from 'node:assert/strict';
import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import { readFileSync, writeFileSync } from 'node:fs';

const [phase, mode] = process.argv.slice(2);
const here = filename => new URL(filename, import.meta.url);
const browser = await chromium.launch();
const page = await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});
page.setDefaultTimeout(12000);
const api = '/research/api';
const base = 'http://127.0.0.1:4503';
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
    const start=Date.parse('2026-11-13T10:00:00Z')/1000;
    const source='DUKASCOPY_SAVED';
    const range=await post('/replay/sessions',{symbol:'EURUSD',timeframe:'M1',source,start,end:start+3600,
      window_bars:60,views:[{view:'comparison',symbol:'GBPUSD',timeframe:'M1'}]});
    const position=35;
    const cutoff=range.market.replay_cutoffs[position];
    const decision={session_id:range.id,position,view:'comparison',time:start+17*60,comparison_placement:'New pane'};
    const png=async color=>page.evaluate(color=>{
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=32;
      const ctx=canvas.getContext('2d');
      ctx.fillStyle=color;ctx.fillRect(0,0,32,32);
      return canvas.toDataURL('image/png').split(',')[1];
    },color);
    const save = async color=>post('/chart-snapshots',{symbol:'EURUSD',source,timeframe:'M1',cutoff,
      decision_replay:decision,replay_lanes:['primary','comparison'],png:await png(color)});
    const snapshot=await save('#005522');
    const damagedSnapshot=await save('#006633');
    const missingSnapshot=await save('#441155');
    const legacySnapshot=await post('/chart-snapshots',{symbol:'EURUSD',source:'DEMO',timeframe:'M1',
      png:await png('#224477')});
    const plan={symbol:'GBPUSD',timeframe:'M1',direction:'BUY',session:'LONDON',context:'Archived pair read',
      observation:'Comparison candle kept',evidence:'Verified frozen archive',hypothesis:'Retain selected decision',
      setup:'Frozen decision setup',trigger:'Review comparison first',invalidation:'Coverage absent',
      management:'Audit only',entry:'1.30',stop:'1.29',target:'1.32',equity_usd:'10000',
      risk_percent:'0.5',pip_value_per_lot_usd:'10'};
    const legacy=await post('/trades',{...plan,symbol:'USDJPY',timeframe:'M15',strategy:'Legacy journal plan'});
    await post('/trades',{...plan,symbol:'EURUSD',strategy:'Legacy same instrument'});
    await post('/trades',{...plan,symbol:'EURUSD',strategy:'Legacy linked capture',snapshot_id:legacySnapshot.id});
    await post('/trades',{...plan,strategy:'Missing journal capture',snapshot_id:missingSnapshot.id});
    const captured=await post('/trades',{...plan,strategy:'Genuine paired journal plan',snapshot_id:snapshot.id});
    const damaged=await post('/trades',{...plan,strategy:'Damaged journal plan',snapshot_id:damagedSnapshot.id});
    writeFileSync(fixture,JSON.stringify({legacy:legacy.id,captured:captured.id,damaged:damaged.id,
      snapshot,damagedSnapshot:damagedSnapshot.id,missingSnapshot:missingSnapshot.id,decision,cutoff},null,2));
  } else {
    const saved=JSON.parse(readFileSync(fixture));
    await button('Market Terminal').click();
    await source.waitFor();
    assert.equal(await source.inputValue(),'DEMO');
    await openJournal();
    if(phase==='linked-baseline') {
      const linked=row('Legacy linked capture');
      await button('Reopen decision replay',linked).click();
      const alert=linked.getByRole('alert');
      await alert.waitFor();
      assert((await alert.innerText()).includes('no recorded replay bookmark'));
      await screenshot('journal-linked-baseline.png');
      writeFileSync(evidence,JSON.stringify({incorrectReplayAction:true,error:await alert.innerText()},null,2));
    } else {
    const search=page.getByRole('searchbox',{name:'Search decision logs'});
    const sorted=await table.getByRole('row').allTextContents();
    assert(sorted[1].includes('Damaged journal plan') && sorted[2].includes('Genuine paired journal plan'));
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
      const missing=row('Missing journal capture');
      await button('Return to decision candle',missing).click();
      const missingAlert=missing.getByRole('alert');
      await missingAlert.waitFor();
      assert((await missingAlert.innerText()).includes('Linked chart snapshot unavailable'));
      assert.equal(await button('Open instrument chart',missing).count(),1);
      await screenshot('journal-missing.png');
      const linked=row('Legacy linked capture');
      assert.equal(await button('Return to decision candle',linked).count(),0);
      assert.equal(await button('Open instrument chart',linked).count(),1);
      assert.equal(await linked.getByRole('button').count(),1);
      await screenshot('journal-linked-corrected.png');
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
  }
} finally {
  await browser.close();
}

