import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';
import {randomUUID} from 'node:crypto';
for(const width of [1376,320,375,768,1440]){
 test('terminal working area at '+width,async({page},info)=>{
  await page.setViewportSize({width,height:768});
  await page.addInitScript(()=>{localStorage.setItem('tradeforge.workspace.page','terminal');localStorage.setItem('tradeforge.workspace.source','DEMO');});
  await page.goto('/');await expect(page.locator('.primary-chart canvas').first()).toBeVisible();await page.evaluate(()=>document.fonts.ready);
  await page.waitForFunction(()=>document.querySelector('.primary-chart .chart-input')!.clientWidth>0);
  const shortcuts=page.getByRole('toolbar',{name:'Drawing shortcuts'});
  for(const name of ['Trendline','Rectangle','Horizontal line']){
    const tool=shortcuts.getByRole('button',{name,exact:true});
    await expect(tool).toBeVisible();
    const hit=await tool.evaluate(el=>{
      const box=el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(box.x+box.width/2,box.y+box.height/2));
    });
    expect(hit).toBe(true);
  }
  const rectangle=shortcuts.getByRole('button',{name:'Rectangle',exact:true});
  await rectangle.click();
  await expect(rectangle).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('.primary-chart .drawing-prompt')).toBeVisible();
  await page.keyboard.press('Escape');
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
test('collapsed inspector gives the chart its full row and keeps the indicator selector inside its panel', async ({page}) => {
  await page.setViewportSize({width: 1024, height: 768});
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page', 'terminal');
    localStorage.setItem('tradeforge.workspace.source', 'DEMO');
  });
  await page.goto('/');
  await page.getByText('Layout', {exact:true}).click();
  await page.getByRole('checkbox', {name:'Show Evidence Inspector'}).uncheck();
  await page.keyboard.press('Escape');
  const grid = page.locator('.terminal-layout');
  const library = page.getByRole('region', {name:'Indicators & layers', exact:true});
  await expect(library.getByText('Indicator library',{exact:true})).toBeVisible();
  const bounds = (await grid.boundingBox())!;
  for (const selector of ['.terminal-chart-zone', '.terminal-action-strip', '.terminal-identity']) {
    const item = (await grid.locator(selector).boundingBox())!;
    expect(item.x).toBeCloseTo(bounds.x, 0);
    expect(item.width).toBeCloseTo(bounds.width, 0);
  }
  expect(await library.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await library.locator('.indicator-library > summary').click();
  await expect(library.getByLabel('Add indicator')).toBeVisible();
  expect(await library.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
});

test('layout popover dismisses by close button, Escape, and outside click', async ({page}) => {
  await page.setViewportSize({width:320,height:568});
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','terminal'));
  await page.goto('/');
  const trigger=page.getByRole('button',{name:'Layout',exact:true});
  const layout=page.getByRole('dialog',{name:'Workspace layout'});
  await trigger.click();
  const bounds=(await layout.boundingBox())!;
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x+bounds.width).toBeLessThanOrEqual(320);
  await layout.getByRole('button',{name:'Close layout'}).click();
  await expect(layout).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.press('Enter');
  await layout.getByLabel('Show Drawing toolbar').focus();
  await page.keyboard.press('Escape');
  await expect(layout).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await expect(layout).toBeVisible();
  await page.mouse.click(2,100);
  await expect(layout).toBeHidden();
});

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
  test('inspector manages layers and the toolbar starts drawings at '+width, async ({page}, info)=>{
    await page.setViewportSize({width,height:850});
    await page.addInitScript(()=>{
      localStorage.setItem('tradeforge.workspace.page','terminal');
      localStorage.setItem('tradeforge.workspace.source','DEMO');
    });
    await page.goto('/');
    const plot=page.locator('.primary-chart .chart-input');
    await expect(plot).toBeVisible();
    await page.getByRole('button',{name:'Drawing layers',exact:true}).click();
    const toolbox=page.getByRole('complementary',{name:'Chart workspace inspector'}).getByRole('region',{name:'Drawings'});
    const summary=toolbox.locator('.inspector-settings > summary');
    const scrollPane=width<801?page.getByRole('complementary',{name:'Chart workspace inspector'}):page.getByRole('region',{name:'Inspector',exact:true});
    await expect(scrollPane).toHaveCSS('scrollbar-width','none');
    const settings=toolbox.getByRole('dialog',{name:'Drawing layers settings'});
    await expect(settings).toBeVisible();
    await expect(settings.getByLabel('Snap to wick')).toBeVisible();
    await expect(toolbox.getByRole('combobox')).toHaveCount(0);
    await expect(toolbox.getByRole('button',{name:'Draw',exact:true})).toHaveCount(0);
    await expect(page.locator('.terminal-chart-zone .terminal-drawing-tools')).toHaveCount(0);
    if(width<801)await expect(page.getByRole('dialog',{name:'Inspector'})).toBeVisible();
    else await expect(page.getByRole('dialog',{name:'Inspector'})).toHaveCount(0);
    expect(await toolbox.evaluate(node=>node.scrollWidth)).toBeLessThanOrEqual(await toolbox.evaluate(node=>node.clientWidth));
    const nav=page.getByRole('navigation',{name:'Inspector views'});
    const navBounds=await nav.boundingBox();
    const summaryBounds=await summary.boundingBox();
    expect(summaryBounds!.y).toBeGreaterThanOrEqual(navBounds!.y+navBounds!.height);
    await page.screenshot({path:info.outputPath('drawing-sidebar.png')});
    await settings.getByRole('button',{name:'Close Drawing layers settings'}).click();
    await expect(summary).toBeFocused();
    await expect(settings).toBeHidden();
    await page.getByRole('navigation',{name:'Inspector views'}).getByRole('button',{name:'Evidence',exact:true}).click();
    const evidence=page.getByRole('dialog',{name:'Evidence settings'});
    await expect(evidence.getByLabel('SMT comparison')).toBeVisible();
    if(width>=801){
      const before=await evidence.boundingBox();
      const dock=await page.locator('.workspace-side-panels').boundingBox();
      expect(before!.x).toBeGreaterThanOrEqual(dock!.x-1);
      expect(before!.x+before!.width).toBeLessThanOrEqual(dock!.x+dock!.width+1);
      await evidence.locator('.indicator-titlebar').press('ArrowLeft');
      expect((await evidence.boundingBox())!.x).toBeLessThan(before!.x);
      const popup=page.waitForEvent('popup');
      await evidence.getByRole('button',{name:'Open in separate window'}).click();
      const window=await popup;
      await window.getByLabel('SMT comparison').selectOption('GBPUSD');
      const close=window.getByRole('button',{name:'Close Evidence settings'});
      // React closes this window during the click. Chromium can discard the
      // action reply, so independently witness the trusted event in the opener.
      await close.evaluate(button=>button.addEventListener('click',event=>{
        if(event.isTrusted)button.ownerDocument.defaultView!.opener.document.documentElement.dataset.evidenceClose='clicked';
      },{capture:true,once:true}));
      await Promise.all([
        window.waitForEvent('close',{timeout:5000}),
        close.click().catch(error=>{
          if(!String(error).includes('Target page, context or browser has been closed'))throw error;
        }),
      ]);
      await expect(page.locator('html')).toHaveAttribute('data-evidence-close','clicked');
      await expect(page.locator('#terminal-evidence summary').first()).toContainText('GBPUSD');
    }else await evidence.getByRole('button',{name:'Close Evidence settings'}).click();
    if(width<801)await page.getByRole('button',{name:'Close Inspector'}).click();
    const draw=page.getByRole('toolbar',{name:'Chart drawing tools'}).getByRole('button',{name:'Draw',exact:true});
    await expect(draw).toBeEnabled();
    await draw.press('Enter');
    await expect(plot).toBeFocused();
    await expect(page.getByRole('dialog',{name:'Inspector'})).toHaveCount(0);
    await expect(page.locator('.primary-chart .drawing-prompt')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator('.primary-chart .drawing-prompt')).toHaveCount(0);
  });
}

