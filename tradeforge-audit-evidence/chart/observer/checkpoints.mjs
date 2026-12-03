import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { writeFileSync } from 'node:fs';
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

const payloads=[];
const stamps=t=>new Date(t*1000).toISOString();
const time=(hm,day='2026-11-13')=>Date.parse(day+'T'+hm+':00Z')/1000;
page.on('response',async r=>{
 const target=r.url().split('?')[0];
 if(!target.endsWith('/indicators/evaluate')&&!target.endsWith('/indicators/smt'))return;
 try{
   const post=r.request().postDataJSON();
   const {candles,partitions,primary,comparison,...input}=post;
   if(primary?.length)input.observed_cutoff=primary.at(-1).time+300;
   payloads.push({endpoint:target.split('/').at(-1),status:r.status(),input,count:candles?.length??null,response:await r.json()});
 }catch{}
});
const evidence=async()=>{
 const result=await page.evaluate(()=>{
   const chart=window.workspaceProbe.series('.primary-chart .chart-input');
   return {markers:window.auditMarkers?.(),chart:chart.map(pane=>pane.map(({type,title,data})=>({type,title,n:data.length,tail:data.slice(-2)}))),
    plot:document.querySelector('.primary-chart .chart-input')?.getBoundingClientRect().toJSON(),
    legend:document.querySelector('.primary-chart .chart-data-legend')?.innerText};
 });
 return result;
};
const compact=(capture,id)=>{
 if(!capture)return;
 if(id==='smt'){
   const events=capture.response.events??capture.response.divergences??[];
   return {status:capture.status,keys:Object.keys(capture.response),rules:[capture.input.period,capture.input.alignment_bars,capture.input.tolerance_bps,capture.input.confirmation_bars],events:events.slice(-12)};
 }
 const response=capture.response.results?.find(row=>row.id===id);
 const input=capture.input.indicators?.find(row=>row.id===id);
 if(!response)return {status:capture.status,input,details:capture.response};
 const {series,...other}=response;
 const traces=Object.fromEntries(Object.entries(series??{}).map(([key,points])=>[key,{count:points.length,tail:points.slice(-4)}]));
 if(mode==='numerical')return {status:capture.status,input,render:other.render,warnings:other.warnings,series:traces};
 const fields=Object.fromEntries(Object.entries(other).map(([key,value])=>[key,Array.isArray(value)?{count:value.length,tail:value.slice(-14)}:value]));
 return {status:capture.status,input,series:traces,fields};
};
const disable=async(label)=>{
 await openLayers();
 await button('Disable '+label,library).click();
 await closeLayers();await wait();
};
const configure=async(kv={})=>{
 await openLayers();
 for(const [label,value] of Object.entries(kv)){
   const field=library.locator('label').filter({hasText:label}).locator('select,input');
   const tag=await field.evaluate(e=>e.tagName);
   if(typeof value==='boolean')await field.setChecked(value);
   else if(tag==='SELECT')await field.selectOption(value);
   else await field.fill(String(value));
 }
 await closeLayers(); await wait();
};
const minutes=(start,end)=>{
 const mins=t=>t.split(':').reduce((n,p)=>n*60+Number(p),0);
 return Array.from({length:(mins(end)-mins(start))/5+1},(_,i)=>{
   const min=mins(start)+i*5;
   return String(Math.floor(min/60)).padStart(2,'0')+':'+String(min%60).padStart(2,'0');
 });
};
const observe=async(id,variant,hm,day='2026-11-13',captureShot=false)=>{
 await seek(hm,day);
 const drawn=await evidence();
 if(captureShot)await shot([outputName===mode?'':outputName+'-',id,variant,day,hm.replace(':','')].join('-').replace(/^-+/,''));
 const capture=payloads.findLast(p=>id==='smt'
   ? p.endpoint==='smt' && (p.input.replay&&p.input.observed_cutoff===time(hm,day)&&p.input.confirmation_bars===Number(variant.at(-1)))
   : p.input.cutoff===time(hm,day)&&p.input.indicators?.some(x=>x.id===id));
 log(id,{variant,cutoff:stamps(time(hm,day)),drawn,actualCutoff:await texts(replay.locator('output')),packet:compact(capture,id)});
};
const go=async()=>{
 await page.goto('http://127.0.0.1:4367/?timezone=UTC');
 const nav=button('Open navigation');
 if(await nav.isVisible())await nav.click();
 await button('Market Terminal').click();
 await combo('Market data source').selectOption('DUKASCOPY_SAVED');
 await button('M5').first().click();
};
const compare=combo('SMT comparison');
const closeToFamily=async(id,kv={})=>{ await add(id);await configure(kv); };
try{
 await go();
 if(mode==='evaluator'){
   await compare.selectOption('none');await wait();
   await load();
   for(const [id,label,points] of [['macd','MACD',['08:05']],['keltner','Keltner Channels',['12:10','15:10']],['swings','Confirmed swing levels',checkpoints]]){
    await add(id);await configure({'Period':5});
    for(const hm of points)await observe(id,'P5',hm,'2026-11-13',true);
    if(id==='swings'){
     await disable(label);await add(id);await configure({});
     for(const hm of checkpoints)await observe(id,'default',hm,'2026-11-13',hm==='12:10');
    }
    await disable(label);
   }
 }else if(mode==='verification'){
   await compare.selectOption('none');await wait();
   await load();
   await add('fair_value_gap'); await closeLayers();await wait();
   for(const hm of ['08:05','08:10','08:15','08:20','08:25']){
    await observe('fair_value_gap','checkpoint',hm,'2026-11-13',true);
   }
   await seek('08:15');
   await button('Save replay position',replay).click();
   await replay.getByText('Replay position saved',{exact:true}).waitFor();
   await page.reload();
   const saved=combo('Resume saved replay');
   if(!await saved.isVisible()){
    const nav=button('Open navigation');
    if(await nav.isVisible())await nav.click();
    await button('Market Terminal').click();
   }
   await saved.selectOption({index:1});
   await replay.locator('output').waitFor();
   await wait();
   log('restored',{cutoff:await texts(replay.locator('output')),drawn:await evidence()});
   await shot('restore-fvg-0815');
   const next=button('Next candle',replay);
   await next.click();await wait();
   log('restored-next',{cutoff:await texts(replay.locator('output')),drawn:await evidence()});
   await shot('restore-fvg-0820');
   await button('Previous candle',replay).click();await wait();
   log('restored-back',{cutoff:await texts(replay.locator('output')),drawn:await evidence()});
   await shot('restore-fvg-0815-rewind');
   await button('Exit replay',replay).click();
   await button('M15').first().click();await wait();
   log('switched-frame',{chart:await texts(main)});
   const instrument=combo('Primary instrument');
   await instrument.selectOption('USDJPY');await wait();
   log('switched-symbol',{chart:await texts(main)});
   await shot('switch-usdjpy-m15');
 }else if(mode==='targeted'){
   await compare.selectOption('none');await wait();
   await load();
   await add('rsi');await configure({});
   for(const hm of checkpoints)await observe('rsi','default',hm);
   await configure({'Period':5});
   for(const hm of checkpoints)await observe('rsi','P5',hm);
   await disable('Relative Strength Index');
   await add('candle_range_theory');
   await configure({'CRT reference timeframe':'H1','CRT fixed reference start (UTC)':'2026-11-13T08:00'});
   for(const hm of ['08:55','09:00','09:05','09:10','09:15','09:30','09:35'])await observe('candle_range_theory','H1',hm);

   await openLayers();
   await library.getByRole('button',{name:/Disable Candle Range Theory/}).click();
   await closeLayers();
   await button('Exit replay',replay).click();
   await load('2026-11-12','2026-11-12','00:00','22:15');
   await add('session_new_york');await configure({});
   for(const hm of ['21:55','22:00','22:05'])await observe('session_new_york','Thursday',hm,'2026-11-12',true);
 }else if(mode==='smt'){
  await compare.selectOption('GBPUSD');
  const config=async(n)=>{
   const disclosure=summary(/^SMT rules$/);
   if(!await page.getByLabel('Swing width',{exact:true}).isVisible())await disclosure.click();
   for(const [name,value] of Object.entries({'Swing width':3,'UTC match (bars)':0,'Tolerance (bps)':0.5,'Confirmation bars':n}))
    await page.getByLabel(name,{exact:true}).fill(String(value));
  };
  for(const confirmation of [0,1]){
   await config(confirmation);await load();
   for(const hm of minutes('09:00','09:40'))await observe('smt','confirm-'+confirmation,hm,'2026-11-13',['09:00','09:20','09:40'].includes(hm));
   await button('Exit replay',replay).click();
  }
 }else{
  await compare.selectOption('none');await wait();
  if(mode==='prior'){
   await load('2026-11-16','2026-11-18','23:00','00:15');
   for(const [id,label] of [['previous_day','Previous UTC day'],['previous_week','Previous UTC week']]){
    await add(id);
    for(const variant of ['forex_weekly','continuous']){
     await configure({'Market schedule':variant});
     for(const [day,hm] of [['2026-11-17','23:55'],['2026-11-18','00:00'],['2026-11-18','00:05'],['2026-11-18','00:10']])
      await observe(id,variant,hm,day,hm==='00:05');
    }
    await disable(label);
   }
  }else{
   await load();
   await openLayers();
   const ids=(await combo('Add indicator',library).locator('option').evaluateAll(list=>list.map(o=>[o.value,o.textContent]))).filter(([id])=>id);
   await closeLayers();
   const catalog=Object.fromEntries(ids);
   if(mode==='numerical'){
    const numeric=ids.slice(0,17);
    for(const [id,label] of numeric){
      await closeToFamily(id);
      for(const hm of checkpoints)await observe(id,'default',hm,'2026-11-13',hm==='12:10');
      await configure({'Period':5});
      for(const hm of checkpoints)await observe(id,'P5',hm);
      await disable(label);
    }
   }
   if(mode==='events'){
    const structure={'Left bars':3,'Right confirmation bars':3,'Pivot tolerance (bps)':0,'Break tolerance (bps)':0,'Pivot price':'wick'};
    const cases=[
     ['fair_value_gap','08:00','08:25','FVG mitigation',['wick','close'],{}],
     ['candle_range_theory','08:55','09:40','CRT reference timeframe',['H1'],{'CRT fixed reference start (UTC)':'2026-11-13T08:00'}],
     ['market_structure','08:45','09:50','Pivot price',['wick','close'],{...structure,'Calculate wick candidates':true,'Show candidates':true}],
     ['liquidity_sweeps','08:15','08:55','Pool equality (bps)',[5,1],structure],
     ['order_blocks','10:45','11:35','OB geometry',['wick','body'],{...structure,'Structure algorithm':'2','OB candidate lookback':20,'OB maximum candidate age':20}],
    ];
    for(const [id,start,end,setting,variants,base] of cases){
     try{
      await add(id);
      for(const variant of variants){
       await configure({...base,[setting]:variant});
       const cutoffs=minutes(start,end);
       for(const hm of cutoffs)await observe(id,String(variant),hm,'2026-11-13',hm===start||hm===end||hm===cutoffs[Math.floor(cutoffs.length/2)]);
       if(id==='fair_value_gap'){
        await button('Previous candle',replay).click();await wait();
        await shot('fair_value_gap-'+variant+'-rewind');
        await button('Next candle',replay).click();await wait();
        await shot('fair_value_gap-'+variant+'-replayed');
       }
      }
      await disable(catalog[id]);
     }catch(e){log('case-error',{id,error:String(e)});try{await disable(catalog[id]);}catch{}}
    }
    for(const [id,end] of [['session_asia','09:00'],['session_london','17:00'],['session_new_york','22:00']]){
      await closeToFamily(id);
      for(const relative of [-5,0,5]) {
       const hm=stamps(time(end)+relative*60).slice(11,16);
       await observe(id,'default',hm,'2026-11-13',true);
      }
      await disable(catalog[id]);
    }
   }
  }
 }
 log('completed',{at:new Date().toISOString(),browser:browser.version()});
}catch(e){
 log('run-error',{error:String(e),body:(await texts(page.locator('body')))?.slice(0,6000)});
 await shot(mode+'-error');throw e;
} finally {await browser.close();}






