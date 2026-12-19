import {expect,test} from '@playwright/test';

test('the same hypothetical entry has distinct outcomes and never writes to the book',async({page},info)=>{
  await page.setViewportSize({width:1280,height:1320});
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const panel=page.getByRole('dialog',{name:'Methods and Strategies'});
  const writes:string[]=[];
  page.on('request',r=>{if(r.method()!=='GET'&&r.url().includes('/markets/'))writes.push(r.url());});
  await panel.getByRole('button',{name:'Shadow outcomes',exact:true}).click();
  await expect(panel.getByText('NSE · ALPHA · missed winner')).toBeVisible();
  await expect(panel.getByText('2.90',{exact:true})).toBeVisible();
  await panel.screenshot({path:info.outputPath('shadow.png')});
  for(const title of ['avoided loss','fill failure','unknown','breakeven']){
    await panel.getByRole('button',{name:title,exact:true}).click();
    await expect(panel.getByText('NSE · ALPHA · '+title)).toBeVisible();
    await expect(panel.getByText(/No linked paper reservation/)).toBeVisible();
  }
  await panel.getByText('Compare 13 trials').click();
  await page.setViewportSize({width:390,height:844});
  expect(await panel.evaluate(e=>e.scrollWidth-e.clientWidth)).toBeLessThanOrEqual(1);
  await panel.getByRole('button',{name:'Review history'}).click();
  await expect(panel.getByText(/No completed reviews/)).toBeVisible();
  expect(writes).toEqual([]);
});
