import {expect,test,type Page} from '@playwright/test';
import {openInspector} from '../e2e/inspector';

// Inspect the series attached to the actual Lightweight Charts pane.
const plotted=(page:Page,kind:'level'|'marker')=>page.evaluate(k=>(window as any).clockPoints(k),kind);
test.beforeEach(async({page})=>{
  await page.addInitScript(()=>{
    const charts=new Set<any>();
    (window as any).workspaceProbe={chart:(factory:Function)=>(...args:unknown[])=>{
      const chart=factory(...args);charts.add(chart);
      const remove=chart.remove.bind(chart);chart.remove=()=>{charts.delete(chart);return remove()};
      return chart;
    }};
    (window as any).clockPoints=(kind:string)=>[...charts].flatMap(c=>c.panes().flatMap((p:any)=>
      p.getSeries().filter((s:any)=>kind==='level'?s.options().title==='NY midnight':
        s.options().lineVisible===false && s.options().crosshairMarkerVisible===false).flatMap((s:any)=>s.data())));
  });
});

test('controlled paired capture shows the same UTC confirmation after monitor reload',async({page},info)=>{
  await page.clock.setFixedTime(new Date('2026-12-09T10:29:59Z'));
  await page.addInitScript(()=>{for(const [k,v] of Object.entries({page:'terminal',source:'MT5',timeframe:'M1','smt-width':'2'}))
    localStorage.setItem('tradeforge.workspace.'+k,v)});
  await page.goto('/');
  await openInspector(page,'Evidence');
  const capture=page.waitForResponse(r=>r.url().endsWith('/smt/live')&&r.ok()&&r.request().postDataJSON().comparison_symbol==='GBPUSD');
  await page.getByRole('combobox',{name:'SMT comparison'}).selectOption('GBPUSD');
  const res=await capture;
  const body=await res.json(), a=body.alerts[0];
  expect(a.confirmation_bar_time).toBe(Date.parse('2026-12-09T12:29:00Z')/1000);
  const terminal=page.locator('strong[role=status]').filter({hasText:'SMT_CONFIRMED'});
  await expect(terminal).toBeVisible();
  const first=await terminal.innerText();
  await expect.poll(async()=>(await plotted(page,'marker')).map((p:any)=>p.time)).toContain(a.confirmation_bar_time);
  const markerSeries=await plotted(page,'marker');
  const payload=res.request().postDataJSON();
  const repoll=await page.request.post('/research/api/indicators/smt/live',{data:payload});
  expect((await repoll.json()).alerts).toEqual([]);
  await page.request.post('/research/api/indicators/smt/monitor',{data:payload});
  await page.reload();
  await openInspector(page,'Evidence');
  const monitor=page.locator('summary').filter({hasText:/^(Background SMT|SMT monitor)$/}).locator('..');
  if(await monitor.getAttribute('open')===null)await monitor.locator('summary').click();
  const notice=monitor.locator('small').filter({hasText:'SMT_CONFIRMED'});
  await expect(notice).toBeVisible({timeout:15000});
  const second=await notice.innerText();
  const saved=await (await page.request.get('/research/api/indicators/smt/alerts')).json();
  expect(saved).toHaveLength(1);expect(saved[0].event_key).toBe(a.event_key);
  const receipt={fixture:true,first,second,markerSeries,marker:a.confirmation_bar_time,event_key:a.event_key,
    confirmed_at:a.confirmed_at,confirmed_at_utc:a.confirmed_at_utc,available_at:a.available_at,observed:a.alert_recorded_at,
    durable_count:saved.length,repoll_alerts:0};
  expect(a.observed_at_utc).toBe(a.alert_recorded_at);
  expect(a.confirmed_at_utc).toBe(Date.parse('2026-12-09T10:30:00Z')/1000);
  expect(a.observed_at_utc-a.confirmed_at_utc).toBe(4);
  console.log('SMT_RECEIPT '+JSON.stringify(receipt));
  await info.attach('alert-readback',{body:JSON.stringify(receipt),contentType:'application/json'});
  expect([first,second].every(s=>s.includes('2026-12-09T10:30:00.000Z'))).toBe(true);
});

test('controlled Midnight overlay retains the latest chart point after window cropping',async({page})=>{
  await page.clock.setFixedTime(new Date('2026-12-09T05:15:00Z'));
  await page.addInitScript(()=>{for(const [k,v] of Object.entries({page:'terminal',source:'MT5',timeframe:'M1','broker-symbol':'AUDUSD','indicators-v1':'[{"id":"midnight_open"}]'}))
    localStorage.setItem('tradeforge.workspace.'+k,v)});
  let crop=false;
  await page.route('**/research/api/market/candles?**',async route=>{
    const res=await route.fetch();const market=await res.json();
    if(crop)market.candles=market.candles.slice(-2);
    await route.fulfill({response:res,json:market});
  });
  const level=()=>page.waitForResponse(r=>r.url().endsWith('/indicators/evaluate')&&r.request().postDataJSON().indicators.some((x:{id:string})=>x.id==='midnight_open'));
  let call=level();await page.goto('/');const full=(await (await call).json()).results[0].series['NY midnight open'].at(-1);
  expect(full.value).toBe(1.23450);
  const point={time:full.time,value:full.value};
  await expect.poll(()=>plotted(page,'level')).toContainEqual(point);
  crop=true;call=level();await page.reload();
  const cropped=(await (await call).json()).results[0];
  console.log('LEVEL_RECEIPT '+JSON.stringify({fixture:true,full,cropped:cropped.series['NY midnight open'],warnings:cropped.warnings}));
  expect(cropped.series['NY midnight open']).toEqual([full]);
  await expect.poll(()=>plotted(page,'level')).toEqual([point]);
  expect(full.available_at).toBe(Date.parse('2026-12-09T05:11:00Z')/1000);
});
