import {expect,test} from '@playwright/test';

test('the local server accepts and removes a session-only Upstox token without a broker call',async({page})=>{
  await page.goto('/');
  await page.getByRole('button',{name:'India',exact:true}).click();
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  const panel=page.getByRole('region',{name:'Upstox',exact:true});
  const input=panel.getByLabel('Upstox Analytics Token');
  await input.fill('local.fixture-upstox.token');
  await panel.getByRole('button',{name:'Save Upstox token'}).click();
  await expect(panel.getByText('Stored in memory for this server session.')).toBeVisible();
  await expect(panel.getByText('Check required')).toHaveCount(2);
  await panel.getByRole('button',{name:'Remove Upstox token'}).click();
  await panel.getByRole('button',{name:'Confirm removal'}).click();
  await expect(input).toHaveValue('');
  await expect(panel.getByText('Not configured')).toHaveCount(2);
});

test('India Settings saves a masked Upstox token and checks each venue on demand',async({page},testInfo)=>{
  const token='fixture.sample-token_123.test';
  let source:string|null=null;
  let checked=false;
  let checks=0;
  await page.route('**/api/markets/upstox/**',async route=>{
    const req=route.request();
    const endpoint=new URL(req.url()).pathname.split('/').at(-1);
    expect(req.url()).not.toContain(token);
    if(endpoint==='credentials'){
      expect(req.postDataJSON()).toEqual({token,remember:true});
      source='windows';
    }else if(endpoint==='check'){
      checks++;
      checked=true;
    }else if(endpoint==='forget'){
      source=null;
      checked=false;
    }else expect(endpoint).toBe('status');
    return route.fulfill({json:{source,configured:!!source,can_remember:true,
      quotes:checked?{NSE:{price_paise:123550,traded_at:1797848991679,ahead_ms:1472}}:{},
      checked_at:checked?Date.now():null,venues:checked?{NSE:'available',BSE:'no_quote'}:{}}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'India',exact:true}).click();
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  const panel=page.getByRole('region',{name:'Upstox',exact:true});
  const input=panel.getByLabel('Upstox Analytics Token');
  await expect(input).toHaveAttribute('type','password');
  const steps=panel.getByRole('listitem');
  await expect(steps).toHaveCount(4);
  await expect(steps.nth(0).getByRole('link',{name:'Upstox Developer Apps'})).toHaveAttribute('href','https://account.upstox.com/developer/apps');
  await expect(steps.nth(1)).toContainText(/revokes.*Generate Token.*Confirm/);
  await expect(steps.nth(2)).toContainText('copy icon');
  await expect(steps.nth(3)).toContainText(/Save Upstox token.*Check Upstox connection/);
  await expect(panel.getByText('Not configured')).toHaveCount(2);
  await panel.scrollIntoViewIfNeeded();
  await panel.screenshot({path:testInfo.outputPath('setup.png')});
  await input.fill(token);
  await panel.getByLabel('Remember on this Windows account').check();
  await panel.getByRole('button',{name:'Save Upstox token'}).click();
  await expect(panel.getByText('Check required')).toHaveCount(2);
  await expect(steps).toHaveCount(0);
  expect(checks).toBe(0);
  await panel.getByRole('button',{name:'Check Upstox connection'}).click();
  await expect(panel.getByText('NSE',{exact:true}).locator('..')).toContainText('Quote available');
  await expect(panel).toContainText('₹1,235.50');
  await expect(panel).toContainText('Last trade 21 Dec 2026, 15:59:51 IST');
  await expect(panel).toContainText('1.47 s ahead');
  await expect(panel.getByText('BSE',{exact:true}).locator('..')).toContainText('No quote returned');
  await page.reload();
  await expect(panel.getByText('Quote available')).toBeVisible();
  expect(checks).toBe(1);
  expect(await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]))).not.toContain(token);
  await page.setViewportSize({width:360,height:780});
  await panel.getByRole('button',{name:'Replace token'}).click();
  await expect(steps).toHaveCount(4);
  await expect(input).toHaveValue('');
  expect(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
  await panel.screenshot({path:testInfo.outputPath('mobile.png')});
  await panel.getByRole('button',{name:'Cancel'}).click();
  await panel.getByRole('button',{name:'Remove Upstox token'}).click();
  await panel.getByRole('button',{name:'Confirm removal'}).click();
  await expect(input).toHaveValue('');
  await expect(panel.getByText('Not configured')).toHaveCount(2);
});
