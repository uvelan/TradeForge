import {expect,test} from '@playwright/test';

test('examine signal combinations and excluded trials without changing a paper policy',async({page},info)=>{
  await page.setViewportSize({width:1200,height:1380});
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const panel=page.getByRole('dialog',{name:'Methods and Strategies'});
  const calls:string[]=[];
  page.on('request',r=>{if(r.url().includes('/markets/'))calls.push(r.method());});
  await panel.getByRole('button',{name:'Agent trials'}).click();
  await expect(panel.getByText('EURUSD · 13 offline trials')).toBeVisible();
  await panel.getByText('FX_GAP_V1_SPREAD_MOVE',{exact:true}).click();
  await expect(panel.locator('.ct details[open]').getByText(/Remove one filter to compare/)).toBeVisible();
  await panel.screenshot({path:info.outputPath('candidates.png')});
  await panel.getByRole('button',{name:'Remove peer'}).click();
  await panel.getByRole('button',{name:'unavailable · 4'}).click();
  await expect(panel.locator('.ct details')).toHaveCount(4);
  await panel.getByRole('button',{name:'India example'}).click();
  await expect(panel.getByText('ALPHA · 13 offline trials')).toBeVisible();
  await panel.getByRole('button',{name:'rejected · 4'}).click();
  await panel.getByText('CASH_TREND_V1_COPY',{exact:true}).click();
  await expect(panel.getByText(/duplicate definition/)).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await panel.evaluate(e=>e.scrollWidth-e.clientWidth)).toBeLessThanOrEqual(1);
  await panel.getByRole('button',{name:'Trial history'}).click();
  await expect(panel.getByText(/No trials recorded/)).toBeVisible();
  expect(new Set(calls)).toEqual(new Set(['GET']));
});
