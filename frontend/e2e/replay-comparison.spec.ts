import {expect,test} from '@playwright/test';

test('compare timing, fill, missing peer and unfilled quote in the read-only Journal',async({page},info)=>{
  const calls:string[]=[];
  page.on('request',req=>{if(req.url().includes('/strategies/parity'))calls.push(req.method());});
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await dialog.getByRole('button',{name:'Replay comparisons'}).click();
  await expect(dialog.getByText(/Synthetic · .*matching examples/)).toBeVisible();
  const method=dialog.getByLabel('Strategy version',{exact:true});
  const example=dialog.getByLabel('Example',{exact:true});
  await method.selectOption('cash/RANGE');
  await example.selectOption({label:'NSE delayed'});
  await expect(dialog.getByText('102.16',{exact:true})).toHaveCount(2);
  await expect(dialog.getByText('295 ms to fill')).toBeVisible();
  await dialog.screenshot({path:info.outputPath('comparison.png')});
  await example.selectOption({label:'NSE missing peer'});
  await expect(dialog.getByText(/Both withheld the signal/)).toBeVisible();
  await method.selectOption('forward/mt5-gap');
  await example.selectOption({label:'Same batch only'});
  await expect(dialog.getByText('No fill',{exact:true})).toHaveCount(2);
  await page.setViewportSize({width:360,height:780});
  await method.selectOption('midnight/strict');
  await example.selectOption({label:'Limit retest'});
  await dialog.getByText('Inputs and receipt').click();
  await expect(dialog.locator('article code').first()).toHaveText(/^[a-f0-9]{64}$/);
  expect(await dialog.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  expect(calls).toEqual(['GET']);
});

test('incompatible evidence stays unavailable',async({page})=>{
  await page.route('**/strategies/parity',route=>route.fulfill({json:{version:1,mode:'SYNTHETIC',
    order_authority:false,items:[{history:{price:1},stream:{price:2}}]}}));
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  await page.getByRole('button',{name:'Replay comparisons'}).click();
  await expect(page.getByText(/no matching replay evidence/)).toBeVisible();
});