test('Depth, Provenance and Journal open movable details from their rows and shortcuts',async({page})=>{
  await page.setViewportSize({width:1440,height:850});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','MT5');
  });
  await page.route('**/market/mt5/depth?*',route=>route.fulfill({json:{
    supported:true,bids:[],asks:[],digits:5,as_of:'2026-12-04T09:00:00Z',
  }}));
  await page.goto('/');
  const nav=page.getByRole('navigation',{name:'Inspector views'});
  for(const name of ['Depth','Provenance','Journal']){
    const row=page.locator('#terminal-'+name.toLowerCase()+' .inspector-settings > summary');
    const popup=page.getByRole('dialog',{name:name+' settings',exact:true});
    await expect(popup).toBeHidden();
    await row.click();
    await expect(popup).toBeVisible();
    if(name==='Depth')await expect(popup.getByRole('button',{name:'Refresh depth'})).toBeVisible();
    if(name==='Provenance')await expect(popup.getByText(/Candle evidence · MT5/)).toBeVisible();
    if(name==='Journal')await expect(popup.getByText('No journal entries with a chart capture.')).toBeVisible();
    const before=(await popup.boundingBox())!;
    const grip=(await popup.locator('.indicator-titlebar').boundingBox())!;
    await page.mouse.move(grip.x+10,grip.y+10);
    await page.mouse.down();
    await page.mouse.move(grip.x-30,grip.y-20);
    await page.mouse.up();
    expect((await popup.boundingBox())!.x).toBeCloseTo(before.x-40,0);
    await popup.getByRole('button',{name:'Close '+name+' settings'}).click();
    await expect(row).toBeFocused();
    await nav.getByRole('button',{name,exact:true}).click();
    await expect(popup).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(popup).toBeHidden();
  }
});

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
  await page.getByRole('button',{name:'Drawing layers',exact:true}).click();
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

