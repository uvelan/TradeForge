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

const cal=(prefix,namespace='schedules.{source-symbol-feed-basis}.')=>[
 [namespace+'kind',prefix+'market schedule','forex_weekly',{restore:false}],
 [namespace+'timezone',prefix+'schedule timezone','UTC'],
 [namespace+'sunday_open',prefix+'Sunday open','18:00'],
 [namespace+'friday_close',prefix+'Friday close','16:00'],
];
const pivots=[
 ['structure.left','Left bars',8],['structure.right','Right confirmation bars',8],
 ['structure.tolerance_bps','Pivot tolerance (bps)',5],['structure.break_bps','Break tolerance (bps)',5],
 ['structure.price_source','Pivot price','close'],['structure.ties','Pivot ties','earliest'],
];
const vis=(prefix,label,keys)=>keys.map(k=>[prefix+'.'+k,'Show '+label+' '+k,false]);
const one=async(id,rows)=>{for(const r of rows)await change('SET-17.'+id+'.'+r[0],r[1],r[2],r[3]);};
try{
 if(mode==='daily-demo'){
   await page.goto('http://127.0.0.1:4367/?timezone=UTC');
   await button('Market Terminal').click();
   await combo('Market data source').selectOption('DEMO');
   await combo('SMT comparison').selectOption('none');
   await button('M15').first().click();
   await button('Indicators & layers').waitFor();await wait();
   await family('candle_range_theory',{},[
     ['crt.reference_frame','CRT reference timeframe','D1',{restore:false}],
     ['crt.daily_timezone','CRT daily timezone','America/New_York'],
     ['crt.daily_boundary','CRT daily boundary','01:00'],
   ]);
 }else if(mode.startsWith('weekend-')){
   await start();await button('Exit replay',replay).click();
   await load('2026-11-13','2026-11-16','19:30','02:05');await seek('02:00','2026-11-16');
   const id=mode.slice(8);
   await add(id);await closeLayers();await wait();
   const label=id==='fair_value_gap'?'FVG ':id==='candle_range_theory'?'CRT ':'Structure ';
   if(id==='liquidity_sweeps')await one(id,[['structure.algorithm_version','Structure algorithm','2',{restore:false}]]);
   if(id==='order_blocks')await one(id,[['structure.algorithm_version','Structure algorithm','1'],['structure.wick_candidates','Calculate wick candidates',true]]);
   const schedule=cal(label,id==='candle_range_theory'?'crt.market_schedule.':undefined);
   if(label==='Structure ')schedule[1][1]='Structure timezone';
   await one(id,[schedule[0]]);
   await cfg({[label+'Sunday open']:'19:00'});
   await one(id,[schedule[1],[schedule[2][0],schedule[2][1],'17:00'],[schedule[3][0],schedule[3][1],'18:00']]);
 }else if(['daily','week'].includes(mode)){
   await page.goto('http://127.0.0.1:4367/?timezone=UTC');
   await button('Market Terminal').click();
   await combo('Market data source').selectOption('DUKASCOPY_SAVED');
   await combo('SMT comparison').selectOption('none');
   await button(mode==='daily'?'M15':'M5').first().click();
   if(mode==='daily'){
     await load('2026-11-10','2026-11-13','00:00','12:15');await seek('12:00');
     await family('candle_range_theory',{'CRT reference timeframe':'D1'},[
       ['crt.daily_timezone','CRT daily timezone','Asia/Tokyo'],
       ['crt.daily_boundary','CRT daily boundary','01:00'],
     ]);
   }else{
     await load('2026-11-09','2026-11-16','00:00','00:20');await seek('00:05','2026-11-16');
     const ns='schedules.{source-symbol-feed-basis}.';
     await family('previous_week',{},[[ns+'kind','Market schedule','forex_weekly',{restore:false}]]);
     await cfg({'Sunday open':'19:00'});
     await one('previous_week',[
       [ns+'timezone','Market timezone','UTC'],
       [ns+'sunday_open','Sunday open','17:00'],
       [ns+'friday_close','Friday close','18:00'],
     ]);
   }
 }else await start();
 if(mode==='ob-states'){
   await seek('11:25');
   await family('order_blocks',{},vis('obVisibility','OB',['partial']));
   await cfg({'OB minimum penetration (%)':100});
   await one('order_blocks',vis('obVisibility','OB',['touched']));
 }
 if(mode==='scope'){
   await add('fair_value_gap');await closeLayers();await wait();
   await cfg({'FVG market schedule':'forex_weekly'});
   await button('Exit replay',replay).click();
   const values=[];
   const readScope=async symbol=>{
     await openLayers();const configured=await get(field('FVG market schedule'));await closeLayers();await wait();
     const persisted=await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>k.includes('indicators-v1'))));
     values.push({symbol,configured,metrics:metrics(),persisted});
   };
   await readScope('EURUSD');
   const instrument=combo('Primary instrument');
   await instrument.selectOption('GBPUSD');await wait();await readScope('GBPUSD');
   await instrument.selectOption('EURUSD');await wait();await readScope('EURUSD');
   log('schedule-scope',{values});
 }
 if(mode==='fvg'){
   await family('fair_value_gap',{},[
    ...vis('fvgVisibility','FVG',['bullish','active','partial','full']),
    ['fvg.mitigation','FVG mitigation','close'],...cal('FVG '),
   ]);
   await cfg({'FVG maximum age':2});
   await one('fair_value_gap',vis('fvgVisibility','FVG',['expired']));
   await disable(/^Disable Fair Value Gaps/);
   const off=await draw();
   await add('fair_value_gap');await closeLayers();await wait();
   const on=await draw();
   log('SET-16.indicators-v1',{off,on,restored:(await packets())?.indicators});
 }
 if(mode==='liquidity'){
   await seek('09:35');
   await family('market_structure',{'Calculate wick candidates':true},[
    ['structure.price_source','Pivot price','close'],['visibility.candidates','Show candidates',false],
   ]);
   await disable(/^Disable Confirmed market structure/);
   await seek('09:45');
   await family('liquidity_sweeps',{},[
    ...pivots,['liquidity.equality_bps','Pool equality (bps)',1],
    ...vis('liquidityVisibility','liquidity',['candidates','terminal']),
    ['structure.algorithm_version','Structure algorithm','2',{restore:false}],
   ]);
   const schedule=cal('Structure ');
   schedule[1][1]='Structure timezone';
   await one('liquidity_sweeps',schedule);
 }
 if(mode==='ob'){
   await seek('11:15');
   await family('order_blocks',{},[
    ...pivots,
    ['structure.algorithm_version','Structure algorithm','1'],
    ['structure.wick_candidates','Calculate wick candidates',true],
    ['ob.geometry','OB geometry','body'],
    ...vis('obVisibility','OB',['bullish','bearish','active','partial','invalidated','touched']),
   ]);
   const schedule=cal('Structure ');
   schedule[1][1]='Structure timezone';
   await one('order_blocks',schedule);
   await cfg({'OB maximum age':2});
   await one('order_blocks',vis('obVisibility','OB',['expired']));
 }
 if(mode==='crt'){
   await family('candle_range_theory',{},[
    ['crt.max_ranges','CRT concurrent ranges',1],...vis('crtVisibility','CRT',['ranges','midpoint','high','expansion','ambiguous','terminal']),
    ['crt.reference_frame','CRT reference timeframe','H1',{restore:false}],
    ['crt.reference_start','CRT fixed reference start (UTC)','2026-11-13T08:00'],
    ...cal('CRT ','crt.market_schedule.'),
   ]);
   await cfg({'CRT reference timeframe':'D1'});
   await one('candle_range_theory',[
    ['crt.daily_timezone','CRT daily timezone','Europe/London'],
    ['crt.daily_boundary','CRT daily boundary','01:00'],
   ]);
 }
 if(mode==='calendars'){
   await button('Exit replay',replay).click();
   await load('2026-11-16','2026-11-18','23:00','00:15');await seek('00:05','2026-11-18');
   for(const [id,label] of [['previous_day','Previous UTC day'],['previous_week','Previous UTC week']]){
    const ns='schedules.{source-symbol-feed-basis}.';
    await family(id,{},[
     [ns+'kind','Market schedule','forex_weekly',{restore:false}],
     [ns+'timezone','Market timezone','UTC'],
     [ns+'sunday_open','Sunday open','18:00'],
     [ns+'friday_close','Friday close','16:00'],
    ]);
    await disable('Disable '+label);
   }
 }
 log('completed',{events:reqs.length,browser:browser.version()});
}catch(e){log('error',{error:String(e),body:(await texts(page.locator('body')))?.slice(-5000)});await shot(mode+'-error');throw e;}
finally{await browser.close();}



