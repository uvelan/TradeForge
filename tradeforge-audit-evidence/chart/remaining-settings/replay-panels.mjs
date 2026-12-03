import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { installProbe } from '../../../frontend/e2e/workspace-probe.ts';
const directory = new URL('./', import.meta.url);
const browser = await chromium.launch({headless:true});
const mode=process.argv[2];
const outputName=process.env.CHART_OBSERVE_OUTPUT??mode;
const page=await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});
page.setDefaultTimeout(7000); await installProbe(page);
await page.addInitScript(()=>{
 const primitives=new Set();
 window.auditMarkers=()=>[...primitives].flatMap(p=>p._internal_markers?.()??[]);
 const base=window.workspaceProbe.chart;
 window.workspaceProbe.chart=factory=>(...args)=>{
  const api=base(factory)(...args);
  const add=api.addSeries.bind(api);
  api.addSeries=(...inputs)=>{
   const series=add(...inputs);
   if(series.seriesType()!=='Candlestick')return series;
   const attach=series.attachPrimitive.bind(series),detach=series.detachPrimitive.bind(series);
   series.attachPrimitive=p=>{if(typeof p._internal_markers==='function')primitives.add(p);return attach(p);};
   series.detachPrimitive=p=>{primitives.delete(p);return detach(p);};
   return series;
  };
  return api;
 };
});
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
const log=(topic,value)=>{runlog.push({topic,value});writeFileSync(new URL(outputName+'-observations.json',directory),JSON.stringify(runlog,null,2));};
const wait=()=>page.waitForTimeout(Number(process.env.CHART_OBSERVE_DELAY ?? 340));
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


const reqs=[];
page.on('response',async response=>{
 if(!response.url().endsWith('/indicators/evaluate'))return;
 try{
  const {indicators,cutoff,timing_policy,symbol,timeframe}=response.request().postDataJSON();
  const value=await response.json();
  reqs.push({status:response.status(),indicators,cutoff,timing_policy,symbol,timeframe,value});
 }catch{}
});
const field=(label,root=library)=>['Start','End','Timezone'].includes(label)?root.getByLabel(label,{exact:true}):root.locator('label').filter({hasText:label}).locator('input, select');
const get=async f=>f.evaluate(e=>({value:e.type==='checkbox'?e.checked:e.value,placeholder:e.placeholder,min:e.min,max:e.max}));
const set=async(f,value)=>{
 if(typeof value==='boolean')await f.setChecked(value);
 else if(await f.evaluate(e=>e.tagName)==='SELECT')await f.selectOption(value);
 else await f.fill(String(value));
};
const cfg=async(values)=>{
 await openLayers();
 for(const [key,value] of Object.entries(values))await set(field(key),value);
 await closeLayers();await wait();
};
const packets=()=>reqs.at(-1);
const metrics=()=>{
 const {value,...input}=packets()??{};
 return {...input,detail:value?.detail,results:value?.results?.map(r=>({id:r.id,authority:r.analysis?.authority,timing:r.analysis?.timing_policy,parameters:r.analysis?.parameters,
   fields:Object.fromEntries(Object.entries(r).filter(([k,v])=>Array.isArray(v)||k.startsWith('current_')).map(([k,v])=>[k,Array.isArray(v)?{count:v.length,tail:v.slice(-2)}:{total:v?.total,items:v?.items?.slice(-2)}])),
   series:Object.fromEntries(Object.entries(r.series??{}).map(([k,v])=>[k,{count:v.length,tail:v.slice(-2)}])),
   warnings:r.warnings,coverage:r.coverage,context:r.context_configuration,rejections:r.rejections,continuity:r.continuity,quality:r.quality}))};
};
const draw=async()=>{
 const summary=await page.evaluate(()=>({markers:window.auditMarkers?.().map(x=>[x.text,x.time,x.price]),series:window.workspaceProbe.series('.primary-chart .chart-input').map(p=>p.map(s=>[s.title,s.data.length,s.data.at(-1)?.value]))}));
 const bytes=await main.screenshot();
 return {...summary,sha256:createHash('sha256').update(bytes).digest('hex')};
};
const change=async(id,label,value,{restore=true,shotName}={})=>{
 try{
  await openLayers();
  const f=field(label);
  const before=await get(f);
  await closeLayers();await wait();
  const base=metrics(),renderBefore=await draw(),start=reqs.length;
  await openLayers();await set(f,value);
  const after=await get(f);
  await closeLayers();await wait();
  if(shotName)await shot(shotName);
  const result=metrics(),renderAfter=await draw();
  log(id,{label,before,after,applied:value,base,result,sent:reqs.length-start,renderBefore,renderAfter});
  if(restore){await openLayers();await set(f,before.value);await closeLayers();await wait();}
 }catch(e){log(id,{label,applied:value,error:String(e)});await closeLayers().catch(()=>{});}
};
const family=async(id,params,rows)=>{
 await add(id);await closeLayers();await wait();
 await cfg(params);
 for(const row of rows)await change('SET-17.'+id+'.'+row[0],row[1],row[2],row[3]);
};
const disable=async id=>{
 await openLayers();
 await library.getByRole('button',{name:id,exact:typeof id==='string'}).click();
 await closeLayers();await wait();
};
const start=async()=>{
 await page.goto('http://127.0.0.1:4367/?timezone=UTC');
 const nav=button('Open navigation');
 if(await nav.isVisible())await nav.click();
 await button('Market Terminal').click();
 await combo('Market data source').selectOption('DUKASCOPY_SAVED');
 await button('M5').first().click();
 await combo('SMT comparison').selectOption('none');
 await load();await seek(mode==='structure'?'09:45':mode==='events'?'11:35':'12:10');
};


