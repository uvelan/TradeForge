import {expect,test,type Page} from '@playwright/test';
import type {Candle,ReplaySession} from '../src/types';

const utc=(stamp:string)=>Date.parse(stamp)/1000;
const start=utc('2026-07-06T06:50:00Z');
const nav=(page:Page)=>page.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
const button=(page:Page,name:string)=>page.getByRole('button',{name,exact:true});
const matrix=(page:Page)=>page.getByRole('tab',{name:'Evidence & SMT Matrix',exact:true}).click();

function candles(symbol:string,step:number,revision=0):Candle[]{
  const price=symbol.startsWith('EUR')?1.1:symbol.startsWith('GBP')?1.3:150;
  const n=symbol.startsWith('EUR')?9:8;
  return Array.from({length:n},(_,i)=>{
    const open=price+(i*i+revision)*.0001;
    return {time:start+i*step,open,high:open+.001,low:open-.001,close:Number((open+.0002).toFixed(5))};
  });
}

for(const action of ['Record Decision','Commit to Trade Plan'])test(`${action} opens only the current matched observation`,async({page})=>{
  let revision=0,failedSymbol:string|undefined;
  const h1=Promise.withResolvers<void>(),h1Requested=Promise.withResolvers<void>();
  await page.route('**/api/market/mt5/symbols',route=>route.fulfill({json:['EURUSD.r','GBPUSD.r','USDJPY.r'].map(name=>({name,digits:5}))}));
  await page.route('**/research/api/market/candles?*',async route=>{
    const {searchParams:q}=new URL(route.request().url());
    const frame=q.get('timeframe'),symbol=q.get('symbol')??'';
    const currentRevision=revision,failure=failedSymbol;
    if(frame==='H1'){
      h1Requested.resolve();
      await h1.promise;
    }
    if(failure&&symbol.startsWith(failure)){
      return route.fulfill({status:503,json:{detail:'Controlled empty peer'}});
    }
    return route.fulfill({json:{source:'MT5',synthetic:false,price_basis:'BID',feed_id:'matrix-fixture',
      candles:candles(symbol,frame==='M15'?900:frame==='H1'?3600:300,currentRevision)}});
  });
  await page.goto('/');
  await nav(page);
  await matrix(page);
  const record=button(page,'Record Decision'),commit=button(page,'Commit to Trade Plan');
  const factor=page.getByRole('button',{name:/HTF Bias Aligned/});
  const refresh=button(page,'Refresh SMT matrix');
  await expect(commit).toBeEnabled();
  await factor.click();await expect(factor).toHaveAttribute('aria-pressed','true');
  await refresh.click();await expect(factor).toHaveAttribute('aria-pressed','true');

  failedSymbol='GBP';await refresh.click();
  await expect(page.getByText('Matching MT5 candles are unavailable for EURUSD and GBPUSD. Refresh to retry.')).toBeVisible();
  await expect(record).toBeEnabled();await expect(commit).toBeDisabled();
  await expect(factor).toHaveAttribute('aria-pressed','false');
  failedSymbol='EUR';await refresh.click();
  await expect(page.getByText('Matching MT5 candles are unavailable for EURUSD and GBPUSD. Refresh to retry.')).toBeVisible();
  await expect(record).toBeDisabled();await expect(commit).toBeDisabled();
  failedSymbol=undefined;await refresh.click();await expect(factor).toHaveAttribute('aria-pressed','true');

  revision=1;await refresh.click();await expect(commit).toBeEnabled();
  await expect(factor).toHaveAttribute('aria-pressed','false');
  await factor.click();
  await button(page,'H1').click();await h1Requested.promise;
  await expect(record).toBeDisabled();await expect(commit).toBeDisabled();await expect(factor).toBeDisabled();
  const quick=page.locator('.obsidian-panel').filter({hasText:'Quick Trade Plan Formulation'}).last();
  await expect(quick.locator('.obsidian-mini-chart-card').filter({hasText:'Reference Close'})).toContainText('—');
  await button(page,'M15').click();await expect(commit).toBeEnabled();
  await expect(factor).toHaveAttribute('aria-pressed','false');
  await factor.click();
  const late=page.waitForResponse(response=>response.url().includes('/market/candles?')&&
    new URL(response.url()).searchParams.get('timeframe')==='H1');
  h1.resolve();await late;
  await expect(quick).toContainText('EURUSD.r (M15)');
  await expect(factor).toHaveAttribute('aria-pressed','true');

  const primaryOnly=action==='Record Decision';
  if(primaryOnly)failedSymbol='GBP';
  await button(page,'H1').click();
  if(primaryOnly){
    await expect(page.getByText('Matching MT5 candles are unavailable for EURUSD and GBPUSD. Refresh to retry.')).toBeVisible();
    await expect(commit).toBeDisabled();await expect(record).toBeEnabled();
  }else{
    await expect(commit).toBeEnabled();
    await expect(factor).toHaveAttribute('aria-pressed','false');
    await factor.click();
  }
  await button(page,action).click();
  const planner=page.getByRole('dialog',{name:'Trade plan builder'});
  const frame=planner.getByText('Timeframe',{exact:true}).locator('..').locator('select');
  await expect(frame).toHaveValue('H1');
  await expect(planner.getByText('Instrument',{exact:true}).locator('..').locator('select')).toHaveValue('EURUSD');
  await expect(planner.getByLabel('Strategy / model',{exact:true})).toHaveValue(
    action==='Record Decision'?'SMT Divergence':'SMT Confluence');
  const primary=candles('EURUSD.r',3600,revision);
  const last=candles('GBPUSD.r',3600,revision).at(-1)!;
  const chosen=primaryOnly?primary.at(-1)!:primary.find(bar=>bar.time===last.time)!;
  const entry=chosen.close.toFixed(5);
  await expect(planner.getByLabel('Entry',{exact:true})).toHaveValue(entry);
  const context=planner.getByPlaceholder('Enter context with observed levels, times, or rules',{exact:true});
  const evidence=planner.getByPlaceholder('Enter evidence with observed levels, times, or rules',{exact:true});
  const chosenOpen=new Date(chosen.time*1000).toISOString();
  const chosenClose=new Date((chosen.time+3600)*1000).toISOString();
  if(primaryOnly){
    await expect(context).toHaveValue(/MT5 · EURUSD.r · H1 · BID .* 9 closed bars/);
    await expect(evidence).toHaveValue(
      `Primary close at ${chosenClose}: EURUSD.r ${entry}. Closing bar opened at ${chosenOpen}. Knowledge cutoff ${chosenClose}. EURUSD.r close availability unknown.`);
  }else{
    await expect(context).toHaveValue(/MT5 · EURUSD.r \/ GBPUSD.r · H1 · BID .* 8 matched closed bars/);
    await expect(evidence).toHaveValue(
      new RegExp(`EURUSD.r ${entry}, GBPUSD.r ${last.close.toFixed(5)}.*Return correlation 1.00.*Checklist reviewed 1/5: HTF Bias Aligned`));
  }
  await expect.poll(()=>page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.planner.draft.v1')??'{}')))
    .toMatchObject({timeframe:'H1',entry,knowledge_cutoff_utc:chosenClose});
});

test('matrix market-zone clock follows configured wall time while chart stays at replay cutoff',async({page},info)=>{
  const observation='2026-07-06T07:30:00Z';
  await page.clock.install({time:new Date(observation)});
  await page.route('**/research/api/market/candles?*',route=>route.fulfill({json:{
    source:'MT5',synthetic:false,price_basis:'BID',candles:candles('EURUSD',300),
  }}));
  await page.goto('/');
  await nav(page);await matrix(page);
  const zone=page.locator('.obsidian-kpi-card').filter({hasText:'Active Kill Zone'});
  await expect(zone).toContainText('08:30 London');
  await expect(zone).toContainText('Wall clock 07:30 UTC · 13:00 IST');

  const replayStart=utc('2026-07-06T06:50:00Z'),end=utc('2026-07-06T09:00:00Z');
  const replayCutoffs=['06:55','07:00','07:30','09:00'].map(time=>utc(`2026-07-06T${time}:00Z`));
  const range:ReplaySession={
    id:'session-clock-fixture',request:{start:replayStart,end,window_bars:5000},views:{},checkpoint:null,
    market:{source:'DUKASCOPY_SAVED',synthetic:false,price_basis:'BID',feed_id:'clock-fixture',
      candles:candles('EURUSD',300).slice(0,4).map((bar,i)=>({...bar,time:replayCutoffs[i]-300})),replay_cutoffs:replayCutoffs},
  };
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:range}));
  await page.getByRole('tab',{name:'Terminal (Chart & Orders)',exact:true}).click();
  await page.getByLabel('Market data source',{exact:true}).selectOption('DUKASCOPY_SAVED');
  await page.getByLabel('From UTC',{exact:true}).fill('2026-07-06');
  await page.getByLabel('From time (UTC)',{exact:true}).fill('06:50');
  await page.getByLabel('Until UTC (exclusive)',{exact:true}).fill('2026-07-06');
  await page.getByLabel('Until time (UTC)',{exact:true}).fill('09:00');
  await button(page,'Load saved range').click();
  await button(page,'Freeze range for replay').click();
  const london=page.locator('.session-strip > span').filter({hasText:'London'});
  const kill=london.locator('[data-kill-state]');
  const rec=page.getByRole('region',{name:'Historical replay'});
  await expect(kill).toHaveText('Kill zone · 08:00–10:00 Europe/London · Ended');
  await rec.getByRole('button',{name:'Restart',exact:true}).click();
  await expect(kill).toHaveText('Kill zone · 08:00–10:00 Europe/London · Upcoming');
  await rec.getByRole('button',{name:'Next candle',exact:true}).click();
  await expect(rec.locator('output')).toContainText('2026-07-06T07:00');
  await expect(kill).toHaveText('Kill zone · 08:00–10:00 Europe/London · Active');
  await rec.getByRole('button',{name:'Next candle',exact:true}).click();
  await expect(london).toContainText('12:30–21:30 IST');
  await page.clock.setSystemTime(new Date('2026-07-10T20:00:00Z'));
  await expect(kill).toHaveAttribute('data-kill-state','Active');
  await expect(rec.locator('output')).toContainText('2026-07-06T07:30');
  await kill.scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath('chart-kill-zone-frozen.png')});

  await page.locator('dialog[aria-label="Session settings"] summary').first().click();
  const londonRow=page.locator('dialog[aria-label="Session settings"] section').filter({has:page.getByRole('heading',{name:'London',exact:true})});
  await londonRow.getByLabel('Kill zone (local)',{exact:true}).fill('09:00-11:00');
  await expect(kill).toHaveText('Kill zone · 09:00–11:00 Europe/London · Upcoming');
  await page.clock.setSystemTime(new Date(observation));
  await matrix(page);
  await expect(zone).toContainText('Inter-Session');
});
