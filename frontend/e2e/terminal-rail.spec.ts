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
for (const width of [320, 1440]) {
  test('keyboard drawing selection keeps focus at '+width,async({page})=>{
    await page.setViewportSize({width,height:768});
    await page.addInitScript(()=>{
      localStorage.setItem('tradeforge.workspace.page','terminal');
      localStorage.setItem('tradeforge.workspace.source','DEMO');
    });
    await page.goto('/');
    await expect(page.locator('.primary-chart canvas').first()).toBeVisible();
    await page.getByRole('button',{name:'Bar replay',exact:true}).click();
    const replay=page.getByRole('region',{name:'Historical replay'});
    await expect(replay.getByRole('button',{name:'Play',exact:true})).toBeEnabled();
    const timeline=replay.getByLabel('Replay timeline');
    const position=await timeline.inputValue();
    const picker=page.locator('.rail-picker');
    const draw=page.getByLabel('Choose drawing tool');
    const trendline=page.getByRole('button',{name:'Draw Trendline',exact:true});
    let writes=0;
    page.on('request',request=>{
      if(['POST','PUT','PATCH','DELETE'].includes(request.method()))writes++;
    });
    for(const key of ['Enter','Space']){
      await draw.press('Enter');
      await expect(trendline).toBeEnabled();
      await trendline.press(key);
      await expect(picker).not.toHaveAttribute('open');
      await expect(draw).toBeFocused();
      await expect(page.locator('button[aria-label="Cursor"]')).toHaveAttribute('aria-pressed','false');
      await page.keyboard.press('Escape');
      await expect(page.locator('button[aria-label="Cursor"]')).toHaveAttribute('aria-pressed','true');
    }
    await draw.press('Shift+ArrowRight');
    await expect(timeline).toHaveValue(position);
    await draw.press('Space');
    await expect(picker).toHaveAttribute('open','');
    await expect(replay.getByRole('button',{name:'Play',exact:true})).toBeEnabled();
    await expect(timeline).toHaveValue(position);
    await draw.press('Escape');
    await expect(draw).toBeFocused();
    expect(writes).toBe(0);
  });
}
