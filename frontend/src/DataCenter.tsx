import {useEffect,useRef,useState} from 'react';
import {ResearchCoverage,type CoverageReport} from './ResearchCoverage';
import {PriorEvidence,type FeedReport} from './PriorEvidence';
import {CalendarClock,ChevronDown,Database,RefreshCw,ShieldCheck} from 'lucide-react';
import {api} from './api';
import {useData} from './useResearchData';
import './DataCenter.css';
import {ModelSearch,ModelTraining,type Training,type SearchJob} from './ModelTraining';

type Series={symbol:string;months:string[];ticks:number;bars:number;first:number|null;last:number|null;
  missing:string[];alternate:string[];failures:{month:string;reason:string}[]};
type Inventory={training?:Training;search?:SearchJob;start:string;end:string;months:string[];rows:Series[];updated?:string;total:number;
  running:boolean;interrupted:boolean;daily:boolean;collector:{error?:string;rejected?:number};
  upstox:boolean;india:{venue:string;provider:string;symbols:number;first_day:string;last_day:string;bars:number}[];
  job:{symbol?:string;venue?:string;counts?:{status:string;n:number}[];follow?:{enabled:number}};
  contracts:{contract:string;bars:number;first:number;last:number}[]};
const url='/markets/data-center';
const number=(n:number)=>n.toLocaleString('en-US');
const day=(ms:number|null)=>ms===null?'—':new Date(ms).toISOString().slice(0,10);
const metal:Record<string,string>={XAUUSD:'Gold',XAGUSD:'Silver'};

function Coverage({row,months}:{row:Series;months:string[]}) {
  const [open,toggle]=useState(false);
  const pending=months.filter(m=>!row.months.includes(m));
  const gaps=new Set(row.missing.map(d=>d.slice(0,7)));
  return <div className="dc-line">
    <button className="dc-grid" onClick={()=>toggle(!open)} aria-expanded={open}>
      <span className="dc-symbol">{row.symbol}<small>{metal[row.symbol]??'Forex'}</small></span>
      <span className="dc-map" aria-label={row.months.length+' of '+months.length+' months'}>
        {months.map(m=><i key={m} title={m+(gaps.has(m)?' · Empty weekdays':pending.includes(m)?' · No file':' · Indexed')}
          className={gaps.has(m)?'gap':pending.includes(m)?'empty':''}/>)}
      </span>
      <span>{row.months.length} / {months.length}</span>
      <span>{number(row.ticks)}</span><span>{number(row.bars)}</span>
      <span className={row.missing.length?'dc-warn':''}>{row.months.length?row.missing.length:'—'}</span>
      <ChevronDown size={16}/>
    </button>
    {open&&<div className="dc-detail">
      <b>{day(row.first)} to {day(row.last)} UTC</b>
      <p>{number(row.ticks)} ticks · {number(row.bars)} minute bars</p>
      {!!row.alternate.length&&<p>Separate MT5 quotes available · {row.alternate.join(', ')}</p>}
      <p>{pending.length?'Unindexed months · '+pending.join(', '):'All requested months indexed.'}</p>
      {!!row.missing.length&&<p>Weekdays without quotes · {row.missing.join(', ')}</p>}
      {!!row.failures.length&&<p>Last checks · {[...new Set(row.failures.map(r=>r.reason))].join(', ')}. Sync again to retry.</p>}
    </div>}
  </div>;
}

