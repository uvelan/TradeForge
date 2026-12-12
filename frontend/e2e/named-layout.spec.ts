import {expect,test} from '@playwright/test';

test('a restored four-pane layout keeps independent studies, colours and linking',async({page})=>{
  const original:Record<string,string>={
    page:'settings','chart-views':'4','forex-symbol':'EURUSD','view-2-symbol':'GBPUSD','view-3-symbol':'USDJPY','view-4-symbol':'XAUUSD',
    timeframe:'M5','secondary-timeframe':'H1','view-3-frame':'M15','view-4-frame':'D1',
    'link-range':'on','link-crosshair':'off','indicators-v1':'[{"id":"cci","period":"20"}]',
    'indicators-v1-view-2':'[{"id":"stochastic"}]','drawing-color-primary':'#55d9b5','drawing-color-2':'#c5a004',
  };
  await page.goto('/');
  await page.evaluate(settings=>{for(const [k,v] of Object.entries(settings))localStorage.setItem('tradeforge.workspace.'+k,v);},original);
  await page.reload();
  await page.getByLabel('Preset name').fill('London four');
  await page.getByRole('button',{name:'Save current workspace'}).click();
  await page.evaluate(()=>{localStorage.setItem('tradeforge.workspace.indicators-v1-view-2','[]');
    localStorage.setItem('tradeforge.workspace.indicators-v1-view-3','[{"id":"cci"}]');
    localStorage.setItem('tradeforge.workspace.drawing-color-2','#111111');
    localStorage.setItem('tradeforge.workspace.chart-views','1');});
  await page.reload();
  page.once('dialog',dialog=>dialog.accept());
  await page.getByRole('button',{name:'Restore',exact:true}).click();
  await expect.poll(()=>page.evaluate(()=>localStorage.getItem('tradeforge.workspace.chart-views'))).toBe('4');
  for(const [key,value] of Object.entries({...original,'indicators-v1-view-3':'[]'})){
    expect(await page.evaluate(k=>localStorage.getItem('tradeforge.workspace.'+k),key)).toBe(value);
  }
});

test('captures and resets density and panel preferences while accepting older presets',async({page})=>{
  await page.goto('/');
  const navigate=(name:string)=>page.locator('.sidebar').getByRole('button',{name,exact:true}).click();
  const density=page.locator('select').filter({has:page.locator('option[value=comfortable]')});
  const layout=page.getByRole('button',{name:'Layout',exact:true});
  await navigate('Market Terminal');
  await layout.click();
  await page.getByRole('button',{name:'Dock inspector left'}).click();
  await page.getByLabel('Evidence Inspector size',{exact:true}).selectOption('380');
  await layout.press('Escape');
  await navigate('Settings');
  await density.selectOption('comfortable');
  await page.getByLabel('Preset name',{exact:true}).fill('Desktop review');
  await page.getByRole('button',{name:'Save current workspace',exact:true}).click();

  page.once('dialog',dialog=>dialog.accept());
  await page.getByRole('button',{name:'Restore default preferences',exact:true}).click();
  await expect(density).toHaveValue('compact');
  await navigate('Market Terminal');
  await layout.click();
  await expect(page.getByRole('button',{name:'Dock inspector right'})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByLabel('Evidence Inspector size',{exact:true})).toHaveValue('auto');
  await layout.press('Escape');
  await navigate('Settings');

  page.once('dialog',dialog=>dialog.accept());
  await page.getByRole('button',{name:'Restore',exact:true}).click();
  await expect(density).toHaveValue('comfortable');
  await navigate('Market Terminal');
  await layout.click();
  await expect(page.getByRole('button',{name:'Dock inspector left'})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByLabel('Evidence Inspector size',{exact:true})).toHaveValue('380');
  await layout.press('Escape');
  await navigate('Settings');

  await page.getByLabel('Import preset JSON',{exact:true}).setInputFiles({
    name:'legacy.json', mimeType:'application/json',
    buffer:Buffer.from(JSON.stringify({version:1,name:'Legacy layout',preferences:{timezone:'UTC'}})),
  });
  const legacy=page.locator('.research-controls').filter({has:page.getByText('Legacy layout',{exact:true})});
  page.once('dialog',dialog=>dialog.accept());
  await legacy.getByRole('button',{name:'Restore',exact:true}).click();
  await expect(page.locator('.timezone-picker select')).toHaveValue('UTC');
  await expect(density).toHaveValue('comfortable');
});

for(const [width,height] of [[1440,900],[1366,768]])test(`Layout actions and all four charts fit at ${width}×${height}`,async({page})=>{
  await page.setViewportSize({width,height});
  await page.goto('/');
  await page.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
  await page.getByLabel('Market data source',{exact:true}).selectOption('DEMO');
  await page.getByLabel('Chart layout',{exact:true}).selectOption('4');
  const charts=page.locator('.terminal-chart-columns .chart-input');
  await expect(charts).toHaveCount(4);
  for(const chart of await charts.all()){
    await expect.poll(()=>chart.evaluate(el=>{
      const rect=el.getBoundingClientRect(), clip=el.closest('.terminal-chart-columns')!.getBoundingClientRect();
      const plot=[...el.querySelectorAll('canvas')].map(canvas=>canvas.getBoundingClientRect())
        .find(canvas=>canvas.width>rect.width/2&&canvas.height>=100);
      if(!plot)return false;
      const hit=document.elementFromPoint(plot.left+plot.width/2,plot.top+plot.height/2);
      return plot.top>=clip.top&&plot.bottom<=clip.bottom+1&&el.contains(hit);
    })).toBe(true);
  }
  const layout=page.getByRole('button',{name:'Layout',exact:true});
  await layout.click();
  const buttons=page.getByRole('dialog',{name:'Workspace layout'}).getByRole('button');
  await expect(buttons).toHaveCount(4);
  for(const button of await buttons.all()){
    const box=await button.boundingBox();
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.y+box!.height).toBeLessThanOrEqual(height);
    await button.click({trial:true});
  }
  await layout.press('Escape');
  await expect(layout).toBeFocused();
});
