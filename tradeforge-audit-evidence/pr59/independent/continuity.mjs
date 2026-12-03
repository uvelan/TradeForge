import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { expect } from '../../../frontend/node_modules/@playwright/test/index.mjs';
import { installProbe } from '../../../frontend/e2e/workspace-probe.ts';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
const mode=process.argv[2]??'after';
const output=process.argv[3];
if(output)mkdirSync(output,{recursive:true});
const browser=await chromium.launch();
const page=await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});
await installProbe(page);
await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.source','DUKASCOPY_SAVED'));
const button=(name,scope=page)=>scope.getByRole('button',{name,exact:true});
const choose=(name,scope=page)=>scope.getByRole('combobox',{name,exact:true});
const tab=name=>page.getByRole('tab',{name,exact:true});
const replay=page.getByRole('region',{name:'Historical replay'});
const second=page.getByRole('region',{name:'Chart view 2',exact:true});
const report=[];
const replayLoads=[];
page.on('request',request=>{
  const url=new URL(request.url());
  if(/\/replay\/sessions\/(?:[a-f0-9]{64})$/.test(url.pathname)||request.method()==='POST'&&url.pathname.endsWith('/replay/sessions')){
    replayLoads.push([request.method(),url.pathname]);
  }
});
const stamp=hm=>Date.parse('2026-11-13T'+hm+':00Z')/1000;
const chartSelectors=['.primary-chart .chart-input','.secondary-chart .chart-input'];
const record=(name,value)=>{
  report.push({name,...value});
  if(output)writeFileSync(join(output,mode+'-continuity.json'),JSON.stringify(report,null,2));
};
const shot=async name=>{if(output)await page.screenshot({path:join(output,mode+'-'+name+'.png')});};
const capture=async()=>{
  const chart=await page.evaluate(selectors=>({
    mounts:[window.workspaceProbe.created,window.workspaceProbe.disposed],
    charts:selectors.map(s=>({range:window.workspaceProbe.range(s),
      candles:window.workspaceProbe.series(s).flat().filter(x=>x.type==='Candlestick').map(x=>[x.title,x.data.length,x.data.at(-1)?.time])})),
  }),chartSelectors);
  const option=choose('Inspection pane');
  const slider=page.getByRole('slider',{name:'Inspect candle',exact:true});
  return {chart,replay:await replay.locator('output').isVisible()?await replay.locator('output').innerText():null,
    pane:await option.isVisible()?await option.inputValue():null,
    candle:await slider.isVisible()?await slider.getAttribute('aria-valuetext'):null,
    draft:await button('Cancel level selection').isVisible(),
    levels:await page.locator('summary').filter({hasText:/Horizontal levels/}).allTextContents()};
};
const freeze=async()=>{
  const date='2026-11-13';
  for(const [name,value] of [['From UTC',date],['From time (UTC)','12:00'],['Until UTC (exclusive)',date],['Until time (UTC)','15:00']]){
    await page.getByLabel(name,{exact:true}).fill(value);
  }
  await button('Load saved range').click();
  const response=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
  await button('Freeze range for replay').click();
  const frozen=await response;
  expect(frozen.status(),await frozen.text()).toBe(201);
  const session=await frozen.json();
  expect(session.market.price_basis).toBe('BID');
  expect(session.views['2'].symbol).toBe('GBPUSD');
  expect(session.views.comparison.symbol).toBe('GBPUSD');
  const hm='13:25';
  await replay.getByLabel('Jump to UTC',{exact:true}).fill(date+'T'+hm);
  await button('Seek',replay).click();
  await expect(replay.locator('output')).toContainText(hm+':00.000Z');
  const pane=choose('Inspection pane');
  await pane.selectOption('2');
  await page.getByRole('slider',{name:'Inspect candle',exact:true}).press('ArrowLeft');
  await expect.poll(()=>page.evaluate(s=>window.workspaceProbe.series(s).flat().some(x=>x.type==='Candlestick'&&x.data.length),chartSelectors[1])).toBe(true);
  await page.evaluate(([selectors,from,to])=>selectors.forEach(selector=>window.workspaceProbe.viewRange(from,to,selector)),[chartSelectors,stamp('12:35'),stamp('13:25')]);
  await expect.poll(()=>page.evaluate(selectors=>selectors.map(selector=>window.workspaceProbe.range(selector)),chartSelectors)).toEqual([{from:7,to:16},{from:7,to:16}]);
  return session.id;
};
try{
  await page.goto('http://127.0.0.1:4508/?timezone=UTC');
  await button('Market Terminal').click();
  await choose('Market data source').selectOption('DUKASCOPY_SAVED');
  await choose('SMT comparison').selectOption('GBPUSD');
  await choose('Chart layout').selectOption('2');
  await choose('View 2 instrument',second).selectOption('GBPUSD');
  await choose('View 2 timeframe',second).selectOption('M5');
  let session;
  for(const [index,name] of ['Evidence & SMT Matrix','Watchlist & Order Book','Trade Journal & Analytics'].entries()){
    if(mode==='before'||index===0)session=await freeze();
    if(index===0 && mode==='after'){
      await choose('Inspection pane').selectOption('primary');
      const plot=page.locator(chartSelectors[0]);
      const point=await page.evaluate(selector=>window.workspaceProbe.drawingPoint(selector,.60,.45),chartSelectors[0]);
      const rangeBefore=await page.evaluate(selector=>window.workspaceProbe.range(selector),chartSelectors[0]);
      await page.mouse.move(point.x,point.y);
      await page.mouse.wheel(0,-300);
      await expect.poll(()=>page.evaluate(selector=>window.workspaceProbe.range(selector),chartSelectors[0])).not.toEqual(rangeBefore);
      await page.mouse.move(point.x,point.y);
      await page.mouse.down();
      await page.mouse.move(point.x+60,point.y,{steps:5});
      await page.mouse.up();
      await plot.focus();
      await page.keyboard.press('Alt+h');
      await page.mouse.click(point.x,point.y);
      await expect(page.locator('summary').filter({hasText:/Horizontal levels/})).toContainText('(1)');
      await choose('Inspection pane').selectOption('2');
      await page.getByRole('slider',{name:'Inspect candle',exact:true}).press('ArrowLeft');
    }
    const before=await capture();
    const requestsBefore=replayLoads.length;

    if(index===0)await shot('chart');
    await tab(name).click();
    await expect(tab(name)).toHaveAttribute('aria-selected','true');
    const chartHidden=!(await page.getByRole('region',{name:'Primary chart',exact:true}).isVisible());
    const hiddenSizes=await page.evaluate(selectors=>selectors.map(s=>document.querySelector(s)?.getBoundingClientRect().width??null),chartSelectors);
    if(mode==='after'){
      await expect(page.getByText('Layout',{exact:true})).not.toBeVisible();
      await page.locator('#workspace-content').focus();
    }
    const keys=mode==='before'?['Alt+h','ArrowRight','ArrowLeft','f','e']:['Alt+h','Shift+ArrowRight','Space','f','e','Escape'];
    for(const key of keys)await page.keyboard.press(key);
    if(mode==='after')await page.waitForTimeout(900);
    await tab('Terminal (Chart & Orders)').click();
    await expect(tab('Terminal (Chart & Orders)')).toHaveAttribute('aria-selected','true');
    if(mode==='after')await expect(replay.locator('output')).toHaveText(before.replay);
    const after=await capture();
    record(name,{session,before,after,chartHidden,hiddenSizes,replayLoads:replayLoads.slice(requestsBefore)});
    if(mode==='before'){
      expect(after.replay).toBeNull();
      expect(after.chart.mounts[1]).toBeGreaterThan(before.chart.mounts[1]);
    }else{
      expect(after).toEqual(before);
      expect(replayLoads).toHaveLength(requestsBefore);
      expect(hiddenSizes).toEqual([0,0]);
    }
  }
  if(mode==='after'){
    const prior=await replay.locator('output').innerText();
    await button('Next candle',replay).click();
    await expect(replay.locator('output')).toContainText('13:30:00.000Z');
    await button('Previous candle',replay).click();
    await expect(replay.locator('output')).toHaveText(prior);
    record('step',{prior,after:await replay.locator('output').innerText()});
    await choose('Inspection pane').selectOption('primary');
    await button('Select plan levels').click();
    const point=await page.evaluate(selector=>window.workspaceProbe.drawingPoint(selector,.7,.4),chartSelectors[0]);
    await page.mouse.click(point.x,point.y);
    await expect(page.getByText('Click primary price for stop',{exact:true})).toBeVisible();

    await choose('Speed',replay).selectOption('0.5');
    await button('Play',replay).click();
    await expect(button('Pause',replay)).toBeVisible();
    await tab('Trade Journal & Analytics').click();
    await page.waitForTimeout(1700);
    await tab('Terminal (Chart & Orders)').click();
    await expect(replay.locator('output')).toHaveText(prior);
    await expect(button('Play',replay)).toBeVisible();
    await expect(page.getByText('Click primary price for stop',{exact:true})).toBeVisible();
    record('active playback pauses off-tab',{cutoff:prior,draft:await button('Cancel level selection').isVisible()});
    await shot('continued');
    await tab('Watchlist & Order Book').click();
    const explicit=button('Open chart');
    await explicit.click({timeout:10000});
    await expect(tab('Terminal (Chart & Orders)')).toHaveAttribute('aria-selected','true');
    await expect(choose('Market data source')).toHaveValue('MT5');
    await expect(replay).toHaveCount(0);
    record('explicit Open chart',{source:await choose('Market data source').inputValue(),replay:await replay.count()});
  }
  console.log('PASS',mode,browser.version());
}catch(e){
  record('error',{message:String(e)});
  await shot('failure').catch(()=>{});
  throw e;
}finally{await browser.close();}


