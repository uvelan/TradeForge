import { useRef, useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { root, useAction } from './model';
import type { Scope } from './model';

export type Gate={pattern:string;minutes:number;lookback:number;comparison:string};
type Branch={op:'AND'|'OR';children:(Gate|Branch)[]};
const leaf=():Gate=>({pattern:'BREAK',minutes:5,lookback:3,comparison:''});
const branch=():Branch=>({op:'AND',children:[leaf()]});
const patterns=['BREAK','BOS','SWEEP','EQUAL','FVG','BLOCK','CRT','CISD','SMT','PSP','CHOCH','PRIOR','SESSION'];

function Conditions({node,change,depth=1}:{node:Branch;change:(v:Branch)=>void;depth?:number}) {
  const update=(i:number,next:Gate|Branch)=>change({...node,children:node.children.map((v,j)=>i===j?next:v)});
  return <fieldset><legend>Group {depth}</legend>
    <select aria-label="Match conditions" value={node.op} onChange={e=>change({...node,op:e.target.value as Branch['op']})}>
      <option value="AND">All conditions</option><option value="OR">Any condition</option>
    </select>
    {node.children.map((child,i)=><div key={i}>
      {'op' in child?<Conditions depth={depth+1} node={child} change={next=>update(i,next)}/>:<div className="md-inline">
        <label>Pattern<select value={child.pattern} onChange={e=>update(i,{...child,pattern:e.target.value,comparison:''})}>
          {patterns.map(p=><option key={p}>{p}</option>)}</select></label>
        <label>Minutes<select value={child.minutes} onChange={e=>update(i,{...child,minutes:Number(e.target.value)})}>
          {[1,3,5,10,15,30,60].map(n=><option key={n}>{n}</option>)}</select></label>
        <label>Lookback<input type="number" min={2} max={30} value={child.lookback} onChange={e=>update(i,{...child,lookback:Number(e.target.value)})}/></label>
        {['SMT','PSP'].includes(child.pattern)&&<label>Peer<input value={child.comparison} onChange={e=>update(i,{...child,comparison:e.target.value.toUpperCase()})}/></label>}
      </div>}
      <button disabled={node.children.length===1} onClick={()=>change({...node,children:node.children.filter((_,j)=>i!==j)})}>Remove item</button>
    </div>)}
    <button disabled={node.children.length>=8} onClick={()=>change({...node,children:[...node.children,leaf()]})}>Add rule</button>
    <button disabled={depth>=4||node.children.length>=8} onClick={()=>change({...node,children:[...node.children,branch()]})}>Add subgroup</button>
  </fieldset>;
}
export type Extras={screen_id?:string;manual_paper?:boolean;sectors?:Record<string,string>;sector_limit_bps?:number;expression?:Branch|null;invalidation?:Branch|null;latency_ms?:number;queue_ahead?:number;structure:Gate[];depth:boolean;tariffs:unknown[]};
export const extras:Extras={structure:[],depth:false,tariffs:[]};

type Saved<T>={id:string;name:string;revision:number;rules:T & {filters:unknown[]}};
type Walk={sign_test?:{nonzero:number;wins:number;bonferroni:number|null};dependence?:{simultaneous_worst:number|null;highest:{symbols:string[];days:number;rho:number;joint_losses:number}[]};attempted_variants:number;block_stress?:{block:number;p95_drawdown:number;breaches:number};id:string;net:number|null;tested_days:number;unused_tail:string[];
  simulation:null|{paths:number;p95_drawdown:number;breaches:number;ruin_pct:number};
  folds:{train:string[];test:string[];status:string;sensitivity?:number;deterioration?:number|null;
    selected?:{signal:string;window:number};holdout?:{trades:number;net:number}}[]};
type Drift={eligibility?:string;comparable?:boolean;alert?:string;acknowledged?:boolean;account:string;day:string;status:string;delta?:number;baseline?:string};
const money=(v?:number|null)=>v==null?'—':'₹'+(v/100).toLocaleString('en-IN',{maximumFractionDigits:2});

export function CashLab<T extends Extras>({venue,params,set,configuration,restore,ids,membership,registry,ruleId,bind,expanded}:{
  expanded?:boolean;
  ruleId:string|null;bind:(pin?:{id:string;rules:string})=>void;
  venue:string;params:T;set:(value:T)=>void;configuration:()=>unknown;restore:(v:unknown[])=>void;ids:string[];registry:string;membership:string|null;
}) {
  const [name,edit]=useState(''),[current,select]=useState<Saved<T>>(),[revision,bump]=useState(0);
  const screens=useData<{name:string;id:string;kind:string;revision:number;groups:unknown[]}[]>(root+"/watchlists?venue="+venue,revision);
  const saved=useData<Saved<T>[]>(root+'/cash-rules?venue='+venue,revision);
  const {run,busy,error}=useAction();
  const [train,training]=useState(10),[test,testing]=useState(5),[report,view]=useState<Walk>();
  const [drift,compare]=useState<Drift[]>();
  const tariffFile=useRef<HTMLInputElement>(null);
  const gates=params.structure??[];
  const sectorCount=Object.keys(params.sectors??{}).length;
  const tariffCount=params.tariffs?.length??0;
  function apply(index:number,patch:Partial<Gate>) {
    set({...params,structure:gates.map((g,i)=>i===index?{...g,...patch}:g)});
  }
  return <details open={expanded} className="mx-research"><summary>Cash strategy versions and walk-forward tests</summary>
    <fieldset disabled={busy}>
      <div className="md-inline">
        <label>Name<input value={name} maxLength={72} onChange={e=>edit(e.target.value)}/></label>
        <select value={current?.id??''} aria-label="Saved cash strategy" onChange={e=>{
          const item=saved?.data?.find(x=>x.id===e.target.value);
          select(item);bind(item?{id:item.id,rules:JSON.stringify(item.rules)}:undefined);
          if(item){edit(item.name);set(item.rules);restore(item.rules.filters);view(undefined);}
        }}><option value="">Open a version</option>{saved?.data?.map(x=>
          <option value={x.id} key={x.id}>{x.name} · v{x.revision}</option>)}</select>
        <button type="button" disabled={name.trim().length<2} onClick={()=>run(async()=>{
          const item=await api.post<Saved<T>>(root+'/cash-rules',{venue,name,rules:configuration(),
            expected:current?.name===name.trim()?current.revision:0});
          select(item);edit(item.name);set(item.rules);restore(item.rules.filters);
          bind({id:item.id,rules:JSON.stringify(item.rules)});bump(v=>v+1);
        })}>Save cash version</button>
      </div>
      <p>{ruleId?"Pinned strategy · "+ruleId.slice(0,12):"Draft settings · save a version to pin its identity"}</p>
      <div className="md-inline"><label>Opening research filter<select value={params.screen_id??''} onChange={e=>set({...params,screen_id:e.target.value||undefined})}>
        <option value="">No financial filter</option>
        {screens?.data?.filter(s=>s.kind==='screen'&&s.groups.length).map(s=><option key={s.id} value={s.id}>{s.name} · v{s.revision}</option>)}
        {params.screen_id&&!screens?.data?.some(s=>s.id===params.screen_id)&&<option value={params.screen_id}>Pinned · {params.screen_id.slice(0,10)}</option>}
      </select></label><small>Historical tests only. Save a screen in Signal Explorer. Missing evidence at the opening blocks entry.</small></div>
      <details><summary>Market capabilities and evidence</summary>
        <div className="md-table"><table><thead><tr><th>Evidence</th><th>Cash</th><th>Forex</th></tr></thead>
          <tbody><tr><td>Structure</td><td>Range breaks, equal levels, sweeps, gaps, blocks, CRT, CISD</td><td>Recording and saved-chart studies</td></tr>
          <tr><td>CHOCH</td><td>Break of the full opposing sequence of highs and lows</td><td>Use the feed-specific structure rules</td></tr>
          <tr><td>PRIOR / SESSION</td><td>Previous closed interval or first complete intervals since session open or restart after a break</td><td>Feed-specific session anchors</td></tr>
          <tr><td>SMT / PSP</td><td>Same-feed closed bars. Forward needs a shared recording.</td><td>Strict arrival review needs compatible manifests</td></tr>
          <tr><td>Size and queue</td><td>Displayed best price only. No inferred replenishment on repeat snapshots.</td><td>Paper scenario capacity</td></tr>
          <tr><td>Session</td><td>Exchange calendar and explicit breaks</td><td>Feed-specific trading week</td></tr></tbody></table></div>
        <p>Supply a dated sector map for the tested period. Unmapped symbols block a sector-limited run.</p>
      </details>
      <p>Every condition must match the most recent completed interval. The main signal still requires volume confirmation. Forward SMT needs the peer in the same recording and matching closed minutes.</p>
      {(['expression','invalidation'] as const).map(key=><details key={key}><summary>{key==='expression'?'Entry conditions':'Reject signal when'}</summary>
        {params[key]&&<Conditions node={params[key]} change={node=>set({...params,[key]:node})}/>}
        <button onClick={()=>set({...params,[key]:params[key]?null:branch()})}>{params[key]?'Clear group':'Create group'}</button>
      </details>)}
      <div className="md-inline">
        <label>Sector map · {sectorCount} {sectorCount===1?'stock':'stocks'}<input type="file" accept=".json" onChange={e=>{
          const file=e.target.files?.[0];if(file)void run(async()=>{
            if(file.size>64000)throw Error('Choose a JSON symbol-to-sector map up to 64 KB.');
            const sectors=JSON.parse(await file.text());
            if(!sectors||typeof sectors!=='object'||Array.isArray(sectors))throw Error('Use a symbol-to-sector object.');
            set({...params,sectors});
          });
        }}/></label>
        <label>Sector limit · bps<input type="number" min={1} max={10000} value={params.sector_limit_bps??10000}
          onChange={e=>set({...params,sector_limit_bps:Number(e.target.value)})}/></label>
        <label>Forward entry latency · ms<input type="number" min={0} max={60000} value={params.latency_ms??0}
          onChange={e=>set({...params,latency_ms:Number(e.target.value)})}/></label>
        {params.depth&&<label>Units ahead at best price<input type="number" min={0} max={1000000} value={params.queue_ahead??0}
          onChange={e=>set({...params,queue_ahead:Number(e.target.value)})}/></label>}
      </div>
      {gates.map((g,i)=><div className="md-inline" key={i}>
        <label>Condition<select value={g.pattern} onChange={e=>apply(i,{pattern:e.target.value,comparison:''})}>
          {patterns.map(s=><option key={s}>{s}</option>)}</select></label>
        <label>Minutes<select value={g.minutes} onChange={e=>apply(i,{minutes:Number(e.target.value)})}>
          {[1,3,5,10,15,30,60].map(n=><option key={n}>{n}</option>)}</select></label>
        <label>Lookback<input type="number" min={2} max={30} value={g.lookback} onChange={e=>apply(i,{lookback:Number(e.target.value)})}/></label>
        {['SMT','PSP'].includes(g.pattern)&&<label>Peer<input value={g.comparison} onChange={e=>apply(i,{comparison:e.target.value.toUpperCase()})}/></label>}
        <button type="button" onClick={()=>set({...params,structure:gates.filter((_,x)=>i!==x)})}>Remove condition</button>
      </div>)}
      <button type="button" disabled={gates.length>=8} onClick={()=>set({...params,structure:[...gates,
        {pattern:'BREAK',minutes:5,lookback:3,comparison:''}]})}>Add structure condition</button>
      <label className="mx-check"><input type="checkbox" checked={!!params.depth}
        onChange={e=>set({...params,depth:e.target.checked,queue_ahead:0})}/>Limit forward fills to displayed size · historical candles disabled</label>
      <div className="md-inline">
        <label>Dated tariff schedule · {tariffCount} {tariffCount===1?'entry':'entries'}<input ref={tariffFile} type="file" accept=".json" onChange={e=>{
          const f=e.target.files?.[0];if(f)void run(async()=>{
            if(f.size>100000)throw Error('Select a schedule under 100 KB');
            const v=JSON.parse(await f.text());if(!Array.isArray(v))throw Error('Use a tariff array');
            set({...params,tariffs:v});
          });
        }}/></label>
        <button type="button" onClick={()=>{
          if(tariffFile.current)tariffFile.current.value='';
          set({...params,tariffs:[]});
        }}>Use estimated fees</button>
      </div>
      <div className="md-inline">
        <label>Training days<input type="number" min="2" max="120" value={train} onChange={e=>training(Number(e.target.value))}/></label>
        <label>Test days<input type="number" min="1" max="60" value={test} onChange={e=>testing(Number(e.target.value))}/></label>
        <button type="button" disabled={!ids.length||params.depth||params.manual_paper||!!params.latency_ms} onClick={()=>run(async()=>{
          view(undefined);view(await api.post<Walk>(root+'/walk-forward',{ids,rule_id:ruleId,rules:configuration(),train,test,registry_id:registry||null,membership}));
        })}>Run rolling validation</button>
        <button type="button" onClick={()=>run(async()=>compare(await api.get<Drift[]>(root+'/drift?venue='+venue)))}>Check forward drift</button>
      </div>
    </fieldset>
    {(error||saved?.error)&&<p role="alert">{error||saved?.error}</p>}
    {drift&&<div className="mx-scroll">{!drift.length&&<p>No recorded forward accounts.</p>}{drift.map(x=>
      <p key={x.account}>{x.day} · {x.account.slice(0,8)} · {x.status} · {x.eligibility} {x.comparable===false&&"· incomplete or incompatible recording"} · expectancy change {money(x.delta)}
        {x.alert&&(x.acknowledged?' · acknowledged':<button disabled={busy} onClick={()=>run(async()=>{
          await api.post(root+'/drift/'+x.alert+'/ack?venue='+venue,{});
          compare(await api.get<Drift[]>(root+'/drift?venue='+venue));
        })}>Acknowledge deterioration</button>)}</p>)}</div>}
    {report&&<article>
      <h4>{report.tested_days} test days · {money(report.net)} · {report.unused_tail.length} unused days</h4>
      <p>Each fold starts with independent capital. Three training trades are required to select a rule.</p>
      <p>{report.attempted_variants} variants attempted across folds. A winning score alone cannot establish an edge.</p>
      {report.sign_test&&<p>Positive days {report.sign_test.wins} / {report.sign_test.nonzero} excluding ties · one-sided sign test, Bonferroni p {report.sign_test.bonferroni?.toPrecision(3)??'unavailable'}. Independent signs assumed. Serial dependence can invalidate this estimate.</p>}
      {report.dependence&&<details><summary>Simultaneous worst observed loss per stock · {money(report.dependence.simultaneous_worst)}</summary>
        <p>Hypothetical sum without portfolio limits. Highest daily net correlations require at least three shared sessions with variation.</p>
        {report.dependence.highest.map(x=><p key={x.symbols.join()}>{x.symbols.join(' / ')} · {x.days} days · correlation {x.rho} · {x.joint_losses} joint losses</p>)}</details>}
      {report.block_stress&&<p>Clustered loss stress · {report.block_stress.block} session blocks · 95th percentile drawdown {money(report.block_stress.p95_drawdown)} · {report.block_stress.breaches} threshold breaches</p>}
      {report.simulation&&<p>Daily bootstrap · 95th percentile drawdown {money(report.simulation.p95_drawdown)} · {report.simulation.breaches} of {report.simulation.paths} paths lost at least {report.simulation.ruin_pct}% of starting capital. Independent sampling can understate clustered losses.</p>}
      {report.folds.map(f=><p key={f.test[0]}>{f.test[0]} – {f.test.at(-1)} · {f.status} · {f.selected?.signal} {f.selected?.window} · net {money(f.holdout?.net)} · expectancy change {money(f.deterioration)} · score above median {money(f.sensitivity)}</p>)}
      <a href={'/research/api/markets/reports/'+report.id} download>Export rule grid and evidence</a>
    </article>}
  </details>;
}
