import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import { expect } from '../../frontend/node_modules/@playwright/test/index.mjs';
import { fileURLToPath } from 'node:url';

const browser=await chromium.launch({headless:true});
const context=await browser.newContext({viewport:{width:1440,height:900},timezoneId:'UTC'});
const page=await context.newPage();
await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.source','DUKASCOPY_SAVED'));
page.on('requestfailed',request=>{if(request.url().includes('/market/candles'))console.error(request.failure(),request.url());});
page.setDefaultTimeout(12000);
page.on('pageerror',error=>console.error('Browser page error',error));
const button=(name,scope=page)=>scope.getByRole('button',{name,exact:true});
const select=(name,scope=page)=>scope.getByRole('combobox',{name,exact:true});
const replay=page.getByRole('region',{name:'Historical replay'});
const chart=page.getByRole('region',{name:'Primary chart',exact:true});
const layers=page.getByRole('dialog',{name:'Indicators & layers',exact:true});
const library=layers.locator('.indicator-library');
const shot=name=>page.screenshot({path:fileURLToPath(new URL(name+'.png',import.meta.url))});
const seek=async hm=>{
  await replay.getByLabel('Jump to UTC',{exact:true}).fill('2026-11-13T'+hm);
  await button('Seek',replay).click();
  await expect(replay.locator('output')).toContainText('T'+hm+':00');
};
const start=async peer=>{
  await page.goto('http://127.0.0.1:4377/?timezone=UTC');
  await button('Market Terminal').click();
  await select('Market data source').selectOption('DUKASCOPY_SAVED');
  await button('M5').first().click();
  await select('SMT comparison').selectOption(peer);
  for(const [label,value] of Object.entries({'From UTC':'2026-11-13','From time (UTC)':'00:00',
      'Until UTC (exclusive)':'2026-11-13','Until time (UTC)':'22:10'})){
    await page.getByLabel(label,{exact:true}).fill(value);
  }
  await button('Load saved range').click();
  await button('Freeze range for replay').click({timeout:20000});
  await expect(replay.locator('output')).toBeVisible({timeout:65000});
};
const editLayers=async action=>{
  await button('Indicators & layers').click();
  await expect(library).toBeVisible();
  await action();
  await button('Close Indicators & layers').click();
};
const add=async ids=>editLayers(async()=>{
  for(const id of ids){
    await select('Add indicator',library).selectOption(id);
    await button('Enable indicator',library).click();
  }
});
const mode=process.argv[2];
try{
  if(mode==='dense'){
    await start('GBPUSD');
    await seek('12:10');
    await add(['fair_value_gap','market_structure','liquidity_sweeps','order_blocks','candle_range_theory','stochastic','cci','ema']);
    const slider=page.getByRole('slider',{name:'Inspect candle',exact:true});
    await slider.press('ArrowLeft');
    const legend=button('Chart legend',chart);
    const inspection=button('Overlay evidence',chart);
    const details=chart.getByRole('region',{name:'Overlay evidence',exact:true});
    for(const [width,height] of [[1440,900],[1366,768]]){
      await page.setViewportSize({width,height});
      await legend.click();
      await expect(chart.getByLabel('Chart data',{exact:true})).toHaveCount(0);
      await shot('dense-'+width+'x'+height);
      await inspection.focus();
      await page.keyboard.press('Enter');
      await expect(details).toBeVisible();
      const families=['Fair Value Gap','Market Structure','Liquidity','Order Block','Candle Range Theory'];
      const family=select('Layer',details);
      const annotation=select('Annotation',details);
      await expect.poll(async()=>family.locator('option').evaluateAll(items=>items.map(x=>x.value))).toEqual(expect.arrayContaining(families));
      await family.selectOption('');
      const atCandle=details.getByRole('checkbox',{name:'Selected candle'});
      await atCandle.check();
      await expect.poll(async()=>annotation.locator('option').evaluateAll(items=>new Set(items.map(x=>x.label.split(' · ')[0])).size)).toBeGreaterThan(1);
      await atCandle.uncheck();
      for(const name of families){
        await family.selectOption(name);
        await expect(annotation).toBeVisible();
        await expect(details.locator('dl')).toContainText(name);
        await expect(details.locator('dl')).toContainText('Available');
        await expect(details.locator('dl')).toContainText('Origin');
        await expect(details.locator('dl')).toContainText('Price');
      }
      await family.selectOption('Fair Value Gap');
      await expect(details.locator('dl')).toContainText('Middle candle');
      await shot('inspection-'+width+'x'+height);
      await family.focus();
      await page.keyboard.press('Escape');
      await expect(inspection).toBeFocused();
      await expect(details).toHaveCount(0);
      await legend.click();
    }
    await inspection.click();
    await select('Layer',details).selectOption('Fair Value Gap');
    await editLayers(()=>button('Disable Fair Value Gaps (FVG)',library).click());
    await expect(select('Layer',details)).toHaveValue('');
    await expect(select('Annotation',details)).toBeVisible();
  }
  if(mode==='smt'){
    await start('GBPUSD');
    const legend=chart.getByLabel('Chart data',{exact:true});
    for(const [forming,confirmed] of [['09:05','09:10'],['09:30','09:35']]){
      await seek(forming);
      await expect(legend).toContainText('1 candidate');
      await expect(legend).toContainText('unconfirmed markers hidden');
      await shot('smt-candidate-'+forming.replace(':',''));
      await button('Next candle',replay).click();
      await expect(replay.locator('output')).toContainText('T'+confirmed+':00');
      await expect(legend).toContainText('0 candidates');
      await expect(legend).not.toContainText('unconfirmed markers hidden');
      await button('Previous candle',replay).click();
      await expect(legend).toContainText('1 candidate');
    }
  }
  if(mode==='sessions'){
    await start('none');
    await add(['session_asia','session_london','session_new_york']);
    const strip=page.getByLabel('Session hours at chart time');
    for(const [name,from,to,end] of [['Asia','08:55','09:00','14:30'],['London','16:55','17:00','22:30'],['New York','21:55','22:00','03:30']]){
      const row=strip.locator('span').filter({hasText:name});
      await seek(from);
      await expect(row).toContainText(end+' IST');
      await expect(row).toContainText('In session');
      await seek(to);
      await expect(row).toContainText('Ended');
    }
    await seek('16:55');
    await editLayers(()=>library.locator('fieldset').filter({hasText:'London session range'}).getByLabel('End',{exact:true}).fill('16:00'));
    const london=strip.locator('span').filter({hasText:'London'});
    await expect(london).toContainText('13:30–22:30 IST');
    await expect(london).toContainText('Range indicator · 13:30–21:30 IST');
    await shot('session-override');
  }
  console.log('PASS',mode,browser.version());
}catch(error){
  await shot('failure-'+mode).catch(()=>{});
  console.error(await page.locator('body').innerText().then(x=>x.slice(-4000)).catch(()=>null));
  throw error;
}finally{
  await browser.close();
}



