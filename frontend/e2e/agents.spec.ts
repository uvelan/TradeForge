import {expect,test} from '@playwright/test';

test('multi-timeframe replay defaults to confirmations and explains filtered signals',async({page})=>{
  const day='2025-01-10',start=Date.UTC(2025,0,10,5);
  const signals=[10,30].map(i=>({at:start+i*60000,side:'BUY',opening:10000,closing:10001,bps:1}));
  const confirmed={...signals[1],confirmation:{m5_end:signals[1].at,m5_open:9998,m5_close:10001,
    m15_end:signals[1].at,m15_close:10001,prior_edge:9999}};
  const paced={cooldown:15,overlapping:0,cooling:0,signals};
  const session={id:'cash',venue:'NSE',symbol:'INFY',basis:'TRADE',provider:'YAHOO',rule:'CASH_TREND_V1',
    first:start,last:start+40*60000,checks:34,count:40,missing:0,scale:100,signals,paced,
    mtf:{...paced,signals:[confirmed],rejected:{history:1,direction:0,breakout:0}}};
  await page.route('**/agents/replay?*',r=>r.fulfill({json:{sessions:[session],day,horizon:5}}));
  await page.route('**/markets/history/*',r=>r.fulfill({json:{
    bars:Array.from({length:40},(_,i)=>[start+i*60000,10000,10002,9999,10001,1])}}));
  await page.goto('/?agentReplay='+day);
  const monitor=page.locator('.ag'),rules=monitor.getByLabel('Replay rule');
  await expect(rules).toHaveValue('mtf');
  await expect(monitor.getByRole('log')).toContainText('M5 at 11:00');
  await expect(monitor.getByRole('log')).toContainText('M15 at 11:00 closed 100.01 above prior high 99.99');
  await monitor.getByText('Full session P&L',{exact:true}).click();
  const review=monitor.getByRole('region',{name:'Rule comparison'});
  await expect(review).toContainText('1 insufficient history');
  await expect(review.locator('tbody tr')).toHaveCount(3);
  await expect(review.locator('tr[aria-current=true]')).toContainText('₹0.01');
  await rules.selectOption('original');
  await expect(review.locator('tr[aria-current=true]')).toContainText('₹0.02');
  await page.reload();
  await expect(rules).toHaveValue('original');
});

test('cooldown suppresses repeated signals and compares identical market data and costs',async({page})=>{
  const day='2025-01-10',start=Date.UTC(2025,0,10,5);
  const signals=[7,12].map(i=>({at:start+i*60000,side:'BUY',opening:10000,closing:10001,bps:1}));
  const session={id:'cash',venue:'NSE',symbol:'INFY',basis:'TRADE',provider:'YAHOO',rule:'CASH_TREND_V1',
    first:start,last:start+20*60000,checks:14,count:20,missing:0,scale:100,signals,
    paced:{cooldown:15,overlapping:0,cooling:1,signals:signals.slice(0,1)}};
  await page.route('**/agents/replay?*',r=>r.fulfill({json:{sessions:[session],day,horizon:5}}));
  await page.route('**/markets/history/*',r=>r.fulfill({json:{
    bars:Array.from({length:20},(_,i)=>[start+i*60000,10000,10002,9999,10001,1])}}));
  await page.goto('/?agentReplay='+day+'&agentPace=on');
  const monitor=page.locator('.ag');
  await expect(monitor.getByLabel('Replay rule')).toHaveValue('paced');
  await monitor.getByLabel('Playback speed').selectOption('20');
  await monitor.getByText('Play to exit',{exact:true}).click();
  await expect(monitor.getByRole('log')).toContainText('15m cooldown');
  await monitor.getByText('Full session P&L',{exact:true}).click();
  const review=monitor.getByRole('region',{name:'Rule comparison'});
  await expect(review).toContainText('1 during cooldown');
  await expect(review.locator('tbody tr').first().locator('td').last()).toHaveText('₹0.02');
  await expect(review.locator('tbody tr').last().locator('td').last()).toHaveText('₹0.01');
  await monitor.getByLabel('Replay rule').selectOption('original');
  await expect(page).not.toHaveURL(/agentPace/);
  await expect(monitor.getByRole('button',{name:'Next signal'})).toBeEnabled();
});

