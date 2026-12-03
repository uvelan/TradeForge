import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { expect } from '../../../frontend/node_modules/@playwright/test/index.mjs';
import { writeFileSync } from 'node:fs';
const browser=await chromium.launch();
const list=[];
const rows=[
  ['summer before','2026-07-06T06:59:20Z','London','08:00–10:00 Europe/London','Upcoming',null],
  ['summer open','2026-07-06T07:00:00Z','London','08:00–10:00 Europe/London','Active','London'],
  ['summer close','2026-07-06T09:00:00Z','London','08:00–10:00 Europe/London','Ended',null],
  ['winter open','2026-11-13T08:00:00Z','London','08:00–10:00 Europe/London','Active','London'],
  ['DST mismatch New York','2026-03-16T12:00:00Z','New York','08:00–10:00 America/New_York','Active','New York'],
  ['DST mismatch London','2026-03-16T09:00:00Z','London','08:00–10:00 Europe/London','Active','London'],
  ['Saturday','2026-07-11T07:30:00Z','London',null,'Closed',null],
  ['custom London','2026-07-06T08:00:00Z','London','09:00–11:00 Europe/London','Active','London','09:00-11:00'],
];
const persist=()=>writeFileSync(new URL('./clock.json',import.meta.url),JSON.stringify(list,null,2));
try{
for(const [name,iso,session,bounds,state,active,custom] of rows){
 const page=await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});
 const cutoff=Date.parse(iso)/1000, step=300;
 const bars=[{time:cutoff-step,open:1.1,high:1.11,low:1.09,close:1.105,available_at:cutoff}];
 const market={symbol:'EURUSD',timeframe:'M5',source:'DUKASCOPY_SAVED',synthetic:false,price_basis:'BID',feed_id:'test-clock',candles:bars,replay_cutoffs:[cutoff]};
 const archive={id:'clock-fixture',request:{start:cutoff-step,end:cutoff,window_bars:5000},market,views:{},checkpoint:null};
 const button=n=>page.getByRole('button',{name:n,exact:true});
 const tab=n=>page.getByRole('tab',{name:n,exact:true});
 await page.clock.install({time:new Date(iso)});

 await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:archive}));
 await page.route('**/research/api/replay/sessions/clock-fixture',route=>route.fulfill({json:archive}));
 await page.route('**/research/api/market/candles?*',route=>route.fulfill({json:market}));
 await page.addInitScript(()=>{localStorage.setItem('tradeforge.workspace.source','DUKASCOPY_SAVED');});
 try{
 await page.goto('http://127.0.0.1:4508/?timezone=UTC');
 await button('Market Terminal').click();
 for(const [label,val] of [['From UTC',iso.slice(0,10)],['From time (UTC)','00:00'],['Until UTC (exclusive)',iso.slice(0,10)],['Until time (UTC)','20:00']]){
   await page.getByLabel(label,{exact:true}).fill(val);
 }
 await button('Load saved range').click();
 await button('Freeze range for replay').click();
 const settings=page.locator('dialog[aria-label="Session settings"]');
 await settings.locator('summary').first().click();
 const line=settings.locator('section').filter({has:page.getByRole('heading',{name:session,exact:true})});
 if(custom)await line.getByLabel('Kill zone (local)',{exact:true}).fill(custom);
 const chart=line.getByText(/^Kill zone ·/);
 await expect(chart).toContainText(state);
 if(bounds)await expect(chart).toContainText(bounds);
 const chartBefore=await chart.innerText();
 const replay=page.getByRole('region',{name:'Historical replay'}).locator('output');
 await expect(replay).toContainText(new Date(iso).toISOString());
 await tab('Evidence & SMT Matrix').click();
 const matrix=page.locator('.obsidian-kpi-card').filter({hasText:'Active Kill Zone'});
 await expect(matrix).toContainText(active??'Inter-Session');
 if(active && bounds) await expect(matrix).toContainText(bounds);
 const matrixText=await matrix.innerText();
 await page.clock.setSystemTime(new Date('2026-12-01T19:00:00Z'));
 await tab('Terminal (Chart & Orders)').click();
 await expect(replay).toContainText(new Date(iso).toISOString());
 await expect(chart).toHaveText(chartBefore);
 list.push({name,iso,chartBefore,matrixText,replay:await replay.innerText()});persist();
 }catch(e){list.push({name,error:String(e)});persist();throw e;}finally{await page.close();}
}
}finally{await browser.close();}

