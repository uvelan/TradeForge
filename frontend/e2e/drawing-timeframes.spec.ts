import {openInspector} from './inspector';
import {expect,test} from '@playwright/test';
import {randomUUID} from 'node:crypto';

test('existing M5 rectangle renders, focuses and keeps its anchors on every chart timeframe',async({page,request})=>{
  const day=Date.UTC(2026,11,3)/1000;
  const minutes={M1:1,M3:3,M5:5,M15:15,M30:30,H1:60,H4:240,D1:1440};
  const endpoint='/research/api/drawings?scope=MT5:EURUSD:M5';
  const anchors=[{time:day+14*3600+55*60,price:'1.08123'},{time:day+18*3600+40*60,price:'1.08345'}];
  const initial=await (await request.get(endpoint)).json();
  const drawing={kind:'rectangle',id:randomUUID(),label:'M5 range',locked:true,color:'#be41c3',
    visible:true,anchors,created_at:day,updated_at:day};
  expect((await request.post(endpoint,{data:{...initial,items:[drawing]}})).ok()).toBe(true);
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','MT5');
    // Measure the rectangle that the drawing renderer actually sends to the canvas.
    const original=CanvasRenderingContext2D.prototype.strokeRect;
    CanvasRenderingContext2D.prototype.strokeRect=function(x,y,w,h){
      if(this.strokeStyle==='#be41c3')this.canvas.dataset.rangeWidth=String(w);
      original.call(this,x,y,w,h);
    };
  });
  await page.route('**/research/api/market/candles?**',route=>{
    const query=new URL(route.request().url()).searchParams;
    const timeframe=query.get('timeframe') as keyof typeof minutes;
    const step=minutes[timeframe]*60;
    const last=Math.floor((day+19*3600)/step)*step;
    const candles=Array.from({length:600},(_,i)=>({time:last-(599-i)*step,open:1.082,close:1.0822,low:1.0805,high:1.084}));
    return route.fulfill({json:{symbol:query.get('symbol'),timeframe,source:'MT5',feed_id:'fixture',price_basis:'BID',candles}});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto('/');
  await page.getByRole('button',{name:'Drawing layers',exact:true}).click();
  for(const timeframe of ['M5','M3','M1','M15','M30','H1','H4','D1']){
    await page.getByRole('button',{name:timeframe,exact:true}).click();
    await expect(page.locator('.primary-chart .pane-label')).toContainText(timeframe);
    await expect(page.locator('.primary-chart .chart-input canvas').first()).toBeVisible();
    await page.getByRole('button',{name:'Focus on M5 range'}).click();
    await expect(page.locator('.primary-chart .chart-input')).toBeFocused();
    await expect.poll(()=>page.locator('.primary-chart canvas[data-range-width]').evaluateAll(
      els=>Math.max(0,...els.map(el=>Number(el.getAttribute('data-range-width')))))).toBeGreaterThan(1);
    await expect(page.getByRole('button',{name:'Unlock layer M5 range'})).toBeVisible();
  }
  await page.getByRole('button',{name:'Unlock layer M5 range'}).click();
  await expect.poll(async()=>(await (await request.get(endpoint)).json()).items[0].locked).toBe(false);
  expect((await (await request.get(endpoint)).json()).items[0].anchors).toEqual(anchors);
  await page.reload();
  await openInspector(page, 'Drawing layers');
  await expect(page.getByRole('button',{name:'Focus on M5 range'})).toBeVisible();
});
