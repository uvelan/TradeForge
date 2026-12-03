import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { writeFileSync } from 'node:fs';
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
 const rangeLayers=new Set();
 window.auditRanges=()=>[...rangeLayers].map(p=>p.zones);
 window.auditMarkers=()=>[...primitives].flatMap(p=>p._internal_markers?.()??[]);
 const base=window.workspaceProbe.chart;
 window.workspaceProbe.chart=factory=>(...args)=>{
  const api=base(factory)(...args);
  const add=api.addSeries.bind(api);
  api.addSeries=(...inputs)=>{
   const series=add(...inputs);
   if(series.seriesType()!=='Candlestick')return series;
   const attach=series.attachPrimitive.bind(series),detach=series.detachPrimitive.bind(series);
   series.attachPrimitive=p=>{if(typeof p._internal_markers==='function')primitives.add(p);if(Array.isArray(p.zones)&&Array.isArray(p.times))rangeLayers.add(p);return attach(p);};
   series.detachPrimitive=p=>{primitives.delete(p);rangeLayers.delete(p);return detach(p);};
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
 await button(['daily','week'].includes(mode)?'Freeze range for replay':'Bar replay').click({timeout:18000});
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


const cutoff=[ '00:55','01:00','01:05','02:55','03:00','03:05','03:55','04:00','04:05'];
const visual=async()=>page.evaluate(()=>({ranges:window.auditRanges(),markers:window.auditMarkers()}));
const expectedTime=hm=>Date.parse('2026-11-13T'+hm+':00Z')/1000;
const packetsLog=[];
const params={'CRT reference timeframe':'H1','CRT minimum penetration':0.01,'CRT market schedule':'forex_weekly'};
const verify=async(variant,rangeCount,anchor)=>{
 await cfg({...params,'CRT concurrent ranges':rangeCount,'CRT fixed reference start (UTC)':anchor});
 for(const hm of cutoff){
  await seek(hm);await wait();
  const appearance=await visual();
  await shot(variant+'-'+hm.replace(':',''));
  const p=reqs.findLast(x=>x.cutoff===expectedTime(hm)&&x.indicators?.some(x=>x.id==='candle_range_theory'&&x.crt?.max_ranges===rangeCount&&x.crt?.reference_start===(anchor?expectedTime('00:00'):null)));
  packetsLog.push({variant,hm,cutoff:await texts(replay.locator('output')),rendered:appearance,packet:p});
 }
};
try{
 await start();
 const source=combo('Market data source');
 await seek('01:00');
 await shot('overlay-off-0100');
 await add('candle_range_theory');await closeLayers();await wait();
 await verify('rolling-2',2,'');
 await verify('rolling-3',3,'');
 await verify('anchored-2',2,'2026-11-13T00:00');
 await cfg({...params,'CRT concurrent ranges':2,'CRT fixed reference start (UTC)':''});
 await seek('04:05');
 await button('Previous candle',replay).click();await wait();
 log('back-to-0400',{cutoff:await texts(replay.locator('output')),visible:await visual()});
 await shot('rewind-0400');
 await button('Next candle',replay).click();await wait();
 log('next-to-0405',{cutoff:await texts(replay.locator('output')),visible:await visual()});
 await shot('replayed-0405');
 log('completed',{at:new Date().toISOString(),browser:browser.version(),source:await source.inputValue()});
 writeFileSync(new URL('rolling-browser-receipts.json',directory),JSON.stringify(packetsLog,null,2));
}catch(e){
 log('error',{error:String(e),body:(await texts(page.locator('body')))?.slice(-4000)});
 writeFileSync(new URL('rolling-browser-receipts.json',directory),JSON.stringify(packetsLog,null,2));
 await shot('error');throw e;
}finally{await browser.close();}
