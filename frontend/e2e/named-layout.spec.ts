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
