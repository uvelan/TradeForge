import {expect,test} from '@playwright/test';

test('peer history saves a bounded chart and reopens the original evidence from the inbox',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  const stamp=Date.parse('2026-02-03T05:02:04Z');
  const id='1'.repeat(64),revision='2'.repeat(64);
  const members=['EURUSD','GBPUSD'].map((symbol,i)=>({symbol,identity:String(i+3).repeat(64),scale:100000}));
  const legs=members.map(m=>({...m,venue:'FX',seq:9,available_bars:2,age_ms:200,receipt_lag_ms:25,reasons:[]}));
  const bars=[100000,100020].map((bid,i)=>({start_ms:stamp-124000+i*60000,end_ms:stamp-64000+i*60000,
    bid:{close:bid},ask:{close:bid+5},closed:true}));
  const request={primary:members[0].identity,peers:[members[1].identity],revision,frame:'M1',lookback:2};
  const evidence={request,at_ms:stamp,id,legs,order_authority:false,assessment:{
    ready:true,reasons:[],frame:'M1',lookback:2,order_authority:false,primary:legs[0],peers:legs.slice(1),
    bars,features:{bid_sma:100010,ask_sma:100015,spread:5}}};
  const posts:unknown[]=[];
  await page.route('**/research/api/markets/rolling',route=>route.fulfill({json:{
    enabled:true,follow_dates:false,revision,order_authority:false,server_ms:stamp,groups:[{
      venue:'FX',provider:'MT5',state:'OBSERVING',stream_id:'f'.repeat(64),seq:9,segments:1,gaps:0,
      generation:1,watermarks:{},members}]}}));
  await page.route('**/research/api/markets/features/*',route=>{
    if(route.request().method()==='POST')posts.push(route.request().postDataJSON());
    else expect(route.request().url()).toContain('/features/'+id);
    return route.fulfill({json:evidence});
  });
  await page.route('**/research/api/markets/events?*',route=>route.fulfill({json:{
    latest:1,through:1,items:[{key:id,seq:1,stage:'FEATURES_READY',severity:'INFO',at_ms:stamp,mode:'RESEARCH',
      deliveries:[],lesson:'capture.readiness.v1'}]}}));
  await page.goto('/');
  await page.locator('.market-desk').getByRole('button',{name:'Data and practice'}).click();
  await page.locator('.instrument-check > summary').click();
  await page.locator('.rolling-capture > summary').click();
  const review=page.locator('.rolling-capture .feature-review');
  await review.locator('summary').first().click();
  await review.getByText(/Why wait for another symbol/).click();
  await review.getByRole('button',{name:'09:17:15'}).click();
  await expect(review.getByText(/stale price blocks/)).toBeVisible();
  expect(posts).toEqual([]);
  await review.getByLabel(/Require FX/).check();
  await review.getByLabel('Closed bars required').fill('2');
  await review.getByRole('button',{name:'Save readiness check'}).click();
  await expect(review.getByRole('img')).toBeVisible();
  expect(posts).toEqual([request]);
  await expect(review.getByText(/Mean closing bid/)).toContainText('1.00010');
  expect(await review.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await review.getByLabel(/Require FX/).uncheck();
  await expect(review.getByRole('img')).toHaveCount(0);
  await page.getByRole('button',{name:'Open activity inbox'}).click();
  const dialog=page.getByRole('dialog',{name:'Activity inbox'});
  await dialog.getByText('Event evidence').click();
  await dialog.getByRole('button',{name:'Open saved bar evidence'}).click();
  await expect(dialog.getByRole('img')).toBeVisible();
  await expect(dialog.getByText(/History ready at cutoff/)).toBeVisible();
  expect(posts).toEqual([request]);
});
