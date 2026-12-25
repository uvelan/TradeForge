import type {Venue} from './markets/model';

export const markets={FX:'Forex',INDIA:'India',NSE:'NSE',BSE:'BSE',ALL:'All markets'};
export type Market=keyof typeof markets;
export type Agent='paper'|'trial'|'rank'|'shadow'|'walk'|'activation'|'smt';
export type Variant={version:string;role:string;status:string;reason:string;side?:string;
  grammar:{setup?:string;confirmation?:string[];trigger?:string;entry?:string;exit?:string}};
type Metrics={resolved:number;unknown:number;sessions:number;baseline_bps:number|null;expectancy_bps:number|null;
  min_resolved?:number;min_sessions?:number;score_bps?:number|null;
  uncertainty_bps:number|null;drawdown_bps:number|null;drawdown_penalty_bps:number|null;turnover_penalty_bps:number|null};
export type Observation={id:string;agent:Agent;symbol:string;venue:Venue;at:number;recorded?:number;
  action:string;reason?:string;side?:string;trial?:string;parent?:string;version?:string;previous?:string;
  variants?:Variant[];peer?:string;features?:Record<string,number>;metrics?:Metrics;score?:number|null;
  quality?:number;scale?:number;net?:number|null;entry?:number;stop?:number;target?:number;rr?:number;
  comparisons?:{version:string;action:string;net:number|null;reason:string}[];
  report?:{resolved:number;sessions:number;unknown:number;submitted:number;policy:string;drift:boolean|null;
    development:Metrics|null;holdout:Metrics|null;overall:Metrics|null;reasons:string[]}};
export type Snapshot={now:number;events:Observation[];next:Record<string,string>;smt_poll?:number;
  lanes?:{symbol:string;venue:Venue;status:string;reason?:string;wins:number;attempts:number;net:number;currency:string;
    evaluation?:{cutoff_ms:number;side:string|null;reason:string;members:{version:string;disposition:string}[]}}[];
  reviews?:{id:string;symbol:string;venue:Venue;version:string;target:number;count:number;registered:number;updated:number|null}[];
  health:Record<Agent,string|Record<string,string>>;order_authority:false};

export function includesMarket(scope:Market,venue:Venue){
  return scope==='ALL'||scope===venue||(scope==='INDIA'&&venue!=='FX');
}
export function restoredMarket(venue:Venue,last:string|null):Market{
  // A deliberate Forex detour in a cash workspace lasts only for this visit.
  if(!last||!Object.hasOwn(markets,last)||(venue!=='FX'&&last==='FX'))return venue;
  return last as Market;
}
export const marketZone=(scope:Market)=>scope==='FX'||scope==='ALL'?'UTC':'IST';
// Cash session calendars use fixed UTC+05:30, as in the replay and backend contracts.
const dayMs=86_400_000;
export const marketDay=(scope:Market,ms:number)=>Math.floor((ms+(marketZone(scope)==='IST'?330*60_000:0))/dayMs);
export function replayDates(scope:Market,now:number){
  const previous=new Date((marketDay(scope,now)-1)*dayMs);
  const max=previous.toISOString().slice(0,10);
  while([0,6].includes(previous.getUTCDay()))previous.setUTCDate(previous.getUTCDate()-1);
  return {max,weekday:previous.toISOString().slice(0,10)};
}
export function stateFor(health:Snapshot['health'][Agent],scope:Market){
  if(typeof health==='string')return health;
  const values=Object.entries(health).filter(([key])=>scope==='ALL'||key===(scope==='FX'?'desk_fx_v1':'desk_india_v1')).map(([,v])=>v);
  return values.find(v=>v.startsWith('CHECK'))??values.find(v=>v==='RECORDED')??values[0]??'OFF';
}
export function status(value:string){
  if(value==='MONITORING'||value==='RECORDED')return 'Active';
  if(['WAITING','IDLE','STARTING'].includes(value))return 'Idle';
  if(value==='OFF')return 'Off';
  if(value==='PAUSED')return 'Paused';
  return 'Check';
}
export const risk=(value?:number|null)=>value==null?'—':(value/10000).toFixed(4)+'R';
export const time=(ms:number)=>new Date(ms).toISOString().slice(0,19).replace('T',' ');
export const words=(s?:string)=>s?s.replaceAll('_',' ').toLowerCase():'—';
export function combine(newer:Observation[],older:Observation[]){
  return [...new Map([...older,...newer].map(e=>[e.id,e])).values()]
    .sort((a,b)=>(b.recorded??b.at)-(a.recorded??a.at));
}

// Keep paged receipts across poll boundaries. SMT is an active-only projection
// whose members can disappear after corrections, so it must never be cached.
export function retainReceipts(rows:Observation[],older:Observation[]){
  return combine(rows.filter(e=>e.agent!=='smt'),older).slice(0,3000);
}

// One shadow opportunity per receipt. Never sum the same trade across competing variants.
export function performance(rows:Observation[]){
  const points=rows.filter(r=>r.agent==='shadow'&&r.net!=null).sort((a,b)=>a.at-b.at);
  let total=0,peak=0,drawdown=0,wins=0,gains=0,losses=0,streak=0;
  const series=[0];
  for(const row of points){
    const net=row.net!;
    total+=net;peak=Math.max(total,peak);drawdown=Math.max(drawdown,peak-total);
    if(net>0){wins++;gains+=net}else losses-=net;
    streak=net>0?Math.max(streak,0)+1:net<0?Math.min(streak,0)-1:0;
    series.push(total);
  }
  const n=points.length;
  return {n,series,streak,total:n?total:null,drawdown:n?drawdown:null,
    winRate:n?(100*wins/n).toFixed(1)+'%':'—',expectancy:n?total/n:null,
    factor:losses?(gains/losses).toFixed(2):'—'};
}

export function freshSelections(rows:Observation[],previous:Snapshot,now:number){
  const seen=new Set(previous.events.map(e=>e.id));
  // The rank worker stamps a receipt before computing and committing it.
  // Compare with published rank evidence, not the wall clock of the last poll.
  const watermark=Math.max(0,...previous.events.filter(e=>e.agent==='rank').map(e=>e.recorded??0));
  return rows.filter(r=>r.agent==='rank'&&r.action==='SELECTED'&&!seen.has(r.id)&&
    r.recorded!=null&&r.recorded>=watermark&&r.recorded<=now&&r.at<=r.recorded&&now-r.at<60000);
}
