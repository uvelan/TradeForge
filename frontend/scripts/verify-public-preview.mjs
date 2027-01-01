// Run against a freshly prepared, disposable public preview only.
import { chromium, expect } from '@playwright/test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createHash } from 'node:crypto';
import { writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { setTimeout as sleep } from 'node:timers/promises';

const [python, head, output] = process.argv.slice(2);
assert(python && /^[0-9a-f]{40}$/.test(head) && output, 'Provide the venv interpreter, revision and report path');
const origin = 'http://127.0.0.1:4196';
const api = origin + '/research/api/markets';
const paired = process.env.TF_WINDOWS_PAIRED_PREVIEW === '1';
const report = { head, cohort: paired ? 'fixed-95' : 'full', platform:process.platform, status:'INCOMPLETE', completed:[],
  excluded:['original T10 archives','paired private snapshot','original Midnight recording','live brokers','load'] };
const hash = value => createHash('sha256').update(value).digest('hex');
const save = () => writeFile(output, JSON.stringify(report,null,2));
function done(message) {
  report.completed.push(message);
  console.log('PASS', message);
}

async function get(path) {
  const result = await fetch(api+path, {signal: AbortSignal.timeout(15000),redirect:'error'});
  assert(result.ok, 'HTTP '+result.status+' on '+path.split('?')[0]);
  return result.json();
}

async function serve(work) {
  const port = createServer();
  port.listen(4196,'127.0.0.1');
  await once(port,'listening');
  await new Promise(resolve=>port.close(resolve));
  const server = spawn(python,['-m','scripts.market_preview','start','--expect',head,'--exit-on-stdin-eof'],
    {stdio:['pipe','inherit','inherit'],windowsHide:true});
  const exit = once(server,'exit');
  try {
    const deadline = Date.now()+60000;
    while (true) {
      assert.equal(server.exitCode,null,'Preview process exited during startup');
      try {
        const response = await fetch(origin+'/preview/info',{signal:AbortSignal.timeout(2000)});
        assert.equal(response.status,200,'Readiness endpoint failed');
        const info = await response.json();
        assert.equal(info.head,head);
        assert.equal(info.data_mode,'public');
        assert.equal(info.cohort,report.cohort);
        break;
      } catch(error) {
        if (Date.now()>=deadline || !['TypeError','TimeoutError'].includes(error.name)) throw error;
        await sleep(300);
      }
    }
    return await work();
  } finally {
    // A Windows venv launcher can exit before its Python worker. Have the
    // worker release its socket and finish shutdown before launching again.
    server.stdin.end();
    const [code] = await exit;
    assert.equal(code,0,'Preview failed to shut down cleanly');
  }
}

async function audit() {
  const [receipt,catalog,caps] = await Promise.all([get('/public-sources'),get('/catalog'),get('/capabilities')]);
  assert.equal(receipt.head,head);
  assert.deepEqual(Object.keys(caps).sort(), ['BSE','FX','NSE']);
  assert(Object.values(caps).every(p=>!p.configured && !p.tickets),'External providers must be disabled');
  const issues = catalog.unavailable.filter(k=>k!=='nse-rss');
  const missing = receipt.unavailable.filter(r=>r.provider!=='DUKASCOPY');
  report.coverage = {equities:catalog.equities, observations:catalog.observations,
    events:catalog.events, sessions:receipt.sessions, missingCatalog:catalog.unavailable,
    missingHours:receipt.unavailable.map(({provider,symbol,day})=>({provider,symbol,day}))};
  console.log('Coverage',JSON.stringify(report.coverage));
  if (issues.length || missing.length) throw Error('Required public sources unavailable');
  assert.equal(Object.keys(catalog.names).length,500);
  const series = catalog.assets.filter(a=>a.first);
  const names = series.filter(a=>a.key.startsWith('NSE/')).map(a=>a.key.slice(4));
  if (catalog.unavailable.includes('nse-rss')) {
    const fallback = catalog.announcement_fallback;
    assert(fallback?.archival && fallback.entries>0 && Date.parse(fallback.latest)<=Date.now());
    assert.match(fallback.hash,/^[0-9a-f]{64}$/);
    assert.equal(fallback.hash,catalog.assets.find(row=>row.key==='announcements')?.hash);
  }
  assert.equal(catalog.equities,500);
  assert.deepEqual(names.sort(),Object.keys(catalog.names).sort());
  const macroKeys=['USDINR','WTI'];
  assert.equal(series.filter(a=>!macroKeys.includes(a.key)).length,515);
  for(const key of macroKeys){
    const found=series.filter(a=>a.key===key);
    assert.equal(found.length,1-Number(catalog.unavailable.includes(key)),'Missing macro receipt '+key);
    if(found.length){
      assert.equal(found[0].category,'Macro');
      assert.match(found[0].note,/release time unknown/);
      const feed=await get('/catalog/series?key='+key);
      assert.equal(feed.hash,found[0].hash);
      assert(feed.rows.length>1000&&feed.rows.every(([day,value],i)=>value>0&&(!i||feed.rows[i-1][0]<day)));
    }
  }
  assert(catalog.observations>=2000000);
  assert(series.filter(a=>!macroKeys.includes(a.key)).reduce((n,a)=>n+a.rows,0)>=2000000);
  assert.equal(series.reduce((n,a)=>n+a.rows,0),catalog.observations);
  for (const key of ['NSE/RELIANCE','NSE/BAGMANE','NSE/ICICILIFE','NIFTY_BANK','NIFTY_IT','NIFTY_PHARMA',
                      'Gold USD','Gold 24K','Nikkei 225','DJIA','HSI']) {
    const asset = series.find(a=>a.key===key);
    const data = await get('/catalog/series?key='+encodeURIComponent(key));
    assert.equal(data.hash,asset.hash);
    assert.equal(data.rows.length,asset.rows);
    assert(data.rows.every(([day,price],i)=>price>0 && (!i || data.rows[i-1][0]<day)), 'Invalid ordered prices');
  }
  for (const category of ['Announcement','Disclosure','Ex-date','Schedule','Effective date']) {
    const rows=(await get('/catalog/events?category='+encodeURIComponent(category))).items;
    assert(rows.length && rows.every(r=>r.category===category && r.link.startsWith('https://')),category);
  }
  done('500 stock identities, benchmark histories and five calendar categories');
  const ids=receipt.sources.map(row=>row.id);
  assert.equal(new Set(ids).size,receipt.sessions);
  assert.equal(hash(ids.join('')),receipt.data_digest);
  const fixed = receipt.sources.filter(row=>row.provider!=='DUKASCOPY_SAVED');
  const optional = receipt.sources.filter(r=>r.provider==='DUKASCOPY_SAVED');
  for (const row of optional) {
    assert.match(row.sha256,/^[a-f0-9]{64}$/);
    assert(Number.isSafeInteger(row.ticks) && row.ticks>0);
    assert(Number.isSafeInteger(row.bars) && row.bars>0);
  }
  const accounted = [...optional, ...receipt.unavailable];
  assert.deepEqual(accounted.map(r=>r.symbol).sort(),paired ? [] : ['EURUSD','GBPUSD']);
  for (const row of accounted) {
    assert.equal(row.venue,'FX');
    assert.equal(row.day,'2025-11-13');
    assert.equal(row.hour_utc,13);
  }
  report.hours = Object.fromEntries(accounted.map(row=>[row.symbol,
    row.provider==='DUKASCOPY_SAVED' ? hash(JSON.stringify([row.id,row.sha256,row.bars,row.ticks])) : null]));
  assert.equal(fixed.length,95);
  const equities = fixed.filter(row=>row.provider==='PUBLIC_NSE_COMMUNITY');
  assert.equal(equities.length,50);
  assert.equal(new Set(equities.map(row=>row.symbol)).size,10);
  for (const symbol of new Set(equities.map(row=>row.symbol))) {
    assert.deepEqual(equities.filter(row=>row.symbol===symbol).map(row=>row.day).sort(),
      [1,2,3,4,5].map(day=>'2021-02-0'+day),symbol);
  }
  assert(equities.every(row=>row.bars===375),'Every public NSE equity session must be complete');
  assert.equal(fixed.reduce((n,row)=>n+row.bars,0),43292);
  const mirrors = fixed.filter(r=>r.provider==='DUKASCOPY_MIRROR');
  assert.equal(mirrors.length,6);
  assert.equal(mirrors.reduce((n,r)=>n+r.ticks,0),32296);
  for (const row of receipt.sources) {
    const saved = await get('/history/'+row.id);
    for (const key of ['id','venue','symbol','provider','day','basis']) assert.equal(saved[key],row[key]);
    assert.equal(saved.bars.length,row.bars);
    assert(saved.bars.every(([t,o,h,l,c,v],i)=>t>=saved.start && t<saved.through &&
      (!i || saved.bars[i-1][0]<t) && l>0 && l<=Math.min(o,c) && Math.max(o,c)<=h && v>=0),
      'Invalid historical candle');
    if (row.provider==='PUBLIC_NSE_COMMUNITY') {
      const open=Date.parse(row.day+'T09:15:00+05:30');
      assert(saved.bars.every(([t],i)=>t===open+i*60000),'Missing or shifted NSE minute');
    }
    if (row.provider==='DUKASCOPY_MIRROR') {
      const asks=saved.source.ask_close_units;
      assert.equal(asks.length,saved.bars.length);
      assert(saved.bars.every((b,i)=>asks[i]>=b[4]),'Crossed quote');
    }
  }
  done('Pinned minute sessions, ordered OHLC and simultaneous bid/ask closes');
  // Bind independent runners to the same market inputs, excluding download
  // times and local paths. Include non-price assets and optional coverage.
  const assets = catalog.assets.map(a=>[a.key,a.hash,a.rows]).sort();
  const fixture = hash(JSON.stringify([receipt.data_digest,assets,report.coverage]));
  const core = {...report.coverage, sessions:fixed.length, missingHours:[]};
  report.core_digest=hash(JSON.stringify([hash(fixed.map(r=>r.id).join('')),assets,core]));
  if (paired) assert.equal(report.core_digest,fixture);
  return {fixture, records:receipt.sources};
}

async function browserJourney(records) {
  const browser = await chromium.launch({headless:true});
  const problems=[];
  try {
    const page=await browser.newPage({viewport:{width:1366,height:768},hasTouch:true,timezoneId:'Asia/Kolkata',serviceWorkers:'block'});
    await page.route('**/*',route=>{
      const url=new URL(route.request().url());
      if (url.origin===origin) return route.continue();
      problems.push('Non-local request');
      return route.abort();
    });
    page.on('pageerror',error=>problems.push('Page exception '+error.name));
    page.on('response',res=>{if(res.status()>=400) problems.push(res.status()+' '+new URL(res.url()).pathname);});
    page.on('console',msg=>{if(msg.type()==='error') problems.push('Console error '+msg.text().slice(0,130));});
    page.setDefaultTimeout(15000);
    const button = name=>page.getByRole('button',{name,exact:true});
    const click = name=>button(name).click();
    const title = name=>page.getByRole('heading',{name}).waitFor();
    const choose = (label,value)=>page.locator('label').filter({hasText:label}).locator('select').selectOption(value);
    const layout = async width=>{
      await page.setViewportSize({width,height:768});
      await page.evaluate(async()=>{await document.fonts.ready;await new Promise(r=>requestAnimationFrame(r));});
      const overflow=await page.locator('.market-desk').evaluate(el=>Math.ceil(el.getBoundingClientRect().right)-innerWidth);
      assert(overflow<=1,'Market desk overflows '+width+'px');
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Document overflow at '+width);
    };
    await page.goto(origin);
    await title(/Public archives · NSE/);
    await choose(/^Instrument/,'BANKNIFTY');
    await title(/^BANKNIFTY · .*index points/);
    const replay=page.getByRole('slider',{name:'Replay M1 bars'});
    await click('Next');
    await expect(replay).toHaveValue('1');
    await click('Back');
    await expect(replay).toHaveValue('0');
    for (const width of [320,390,768,1024,1920,1366]) {
      await layout(width);
      await page.screenshot({path:output.replace(/\.json$/, '-'+width+'.png'), fullPage:true});
    }
    await replay.focus();
    await page.keyboard.press('ArrowRight');
    await expect(replay).toHaveValue('1');
    await page.keyboard.press('ArrowLeft');
    await expect(replay).toHaveValue('0');
    await click('BSE');
    await title(/^SENSEX · .*index points/);
    await click('Forex');
    await title(/Public archives · FX/);
    const quote=records.find(r=>r.provider==='DUKASCOPY_MIRROR' && r.symbol==='GBPUSD');
    await choose(/^Instrument/,'GBPUSD');
    await choose(/^Date and source/,quote.id);
    await page.getByText(/^Spread [0-9]/).waitFor();
    await click('Last');
    await expect(replay).toHaveValue('59');
    done('Bank Nifty rewind, SENSEX replay and GBPUSD quote replay');
    await click('India');
    await click('NSE');
    // Non-macro series use PriceView. Check the two latest observations
    // against the source, including keyboard movement in both directions.
    const inspectHistory = async key => {
      const {rows} = await get('/catalog/series?'+new URLSearchParams({key}));
      assert(rows.length>=2, 'Insufficient public history for '+key);
      const value = ([date,close]) =>
        new Date(date).toISOString().slice(0,16).replace('T',' ')+' · '+close.toFixed(2);
      const plot = page.locator('.market-desk .pv-plot');
      const chart = plot.getByRole('img');
      const readout = plot.locator('.pv-value');
      await expect(chart).toBeVisible();
      await expect(readout).toHaveText(value(rows.at(-1)));
      await chart.press('ArrowLeft');
      await expect(readout).toHaveText(value(rows.at(-2)));
      await chart.press('ArrowRight');
      await expect(readout).toHaveText(value(rows.at(-1)));
    };
    await click('Market history');
    await page.getByPlaceholder('Symbol or company').fill('ICICILIFE');
    await title(/^ICICILIFE/);
    await inspectHistory('NSE/ICICILIFE');
    await layout(320);
    await click('Gold');
    await title(/^Gold 24K/);
    await inspectHistory('Gold 24K');
    await click('International indices');
    await title(/^DJIA/);
    await inspectHistory('DJIA');
    await click('Calendar');
    await page.locator('tbody tr').first().waitFor();
    await choose(/^Record type/,'Schedule');
    await page.getByRole('cell',{name:'Schedule',exact:true}).first().waitFor();
    await layout(320);
    await layout(1366);
    done('Stock, gold and international charts, calendar and 320/1366px outer widths');
    await click('Portfolio');
    await page.getByText(/^0 selected · 50 saved sessions/).waitFor();
    await click('Select newest per stock and day');
    await page.getByLabel('Holdout begins').fill('2021-02-04');
    const pending=page.waitForResponse(r=>r.url()===api+'/portfolio' && r.request().method()==='POST');
    await click('Run backtest');
    const response=await pending;
    assert.equal(response.status(),200,'Public portfolio rejected');
    const result=await response.json();
    const selected=records.filter(r=>r.provider==='PUBLIC_NSE_COMMUNITY');
    assert.deepEqual([...result.request.ids].sort(),selected.map(r=>r.id).sort());
    const stocks=new Set(selected.map(r=>r.symbol));
    assert.equal(stocks.size,10);
    assert.equal(result.request.ids.length,50);
    for (const day of result.days) assert.deepEqual([...day.symbols].sort(),[...stocks].sort());
    assert.deepEqual(result.days.map(d=>d.period),['development','development','development','holdout','holdout']);
    for(const period of Object.values(result.periods)) {
      assert.equal(period.summary.open,0);
      assert.equal(period.cash-period.initial,period.summary.net);
    }
    await page.getByText('Daily balances · 5',{exact:true}).waitFor();
    await page.getByText('Cash strategy versions and walk-forward tests',{exact:true}).click();
    await page.getByLabel('Name',{exact:true}).fill('Public session study');
    const save=page.waitForResponse(r=>r.url()===api+'/cash-rules' && r.request().method()==='POST');
    await click('Save cash version');
    const version=await save;
    assert.equal(version.status(),200);
    const saved=await version.json();
    assert.equal(saved.venue,'NSE');
    assert.equal(saved.revision,1);
    await page.getByLabel('Training days').fill('3');
    await page.getByLabel('Test days').fill('1');
    const run=page.waitForResponse(r=>r.url()===api+'/walk-forward' && r.request().method()==='POST');
    await click('Run rolling validation');
    const walk=await run;
    assert.equal(walk.status(),200);
    const validated=await walk.json();
    assert.equal(validated.folds.length,2);
    assert.equal(validated.request.rule_id,saved.id,'Walk-forward lost the selected strategy revision');
    assert.equal(validated.attempted_variants,18);
    assert.equal(validated.sign_test.trials,18);
    for(const fold of validated.folds) assert(fold.train.at(-1)<fold.test[0]);
    await page.getByText('Export rule grid and evidence',{exact:true}).waitFor();
    await click('Public archives');
    await choose(/^Instrument/,'RELIANCE');
    await title(/^RELIANCE ·/);
    await page.getByText('Replay saved cash rules here',{exact:true}).click();
    await page.getByLabel('Saved rule',{exact:true}).selectOption(saved.id);
    await click('First');
    await click('Evaluate at closed minute');
    await page.getByText(/^INSUFFICIENT_DATA ·/).waitFor();
    await page.getByText(/^INSUFFICIENT_DATA · WARMUP/).waitFor();
    await click('Linked timeframes');
    await expect(page.getByRole('img',{name:'RELIANCE candle chart'})).toHaveCount(2);
    await click('Last');
    await expect(page.getByText(/^INSUFFICIENT_DATA ·/)).toHaveCount(0);
    const primary=page.locator('.mx-chart').first();
    await primary.getByRole('button',{name:'1m',exact:true}).click();
    const readout=primary.locator('.md-readout');
    const proof=page.waitForResponse(r=>r.url()===api+'/review'&&r.request().method()==='POST');
    await page.getByText('Decision review · news and AI',{exact:true}).click();
    await page.getByLabel('Plan, reasoning and invalidation').fill('Review spread, volume and risk before entry.');
    await click('Check evidence');
    const reviewed=await (await proof).json();
    assert.equal(reviewed.index,374);
    assert.equal(reviewed.symbol,'RELIANCE');
    for(const [key,label] of Object.entries({EMA:'EMA 20',ATR:'ATR 14',RSI:'RSI 14',MACD:'MACD 12/26',VWAP:'VWAP'})){
      const expected=reviewed.computed[key];
      assert(Number.isFinite(expected));
      const text=await readout.locator('span').filter({hasText:label+' · '}).innerText();
      assert(Math.abs(Number(text.split(' · ')[1])-expected)<(key==='RSI'?.050001:.005001),label);
    }
    // Inspecting the prior candle moves the cursor, never the replay cutoff.
    const chart = primary.getByRole('img',{name:'RELIANCE candle chart'});
    const through = readout.locator('strong').first();
    const inspected = readout.locator('span').first();
    await chart.press('Escape');
    await expect(inspected).toHaveText('15:29:00');
    const cutoff = await through.innerText();
    assert.match(cutoff,/through .*15:29:00$/);
    await chart.press('ArrowLeft');
    await expect(inspected).toHaveText('15:28:00');
    await expect(through).toHaveText(cutoff);
    await expect(replay).toHaveValue('374');
    await chart.press('Escape');
    await expect(inspected).toHaveText('15:29:00');
    await expect(through).toHaveText(cutoff);
    await expect(replay).toHaveValue('374');
    for(const [width,height] of [[390,844],[844,390]]){
      await page.setViewportSize({width,height});
      await button('Back').tap();
      await expect(replay).toHaveValue('373');
      await button('Next').tap();
      await expect(replay).toHaveValue('374');
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      await page.screenshot({path:output.replace(/\.json$/, '-touch-'+width+'.png'),fullPage:true});
    }
    await layout(390);
    await layout(1366);
    done('Verified RELIANCE indicators, keyboard inspection and portrait/landscape touch replay');
    done('Saved rule on closed public bars and linked replay cutoff');
    await click('Data and practice');
    await click('Rank prior sessions');
    await title(/Previous session/);
    await click('Daily and weekly coaching');
    await page.getByText('Practice studies can overlap.',{exact:false}).waitFor();
    await layout(320);
    await layout(1366);
    done('Cash strategy version, two walk-forward windows, premarket ranking and weekly review');
    assert.deepEqual(problems,[]);
    done(`Portfolio of ${stocks.size} stocks across ${result.request.ids.length} sessions, holdout split and independent cash reconciliation`);
    return result.id;
  } finally {
    await browser.close();
  }
}

try {
  await save();
  const before=await serve(async()=>{
    const snapshot=await audit();
    const id=await browserJourney(snapshot.records);
    return {snapshot,id,reportHash:hash(JSON.stringify(await get('/reports/'+id)))};
  });
  await serve(async()=>{
    const after=await audit();
    assert.equal(after.fixture,before.snapshot.fixture);
    assert.equal(hash(JSON.stringify(await get('/reports/'+before.id))),before.reportHash);
  });
  report.reopened=true;
  report.fixture_digest=before.snapshot.fixture;
  report.reportHash=before.reportHash;
  done('Fresh process reopened the same market history and saved paper report');
  report.status='PASS';
} catch (error) {
  report.status='FAIL';
  console.error(error);
  process.exitCode=1;
} finally {
  await save();
}
