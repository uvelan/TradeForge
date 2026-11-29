import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';
for(const width of [1376,320,375,768,1440]){
 test('terminal working area at '+width,async({page},info)=>{
  await page.setViewportSize({width,height:768});
  await page.addInitScript(()=>{localStorage.setItem('tradeforge.workspace.page','terminal');localStorage.setItem('tradeforge.workspace.source','DEMO');});
  await page.goto('/');await expect(page.locator('.primary-chart canvas').first()).toBeVisible();await page.evaluate(()=>document.fonts.ready);
  await page.waitForFunction(()=>document.querySelector('.primary-chart .chart-input')!.clientWidth>0);
  if(width>=1000){
   const geometry=await page.evaluate(()=>{
    const rect=(selector:string)=>document.querySelector(selector)!.getBoundingClientRect();
    return {height:document.documentElement.scrollHeight,viewport:innerHeight,chart:rect('.primary-chart .chart-input').height,
      tops:['.replay-card','[aria-label="Indicators & layers"]','[aria-label="Session settings"]'].map(selector=>rect(selector).top)};
   });
   expect(geometry.height).toBeLessThanOrEqual(geometry.viewport);
   expect(geometry.chart).toBeGreaterThan(260);
   expect(Math.max(...geometry.tops)-Math.min(...geometry.tops)).toBeLessThan(2);
  }else{
   const draw=page.getByLabel('Choose drawing tool');await draw.press('Enter');
   await page.getByRole('button',{name:'Draw Trendline',exact:true}).click();
   await expect(page.locator('.rail-picker')).not.toHaveAttribute('open');
   await page.keyboard.press('Escape');
  }
  const tag=process.env.TF_RAIL_SHOT;
  await page.screenshot({path:tag?resolve('../docs/implementation/chart-side-rail/'+tag+'-'+width+'.png'):info.outputPath('terminal.png')});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
 });
}