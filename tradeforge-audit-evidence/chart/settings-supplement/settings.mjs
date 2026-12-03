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
try{
 if(mode==='scoping'){
  await page.goto('http://127.0.0.1:4367/?timezone=UTC');
  await button('Market Terminal').click();
  await combo('Market data source').selectOption('DUKASCOPY_SAVED');
  await combo('Chart layout').selectOption('2');
  const second=page.getByRole('region',{name:'Chart view 2'});
  await combo('View 2 instrument',second).selectOption('GBPUSD');
  await combo('View 2 timeframe',second).selectOption('M5');
  await button('Indicators & layers').click();
  await combo('Indicator',library.locator('..')).selectOption('ema');
  const primaryPeriod=library.locator('..').getByLabel('Period',{exact:true});
  await primaryPeriod.fill('7'); await closeLayers();
  const disclosure=second.getByText('View 2 indicators',{exact:true});
  await disclosure.click();
  await combo('Indicator',second).selectOption('sma');
  await second.getByLabel('Period',{exact:true}).fill('9'); await wait();
  const chart=()=>page.evaluate(()=>['.primary-chart','.secondary-chart'].map(s=>window.workspaceProbe.series(s+' .chart-input').map(p=>p.map(x=>[x.title,x.data.length,x.data.at(-1)?.value]))));
  const initial=await chart();
  await page.reload();
  const nav=button('Open navigation'); if(await nav.isVisible())await nav.click();
  if(!await main.isVisible())await button('Market Terminal').click();
  for(let i=0;i<20;i++){
   const plots=await chart();
   if(plots[0].flat().some(x=>x[0]==='EMA')&&plots[1].flat().some(x=>x[0]==='SMA'))break;
   await wait();
  }
  const reopened=await chart();
  const scope=await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>k.includes('indicator'))));
  log('SET-16.indicator',{initial,reopened,scope,paneLabels:[await texts(main.locator('.pane-label')),await texts(second.locator('.pane-label'))]});
  log('SET-16.indicator-period',{main:7,second:9,scope,initial,reopened});
  await shot('independent-panes-after-reload');
 }else{
  await start();
  if(mode==='displacement'){
   await button('Exit replay',replay).click();
   await combo('Primary instrument').selectOption('GBPUSD');
   await load('2026-11-10','2026-11-10','00:00','04:00');
   await seek('03:25','2026-11-10');
   await family('fair_value_gap',{},[['fvg.displacement','FVG displacement','directional_body_bps_v1',{shotName:'gbpusd-displacement-negative-middle'}]]);
  }
  if(mode==='transitions'){
   await seek('16:30');
   await family('fair_value_gap',{},[['fvg.displacement','FVG displacement','directional_body_bps_v1',{shotName:'fvg-directional-displacement'}]]);
   await disable(/^Disable Fair Value Gaps/);
   await seek('09:40');
   await add('candle_range_theory');await closeLayers();await wait();
   await cfg({'CRT reference timeframe':'H1','CRT fixed reference start (UTC)':'2026-11-13T08:00','CRT minimum reclaim':.001});
   await change('SET-17.candle_range_theory.crt.candidate_age','CRT maximum candidate age',1,{shotName:'crt-candidate-age-one'});
   await cfg({'CRT minimum reclaim':0});await seek('10:45');
   await change('SET-17.candle_range_theory.crt.invalidate','CRT close invalidation','none',{shotName:'crt-invalidation-off'});
  }
  if(mode==='fvg'){
   await add('fair_value_gap');await closeLayers();await wait();
   await change('SET-16.analytical-timing','Evidence timing policy','STRICT_CAUSAL',{shotName:'fvg-strict-without-arrivals'});
   const id='SET-17.fair_value_gap.';
   await change(id+'fvg.min_price','Minimum price gap',.001);
   await change(id+'fvg.min_bps','Minimum gap (bps)',10);
   await change(id+'fvg.atr_multiple','ATR multiple',3,{restore:false});
   await change(id+'fvg.atr_period','ATR period',5);
   await cfg({'ATR multiple':0});
   await change(id+'fvg.displacement','FVG displacement','directional_body_bps_v1',{restore:false});
   await change(id+'fvg.min_body_bps','Middle body (bps)',10);
   await cfg({'FVG displacement':'none'});
   await change(id+'fvg.max_age_bars','FVG maximum age',2);
   await change(id+'fvg.history_start','FVG archive start (UTC)','2026-11-13T04:00');
   await change(id+'fvgVisibility.invalidated','Show FVG invalidated',false,{shotName:'fvg-hide-invalidated'});
   await change(id+'fvgVisibility.bearish','Show FVG bearish',false);
   await change(id+'fvg.min_ticks','Minimum ticks',5,{restore:false,shotName:'fvg-missing-tick-size'});
   await change(id+'tickSize.{source-symbol-feed-basis}.size','Declared tick size',.00001,{restore:false});
   await change(id+'tickSize.{source-symbol-feed-basis}.reference','Tick source reference','Dukascopy EURUSD audit increment',{restore:false});
  }
  if(mode==='session'){
   await seek('16:30');
   for(const [id,display,values] of [
    ['session_asia','Asia session range',['UTC','11:00','17:00']],
    ['session_london','London session range',['Asia/Tokyo','10:00','15:00']],
    ['session_new_york','New York session range',['UTC','10:00','11:00']],
   ]){
    await family(id,{},[['session.timezone','Timezone',values[0]],['session.start','Start',values[1]],['session.end','End',values[2]]]);
    await disable('Disable '+display);
   }
  }
  if(mode==='structure'){
   await family('market_structure',{},[
    ['structure.left','Left bars',8],['structure.right','Right confirmation bars',8],
    ['structure.tolerance_bps','Pivot tolerance (bps)',5],['structure.break_bps','Break tolerance (bps)',5],
    ['structure.ties','Pivot ties','earliest'],['structure.wick_candidates','Calculate wick candidates',true],
    ['structure.algorithm_version','Structure algorithm','2',{restore:false}],
    ['schedules.{source-symbol-feed-basis}.kind','Structure market schedule','forex_weekly',{restore:false}],
    ['schedules.{source-symbol-feed-basis}.timezone','Structure timezone','UTC'],
    ['schedules.{source-symbol-feed-basis}.sunday_open','Structure Sunday open','18:00'],
    ['schedules.{source-symbol-feed-basis}.friday_close','Structure Friday close','16:00'],
    ['visibility.swings','Show swings',false],['visibility.breaks','Show breaks',false],
   ]);
   await disable(/^Disable Confirmed market structure$/);
  }
  if(mode==='structure'||mode==='liquidity'){
   await seek('09:45');
   await family('liquidity_sweeps',{},[
    ['liquidity.penetration_bps','Penetration (bps)',15],['liquidity.reclaim_bps','Reclaim (bps)',15],
    ['liquidity.min_touches','Minimum touches',5],['liquidity.max_touches','Maximum touches',2],
    ['liquidity.min_separation_bars','Touch separation',20],['liquidity.max_age_bars','Maximum age (bars)',2],
    ['liquidityVisibility.zones','Show liquidity zones',false],['liquidityVisibility.sweeps','Show liquidity sweeps',false],
   ]);
  }
  if(mode==='events'){
   await family('order_blocks',{},[
    ['ob.lookback','OB candidate lookback',2],['ob.candidate_age','OB maximum candidate age',2],
    ['ob.min_body','OB minimum body',.001],['ob.min_break','OB minimum break distance',.001],
    ['ob.min_displacement','OB minimum displacement',.001],['ob.min_penetration_pct','OB minimum penetration (%)',90],
    ['ob.max_age_bars','OB maximum age',2],['ob.allow_choch','Allow confirmed CHOCH',true],
    ['ob.mitigation','OB mitigation','close'],['ob.include_context','Include FVG and liquidity context',true,{restore:false}],
    ['contextPolicy','OB context policy','shared',{shotName:'ob-shared-missing-context'}],
    ['obVisibility.full','Show OB full',false],['structure.history_start','OB archive start (UTC)','2026-11-13T04:00'],
   ]);
   await disable(/^Disable Confirmed Order Blocks/);
  }
  if(mode==='events'||mode==='crt'){
   await seek('09:40');
   await family('candle_range_theory',{'CRT reference timeframe':'H1','CRT fixed reference start (UTC)':'2026-11-13T08:00'},[
    ['crt.max_age','CRT maximum reference age',1],['crt.candidate_age','CRT maximum candidate age',1],
    ['crt.min_penetration','CRT minimum penetration',.001],['crt.min_reclaim','CRT minimum reclaim',.001],
    ['crt.invalidate','CRT close invalidation','none'],['crt.include_context','Include CRT context',true,{restore:false}],
    ['contextPolicy','CRT context policy','shared',{shotName:'crt-shared-missing-context'}],
    ['crtVisibility.low','Show CRT low',false],['crt.history_start','CRT archive start (UTC)','2026-11-13T00:00',{restore:false}],
    ['crt.reference_mode','CRT reference source','native',{shotName:'crt-native-reference'}],
   ]);
  }
 }
 log('completed',{events:reqs.length,browser:browser.version()});
}catch(e){log('error',{error:String(e),body:(await texts(page.locator('body')))?.slice(-5000)});await shot(mode+'-error');throw e;}
finally{await browser.close();}







