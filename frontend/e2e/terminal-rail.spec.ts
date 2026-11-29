import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';
for(const width of [1376,320,375,768,1440]){
 test('terminal working area at '+width,async({page},info)=>{
  await page.setViewportSize({width,height:768});
  await page.addInitScript(()=>{localStorage.setItem('tradeforge.workspace.page','terminal');localStorage.setItem('tradeforge.workspace.source','DEMO');});
  await page.goto('/');await expect(page.locator('.primary-chart canvas').first()).toBeVisible();await page.evaluate(()=>document.fonts.ready);
  await page.waitForFunction(()=>document.querySelector('.primary-chart .chart-input')!.clientWidth>0);
  const tag=process.env.TF_RAIL_SHOT;
  await page.screenshot({path:tag?resolve('../docs/implementation/chart-side-rail/'+tag+'-'+width+'.png'):info.outputPath('terminal.png')});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
 });
}