import { useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { root, useAction } from './model';
import type { Scope } from './model';

export type Gate={pattern:string;minutes:number;lookback:number;comparison:string};
export type Extras={structure:Gate[];depth:boolean;tariffs:unknown[]};
export const extras:Extras={structure:[],depth:false,tariffs:[]};

type Saved<T>={id:string;name:string;revision:number;rules:T & {filters:unknown[]}};
type Walk={id:string;net:number|null;tested_days:number;unused_tail:string[];
  simulation:null|{paths:number;p95_drawdown:number;breaches:number;ruin_pct:number};
  folds:{train:string[];test:string[];status:string;sensitivity?:number;deterioration?:number|null;
    selected?:{signal:string;window:number};holdout?:{trades:number;net:number}}[]};
type Drift={account:string;day:string;status:string;delta?:number;baseline?:string};
const money=(v?:number|null)=>v==null?'—':'₹'+(v/100).toLocaleString('en-IN',{maximumFractionDigits:2});

export function CashLab<T extends Extras>({venue,params,set,configuration,restore,ids}:{
  venue:string;params:T;set:(value:T)=>void;configuration:()=>unknown;restore:(v:unknown[])=>void;ids:string[];
}) {
  const [name,edit]=useState(''),[current,select]=useState<Saved<T>>(),[revision,bump]=useState(0);
  const saved=useData<Saved<T>[]>(root+'/cash-rules?venue='+venue,revision);
  const {run,busy,error}=useAction();
  const [train,training]=useState(10),[test,testing]=useState(5),[report,view]=useState<Walk>();
  const [drift,compare]=useState<Drift[]>();
  const gates=params.structure??[];
  function apply(index:number,patch:Partial<Gate>) {
    set({...params,structure:gates.map((g,i)=>i===index?{...g,...patch}:g)});
  }
  return <details className="mx-research"><summary>Cash strategy versions and walk-forward tests</summary>
    <fieldset disabled={busy}>
      <div className="md-inline">
        <label>Name<input value={name} maxLength={72} onChange={e=>edit(e.target.value)}/></label>
        <select value={current?.id??''} aria-label="Saved cash strategy" onChange={e=>{
          const item=saved?.data?.find(x=>x.id===e.target.value);
          select(item);
          if(item){edit(item.name);set(item.rules);restore(item.rules.filters);view(undefined);}
        }}><option value="">Open a version</option>{saved?.data?.map(x=>
          <option value={x.id} key={x.id}>{x.name} · v{x.revision}</option>)}</select>
        <button type="button" disabled={name.trim().length<2} onClick={()=>run(async()=>{
          const item=await api.post<Saved<T>>(root+'/cash-rules',{venue,name,rules:configuration(),
            expected:current?.name===name.trim()?current.revision:0});
          select(item);edit(item.name);bump(v=>v+1);
        })}>Save cash version</button>
      </div>
      <p>Every condition must match the most recent completed interval. The main signal still requires volume confirmation. SMT uses a second historical instrument at the same time.</p>
      {gates.map((g,i)=><div className="md-inline" key={i}>
        <label>Condition<select value={g.pattern} onChange={e=>apply(i,{pattern:e.target.value,comparison:''})}>
          {['BREAK','SWEEP','FVG','BLOCK','CRT','SMT'].map(s=><option key={s}>{s}</option>)}</select></label>
        <label>Minutes<select value={g.minutes} onChange={e=>apply(i,{minutes:Number(e.target.value)})}>
          {[1,3,5,10,15,30,60].map(n=><option key={n}>{n}</option>)}</select></label>
        <label>Lookback<input type="number" min={2} max={30} value={g.lookback} onChange={e=>apply(i,{lookback:Number(e.target.value)})}/></label>
        {g.pattern==='SMT'&&<label>Peer<input value={g.comparison} onChange={e=>apply(i,{comparison:e.target.value.toUpperCase()})}/></label>}
        <button type="button" onClick={()=>set({...params,structure:gates.filter((_,x)=>i!==x)})}>Remove condition</button>
      </div>)}
      <button type="button" disabled={gates.length>=8} onClick={()=>set({...params,structure:[...gates,
        {pattern:'BREAK',minutes:5,lookback:3,comparison:''}]})}>Add structure condition</button>
      <label className="mx-check"><input type="checkbox" checked={!!params.depth}
        onChange={e=>set({...params,depth:e.target.checked})}/>Limit forward fills to displayed size · historical candles disabled</label>
      <label>Dated tariff schedule · {params.tariffs?.length??0} entries<input type="file" accept=".json" onChange={e=>{
        const f=e.target.files?.[0];if(f)void run(async()=>{
          if(f.size>100000)throw Error('Select a schedule under 100 KB');
          const v=JSON.parse(await f.text());if(!Array.isArray(v))throw Error('Use a tariff array');
          set({...params,tariffs:v});
        });
      }}/></label>
      <button type="button" onClick={()=>set({...params,tariffs:[]})}>Use estimated fees</button>
      <div className="md-inline">
        <label>Training days<input type="number" min="2" max="120" value={train} onChange={e=>training(Number(e.target.value))}/></label>
        <label>Test days<input type="number" min="1" max="60" value={test} onChange={e=>testing(Number(e.target.value))}/></label>
        <button type="button" disabled={!ids.length||params.depth} onClick={()=>run(async()=>{
          view(undefined);view(await api.post<Walk>(root+'/walk-forward',{ids,rules:configuration(),train,test}));
        })}>Run rolling validation</button>
        <button type="button" onClick={()=>run(async()=>compare(await api.get<Drift[]>(root+'/drift?venue='+venue)))}>Check forward drift</button>
      </div>
    </fieldset>
    {(error||saved?.error)&&<p role="alert">{error||saved?.error}</p>}
    {drift&&<div className="mx-scroll">{!drift.length&&<p>No recorded forward accounts.</p>}{drift.map(x=>
      <p key={x.account}>{x.day} · {x.account.slice(0,8)} · {x.status} · expectancy change {money(x.delta)}</p>)}</div>}
    {report&&<article>
      <h4>{report.tested_days} test days · {money(report.net)} · {report.unused_tail.length} unused days</h4>
      <p>Each fold starts with independent capital. Three training trades are required to select a rule.</p>
      {report.simulation&&<p>Daily bootstrap · 95th percentile drawdown {money(report.simulation.p95_drawdown)} · {report.simulation.breaches} of {report.simulation.paths} paths lost at least {report.simulation.ruin_pct}% of starting capital. Independent sampling can understate clustered losses.</p>}
      {report.folds.map(f=><p key={f.test[0]}>{f.test[0]} – {f.test.at(-1)} · {f.status} · {f.selected?.signal} {f.selected?.window} · net {money(f.holdout?.net)} · expectancy change {money(f.deterioration)} · score above median {money(f.sensitivity)}</p>)}
      <a href={'/research/api/markets/reports/'+report.id} download>Export rule grid and evidence</a>
    </article>}
  </details>;
}
