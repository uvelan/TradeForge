import {expect,test,type Page} from '@playwright/test';

const route = '**/api/markets/methods/indicator-demo?*';

async function lesson(page:Page,id:string){
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const dialog = page.getByRole('dialog',{name:'Methods and Strategies'});
  await dialog.getByLabel('Search methods').fill(id);
  await dialog.locator('.cu-entry .ml-row').filter({hasText:id}).first().click();
  const open = dialog.getByText('Play indicator chart',{exact:true});
  await expect(open).toBeVisible();
  const panel = dialog.getByRole('region',{name:'Synthetic indicator chart'});
  return {
    dialog,open,panel,
    press:(name:string)=>panel.getByRole('button',{name,exact:true}).click(),
    image:panel.getByRole('img'),
    exact:panel.getByText('Exact chart values',{exact:true}),
    slider:panel.getByRole('slider',{name:'Inspect candle'}),
  };
}

test('only the opened lesson fetches a chart and rewinding removes later values',async({page},info)=>{
  const requests:URL[] = [];
  page.on('request',r=>{
    if(r.url().includes('/methods/indicator-demo?')) requests.push(new URL(r.url()));
  });
  const {dialog,panel,open,press,image,slider,exact} = await lesson(page,'indicator.sma');
  await expect(panel).toHaveCount(0);
  expect(requests).toHaveLength(0);
  await open.click();
  await expect(image).toHaveAccessibleName(/^10 synthetic candles/);
  await expect(panel).toContainText('Cutoff 2026-07-06 00:10:00 UTC');
  await press('Next chart step');
  await expect(image).toHaveAccessibleName(/^19 synthetic candles/);
  await expect(panel).not.toContainText('SMA 101');
  await press('Next chart step');
  await expect(panel).toContainText('SMA 101');
  await expect(slider).toHaveValue('20');
  await slider.press('ArrowLeft');
  await expect(panel).toContainText('SMA —');
  await slider.press('End');
  await expect(panel).toContainText('SMA 101');
  await exact.click();
  const table = panel.getByRole('table');
  await expect(table.getByRole('row')).toHaveCount(21);
  const row = table.getByRole('row',{name:/00:19:00/});
  await expect(row.getByRole('cell')).toHaveText(['119','121','119','120','101','—']);
  await exact.click();
  await page.setViewportSize({width:1180,height:1070});
  await open.evaluate(el=>el.scrollIntoView({block:'start'}));
  await dialog.evaluate(el=>el.scrollTop-=95);
  await dialog.screenshot({path:info.outputPath('sma-worked.png')});
  await press('Next chart step');
  await expect(image).toHaveAccessibleName(/^23 synthetic candles/);
  await press('Previous chart step');
  await expect(image).toHaveAccessibleName(/^20 synthetic candles/);
  await press('Restart chart');
  await expect(image).toHaveAccessibleName(/^10 synthetic candles/);
  await expect(panel).not.toContainText('SMA 101');
  expect([...new Set(requests.map(r=>r.searchParams.get('step')))]).toEqual(['0','1','2','3']);
  for(const url of requests){
    expect(url.searchParams.get('id')).toBe('indicator.sma');
    expect(url.searchParams.get('revision')).toMatch(/^[a-f0-9]{64}$/);
  }
  await open.click();
  await expect(panel).toHaveCount(0);
});

test('mobile oscillator keeps an independent scale and a shared candle cursor',async({page},info)=>{
  const {dialog,panel,open,press,image,slider,exact} = await lesson(page,'indicator.rsi');
  await page.setViewportSize({width:375,height:800});
  await open.click();
  await press('Next chart step');
  await press('Next chart step');
  await expect(image).toHaveAccessibleName(/15 synthetic candles with separate indicator pane/);
  await expect(panel).toContainText('RSI 75');
  await open.evaluate(el=>el.scrollIntoView({block:'start'}));
  await dialog.evaluate(el=>el.scrollTop-=82);
  await dialog.screenshot({path:info.outputPath('rsi-mobile.png')});
  await slider.press('Home');
  await expect(panel).toContainText('RSI —');
  await exact.click();
  await expect(panel.getByRole('cell',{name:'75',exact:true})).toHaveCount(1);
  expect(await dialog.evaluate(d=>d.scrollWidth-d.clientWidth)).toBeLessThanOrEqual(1);
});

test('event labels follow their confirmation bar in both directions',async({page})=>{
  const {panel,open,press,image} = await lesson(page,'indicator.fair_value_gap');
  await open.click();
  await expect(image).toHaveAccessibleName(/^1 synthetic candle/);
  await press('Next chart step');
  await expect(image).toHaveAccessibleName(/^2 synthetic candles/);
  await expect(panel.getByRole('listitem')).toHaveCount(0);
  await press('Next chart step');
  await expect(panel.getByRole('listitem')).toHaveText(['Gap 101–103 · bar opened 00:02 UTC']);
  await press('Next chart step');
  await expect(panel.getByRole('listitem')).toHaveText([
    'Gap 101–103 · bar opened 00:02 UTC','25% covered · bar opened 00:03 UTC',
  ]);
  await press('Previous chart step');
  await expect(image).toHaveAccessibleName(/^3 synthetic candles/);
  await expect(panel).not.toContainText('25% covered');
});

test('rejected frames never retain a stale chart or display unverified text',async({page})=>{
  let change:Record<string,unknown> = {};
  await page.route(route,async intercepted=>{
    const response = await intercepted.fetch();
    await intercepted.fulfill({response,json:{...await response.json(),...change}});
  });
  const {panel,open,press,image} = await lesson(page,'indicator.midnight_open');
  await open.click();
  await expect(panel).toContainText('Cutoff 2026-07-06 04:00:00 UTC');
  await press('Next chart step');
  await expect(panel).toContainText('Cutoff 2026-07-06 04:05:00 UTC');
  await expect(panel).not.toContainText('NY midnight open');
  for(const invalid of [{id:'indicator.ema'},{revision:'stale'},{mode:'LIVE'},{order_authority:true},{cutoff:1},{step:3}]){
    change = {...invalid,caption:'Unverified caption'};
    await press('id' in invalid?'Next chart step':'Retry chart');
    await expect(panel.getByRole('alert')).toContainText('could not be verified');
    await expect(image).toHaveCount(0);
    await expect(panel).not.toContainText('Unverified caption');
  }
  change = {};
  await press('Retry chart');
  await expect(panel).toContainText('Cutoff 2026-07-06 04:05:08 UTC');
  await expect(panel).toContainText('NY midnight open 100');
});