export function DataCenter({workspace}:{workspace?:string}){
  const [rev,reload]=useState(0);
  const response=useData<Inventory>(url,rev);
  const data=response?.data;
  const [message,setMessage]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [venue,setVenue]=useState(workspace??'NSE');
  const [symbol,setSymbol]=useState('');
  const [isin,setIsin]=useState('');
  useEffect(()=>{
    const tick=()=>{if(!document.hidden)reload(r=>r+1);};
    const onVisibility=()=>{if(!document.hidden)reload(r=>r+1);};
    const id=window.setInterval(tick,data?.training?.running||data?.search?.running?1000:data?.running?2500:12000);
    document.addEventListener('visibilitychange',onVisibility);
    return ()=>{window.clearInterval(id);document.removeEventListener('visibilitychange',onVisibility);};
  },[data?.running,data?.training?.running,data?.search?.running]);
  async function update(path:string,body:object,success:string){
    setBusy(true);setError('');setMessage('');
    try{await api.post(url+path,body);setMessage(success);reload(r=>r+1)}
    catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  if(!data)return <section className="dc"><h1>AI Data Center</h1>
    <p role="status">{response?.error??'Reading local history…'}</p>
    {response?.error&&<button onClick={()=>reload(r=>r+1)}>Retry</button>}</section>;
  const count=data.rows.reduce((n,r)=>n+r.months.length,0);
  const total=(key:'ticks'|'bars')=>number(data.rows.reduce((n,r)=>n+r[key],0));
  const years=data.months.filter((_,index)=>index%12===0);
  return <section className="dc">
    <div className="dc-top">
      <div><h1>AI Data Center</h1>{workspace&&<span className="in-heading">Workspace · {workspace} / INR / IST</span>}<p>Historical data for model research · All markets</p></div>
      <div className="dc-actions">
        <button aria-pressed={data.daily} disabled={busy} onClick={()=>update('/schedule',{enabled:!data.daily},
          data.daily?'Daily sync paused.':'Daily sync enabled while the local API runs.')}>
          <CalendarClock size={16}/> Daily sync {data.daily?'on':'off'}</button>
        <button className="dc-primary" disabled={busy||data.running||data.training?.running||data.search?.running} onClick={()=>update('/sync',{},'Sync requested. Coverage updates during verification.')}>
          <RefreshCw size={16}/>{data.running?'Syncing…':'Sync now'}</button>
      </div>
    </div>
    {(message||error)&&<p role="status" className={error?'dc-warn':''}>{error||message}</p>}
    {(data.interrupted||data.collector.error||!!data.collector.rejected)&&<p role="alert" className="dc-warn">
      {data.interrupted?'Collection interrupted. ':''}{data.collector.error??''}
      {data.collector.rejected?' MNQ files rejected · '+data.collector.rejected:''} Check the source and retry sync.</p>}
    {data.search&&<ModelSearch job={data.search} busy={busy} daily={data.daily}
      toggle={()=>update('/search-schedule',{enabled:!data.search?.enabled},'')}/>}
    <ModelTraining job={data.training??{}} disabled={busy||data.running||data.search?.running||count!==data.total||data.interrupted}
      start={target_r=>update('/train',{target_r},'')}/>
    <section className="dc-panel">
      <div className="dc-top dc-pad"><div><h2><Database size={17}/> Forex &amp; metals</h2>
        <p>Exness Standard · {data.start} to {data.end} UTC</p></div>
        <span className="dc-status"><ShieldCheck size={16}/>{data.updated?'Checked '+new Date(data.updated).toISOString().slice(0,16).replace('T',' ')+' UTC':'Awaiting first sync'}</span>
      </div>
      <div className="dc-facts">
        <div><small>Bid / ask ticks</small><strong>{total('ticks')}</strong></div>
        <div><small>One-minute bars</small><strong>{total('bars')}</strong></div>
        <div><small>Monthly files indexed</small><strong>{count} <em>/ {data.total}</em></strong></div>
      </div>
      <div className="dc-grid dc-head">
        <span>Instrument</span><span className="dc-years">{years.map(y=><span key={y}>{y.slice(0,4)}</span>)}</span>
        <span>Months</span><span>Ticks</span><span>1m bars</span><span>Empty days</span><span/>
      </div>
      {data.rows.map(row=><Coverage key={row.symbol} row={row} months={data.months}/>)}
      <div className="dc-pad dc-note">
        <div className="dc-legend"><span><i/>Indexed</span><span><i className="gap"/>Empty weekdays</span><span><i className="empty"/>No file</span></div>
        <p>Empty days count weekdays without quotes in indexed files, including holidays. Open an instrument for dates.</p>
        {data.rows.some(r=>r.alternate.length>0)&&<p>Separate MT5 history · {data.rows.filter(r=>r.alternate.length).map(r=>r.symbol+' ('+r.alternate.length+' days)').join(', ')}. Excluded from Exness totals.</p>}
        <p>Daily sync runs after 03:00 UTC while the API is open. It refreshes quotes and scans the MNQ inbox.</p>
      </div>
    </section>
    <CashCoverage workspace={workspace}/>
    <div className="dc-sources">
      <section className="dc-panel dc-pad"><h2>India · NSE &amp; BSE</h2>
        {data.india.map(r=><p key={r.venue+r.provider}><b>{r.venue} · {r.provider}</b> · {number(r.bars)} bars across {r.symbols} listings<br/>{r.first_day} to {r.last_day}</p>)}
        {!data.upstox?<p className="dc-warn">Set up Upstox in India → Settings to queue minute history and daily updates.</p>:
        <form onSubmit={e=>{e.preventDefault();void update('/india',{venue,symbol,isin},'Indian history queued with daily updates.')}}>
          <label>Exchange<select value={venue} onChange={e=>setVenue(e.target.value)}><option>NSE</option><option>BSE</option></select></label>
          <label>Symbol<input required value={symbol} maxLength={20} onChange={e=>setSymbol(e.target.value.toUpperCase())}/></label>
          <label>ISIN<input required value={isin} pattern="IN[A-Z0-9]{9}[0-9]" onChange={e=>setIsin(e.target.value.toUpperCase())}/></label>
          <button disabled={busy}>Queue history + daily updates</button></form>}
        {data.job.symbol&&<p>Latest queue · {data.job.venue} {data.job.symbol} · {data.job.counts?.map(x=>x.n+' '+x.status).join(', ')}</p>}
      </section>
      <section className="dc-panel dc-pad"><h2>MNQ · CME futures</h2>
        {data.contracts.length?data.contracts.map(c=><p key={c.contract}>{c.contract} · {number(c.bars)} bars · {day(c.first*1000)} to {day(c.last*1000)}</p>):
          <p className="dc-warn">Awaiting licensed contract files</p>}
        <p>Save Databento GLBX.MDP3 one-minute CSVs with outright symbols in <code>market/ai-data/mnq-inbox</code> under research storage. Select Sync now to import.</p>
        <a href="https://databento.com/docs/api-historical/metadata" target="_blank" rel="noreferrer">Check historical cost estimates ↗</a>
      </section>
    </div>
  </section>;
}

type SignalReview={
  id:string;
  scope:string;
  feed:FeedReport;
  fundamentals?:{
    issuer_id:string;
    filing:{period:string;frequency:string;scope:string;published:string;source:string}|null;
    ratios:Record<string,{value:number|null;reason:string|null}>;
    adverse_effects:string[];
    expectation:{source:string|null;reason:string|null};
  }|null;
  signals:{
    id:string;cutoff_ms:number;side:string|null;reason:string|null;
    features:{intraday_volume:number|null;same_time_volume:number|null}|null;
    review:{disposition:string;vetoes:string[];findings:{area:string;status:string;detail:string}[]};
  }[];
  headlines:Record<string,{items:{id:string;title:string}[];omitted:number}>;
};

function CashCoverage({workspace}:{workspace?:string}){
  const [venue,setVenue]=useState(workspace??'NSE');
  const [pending,setPending]=useState(false);
  const [error,setError]=useState('');
  const [report,setReport]=useState<CoverageReport>();
  const [review,setReview]=useState<{symbol:string;day:string;data:SignalReview}>();
  const [loading,setLoading]=useState(false);
  const request=useRef<AbortController|null>(null);
  useEffect(()=>()=>request.current?.abort(),[]);
  function reset(){
    request.current?.abort();
    setReview(undefined);setLoading(false);
    setReport(undefined);setError('');setPending(false);
  }
  async function windows(index:number){
    if(!report)return;
    request.current?.abort();
    const ctrl=request.current=new AbortController();
    const {day,symbol}=report.rows[index];
    setReview(undefined);setLoading(true);setError('');
    try{
      const data=await api.post<SignalReview>('/markets/research-lab/coverage/'+venue+'/'+report.id+'/snapshot?offset='+index,{},{signal:ctrl.signal});
      if(!ctrl.signal.aborted)setReview({symbol,day,data});
    }catch(e){if(!ctrl.signal.aborted)setError((e as Error).message)}
    finally{if(!ctrl.signal.aborted)setLoading(false)}
  }
  async function inspect(form:HTMLFormElement){
    const fields=new FormData(form);
    const symbols=String(fields.get('symbols')).trim().toUpperCase().split(/[,\s]+/);
    reset();
    const ctrl=request.current=new AbortController();
    setPending(true);
    try{
      const result=await api.post<CoverageReport>('/markets/research-lab/coverage',{
        venue,symbols,provider:fields.get('provider'),start:fields.get('start'),end:fields.get('end'),
        clock:fields.get('clock')
      },{signal:ctrl.signal});
      if(!ctrl.signal.aborted)setReport(result);
    }catch(e){if(!ctrl.signal.aborted)setError((e as Error).message)}
    finally{if(!ctrl.signal.aborted)setPending(false)}
  }
  return <section className="dc-panel dc-pad rc-panel" aria-label="Cash session coverage">
    <h2>Cash session coverage</h2>
    {workspace&&venue!==workspace&&<p className="dc-warn">Coverage uses {venue}. Your workspace remains {workspace}.</p>}
    <p>Check saved minutes against the exchange calendar. Up to 500 symbol-days including closures. Checks and window reviews save local receipts.</p>
    <form onChange={reset} onSubmit={e=>{e.preventDefault();void inspect(e.currentTarget)}}>
      <label>Venue<select value={venue} onChange={e=>setVenue(e.target.value)}><option>NSE</option><option>BSE</option></select></label>
      <label>Provider<select key={venue} name="provider"><option>UPSTOX</option><option>{'KITE_'+venue}</option>
        <option>YAHOO</option>{venue==='NSE'&&<option>PUBLIC_NSE_COMMUNITY</option>}</select></label>
      <label>Symbols<input name="symbols" required placeholder="INFY, HDFCBANK" maxLength={1100}/></label>
      <label>From<input name="start" type="date" required/></label>
      <label>Through<input name="end" type="date" required/></label>
      <label>Issuer evidence<select name="clock"><option value="RECEIVED">Received by open</option>
        <option value="PUBLISHED">Published by open · retrospective</option></select></label>
      <button disabled={pending}>{pending?'Checking…':'Check saved sessions'}</button>
    </form>
    {error&&<p role="alert" className="dc-warn">{error}</p>}
    {report&&<ResearchCoverage report={report} onSignals={windows}/>}
    {loading&&<p role="status">Reading decision windows…</p>}
    {review&&<section aria-label="Historical windows" className="rc-report">
      <h2>{review.symbol} · {review.day} · IST</h2>
      <p>{review.data.scope}</p>
      <p>Saved window review · <code>{review.data.id}</code></p>
      <PriorEvidence report={review.data.feed}/>
      <details><summary>Financial evidence received by the open</summary>
        {review.data.fundamentals?<FinancialEvidence data={review.data.fundamentals}/>:
          <p>No verified issuer at the opening cutoff.</p>}
      </details>
      {!review.data.signals.length?<p>No completed decision windows.</p>:
        <div className="rc-scroll"><table>
          <caption>Volume multiples compare the last five minutes with the preceding ten and the same time across five prior sessions.</caption>
          <thead><tr><th>Close</th><th>Direction</th><th>Price and volume check</th>
            <th>Intraday</th><th>Five sessions</th><th>Research findings</th></tr></thead>
          <tbody>{review.data.signals.map(s=><tr key={s.id}>
            <td>{new Date(s.cutoff_ms).toLocaleTimeString('en-GB',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'})}</td>
            <td>{s.side??'—'}</td><td>{s.reason?.replaceAll('_',' ')??'Passed'}</td>
            <td>{s.features?.intraday_volume??'—'}</td><td>{s.features?.same_time_volume??'—'}</td>
            <td style={{whiteSpace:'normal',minWidth:'16rem'}}><details>
              <summary>{s.review.disposition.replaceAll('_',' ')}</summary>
              {s.review.vetoes.length>0&&<p>Vetoes · {s.review.vetoes.join(', ').replaceAll('_',' ')}</p>}
              {s.review.findings.map(f=><p key={f.area}><strong>{f.area} · {f.status}</strong> {f.detail}</p>)}
            </details></td>
          </tr>)}</tbody>
        </table></div>}
      <details><summary>Headlines received by the open</summary>
        {Object.entries(review.data.headlines).map(([name,group])=><div key={name}>
          <b>{name==='*'?'Market':name} · {group.items.length} shown · {group.omitted} omitted</b>
          {group.items.map(item=><p key={item.id}>{item.title}</p>)}
        </div>)}
      </details>
    </section>}
  </section>;
}

function FinancialEvidence({data}:{data:NonNullable<SignalReview['fundamentals']>}){
  const f=data.filing;
  return <>
    <p>{data.issuer_id} · {f?[f.period,f.frequency,f.scope].join(' · '):'No filing available'}</p>
    {f&&<p>Published {f.published} · {f.source}</p>}
    {Object.entries(data.ratios).map(([name,item])=><p key={name}>
      {name.replaceAll('_',' ')} · {item.value===null?(item.reason??'Unavailable'):
      item.value.toLocaleString('en-GB',{maximumFractionDigits:3})+(name.endsWith('_pct')?'%':'×')}
    </p>)}
    {data.adverse_effects.map(effect=><p key={effect}>{effect.replaceAll('_',' ')}</p>)}
    <p>Expectations · {data.expectation.source??data.expectation.reason??'Unverified'}</p>
  </>;
}
