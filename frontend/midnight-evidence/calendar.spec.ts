import {expect,test} from '@playwright/test';

test('calendar panel identifies the pinned release and drops it while rewinding to earlier evidence',async({page})=>{
  // A presentation fixture also runs without any downloaded market or calendar archive.
  const id='a'.repeat(64),digest='b'.repeat(64),end=1780477200,at=end-1800;
  await page.route('**/research/api/midnight/runs',r=>r.fulfill({json:[{id,label:'Fixture schedule'}]}));
  let started!:()=>void, release!:()=>void;
  const requestStarted=new Promise<void>(resolve=>{started=resolve;});
  const paused=new Promise<void>(resolve=>{release=resolve;});
  await page.route('**/research/api/midnight/GBPUSD/2026-06-03/strict?**',async route=>{
    const qs=new URL(route.request().url()).searchParams;
    const t=Number(qs.get('at')),pinned=qs.get('run')===id;
    if(pinned && t===at-180){started();await paused;}
    const visible=pinned && t>=at;
    await route.fulfill({json:{cutoff:t,start:end-18000,end,cases:[],candles:[],coverage:{midnight:null,first_missing:null,zones:[]},
      partition:'fixture',feed:'fixture',availability:'fixture',calendar_status:{as_of:t,status:visible?'NEWS_BLACKOUT':pinned?'PASS':'UNKNOWN_CALENDAR',
        covered:pinned?['GBP','USD']:[],missing:pinned?[]:['GBP','USD'],reason:pinned?'Fixture schedule':'No pinned historical calendar',
        sources:pinned?[{id:'fixture source',url:'https://example.invalid/schedule'}]:[],calendar_sha256:pinned?digest:null,
        events:visible?[{id:'fixture',title:'Fixture release',at:at+60,published:at,source:'fixture source'}]:[]}}});
  });
  await page.goto('/?midnight=GBPUSD/2026-06-03/strict&at='+at);
  await expect(page.getByText('NO TRADE · Archived news coverage unavailable')).toBeVisible();
  await page.getByLabel('Research inputs').selectOption(id);
  const panel=page.getByRole('region',{name:'Replay cutoff calendar'});
  await expect(panel.getByText('NEWS_BLACKOUT')).toBeVisible();
  await expect(panel).toContainText('Covered currencies GBP, USD');
  await expect(panel).toContainText('Fixture release');
  await panel.getByText('Calendar provenance').click();
  await expect(panel.getByRole('link',{name:'fixture source'})).toHaveAttribute('href','https://example.invalid/schedule');
  await expect(panel).toContainText(digest);
  await page.getByRole('button',{name:'Previous candle'}).click();await requestStarted;
  await expect(panel).toHaveCount(0);
  release();
  await expect(panel.getByText('PASS',{exact:true})).toBeVisible();
  await expect(panel.getByText('Fixture release')).toHaveCount(0);
  await page.reload();
  await expect(page.getByLabel('Research inputs')).toHaveValue(id);
  await expect(panel.getByText('PASS',{exact:true})).toBeVisible();
});
