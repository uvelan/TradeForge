import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { writeFileSync } from 'node:fs';
const directory = new URL('./', import.meta.url);
const browser = await chromium.launch({headless:true});
const page=await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});
page.setDefaultTimeout(7000);
const button=(name,scope=page)=>scope.getByRole('button',{name,exact:true});
const combo=(name,scope=page)=>scope.getByRole('combobox',{name,exact:true});
const replay=page.getByRole('region',{name:'Historical replay'});
const layers=page.getByRole('dialog',{name:'Indicators & layers',exact:true});
const library=layers.locator('.indicator-library');
const main=page.getByRole('region',{name:'Primary chart',exact:true});
const shot=(name)=>page.screenshot({path:new URL(name+'.png',directory).pathname.replace(/^\/([A-Z]:)/i,'$1')});
const texts=(loc)=>loc.innerText().catch(()=>null);
const summary=(name)=>page.locator('summary').filter({hasText:name});
const runlog=[];
const log=(topic,value)=>{runlog.push({topic,value});writeFileSync(new URL('actions.json',directory),JSON.stringify(runlog,null,2));};
const wait=()=>page.waitForTimeout(290);
const requests=[];
page.on('response',r=>{if(r.url().includes('/research/api/'))requests.push([r.status(),r.request().method(),r.url()]);});
const checkpoints=['08:00','08:05','08:10','12:00','12:05','12:10','15:00','15:05','15:10'];
const seek=async(hm,day='2026-11-13')=>{
 await replay.getByLabel('Jump to UTC',{exact:true}).fill(day+'T'+hm);
 await button('Seek',replay).click();
 await replay.locator('output').getByText(day+'T'+hm,{exact:false}).waitFor().catch(async e=>{
  if(!(await texts(replay.locator('output'))).includes(day+'T'+hm))throw e;
 });
 await wait();
};
const openLayers=async()=>{
 if(!(await library.isVisible()))await button('Indicators & layers').click();
 if(await library.getAttribute('open')===null)await library.locator('summary').click();
};
const closeLayers=async()=>{
 const b=page.getByRole('button',{name:/Close Indicators/});
 if(await b.isVisible())await b.click();
 else await main.locator('.pane-label').click();
};
const inspect=async()=>{await wait();};
const add=async(id)=>{
 await openLayers();
 await combo('Add indicator',library).selectOption(id);
 await button('Enable indicator',library).click();
 await wait();
};
const load=async(day='2026-11-13',to='2026-11-13',fromHM='00:00',toHM='22:10')=>{
 await page.getByLabel('From UTC',{exact:true}).fill(day);
 await page.getByLabel('From time (UTC)',{exact:true}).fill(fromHM);
 await page.getByLabel('Until UTC (exclusive)',{exact:true}).fill(to);
 await page.getByLabel('Until time (UTC)',{exact:true}).fill(toHM);
 await button('Load saved range').click();
 await button('Bar replay').click({timeout:18000});
 await replay.locator('output').waitFor({timeout:18000});
};
try{
 await page.goto('http://127.0.0.1:4367/?timezone=UTC');
 const nav=button('Open navigation');
 if(await nav.isVisible())await nav.click();
 await button('Market Terminal').click();
 await combo('Market data source').selectOption('DUKASCOPY_SAVED');
 await button('M5').first().click();
 const compare=combo('SMT comparison');
 await compare.selectOption('none'); await wait();
 await load();
 await seek('12:10');
 await inspect();
 await page.evaluate(()=>window.scrollTo(0,0));
 await shot('clean-off-1440x900');
 await add('fair_value_gap');
 await closeLayers();
 await inspect();
 await page.evaluate(()=>window.scrollTo(0,0));
 await shot('clean-single-1440x900');
 await page.setViewportSize({width:1366,height:768});
 await wait();
 await shot('clean-single-1366x768');
 await button('Exit replay',replay).click();
 await compare.selectOption('GBPUSD'); await wait();
 await load(); await seek('12:10');
 const complete=await (await openLayers(),combo('Add indicator',library).locator('option').evaluateAll(options=>options.map(o=>[o.value,o.textContent])));
 for(const id of ['market_structure','liquidity_sweeps','order_blocks','candle_range_theory','stochastic','cci','ema']) {
  if(complete.some(([value])=>value===id)){try{await add(id);}catch(error){log(id,String(error));}}
 }
 await closeLayers();
 await inspect();
 await page.evaluate(()=>window.scrollTo(0,0));
 await shot('dense-repeat-1366x768');
 await page.setViewportSize({width:1440,height:900});
 await wait();
 await shot('dense-repeat-1440x900');
 log('capture complete',{browser:browser.version(),complete,requests});
} catch(error){
 log('error',{message:String(error),requests,body:(await page.locator('body').innerText()).slice(0,14000)});
 await shot('error');
 throw error;
} finally {await browser.close();}