test('historical replay opens both markets and stays separate from live activity',async({page})=>{
  const day='2025-01-10',start=Date.UTC(2025,0,10,5);
  const session={first:start,last:start+12*60000,checks:6,count:12,missing:0,scale:100,
    signals:[{at:start+7*60000,side:'BUY',opening:10000,closing:10001,bps:1}]};
  const sessions=[
    {...session,id:'india',venue:'NSE',symbol:'INFY',basis:'TRADE',provider:'YAHOO',rule:'CASH_TREND_V1'},
    {...session,id:'fx',venue:'FX',symbol:'EURUSD',scale:100000,basis:'BID',provider:'MT5',rule:'FX_GAP_V1'}];
  await page.route('**/agents/replay?*',r=>r.fulfill({json:{sessions,day,horizon:5}}));
  await page.route('**/markets/history/*',r=>r.fulfill({json:{
    bars:Array.from({length:12},(_,i)=>[start+i*60000,10000,10002,9999,10001,1])}}));
  await page.goto('/?agentReplay='+day);
  const monitor=page.locator('.ag');
  await expect(monitor.getByLabel('Replay instrument').locator('option')).toHaveCount(2);
  await expect(monitor.getByRole('img',{name:/INFY.*IST/})).toBeVisible();
  const step=monitor.getByRole('button',{name:'Step',exact:true});
  const account=monitor.locator('.ag-account');
  const mode=monitor.getByLabel('Chart type');
  for(const chart of ['Renko','Point & Figure']){
    await mode.selectOption(chart);
    await expect(monitor.locator('.pv-view').getByRole('status')).toContainText('Showing source candles for '+chart);
    await expect(monitor.getByRole('img',{name:/Candlestick/})).toBeVisible();
  }
  await mode.selectOption('Candlestick');
  await expect(monitor.getByLabel('Earlier prices')).toBeDisabled();
  await monitor.getByLabel('Zoom in').click();
  await expect(monitor.getByLabel('Earlier prices')).toBeEnabled();
  await monitor.getByLabel('Zoom out').click();
  await expect(monitor.getByRole('log')).toContainText('Prior SMA');
  await expect(account.locator('dd').nth(1)).toHaveText('₹0.00');
  await step.click();
  await step.click();
  await expect(account.locator('dd').nth(1)).toHaveText('₹100.00');
  await expect(monitor.locator('.pv-value')).toContainText('100.00 · Partial');
  await step.click();
  await expect(account.locator('dd').nth(2)).toHaveText('₹0.01');
  await expect(account.locator('dd').nth(3)).toHaveText('₹0.00');
  await monitor.getByLabel('Playback speed').selectOption('20');
  await monitor.getByText('Play to exit',{exact:true}).click();
  await expect(account.locator('dd').nth(3)).toHaveText('₹0.01');
  await expect(monitor.getByRole('log')).toContainText('5m time exit');
  await monitor.locator('.ag-trades summary').click();
  await monitor.getByRole('button',{name:'#1'}).click();
  await expect(account.locator('dd').nth(3)).toHaveText('₹0.00');
  await monitor.locator('.ag-settings summary').click();
  await monitor.getByLabel('Shares',{exact:true}).fill('10');
  await monitor.getByLabel('Round-trip cost (INR)').fill('2');
  await monitor.getByText('Apply & restart').click();
  await monitor.getByText('End',{exact:true}).click();
  await expect(account.locator('dd').nth(3)).toHaveText('-₹1.90');
  await expect(step).toBeDisabled();
  await expect(monitor.getByRole('status')).toContainText('Choose Replay');
  await monitor.getByText('Apply & restart').click();
  await expect(step).toBeEnabled();
  await expect(account.locator('dd').nth(3)).toHaveText('₹0.00');
  await monitor.getByLabel('Starting capital (INR)').fill('20');
  await monitor.getByText('Apply & restart').click();
  await expect(monitor.getByRole('status')).toContainText('No trades qualify');
  await expect(monitor.getByText('Play to exit',{exact:true})).toBeDisabled();
  await monitor.getByLabel('Agent market').selectOption('FX');
  await expect(monitor.getByRole('img',{name:/EURUSD.*UTC/})).toBeVisible();
  await expect(monitor.getByLabel('Replay instrument').locator('option')).toHaveCount(1);
  await monitor.getByRole('button',{name:'Live activity'}).click();
  await expect(page).not.toHaveURL(/agentReplay/);
  await expect(monitor.locator('.ag-replay')).toHaveCount(0);
});

