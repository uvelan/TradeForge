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
