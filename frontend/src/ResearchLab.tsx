import {useEffect,useRef,useState} from 'react';
import {api} from './api';
import './researchLab.css';
import {PracticeDesk,ExperimentJournal} from './ResearchWorkspace';
import {ResearchComparison,type Cohort} from './ResearchComparison';

type Venue='NSE'|'BSE';
type Brief={cutoff:number,companies:Record<string,{sector:string,bear_case:string[],
  fundamentals:Record<string,string|number|null>,news:{title:string,published:string}[]}>,
  macro:{title:string,published:string}[]};
type Catalog={inventory:{provider:string,symbol:string,first:string,last:string,sessions:number}[],
  jobs?:{id:string,day:string,phase:string,action:string,reason?:string,publication?:string}[],
  runs:{id:string,provider:string,first:string,last:string}[],brief:Brief|null,truncated:boolean,runs_truncated?:boolean};
type Stats={count:number,wins:number,net:number|null,stressed:number|null,drawdown:number|null};
type Row={symbol:string,reason:string|null,signal:{side:string|null,at:number,volume_ratio:number|null},
  trade?:{net:number},counterfactual?:{net:number}};
type Report={id:string,offset:number,sessions:number,limitations:string[],rows:Row[],desk:Record<string,Brief>,
  cohort?:Cohort,monitor?:{status:string;priced:number;alerts:unknown[]},
  study:{provider:string,start:string,end:string,quantity:number,slippage_bp:number,short_eligible:string[]},
  risk?:{blockers:string[],partial_days:string[],profitable_skips:number,sign_test:{trials:number,bonferroni:number|null}},
  summary:{windows:number,total:Stats,sides:Record<string,Stats>,missed:Record<string,Stats>,
    drift:Record<string,number[]>,split:string|null,rejected:Record<string,number>},
  verification:null|{scope:string,engines:Record<string,{matched:boolean,fills:number}>,
    benchmark:{xgboost?:string,status:string,folds?:{day:string,train:number,test:number,model_mae_bp:number,baseline_mae_bp:number}[]}}};
const base='/markets/research-lab';
const rupees=(p?:number|null)=>p==null?'—':(p/100).toLocaleString('en-IN',{style:'currency',currency:'INR'});
const ist=(ms:number)=>new Date(ms).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',hour12:false});

function Evidence({data}:{data:Brief}){
  return <details><summary>Research as of {ist(data.cutoff)} IST</summary>
    {data.macro.map((n,i)=><p key={i}>{n.published} · {n.title}</p>)}
    {Object.entries(data.companies).map(([s,c])=><article key={s}>
      <strong>{s} · {c.sector}</strong>
      <p>{['fcf_yield','ev_ebitda','peer_median','roic','net_debt'].map((k,i)=>
        ['FCF yield %','EV/EBITDA','Peer median','ROIC %','Net debt/EBITDA'][i]+' '+(c.fundamentals[k]??'—')).join('  ·  ')}</p>
      {c.bear_case.length>0&&<p>{c.bear_case.join(' · ')}</p>}
      {c.news.map((n,i)=><p key={i}>{n.published} · {n.title}</p>)}
    </article>)}</details>;
}

