import {expect,test} from '@playwright/test';
import {installProbe} from './workspace-probe';

test('period studies evaluate closed MT5 quotes in UTC and plot on broker time',async({page})=>{
  const first=Date.UTC(2026,9,1,12)/1000, offset=10800;
  const candles=Array.from({length:22},(_,i)=>({
    time:first+i*60+offset,session_utc_open:first+i*60,open:100+i,high:101+i,low:99+i,close:100+i,
  }));
  const cutoff=candles[21].session_utc_open;
  await installProbe(page);
  await page.clock.setFixedTime(new Date(cutoff*1000));
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','MT5');
    localStorage.setItem('tradeforge.workspace.timeframe','M1');
    localStorage.setItem('tradeforge.workspace.indicators-v1',JSON.stringify([{id:'ema',period:20},{id:'rsi',period:14}]));
    Object.assign(window,{EventSource:class extends EventTarget {close(){}}});
  });
  await page.route('**/market/mt5/symbols',r=>r.fulfill({json:[{name:'EURUSD',digits:5,description:'Euro'}]}));
  await page.route('**/market/candles?**',r=>r.fulfill({json:{source:'MT5',feed_id:'mt5:MetaQuotes-Demo',
    session_clock_zone:'Europe/Helsinki',price_basis:'BID',latest_unconfirmed:true,synthetic:false,candles}}));
  const response=page.waitForResponse(r=>r.url().endsWith('/indicators/evaluate')&&r.request().postDataJSON().indicators[0]?.id==='ema');
  await page.goto('/');
  const evaluation=await response;
  expect(evaluation.request().postDataJSON().cutoff).toBe(cutoff);
  expect((await evaluation.json()).results[0].series.EMA.at(-1)).toMatchObject({time:cutoff-60,value:110.5});
  await expect.poll(()=>page.evaluate(()=>window.workspaceProbe.series('.primary-chart .chart-input').flat()
    .filter(s=>['EMA','RSI'].includes(s.title)).map(s=>[s.title,s.data.at(-1)]))).toEqual([
      ['EMA',{time:cutoff+offset-60,value:110.5}],['RSI',{time:cutoff+offset-60,value:100}]
    ]);
});

test('MT5 Order Blocks confirms the latest break in UTC and labels its broker candle',async({page})=>{
  const first=Date.UTC(2026,11,4,10)/1000, offset=7200, step=60;
  const candles=[10,12,10,13,11,14,12,15,13,10,11].map((price,i)=>({
    time:first+i*step+offset,session_utc_open:first+i*step,open:price,high:price,low:price,close:price,
  }));
  const forming=candles.at(-1)!,confirming=candles.at(-2)!;
  await installProbe(page);
  await page.clock.setFixedTime(new Date(forming.session_utc_open*1000));
  await page.addInitScript(time=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.timeframe','M1');
    localStorage.setItem('tradeforge.workspace.indicators-v1',JSON.stringify([{id:'order_blocks',
      structure:{algorithm_version:2,left:1,right:1,price_source:'close'}}]));
    Object.assign(window,{EventSource:class extends EventTarget {close(){}}});
    const paint=CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText=function(label,x,y,maxWidth){
      if(label==='CHoCH'&&this.canvas.closest('.primary-chart')){
        const center=this.canvas.getBoundingClientRect().left+x+this.measureText(label).width/2;
        this.canvas.dataset.chochAligned=String(Math.abs(center-window.workspaceProbe.point(time).x)<1);
      }
      if(maxWidth===undefined)paint.call(this,label,x,y);else paint.call(this,label,x,y,maxWidth);
    };
  },confirming.time);
  await page.route('**/market/candles?**',r=>r.fulfill({json:{source:'MT5',feed_id:'mt5:MetaQuotes-Demo',
    session_clock_zone:'Europe/Helsinki',price_basis:'BID',latest_unconfirmed:true,synthetic:false,candles}}));
  const evaluated=page.waitForResponse(r=>r.url().endsWith('/indicators/evaluate')&&
    r.request().postDataJSON().indicators[0]?.id==='order_blocks');
  await page.goto('/');
  const response=await evaluated;
  expect(response.request().postDataJSON().cutoff).toBe(forming.session_utc_open);
  expect(response.request().postDataJSON().candles.at(-1).time).toBe(confirming.session_utc_open);
  expect((await response.json()).results[0].chart_breaks.at(-1)).toMatchObject({type:'CHOCH',break_time:confirming.session_utc_open});
  await expect(page.locator('.primary-chart canvas[data-choch-aligned=true]').first()).toBeAttached();
});

test('one chart library edits a saved indicator and Donchian reaches the last completed broker bar',async({page})=>{
  const now=Date.parse('2026-12-04T04:25:00Z')/1000;
  const bars=Array.from({length:70},(_,i)=>({
    time:now+(i-45)*300,open:100+i,close:100+i,high:101+i,low:99+i
  }));
  const feed={source:'MT5',feed_id:'mt5:test',price_basis:'BID',timestamp_policy:'UNVERIFIED_TIMESTAMP_DOMAIN',
    candles:bars,latest_unconfirmed:true,synthetic:false};
  await installProbe(page);
  await page.clock.setFixedTime(new Date(now*1000));
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','MT5');
    localStorage.setItem('tradeforge.workspace.indicator','donchian');
    localStorage.setItem('tradeforge.workspace.indicator-period','20');
    Object.assign(window,{EventSource:class extends EventTarget {close(){}}});
  });
  await page.route('**/market/mt5/symbols',route=>route.fulfill({json:[{name:'EURUSD',description:'Euro',digits:5}]}));
  await page.route('**/market/candles?**',route=>route.fulfill({json:feed}));
  const evidence=page.waitForResponse(r=>r.url().endsWith('/indicators/evaluate') && r.request().postDataJSON().indicators.some((i:{id:string})=>i.id==='donchian'));
  await page.goto('/');
  const result=(await (await evidence).json()).results[0];
  expect(result.series.Upper.at(-1).time).toBe(now-300);
  const chart=()=>page.evaluate(()=>window.workspaceProbe.series('.primary-chart .chart-input').flat()
    .filter((s:{title:string})=>['Upper','Lower'].includes(s.title))
    .map((s:{title:string;data:{time:number;value:number}[]})=>[s.title,s.data[0].time,s.data.at(-1)]));
  await expect.poll(chart).toEqual([
    ['Upper',bars[19].time,{time:bars[68].time,value:bars[68].high}],
    ['Lower',bars[19].time,{time:bars[68].time,value:bars[49].low}]
  ]);
  await page.getByRole('button',{name:'Indicators & layers',exact:true}).click();
  const panel=page.getByRole('dialog',{name:'Indicators & layers'});
  await expect(panel.getByRole('combobox',{name:'Add indicator',exact:true})).toBeVisible();
  await expect(panel.getByRole('combobox',{name:'Indicator',exact:true})).toHaveCount(0);
  const settings=panel.getByRole('group',{name:'Donchian Channels'});
  const period=settings.getByLabel('Period');
  await expect(period).toHaveValue('20');
  await period.fill('2');
  await expect.poll(chart).toEqual([
    ['Upper',bars[1].time,{time:bars[68].time,value:bars[68].high}],
    ['Lower',bars[1].time,{time:bars[68].time,value:bars[67].low}]
  ]);
  await settings.getByRole('button',{name:'Disable Donchian Channels'}).click();
  await expect.poll(chart).toEqual([]);
});
