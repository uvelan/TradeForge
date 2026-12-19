import {expect,test} from '@playwright/test';

test('exchange settings drive quote failover, recovery and history priority',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  let recovered=false;
  await page.route('**/markets/monitor',route=>{
    const {priority}=route.request().postDataJSON();
    const now=Date.now();
    return route.fulfill({json:{server_ms:now,selected:priority[recovered?0:1],
      providers:priority.map((provider:string,i:number)=>({provider,quality:i||recovered?'Fresh':'Stale',
        bid:10000,ask:10004,midpoint:10002,observed:now-(i||recovered?0:45000)})),
      gap:recovered?10:null,alert:recovered,unit:'bps'}});
  });
  await page.goto('/');
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  await button('Settings').click();
  await button('Move Upstox up in live').click();
  await button('Move Yahoo up in daily').click();
  await button('Save priority').click();
  await button('Market Terminal').click();
  await expect(page.getByText('RELIANCE · Kite · Fallback')).toBeVisible();
  await expect(page.getByText('Mid 100.020')).toBeVisible();
  recovered=true;
  await expect(page.getByText('RELIANCE · Upstox',{exact:true})).toBeVisible({timeout:9000});
  await expect(page.getByText(/Price discrepancy/)).toBeVisible();
  await button('Strategy Lab').click();
  await expect(page.getByText(/Provider order · Yahoo → Kite/)).toBeVisible();
  await button('BSE').click();
  await button('Strategy Lab').click();
  await expect(page.getByText(/Provider order · Kite → Yahoo/)).toBeVisible();
});


test('Yahoo reference prices stay separate and disappear when either broker recovers',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  let broker:string|null=null;
  await page.route('**/markets/monitor',route=>{
    const {venue,symbol,yahoo_fallback}=route.request().postDataJSON();
    const now=Date.now(),bse=venue==='BSE',observed=now-(bse?900000:1000);
    const providers=['Kite','Upstox'].map(provider=>provider===broker?
      {provider,observed:now,bid:10000,ask:10006,midpoint:10003,quality:'Fresh'}:
      {provider,quality:'Not connected'});
    const reference=broker||!yahoo_fallback?null:{venue,symbol,provider:'Yahoo Finance',
      status:bse?'DELAYED':'LIVE',ticker:symbol+(bse?'.BO':'.NS'),observed,received:now,
      session_end:now+3600000,live_until:observed+30000,stale_at:now+90000,reference_only:true,
      last:12345,previous:12000,gap_minutes:1,points:[[observed-180000,12200],[observed-60000,12300]],
      candles:bse?[[observed-180000,12100,12210,12050,12200],[observed-60000,12200,12310,12150,12300]]:[]};
    return route.fulfill({json:{server_ms:now,providers,selected:broker,reference,gap:null,alert:false}});
  });
  await page.goto('/');
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  await button('Market Terminal').click();
  const panel=page.locator('.tf-providers');
  await expect(panel).toContainText('RELIANCE.NS · Yahoo Finance');
  await expect(panel.getByRole('status')).toHaveText('LIVE');
  await expect(panel).toContainText('₹123.45');
  await expect(panel).toContainText('1 missing minute');
  await panel.getByText(/Minute reference/).click();
  await expect(panel.getByLabel('Chart type')).toHaveValue('Line');
  await expect(panel.locator('option[value="Candlestick"]')).toBeDisabled();
  await expect(panel).not.toContainText('Mid ');
  await expect(button('Record saved watchlist')).toBeDisabled();
  await button('BSE').click();
  await button('Market Terminal').click();
  await expect(panel).toContainText('RELIANCE.BO · Yahoo Finance');
  await expect(panel.getByRole('status')).toHaveText('DELAYED');
  await expect(panel).toContainText('15 min exchange delay');
  await panel.getByText(/Minute reference/).click();
  await expect(panel.getByLabel('Chart type')).toHaveValue('Candlestick');
  await panel.getByLabel('Chart type').selectOption('Line');
  await expect(panel.getByRole('img',{name:/Completed minutes · reference · Line/})).toBeVisible();
  await expect(panel).not.toContainText('RELIANCE.NS');
  broker='Upstox';
  await expect(panel).toContainText('Upstox · Fallback',{timeout:10000});
  await expect(panel).not.toContainText('Yahoo Finance');
  await expect(panel).toContainText('Mid 100.030');
  broker='Kite';
  await expect(panel.getByText('RELIANCE · Kite',{exact:true})).toBeVisible({timeout:10000});
  broker=null;
  await button('Settings').click();
  await page.getByLabel(/Use Yahoo Finance when neither broker/).uncheck();
  await button('Save priority').click();
  await button('Market Terminal').click();
  await expect(panel).toContainText('No fresh quote');
  await expect(panel).not.toContainText('Yahoo Finance');
});


test('the first broker status resolves before the interactive quote panel mounts',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  const release=Promise.withResolvers<void>();
  await page.route('**/markets/kite/status',async route=>{
    await release.promise;
    await route.fulfill({json:{connection:null,session:false,venues:{NSE:'unknown'}}});
  });
  await page.route('**/markets/monitor',route=>route.fulfill({json:{
    server_ms:Date.now(),providers:[],selected:null,reference:null,gap:null,alert:false,
  }}));
  try{
    await page.goto('/');
    await page.getByRole('button',{name:'Market Terminal',exact:true}).click();
    await expect(page.getByRole('status').filter({hasText:'Checking feeds…'})).toBeVisible();
    await expect(page.locator('.tf-providers')).toHaveCount(0);
  }finally{release.resolve()}
  await expect(page.locator('.tf-providers')).toContainText('No fresh quote');
});

test('a second tab can disable Yahoo while an older fallback request is in flight', async({page,context})=>{
  await context.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  const pending=Promise.withResolvers<void>();
  const release=Promise.withResolvers<void>();
  await page.route('**/markets/monitor',async route=>{
    const {symbol,venue,yahoo_fallback}=route.request().postDataJSON();
    if(yahoo_fallback){
      pending.resolve();
      await release.promise;
    }
    const now=Date.now();
    const reference=yahoo_fallback?{provider:'Yahoo Finance',reference_only:true,venue,symbol,
      ticker:symbol+'.NS',status:'STALE',last:12345,points:[],observed:now,received:now}:null;
    await route.fulfill({json:{server_ms:now,selected:null,providers:[],gap:null,alert:false,reference}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Market Terminal',exact:true}).click();
  await pending.promise;
  const other=await context.newPage();
  try{
    await other.route('**/markets/monitor',route=>route.abort());
    await other.goto('/');
    await other.getByRole('button',{name:'Settings',exact:true}).click();
    await other.getByLabel(/Use Yahoo Finance when neither broker/).uncheck();
    await other.getByRole('button',{name:'Save priority'}).click();
    await expect(other.getByText('Saved for NSE in this browser.')).toBeVisible();
    await page.bringToFront();
    await expect(page.locator('.tf-providers')).toContainText('No fresh quote',{timeout:9000});
  } finally {
    release.resolve();
    await other.close();
  }
  await expect(page.locator('.tf-yahoo')).toHaveCount(0);
});