function Results({data,move,busy}:{data:Report,move:(offset:number)=>void,busy:boolean}){
  const {summary:s,study,verification:v}=data;
  return <>
    <section className="ag-panel cash-lab">
      <header className="ag-line"><h2>{study.provider} · {study.start} – {study.end}</h2><strong>Promotion blocked</strong></header>
      <p>{data.sessions} sessions · {study.quantity} {study.quantity===1?'share':'shares'} per trade · {study.slippage_bp} bp per side · Shorts {study.short_eligible.join(', ')||'off'}</p>
      <div className="lab-grid">{Object.entries({Combined:s.total,...s.sides}).map(([name,t])=>
        <article key={name}><small>{name} · {t.count} trades · {t.wins} {t.wins===1?'win':'wins'}</small>
          <b className={(t.net??0)<0?'negative':''}>{rupees(t.net)}</b>
          <p>Double slippage {rupees(t.stressed)} · Drawdown {rupees(t.drawdown)}</p></article>)}</div>
      {data.risk&&<details><summary>Risk review · {data.risk.blockers.length} blockers</summary>
        {data.risk.blockers.map(x=><p key={x}>{x}</p>)}
        <p>{data.risk.partial_days.length} incomplete cross-sections · {data.risk.profitable_skips} profitable skips</p>
        <p>Daily sign test · {data.risk.sign_test.trials} declared trials · Adjusted p-value {data.risk.sign_test.bonferroni?.toFixed(4)??'—'}</p>
      </details>}
      <details><summary>Rejections and missed outcomes</summary>
        {Object.entries(s.rejected).map(([reason,n])=><p key={reason}>{reason} · {n} skipped · {s.missed[reason]?.count??0} priced · hypothetical {rupees(s.missed[reason]?.net)}</p>)}
        <p>These outcomes can overlap. They are excluded from account returns.</p></details>
      <details open><summary>Model comparison and drift</summary>
        {v?<><p>{v.scope}</p>{Object.entries(v.engines).map(([name,x])=><p key={name}>{name} · {x.fills} fills · {x.matched?'Matched':'Mismatch'}</p>)}
          <p>{v.benchmark.xgboost?'XGBoost':'Qlib'} · {v.benchmark.status}</p>{v.benchmark.folds?.map(f=><p key={f.day}>{f.day} · {f.train} train / {f.test} test · Mean absolute error {f.model_mae_bp.toFixed(2)} bp vs baseline {f.baseline_mae_bp.toFixed(2)} bp</p>)}</>:
          <p>No independent check saved. Use the offline verification command with the run ID below.</p>}
        <code>{data.id}</code>
        {s.split&&<p>Feature means before and from {s.split}</p>}
        {Object.entries(s.drift).map(([name,a])=><p key={name}>{name.replaceAll('_',' ')} · {a.join(' → ')}</p>)}
      </details>
      {data.limitations.map(x=><p key={x}>{x}</p>)}
    </section>
    <section className="ag-panel cash-lab">
      <header className="ag-line"><h2>Decision journal</h2><div className="ag-tools">
        <button disabled={busy||!data.offset} onClick={()=>move(data.offset-50)}>Previous</button>
        <span>{data.offset+1}–{data.offset+data.rows.length} of {s.windows}</span>
        <button disabled={busy||data.offset+50>=s.windows} onClick={()=>move(data.offset+50)}>Next</button>
      </div></header>
      {Object.entries(data.desk).map(([day,brief])=><Evidence key={day} data={brief}/>)}
      <div className="lab-scroll"><table><thead><tr>{['Decision · IST','Stock','Side','Volume ratio','Result','Net','If skipped'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{data.rows.map(r=><tr key={r.symbol+r.signal.at}><td>{ist(r.signal.at)}</td><td>{r.symbol}</td><td>{r.signal.side??'—'}</td>
          <td>{r.signal.volume_ratio?.toFixed(2)??'—'}</td><td>{r.reason??'Simulated'}</td><td>{rupees(r.trade?.net)}</td><td>{rupees(r.counterfactual?.net)}</td></tr>)}</tbody></table></div>
    </section></>;
}

export function ResearchLab({initial,exchange}:{initial:Venue;exchange?:(next:Venue)=>void}){
  const [venue,setVenue]=useState(initial);
  return <><div className="ag-tools">{(['NSE','BSE'] as const).map(v=>
    <button key={v} aria-pressed={venue===v} onClick={()=>exchange?exchange(v):setVenue(v)}>{v} cash</button>)}</div>
    <Workspace key={venue} venue={venue}/></>;
}

function Workspace({venue}:{venue:Venue}){
  const [baseline,pin]=useState<Cohort>();
  const [search,filter]=useState('');
  const [catalog,setCatalog]=useState<Catalog>(),[data,setData]=useState<Report>();
  const [error,fail]=useState(''),[busy,lock]=useState(false),[feed,choose]=useState('');
  const [names,setNames]=useState<string[]>([]),[short,allow]=useState(false);
  const [start,from]=useState(''),[end,to]=useState('');
  const request=useRef<AbortController|null>(null);
  async function load(id='',offset=0,create=false){
    request.current?.abort();
    const ctrl=request.current=new AbortController();
    const options={signal:ctrl.signal};
    lock(true);fail('');
    try{
      if(create){
        const result=await api.post<{id:string}>(base,{venue,provider:feed,symbols:names,start,end,short_eligible:short?names:[]},options);
        id=result.id;
      }
      const inventory=await api.get<Catalog>(base+'?venue='+venue,options);
      const report=id?await api.get<Report>(base+'/'+venue+'/'+id+'?offset='+offset,options):undefined;
      const reference=baseline&&report&&baseline.id!==report.id
        ?await api.get<Report>(base+'/'+venue+'/'+baseline.id+'?offset=0',options):undefined;
      if(!ctrl.signal.aborted){
        setCatalog(inventory);setData(report);
        if(reference)pin(reference.cohort);
        else if(baseline&&report?.id===baseline.id)pin(report.cohort);
      }
    }catch(e){if(!ctrl.signal.aborted){setData(undefined);pin(undefined);fail((e as Error).message)}}
    finally{if(!ctrl.signal.aborted)lock(false)}
  }
  useEffect(()=>{
    const link=new URLSearchParams(location.search);
    const id=link.get('cashRun')??'';
    void load(link.get('cashVenue')===venue&&/^[a-f0-9]{64}$/.test(id)?id:'');
    return ()=>request.current?.abort();
  },[]);
  const list=catalog?.inventory.filter(item=>item.provider===feed)??[];
  return <>
    <section className="ag-panel cash-lab">
      <header className="ag-line"><h2>Opening range research · {venue}</h2><button disabled={busy} onClick={()=>load(data?.id,data?.offset)}>Refresh lab</button></header>
      <p>Every 30 minutes, compare the close with the first 15 minutes of that window. Require 1.2× volume, simulate at the next minute close and hold for 15 minutes.</p>
      {catalog?.brief&&<Evidence data={catalog.brief}/>}
      {!!catalog?.jobs?.length&&<details><summary>Recent local research jobs</summary>
        {catalog.jobs.map(j=><p key={j.id}>{j.day} · {j.phase} · {j.action==='DELIVERED'?'Local receipt saved':j.action}
          {j.reason&&' · '+j.reason} {j.publication&&<code>{j.publication}</code>}</p>)}
      </details>}
      <form className="ag-tools" onSubmit={e=>{e.preventDefault();if(/^[a-f0-9]{64}$/.test(search))void load(search)}}>
        <label>Search studies <input value={search} placeholder="Date, feed or run ID" onChange={e=>filter(e.target.value.trim())}/></label>
        <button disabled={busy||!/^[a-f0-9]{64}$/.test(search)}>Open by ID</button>
      </form>
      {catalog?.runs.length?<label>Saved run <select disabled={busy} value={data?.id??''} onChange={e=>load(e.target.value)}>
        <option value="">Choose a run</option>{catalog.runs.filter(r=>[r.id,r.first,r.last,r.provider].some(v=>v.toLowerCase().includes(search.toLowerCase()))).map(r=><option key={r.id} value={r.id}>{r.first} – {r.last} · {r.provider} · {r.id.slice(0,12)}</option>)}</select></label>:null}
      {data&&<div className="ag-tools">
        <a href={'?agents&cashVenue='+venue+'&cashRun='+data.id}>Link to this run</a>
        {data.cohort&&<button onClick={()=>pin(data.cohort)}>Use as baseline</button>}
        {baseline&&<button onClick={()=>pin(undefined)}>Clear baseline</button>}
        {data.monitor&&<p>Drift · {data.monitor.status} · {data.monitor.priced} priced · {data.monitor.alerts.length} alerts</p>}
      </div>}
      {baseline&&data?.cohort&&baseline.id!==data.id&&<ResearchComparison left={baseline} right={data.cohort}/>}
      {catalog?.inventory.length?<fieldset disabled={busy}><div className="ag-tools">
        <label>Provider <select value={feed} onChange={e=>{choose(e.target.value);setNames([]);allow(false);setData(undefined);pin(undefined);fail('')}}>
          <option value="">Choose a feed</option>{[...new Set(catalog.inventory.map(x=>x.provider))].map(p=><option key={p}>{p}</option>)}</select></label>
        <label>From <input type="date" value={start} onChange={e=>from(e.target.value)}/></label>
        <label>Through <input type="date" value={end} onChange={e=>to(e.target.value)}/></label></div>
        <div className="ag-tools lab-symbols">{list.map(r=><button key={r.symbol} aria-pressed={names.includes(r.symbol)}
          title={r.first+' – '+r.last} onClick={()=>{setNames(old=>old.includes(r.symbol)?old.filter(x=>x!==r.symbol):[...old,r.symbol]);allow(false)}}>
          {r.symbol} · {r.sessions}</button>)}</div>
        <label><input type="checkbox" checked={short} onChange={e=>allow(e.target.checked)}/> Simulate shorts for selected stocks. Eligibility is assumed.</label>
        <p>₹1,00,000 · One share · 3 bp slippage per side · Up to 500 sessions. No broker orders.</p>
        <button className="lab-run" disabled={!names.length||names.length>50||!start||!end||start>end} onClick={()=>load('',0,true)}>Run paper study</button>
      </fieldset>:catalog&&<p>No complete cash sessions. Import minute history in Data Center or load the pinned public NSE sample.</p>}
      {catalog?.truncated&&<p>Showing the first 1,000 provider and symbol pairs.</p>}
      {catalog?.runs_truncated&&<p>Showing 200 recent studies. Enter a full run ID to open an older study.</p>}
      {busy&&<p role="status">Reading research evidence…</p>}{error&&<p role="alert">{error}</p>}
    </section>
    {data&&<Results data={data} busy={busy} move={offset=>load(data.id,offset)}/>}
    <ExperimentJournal/>
    <PracticeDesk venue={venue}/>
  </>;
}