const wire=[];
let sessionId;
page.on('response',async r=>{
 const p=r.request();
 if(!r.url().includes('/replay/sessions')&&!r.url().includes('/indicators/smt')&&!r.url().includes('/indicators/signals'))return;
 try{
   const u=new URL(r.url());
   const result=await r.json();
   if(p.method()==='POST'&&u.pathname.endsWith('/replay/sessions')&&r.status()===201)sessionId=result.id;
   const body=p.method()==='POST'?p.postDataJSON():undefined;
   wire.push({route:u.pathname.split('/').at(-1),method:p.method(),status:r.status(),query:Object.fromEntries(u.searchParams),scope:body&&{
    period:body.period,alignment:body.alignment_bars,tolerance:body.tolerance_bps,confirmation:body.confirmation_bars,replay:body.replay,
    rules:body.smt_rules??body.signal_rules,calendar:body.primary?.calendar,cutoff:body.cutoff,
   },result:{id:result.id??result.receipt_id,cutoff:result.cutoff,view:result.view,symbol:result.symbol,total:result.total,
     selected:result.selected?.id??result.selected?.zone_id??result.selected?.range_id,reason:result.reason,
     status:result.status,events:result.events?.map(x=>[x.id,x.status??x.current_state,x.confirmed_at])?.slice(-7),detail:result.detail}});
 }catch{}
});
const compare=combo('SMT comparison');
const setup=async()=>{
 await page.goto('http://127.0.0.1:4367/?timezone=UTC');
 if(await button('Open navigation').isVisible())await button('Open navigation').click();
 await button('Market Terminal').click();
 await combo('Market data source').selectOption('DUKASCOPY_SAVED');
 await button('M5').first().click();
};
const select=(name)=>page.getByRole('combobox',{name:new RegExp('^'+name.replace(/[.*+?^{}()|[\]\\]/g,'\\$&'))});
const textInput=(name)=>page.getByLabel(name,{exact:true});
const storage=()=>page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>k.includes('replay-')||k.includes('smt-')||k.includes('analytical-timing'))));
const open=async label=>{
 const toggle=page.locator('summary').getByText(label,{exact:true});
 if(await toggle.locator('..').getAttribute('open')===null)await toggle.click();
 await wait();
};
const record=async(id,value,expectedLabel,articleName)=>{
 const f=select(expectedLabel);
 const before=await f.inputValue(), options=await f.locator('option').evaluateAll(o=>o.map(x=>[x.value,x.label]));
 const start=wire.length;
 await f.selectOption(value);
 await wait();
 log(id,{before,after:await f.inputValue(),options,receipt:articleName?await texts(page.getByRole('article',{name:articleName,exact:true})):null,wire:wire.slice(start),storage:await storage()});
};
const first=async(name)=>{const f=select(name);await f.locator('option:not([value=""]):not([disabled])').first().waitFor({state:'attached'});return await f.locator('option:not([value=""]):not([disabled])').first().getAttribute('value');};
const smtFamily=page.getByRole('region',{name:'Recorded SMT at chart cutoff'});
try{
 await setup();
 if(mode==='recorded'){
  await button('Data Library').click();
  const panel=page.locator('section.card').filter({has:page.getByRole('heading',{name:'Historical SMT watch'})});
  const imports=JSON.parse(readFileSync(new URL('../imports.json',import.meta.url)));
  for(const symbol of ['EURUSD','GBPUSD']){
   const day=imports.find(x=>x.source.symbol===symbol&&x.source.day==='2026-11-13');
   await panel.getByRole('combobox',{name:new RegExp('^'+symbol+' M5 BID partition')}).selectOption(day.candle_datasets.find(x=>x.timeframe==='M5').id);
  }
  await panel.getByLabel('Start UTC',{exact:true}).fill('2026-11-13T07:00');
  await panel.getByLabel('End UTC',{exact:true}).fill('2026-11-13T10:30');
  await button('Watch exact M5 pairs',panel).click();
  await panel.getByText(/EURUSD \/ GBPUSD · COMPLETE/).waitFor({timeout:30000});
  log('watch',{panel:await texts(panel),wire:wire.slice(-10)});
  await button('Market Terminal').click();
  await combo('Market data source').selectOption('DUKASCOPY_SAVED');
  await compare.selectOption('GBPUSD');await load();await seek('10:25');
  await record('SET-18.recorded-smt-family.{scope}',await first('Recorded SMT family'),'Recorded SMT family');
  const picked=(await texts(smtFamily))?.slice(0,4000);
  await button('Save replay position',replay).click();await replay.getByText('Replay position saved').waitFor();
  const pin=sessionId;await page.reload();
  if(!await main.isVisible())await button('Market Terminal').click();
  await combo('Resume saved replay').selectOption(pin);await replay.locator('output').waitFor();
  await wait();
  log('recorded-reload',{picked,after:(await texts(smtFamily))?.slice(0,4000),selected:await select('Recorded SMT family').inputValue(),storage:await storage()});
 }
 if(mode==='panels'){
  await compare.selectOption('GBPUSD');
  await load();await seek('12:10');
  const h1=select('H1 chart pane');
  await record('SET-18.replay-h1-view','comparison','H1 chart pane','Selected H1 interval');
  const panels=[
   ['structure','Replay structure and liquidity','Event chart pane','Replay event','Selected replay event','event'],
   ['zones','Replay FVG and order blocks','Zone chart pane','Replay zone','Selected replay zone','selected'],
   ['crt','Replay Candle Range Theory','CRT chart pane','CRT H1 reference','Selected CRT range','selected']
  ];
  for(const [key,name,pane,item,article,itemKey] of panels){
   await open(name);
   log('SET-18.replay-'+key+'-open.{session}',{before:'off',after:'on',visible:await page.getByRole('region',{name,exact:true}).isVisible(),storage:await storage()});
   await record('SET-18.replay-'+key+'-pane.{session}','comparison',pane);
   if(key==='zones')await record('SET-18.replay-zones-mitigation.{session}','close','Zone mitigation');
   if(key==='crt'){
    const f=textInput('CRT as of (UTC)');const before=await f.inputValue(),start=wire.length;
    await f.fill('2026-11-13T11:30:00');await button('Inspect CRT cutoff').click();await wait();
    log('SET-18.replay-crt-cutoff.{session}',{before,after:await f.inputValue(),storage:await storage(),wire:wire.slice(start)});
   }
   const id='SET-18.replay-'+key+'-'+itemKey+'.{session}.{pane}'+(key==='zones'?'.{mitigation}':'');
   try{await record(id,await first(item),item,article);}catch(e){log(id,{error:String(e),panel:await texts(page.getByRole('region',{name,exact:true}))});}
  }
  await open('Replay CRT and SMT confluence');
  log('SET-18.replay-confluence-open.{session}',{before:'off',after:'on',storage:await storage()});
  await record('SET-18.replay-confluence-selected.{session}','current','Confluence receipt','Selected confluence receipt');
  if(await button('Save exact receipt').isVisible()){
   await button('Save exact receipt').click();await wait();
   const picker=select('Confluence receipt');
   const pinned=await picker.locator('option').last().getAttribute('value');
   if(pinned&&pinned!=='current')await record('SET-18.replay-confluence-selected.{session}',pinned,'Confluence receipt','Selected confluence receipt');
  }
  try{await record('SET-18.recorded-smt-family.{scope}',await first('Recorded SMT family'),'Recorded SMT family');}
  catch(e){log('SET-18.recorded-smt-family.{scope}',{prerequisite:await texts(smtFamily),error:String(e)});}
  await button('Save replay position',replay).click();await replay.getByText('Replay position saved').waitFor();
  const saved=await storage(),pin=sessionId;
  await shot('inspector-before-reload');
  await page.reload();
  if(!await main.isVisible())await button('Market Terminal').click();
  await combo('Resume saved replay').selectOption(pin);await replay.locator('output').waitFor();
  await wait();await wait();
  log('reload',{cutoff:await texts(replay.locator('output')),before:saved,after:await storage(),
    inputs:await page.locator('#terminal-evidence select').evaluateAll(items=>items.map(i=>[i.labels?.[0]?.textContent?.slice(0,55),i.value]))});
  await shot('inspector-after-reload');
 }
 if(mode==='smt'){
  await compare.selectOption('GBPUSD');
  await open('SMT rules');
  const align=textInput('UTC match (bars)'), toggle=page.getByRole('checkbox',{name:'Mark SMT',exact:true});
  const before=await align.inputValue();
  await align.fill('2');await load();await seek('09:35');
  log('SET-13.smt-alignment',{before,after:await align.inputValue(),chart:await texts(main.getByLabel('Chart data')),wire:wire.slice(-16),storage:await storage()});
  await toggle.uncheck();await wait();const off=await texts(main.getByLabel('Chart data'));
  await toggle.check();await wait();const on=await texts(main.getByLabel('Chart data'));
  log('SET-12.show-smt',{before:true,off,on,storage:await storage(),wire:wire.slice(-12)});
  try{
   await open('SMT monitor');
   const monitor=page.locator('details').filter({has:page.locator('summary').getByText('SMT monitor',{exact:true})}).last();
   await monitor.getByRole('combobox').first().selectOption('strict');
   const strict=page.getByRole('region',{name:'Strict causal SMT'});
   const market=strict.getByRole('combobox');
   const initial=await market.inputValue(),start=wire.length;
   await market.selectOption('forex_weekly');await wait();await wait();
   const forex=await texts(strict);
   await market.selectOption('continuous');await wait();await wait();
   const continuous=await texts(strict);
   log('strict-smt-calendar',{initial,forex,continuous,wire:wire.slice(start),storage:await storage()});
  }catch(e){log('strict-smt-calendar',{error:String(e),body:(await texts(page.locator('#terminal-evidence')))?.slice(0,5000)});}
  await button('Exit replay',replay).click();
  await compare.selectOption('USDJPY');await wait();
  await load();await seek('09:35');
  log('SET-12.chart-comparison',{before:'GBPUSD',after:await compare.inputValue(),evidence:(await texts(page.locator('#terminal-evidence')))?.slice(0,5500),wire:wire.slice(-14)});
  await shot('missing-usdjpy-peer');
 }
 log('completed',{sessionId,wire});
}catch(e){log('error',{error:String(e),body:(await texts(page.locator('body')))?.slice(-7500),wire:wire.slice(-25)});await shot(mode+'-error');throw e;}
finally{await browser.close();}



