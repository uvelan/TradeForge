import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';
import {randomUUID} from 'node:crypto';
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

for (const width of [390, 1440]) {
  test('drawing controls open in the chart inspector at '+width, async ({page}, info)=>{
    await page.setViewportSize({width,height:850});
    await page.addInitScript(()=>{
      localStorage.setItem('tradeforge.workspace.page','terminal');
      localStorage.setItem('tradeforge.workspace.source','DEMO');
    });
    await page.goto('/');
    const plot=page.locator('.primary-chart .chart-input');
    await expect(plot).toBeVisible();
    await page.getByRole('button',{name:'Drawing options',exact:true}).click();
    const toolbox=page.getByRole('complementary',{name:'Chart workspace inspector'}).getByRole('region',{name:'Drawings'});
    const summary=toolbox.getByText(/^Drawing toolbox/);
    await expect(toolbox.getByRole('combobox',{name:'Select drawing'})).toHaveCount(0);
    const scrollPane=width<801?page.getByRole('complementary',{name:'Chart workspace inspector'}):page.getByRole('region',{name:'Inspector',exact:true});
    await expect(scrollPane).toHaveCSS('scrollbar-width','none');
    await expect(summary).toBeFocused();
    await expect(toolbox.getByLabel('Drawing tool',{exact:true})).toBeVisible();
    await expect(page.locator('.terminal-chart-zone .terminal-drawing-tools')).toHaveCount(0);
    if(width<801)await expect(page.getByRole('dialog',{name:'Inspector'})).toBeVisible();
    else await expect(page.getByRole('dialog',{name:'Inspector'})).toHaveCount(0);
    expect(await toolbox.evaluate(node=>node.scrollWidth)).toBeLessThanOrEqual(await toolbox.evaluate(node=>node.clientWidth));
    const nav=page.getByRole('navigation',{name:'Inspector views'});
    const navBounds=await nav.boundingBox();
    const summaryBounds=await summary.boundingBox();
    expect(summaryBounds!.y).toBeGreaterThanOrEqual(navBounds!.y+navBounds!.height);
    await page.screenshot({path:info.outputPath('drawing-sidebar.png')});

    const draw=toolbox.getByRole('button',{name:'Draw',exact:true});
    await expect(draw).toBeEnabled();
    await draw.press('Enter');
    await expect(plot).toBeFocused();
    await expect(page.getByRole('dialog',{name:'Inspector'})).toHaveCount(0);
    await expect(page.locator('.primary-chart .drawing-prompt')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator('.primary-chart .drawing-prompt')).toHaveCount(0);
  });
}

test('grouped drawing tools and layer actions use the current drawing book', async ({page, request}, info)=>{
  const endpoint='/research/api/drawings?scope=DEMO%3AGBPUSD%3AM5';
  const version=await (await request.get(endpoint)).json();
  const bars=(await (await request.get('/research/api/market/candles?source=DEMO&symbol=GBPUSD&limit=600')).json()).candles;
  const timestamp=Math.floor(Date.now()/1000);
  const layers=[
    {kind:'rectangle',label:'Rectangle 1',offset:-24,count:2,color:'#bc90e4'},
    {kind:'entry',label:'Entry Line',offset:-20,count:1,color:'#55d9b5'},
    {kind:'stop',label:'Stop Line',offset:-16,count:1,color:'#ff5c6a'},
  ].map(({kind,label,offset,count,color})=>({
    id:randomUUID(),kind,label,color,visible:true,locked:false,created_at:timestamp,updated_at:timestamp,
    anchors:bars.slice(offset,offset+count).map((bar:{time:number;close:number})=>({time:bar.time,price:bar.close.toFixed(5)})),
  }));
  expect((await request.post(endpoint,{data:{...version,items:layers}})).ok()).toBeTruthy();
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(()=>{
    for(const [key,value] of Object.entries({page:'terminal',source:'DEMO','forex-symbol':'GBPUSD','drawing-tool':'rectangle'}))
      localStorage.setItem('tradeforge.workspace.'+key,value);
  });
  await page.goto('/');
  await expect(page.locator('.primary-chart .chart-input')).toBeVisible();
  await page.getByRole('button',{name:'Drawing options',exact:true}).click();
  const toolbox=page.getByRole('region',{name:'Drawings'});
  const selectRectangle=toolbox.getByRole('button',{name:'Rectangle 1',exact:true});
  const hideEntry=toolbox.getByRole('button',{name:'Hide layer Entry Line',exact:true});
  const stopLine=toolbox.getByRole('button',{name:'Stop Line',exact:true});
  const undo=toolbox.getByRole('button',{name:'Undo drawing edit',exact:true});
  await selectRectangle.click();
  await expect(selectRectangle).toHaveAttribute('aria-pressed','true');
  await selectRectangle.press('Space');
  await expect(selectRectangle).toHaveAttribute('aria-pressed','false');
  await selectRectangle.press('Enter');
  await expect(selectRectangle).toHaveAttribute('aria-pressed','true');
  await expect(toolbox.getByRole('list')).toHaveCSS('scrollbar-width','none');
  await hideEntry.click();
  await expect(toolbox.getByRole('button',{name:'Show layer Entry Line',exact:true})).toBeVisible();
  await undo.click();
  await expect(hideEntry).toBeVisible();
  await toolbox.getByRole('button',{name:'Delete layer Stop Line',exact:true}).click();
  await expect(stopLine).toHaveCount(0);
  await undo.click();
  await expect(stopLine).toBeVisible();

  const picker=page.getByLabel('Choose drawing tool');
  await picker.click();
  await page.getByRole('group',{name:'Trade levels'}).getByRole('button',{name:'Draw Entry line',exact:true}).click();
  await picker.click();
  const menu=page.getByRole('group',{name:'Drawing tools',exact:true});
  await expect(menu.getByRole('group',{name:'Annotate'})).toBeVisible();
  await expect(menu.getByRole('group',{name:'Zones'})).toBeVisible();
  const annotation=menu.getByRole('button',{name:'Draw Text',exact:true});
  expect(await annotation.evaluate(node=>{
    const {left,top,width,height}=node.getBoundingClientRect();
    return node.contains(document.elementFromPoint(left+width/2,top+height/2));
  })).toBeTruthy();
  await expect(menu.getByRole('button',{name:'Draw Entry line',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.screenshot({path:info.outputPath('drawing-tools-and-layers.png')});
  await expect(menu).toHaveCSS('scrollbar-width','none');
  await menu.hover();
  await page.mouse.wheel(0,400);
  await expect.poll(()=>menu.evaluate(element=>element.scrollTop)).toBeGreaterThan(0);
});