test('loading history cannot retain an invalidated SMT alert',async({page})=>{
  let active=true;
  const at=Date.now();
  const signal={id:'a'.repeat(64),agent:'smt',symbol:'EURUSD',venue:'FX',at,action:'SMT_CONFIRMED'};
  const snapshot={health:{smt:'MONITORING'},order_authority:false,now:at};
  await page.route('**/markets/agents',r=>r.fulfill({json:{...snapshot,events:active?[signal]:[],next:{rank:'b'.repeat(64)}}}));
  await page.route('**/markets/agents?stream=rank*',r=>r.fulfill({json:{...snapshot,events:[],next:{}}}));
  await page.goto('/');
  await page.locator('.sidebar').getByText('Agents',{exact:true}).click();
  const monitor=page.locator('.ag');
  await expect(monitor.locator('.ag-event')).toContainText('smt confirmed');
  await monitor.getByText('Load earlier events').click();
  await expect(monitor.getByText('Load earlier events')).toHaveCount(0);
  active=false;
  await monitor.getByLabel('Refresh agents').click();
  await expect(monitor.locator('.ag-event')).toHaveCount(0);
});

test('history streams stay exhausted when their last pages arrive at different times',async({page})=>{
  const state={health:{},order_authority:false,now:Date.now(),events:[]};
  const initial={rank:'a'.repeat(64),shadow:'b'.repeat(64)};
  const calls:string[]=[];
  await page.route('**/markets/agents',r=>r.fulfill({json:{...state,next:initial}}));
  await page.route('**/markets/agents?stream=*',r=>{
    const query=new URL(r.request().url()).searchParams;
    calls.push(query.get('stream')!);
    const next=query.get('before')===initial.shadow?{shadow:'c'.repeat(64)}:{};
    return r.fulfill({json:{...state,next}});
  });
  await page.goto('/');
  await page.locator('.sidebar').getByText('Agents',{exact:true}).click();
  const load=page.locator('.ag').getByText('Load earlier events');
  await load.click();
  await load.click();
  await expect(page.locator('.ag footer button')).toHaveCount(0);
  expect(calls.sort()).toEqual(['rank','shadow','shadow']);
});

test('an expired variant falls back to the visible baseline when the live window rolls',async({page})=>{
  let fx=true;
  const base={at:Date.now(),agent:'shadow',action:'SHADOW_WIN'};
  const original={...base,id:'fx',symbol:'EURUSD',venue:'FX',net:8000,comparisons:[{version:'MOVE',net:5000,action:'SHADOW_WIN'}]};
  const cash={...base,id:'cash',symbol:'TCS',venue:'NSE',net:7000};
  await page.route('**/markets/agents',r=>r.fulfill({json:{health:{},order_authority:false,now:Date.now(),events:[fx?original:cash],next:{}}}));
  await page.goto('/');
  await page.locator('.sidebar').getByText('Agents',{exact:true}).click();
  const monitor=page.locator('.ag');
  await monitor.getByLabel('Agent market').selectOption('ALL');
  await monitor.getByText('Performance',{exact:true}).click();
  const selection=monitor.getByLabel('Strategy performance');
  await selection.selectOption('MOVE');
  await expect(monitor.locator('dd').filter({hasText:'0.5000R'}).first()).toBeVisible();
  fx=false;
  await monitor.getByLabel('Refresh agents').click();
  await expect(selection).toHaveValue('');
  await expect(monitor.locator('dd').filter({hasText:'0.7000R'}).first()).toBeVisible();
});