for (const width of [390, 1440]) {
  test('Watchlist is a standalone panel with independent visibility at '+width, async ({page}) => {
    await page.setViewportSize({width, height: 850});
    await page.addInitScript(() => {
      localStorage.setItem('tradeforge.workspace.page', 'terminal');
      localStorage.setItem('tradeforge.workspace.source', 'DEMO');
    });
    await page.goto('/');
    const layout = page.getByRole('button', {name: 'Layout', exact: true});
    const toggle = page.getByRole('checkbox', {name: 'Show Watchlist'});
    const inspector = page.getByRole('complementary', {name: 'Chart workspace inspector'});
    const panel = page.getByRole('region', {name:'Watchlist panel'});
    async function verifyInspector(shown: boolean) {
      await expect(inspector.locator('#terminal-watchlist')).toHaveCount(0);
      await expect(inspector.getByRole('button', {name:'Watchlist',exact:true})).toHaveCount(0);
      if(shown)await expect(panel.locator('.watch-row').first()).toBeVisible();
      else await expect(page.locator('#terminal-watchlist')).toBeHidden();
    }
    await verifyInspector(true);
    await layout.click();
    await toggle.uncheck();
    await page.getByRole('button', {name: 'Close layout'}).click();
    await verifyInspector(false);
    await page.reload();
    await verifyInspector(false);
    await layout.click();
    await expect(toggle).not.toBeChecked();
    await toggle.check();
    await page.getByRole('button', {name: 'Close layout'}).click();
    await verifyInspector(true);
  });
}

test('opening Layout dismisses the drawing picker and hiding the toolbar keeps layers available', async ({page}) => {
  await page.setViewportSize({width:1440,height:850});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
  });
  await page.goto('/');
  const picker=page.getByLabel('Choose drawing tool');
  const layout=page.getByRole('button',{name:'Layout',exact:true});
  await picker.click();
  await expect(page.getByRole('button',{name:'Draw Rectangle',exact:true})).toBeVisible();
  await layout.click();
  await expect(page.locator('.rail-picker')).not.toHaveAttribute('open','');
  await page.getByLabel('Show Drawing toolbar').uncheck();
  await page.getByRole('button',{name:'Close layout'}).click();
  await expect(picker).toBeHidden();
  await page.getByRole('navigation',{name:'Inspector views'}).getByRole('button',{name:'Drawings'}).click();
  const settings = page.getByRole('dialog',{name:'Drawing layers settings'});
  await expect(settings.getByRole('button',{name:'Open in separate window'})).toBeFocused();
  await expect(settings.getByRole('button',{name:'Undo drawing edit'})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#terminal-drawings .inspector-settings > summary')).toBeFocused();
});

test('workspace panels minimize, restore, close, dock and persist individually',async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(()=>{localStorage.setItem('tradeforge.workspace.page','terminal');localStorage.setItem('tradeforge.workspace.source','DEMO');});
  await page.goto('/');
  const layout=page.getByRole('button',{name:'Layout',exact:true});
  const chart=page.getByRole('region',{name:'Primary chart',exact:true});
  for(const name of ['Sessions','Indicators','Bar Replay','Watchlist','Evidence Inspector','Toolbar','Drawing toolbar']){
    const minimize=page.getByRole('button',{name:'Minimize '+name,exact:true});
    await minimize.click();
    await expect(minimize).toBeHidden();
    await page.getByRole('button',{name:'Restore '+name,exact:true}).click();
    await page.getByRole('button',{name:'Close '+name,exact:true}).click();
    await layout.click();
    const toggle=page.getByRole('checkbox',{name:'Show '+name,exact:true});
    await expect(toggle).not.toBeChecked();
    await toggle.check();
    await page.getByRole('button',{name:'Close layout'}).click();
    await expect(minimize).toBeVisible();
    await expect(chart).toBeVisible();
  }
  await layout.click();
  await page.getByRole('checkbox',{name:'Show Evidence Inspector'}).uncheck();
  await page.getByRole('button',{name:'Close layout'}).click();
  await page.getByRole('button',{name:'Inspect evidence',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Inspector',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Close Inspector',exact:true}).click();
  await layout.click();
  await page.getByLabel('Sessions position',{exact:true}).selectOption('side');
  await page.getByLabel('Evidence Inspector position',{exact:true}).selectOption('bottom');
  await page.getByRole('button',{name:'Close layout'}).click();
  await expect(page.locator('.workspace-side-panels .tile-sessions')).toBeVisible();
  await expect(page.locator('.workspace-bottom-panels .tile-inspector')).toBeVisible();
  await page.getByRole('button',{name:'Minimize Indicators',exact:true}).click();
  await page.getByRole('button',{name:'Close Watchlist',exact:true}).click();
  await page.reload();
  await expect(page.locator('.workspace-side-panels .tile-sessions')).toBeVisible();
  await expect(page.getByRole('button',{name:'Restore Indicators',exact:true})).toBeVisible();
  await expect(page.locator('#terminal-watchlist')).toBeHidden();
  await layout.click();
  await page.getByRole('button',{name:'Reset layout'}).click();
  await page.getByRole('button',{name:'Close layout'}).click();
  await expect(page.locator('.workspace-side-panels .tile-inspector')).toBeVisible();
  await expect(page.locator('#terminal-watchlist')).toBeVisible();
});
