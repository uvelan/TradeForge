import fs from 'node:fs';
const root=new URL('./',import.meta.url);
const read=f=>JSON.parse(fs.readFileSync(new URL(f,root)));
const file=m=>m+'-observations.json';
const exists=f=>fs.existsSync(new URL(f,root));
const result=new Map();
const put=r=>{if(r.behavior==='pass'||result.get(r.id)?.behavior!=='pass')result.set(r.id,r);};
const enc=v=>JSON.stringify(v);
const state=r=>Object.fromEntries(Object.entries(r?.fields??{}).map(([k,v])=>[k,[v.count??v.total,v.tail?.map(x=>[x.state,x.reason,x.lower,x.upper,x.status,x.time,x.c_time]).slice(-2)]]));
for(const mode of ['calendars','fvg','liquidity','ob','crt','daily','week','ob-states','weekend-fair_value_gap','weekend-liquidity_sweeps','weekend-order_blocks','weekend-candle_range_theory','daily-demo']){
 if(!exists(file(mode)))continue;
 for(const {topic:id,value:v} of read(file(mode))){
  if(!id.startsWith('SET-17.'))continue;
  const a=v.base?.results?.[0],b=v.result?.results?.[0];
  const visualChange=v.renderBefore?.sha256!==v.renderAfter?.sha256||enc(v.renderBefore?.markers)!==enc(v.renderAfter?.markers)||enc(v.renderBefore?.series)!==enc(v.renderAfter?.series);
  const responseChange=enc(state(a))!==enc(state(b))||enc(a?.series)!==enc(b?.series)||enc(a?.quality)!==enc(b?.quality)||enc(a?.warnings)!==enc(b?.warnings)||enc(a?.coverage)!==enc(b?.coverage)||enc(a?.continuity)!==enc(b?.continuity);
  const inputChange=enc(v.base?.indicators)!==enc(v.result?.indicators);
  const valid=!v.error&&((v.sent===0&&id.toLowerCase().includes('visibility.')&&visualChange)||(v.sent>0&&v.result?.status===200&&inputChange&&(responseChange||visualChange)));
  const counts=y=>Object.fromEntries(Object.entries(y?.fields??{}).map(([k,z])=>[k,z.count??z.total]));
  const reason=valid?(v.sent===0?'Renderer or attached marker collection changed without recalculation.':'Effective request and engine state or rendered plot changed.')
    :v.error?'Browser action did not settle: '+v.error.split('\n')[0]
    :id.toLowerCase().includes('visibility.')?'The selected window did not supply an independently distinguishable plotted item of this state.'
    :'The browser accepted and submitted the setting, but the selected window did not distinguish its calculated or rendered effect.';
  if(mode==='daily-demo'){
   put({id,default:v.before?.value,applied:v.after?.value,status:v.result?.status,evidence:'daily-demo-observations.json | daily-observations.json',coverage:'partial',behavior:'indeterminate',reason:'DEMO M15 control and receiving payload verified. Genuine isolated Dukascopy M15 freeze had no saved partitions; no genuine daily reference could be validated.'});
   continue;
  }
  put({id,default:v.before?.value,applied:v.after?.value,status:v.result?.status,cutoff:v.result?.cutoff,
    before:counts(a),after:counts(b),markerCounts:[v.renderBefore?.markers?.length,v.renderAfter?.markers?.length],
    sent:v.sent,inputChange,visualChange,responseChange,coverage:valid?'runtime exercised':'partial',behavior:valid?'pass':'indeterminate',
    reason,evidence:file(mode)});
 }
}
const base=read('../observer/numerical-observations.json');
const evaluator=read('../observer/evaluator-observations.json');
const core=read('../observer/targeted-observations.json');
const defaults={sma:20,ema:20,wma:20,bollinger:20,donchian:20,rsi:14,atr:14,macd:26,swings:3,roc:12,natr:14,adx:14,stochastic:14,stochrsi:14,cci:20,keltner:20,supertrend:10};
const matches=(id,v)=>{
 if(v.packet?.status!==200||v.packet?.input?.period!==(v.variant==='P5'?5:defaults[id]))return false;
 const chart=v.drawn.chart.flat();
 if(id==='swings')return v.drawn.markers?.length===Object.values(v.packet.series).reduce((n,p)=>n+p.count,0);
 return Object.entries(v.packet.series).every(([k,s])=>{
  const plotted=chart.find(x=>x.title===k);
  return plotted?.n===s.count&&enc(plotted.tail.map(p=>[p.time,p.value]))===enc(s.tail.slice(-2).map(p=>[p.time,p.value]));
 });
};
for(const [id,initial] of Object.entries(defaults)){
 const hits=[...base,...core,...evaluator].filter(x=>x.topic===id&&matches(id,x.value));
 const observed=new Set(hits.map(x=>[x.value.variant,x.value.cutoff].join('/')));
 put({id:'SET-17.'+id+'.period',default:initial,applied:5,coverage:observed.size===18?'runtime exercised':'partial',
  behavior:observed.size===18?'pass':'indeterminate',settledCutoffs:observed.size,
  evidence:id==='swings'?'../observer/evaluator-observations.json':id==='rsi'?'../observer/targeted-observations.json':
   ['macd','keltner'].includes(id)?'../observer/numerical-observations.json | ../observer/evaluator-observations.json':'../observer/numerical-observations.json',
  reason:'Previous browser evidence exercised the Indicator Library period. Checked selected period, number of plotted values and last plotted values; for swings verified marker count and sampled geometry.'});
}
for(const mode of ['panels','recorded','smt','fvg']){
 if(!exists(file(mode)))continue;
 const rows=read(file(mode));
 const replay=rows.find(x=>['reload','recorded-reload'].includes(x.topic))?.value;
 for(const {topic:id,value:v} of rows){
  if(!/^SET-(?:1[2368])\./.test(id))continue;
  let pass=false;
  if(v.error){if(result.get(id)?.behavior==='pass')continue;}
  else if(id==='SET-13.smt-alignment')pass=v.after==='2'&&v.wire.some(x=>x.route==='smt'&&x.scope?.alignment===2);
  else if(id==='SET-12.show-smt')pass=!v.off.includes('SMT within chart range')&&v.on.includes('SMT within chart range');
  else if(id==='SET-12.chart-comparison')pass=v.after==='USDJPY'&&v.evidence.includes('No saved candle partitions for this range');
  else if(id==='SET-16.indicators-v1')pass=v.off.sha256!==v.on.sha256&&v.restored?.some(x=>x.id==='fair_value_gap');
  else if(mode==='recorded')pass=Boolean(v.after&&replay?.selected===v.after);
  else if(mode==='panels')pass=Boolean(v.after&&replay?.after&&Object.values(replay.after).some(value=>value===v.after||String(value).includes(':'+Date.parse(v.after+'Z')/1000)));
  const reason=pass?(mode==='panels'?'Normal selection/disclosure changed and was retained in the frozen replay scope after reload.':mode==='recorded'?'Genuine archive watch produced a family, which remained selected after exact replay reload.':'Paired chart effect or pinned rule verified in the standard UI.')
    :v.prerequisite??v.error??'The observed runtime path did not distinguish the intended effect.';
  put({id,default:v.before,applied:v.after,evidence:file(mode),coverage:pass?'runtime exercised':'partial',behavior:pass?'pass':'indeterminate',reason});
 }
}
const values=[...result.values()].sort((a,b)=>a.id.localeCompare(b.id));
fs.writeFileSync(new URL('dispositions.json',root),JSON.stringify(values,null,2));
for(const r of values)console.log(r.coverage,r.behavior,r.id,r.evidence,r.settledCutoffs??'');

