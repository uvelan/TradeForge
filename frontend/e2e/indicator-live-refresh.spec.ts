import {addIndicator} from './indicator-picker';
import {expect,test} from '@playwright/test';

test('indicator settings stay stable between eligible MT5 candle updates',async({page})=>{
  const start=Date.UTC(2026,6,6,10)/1000;
  const candles=Array.from({length:40},(_,i)=>({
    time:start+(i-36)*300,open:1.08,high:1.09,low:1.07,close:1.085,volume:100
  }));
  // Bar 35 closes at 10:00 but arrives 90 seconds later. The last bar is still forming.
  const rows=candles.map((bar,i)=>i===35?{...bar,available_at:start+90}:bar);
  const feed={source:'MT5',feed_id:'mt5:fixture',price_basis:'BID',candles:rows,latest_unconfirmed:true};
  await page.clock.install({time:new Date((start+10)*1000)});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','MT5');
    localStorage.setItem('tradeforge.workspace.timeframe','M5');
    class Stream extends EventTarget {
      constructor(){super();Object.assign(window,{indicatorTestStream:this});}
      close(){}
    }
    Object.assign(window,{EventSource:Stream});
  });
  await page.route('**/market/mt5/symbols',route=>route.fulfill({json:[{name:'EURUSD',description:'Euro',digits:5}]}));
  await page.route('**/market/candles?**',route=>route.fulfill({json:feed}));
  const requests:{cutoff:number;indicators:{period:number}[]}[]=[];
  page.on('request',r=>{if(r.url().endsWith('/indicators/evaluate'))requests.push(r.postDataJSON());});
  await page.goto('/');
  await addIndicator(page,'ema');
  await expect.poll(()=>requests.length).toBe(1);
  const period=page.getByLabel('Period',{exact:true}).first();
  await period.focus();
  for(let i=1;i<=3;i++){
    await page.clock.runFor(1000);
    await page.evaluate(data=>{
      const stream=(window as unknown as {indicatorTestStream:EventTarget}).indicatorTestStream;
      stream.dispatchEvent(new MessageEvent('candles',{data:JSON.stringify({candles:data})}));
    },{...feed,candles:[{...rows.at(-1)!,volume:100+i}]});
    await page.clock.runFor(150);
  }
  expect(requests.map(r=>r.cutoff)).toEqual([start-300]);
  await expect(period).toBeFocused();
  await period.fill('12');
  await expect.poll(()=>requests.at(-1)?.indicators[0].period).toBe(12);
  await page.clock.fastForward(80_000);
  await expect.poll(()=>requests.map(r=>r.cutoff)).toEqual([start-300,start-300,start+90]);
  await expect(period).toHaveValue('12');
});