test('agents use the local worker endpoint and remember each workspace independently',async({page})=>{
  await page.goto('/');
  const nav=()=>page.locator('.sidebar').getByRole('button',{name:'Agents',exact:true});
  const monitor=page.locator('.ag');
  const scope=monitor.getByLabel('Agent market');
  await nav().click();
  await expect(monitor.locator('.ag-worker')).toHaveCount(7);
  await expect(scope).toHaveValue('FX');
  await monitor.getByText('View saved sessions').click();
  await expect(monitor.getByLabel('Replay date')).toBeVisible();
  await monitor.getByRole('button',{name:'Overview',exact:true}).click();
  await monitor.getByRole('button',{name:'Pause',exact:true}).click();
  await expect(monitor.getByText(/Paused ·/)).toBeVisible();
  await expect(monitor.getByText(/Resume to refresh worker status/)).toBeVisible();
  await scope.selectOption('ALL');
  await page.getByRole('button',{name:'India',exact:true}).click();
  await nav().click();
  await expect(scope).toHaveValue('NSE');
  await expect(monitor.locator('.ag-worker')).toHaveCount(6);
  await scope.selectOption('BSE');
  await page.reload();
  await expect(scope).toHaveValue('BSE');
  await page.getByRole('button',{name:'Forex',exact:true}).click();
  await expect(scope).toHaveValue('ALL');
  for(const width of [1920,1440,1280,1024,768,390]){
    await page.setViewportSize({width,height:880});
    expect(await monitor.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test('rankings open frozen decision candles and never combine venues',async({page})=>{
  const at=Date.UTC(2025,10,13,14);
  let fail=false;
  await page.route('**/markets/agents',route=>fail?route.fulfill({status:503,json:{detail:'Worker unavailable'}}):
    route.fulfill({json:{now:at,health:{rank:'RECORDED'},next:{},order_authority:false,events:[
      {id:'fx',trial:'trial',at,agent:'rank',venue:'FX',symbol:'EURUSD',action:'SELECTED',side:'BUY',version:'FX_GAP_V1',score:1500},
      {id:'in',at,agent:'rank',venue:'NSE',symbol:'TCS',action:'ABSTAIN'},
      {id:'outcome',at,agent:'shadow',venue:'FX',symbol:'EURUSD',action:'SHADOW_WIN',net:12000}
    ]}}));
  await page.route('**/markets/agents/chart/trial',r=>r.fulfill({json:{at,venue:'FX',symbol:'EURUSD',scale:100000,
    bars:[{time:at-60000,open:1,high:1.1,low:0.9,close:1.02}]}}));
  await page.goto('/');
  await page.locator('.sidebar').getByText('Agents',{exact:true}).click();
  const monitor=page.locator('.ag');
  await monitor.getByText('Decisions',{exact:true}).click();
  await expect(monitor.getByText('TCS',{exact:true})).toHaveCount(0);
  await monitor.getByText('EURUSD',{exact:true}).click();
  await monitor.getByText('Decision chart').click();
  await expect(monitor.locator('.pv-plot svg').first()).toBeVisible();
  await monitor.getByText('Performance',{exact:true}).click();
  await expect(monitor.getByText('100.0%',{exact:true})).toBeVisible();
  fail=true;
  await monitor.getByLabel('Refresh agents').click();
  await expect(monitor.getByRole('alert')).toContainText('Showing the last successful snapshot');
});
