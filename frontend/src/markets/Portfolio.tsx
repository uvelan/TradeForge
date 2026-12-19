import {policy} from './providerPolicy';
import { JournalLink } from './JournalLink';
import { CashLab, extras } from './CashLab';
import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { root, stamp, useAction } from './model';
import type { Scope, Capture, CatalogItem } from './model';

const labels = {
  capital:'Starting capital · ₹',risk:'Trade risk · bps',daily_loss:'Day loss limit · bps',
  stop:'Stop · bps',reward:'Target · R',slots:'Exposure slots',slip:'Slippage · paise per share',
  window:'Lookback · minutes',volume_pct:'Minimum volume · % of mean',
};
type Key = keyof typeof labels;
const keys = Object.keys(labels) as Key[];
const defaults = {...extras,capital:100000,risk:50,daily_loss:150,stop:50,reward:2,slots:3,slip:5,window:15,volume_pct:150,
  signal:'RANGE',side:'BOTH',trailing:false,partial:false};
type Summary={trades:number;wins:number;net:number|null;expectancy:number|null;fees:number;drawdown:number;open:number;blocked:number};
type Fill={at:number;symbol:string;price:number;net:number;quantity:number;side:number;reason:string;fees:Record<string,number>};
type Period={summary:Summary;fills:Fill[]};
type Report={version?:number;matching_version?:string;warning?:string;selection?:{signal:string;window:number;score:number|null;summary:Summary}[];id:string;venue:string;request:{rules:typeof defaults};periods:Record<string,Period>;
  days:{day:string;net:number;balance:number;halted:boolean;period:string}[]};
type Account=Period & {matching_version?:string;marks?:{symbol:string;gross_unrealized:number|null;exposure:number|null}[];traces?:Record<string,{reason:string}|null>;decisions?:Record<string,string>;id:string;session:string;venue:string;cursor:number;status:string;rules:typeof defaults;ignored:number};
const rupees=(n:number|null)=>n==null?'—':(n/100).toLocaleString('en-IN',{style:'currency',currency:'INR'});

function SummaryCard({value}: {value:Period}) {
  const s=value.summary;
  return <>
    <div className="mx-kpis">{Object.entries({
      'Net':rupees(s.net),'Closed':s.trades,'Wins':s.wins,'Per trade':rupees(s.expectancy),'Charges':rupees(s.fees),
      'Drawdown':rupees(s.drawdown),'Open':s.open,'Blocked':s.blocked,
    }).map(([label,v])=><div key={label}><small>{label}</small><strong>{v}</strong></div>)}</div>
    <details><summary>Fill ledger · {value.fills.length}</summary>
      <div className="md-table"><table><thead><tr>{['IST','Stock','Action','Qty','Price','Costs','Cash flow','Reason'].map(k=><th key={k}>{k}</th>)}</tr></thead>
        <tbody>{value.fills.map((f,i)=><tr key={i}>
          <td>{stamp('NSE',f.at,true)}</td><td>{f.symbol}</td><td>{f.side===1?'BUY':'SELL'}</td><td>{f.quantity}</td>
          <td>{rupees(f.price)}</td><td><details><summary>{rupees(Object.values(f.fees).reduce((a,b)=>a+b,0))}</summary>
            {Object.entries(f.fees).map(([key,n])=><div key={key}>{key} · {rupees(n)}</div>)}</details></td>
          <td>{rupees(f.net)}</td><td>{f.reason}</td></tr>)}</tbody></table></div>
    </details>
  </>;
}

export function Portfolio({scope,symbols,capture,preview=false,builder=false,onTest}: {builder?:boolean;onTest?:()=>void;preview?:boolean;scope:Scope;symbols:string[];capture?:Capture}) {
  const {venue}=scope;
  const [params,set]=useState(defaults);
  const [description,describe]=useState('');
  const [suggestion,suggest]=useState<{model:string;changes:Pick<typeof defaults,'signal'|'window'|'side'|'volume_pct'|'structure'>}>();
  const [audit,inspect]=useState<{account:string;id:string}>();
  const [registry,setRegistry]=useState("");
  const [membership,setMembership]=useState("");
  const [filters,editFilters]=useState('[]');
  function configuration() {
    let parsed:unknown;
    try { parsed=JSON.parse(filters); } catch { throw Error('Use a JSON array of conditions.'); }
    if(!Array.isArray(parsed))throw Error('Use a list of conditions.');
    return {...params,filters:parsed};
  }
  const [pin,setPin]=useState<{id:string;rules:string}>();
  const draftRevision=useRef(0);
  useEffect(()=>{
    draftRevision.current++;
    suggest(undefined);
  },[params,filters,pin,description]);
  function ruleId(){
    try{return pin&&pin.rules===JSON.stringify(configuration())?pin.id:null;}
    catch{return null;}
  }
  const [version,refresh]=useState(0);
  const sessions=useData<(CatalogItem & {session_end:number;disputed:number})[]>(root+'/sessions?venue='+venue,version);
  const accounts=useData<Account[]>(root+'/forward?venue='+venue,version,true);
  const lock=useData<{locked:boolean;blockers:Record<string,string>}>(root+'/paper/lock',version,true);
  const [reason,explain]=useState(''),[reviewer,identify]=useState('');
  const saved=useData<{id:string;created:number}[]>(root+'/reports?kind=PORTFOLIO&venue='+venue,version);
  const [start,from]=useState(''),[end,to]=useState(''),[holdout,cut]=useState('');
  const [selected,choose]=useState<string[]>([]);
  const [journal,showJournal]=useState<{account:string;journal:string;flags:{symbol:string;flag:string;exercise:string}[]}>();
  const [report,view]=useState<Report>();
  const [status,note]=useState('');
  const {run,busy,error}=useAction();
  const [stockList,setStockList]=useState('');
  const stocks=stockList.trim()?Array.from(new Set(stockList.toUpperCase().split(/[,\s]+/).filter(Boolean))):symbols;
  const rows=(sessions?.data??[]).filter(s=>stocks.includes(s.symbol)&&(!start||s.day>=start)&&(!end||s.day<=end));
  const valid=rows.filter(s=>!s.disputed&&!s.missing&&s.basis==='TRADE'&&s.through===s.session_end);
  const eligible=new Set(valid.map(s=>s.id));
  const chosen=valid.filter(s=>selected.includes(s.id));
  const ids=chosen.map(s=>s.id);
  const sources=[...new Set(chosen.map(s=>s.provider))];
  const active=capture?.venue===venue && capture.state==='RUNNING';
  return <section id="cash-portfolio" tabIndex={-1}>
     {builder?<div className="md-title"><h3>Cash rules · {venue}</h3><button onClick={onTest}>Test in Strategy Lab</button></div>:
    <div className="md-title"><h3>Portfolio lab · {venue}</h3><button onClick={()=>refresh(x=>x+1)}>Refresh catalog</button></div>}
    {!preview&&<label>Stocks for historical research
      <input value={stockList} placeholder={symbols.join(', ')} disabled={busy}
        onChange={e=>{setStockList(e.target.value);choose([]);view(undefined);}}/>
      Separate stock symbols with commas. Leave blank to use the watchlist. Forward accounts use the recording.
    </label>}
    <p>Selected universe · {stocks.join(' · ')}. One position per instrument per day. Shared capital across symbols.
      Estimated charges include brokerage, transaction costs, STT, GST, stamp duty and SEBI fees.</p>
    {!builder&&<>
    {!document.querySelector('meta[name="tradeforge-preview"]')&&<div className="md-inline">
      <button className="md-warn" disabled={busy} onClick={()=>run(async()=>{
        const data=await api.post<{accounts:number}>(root+'/paper/emergency',{});
        note('Paper entries locked. Pending signals cancelled across '+data.accounts+' accounts. Open positions need a later eligible quote.');refresh(n=>n+1);
      })}>Halt all Indian paper accounts</button>
      <button disabled={busy} onClick={()=>run(async()=>{await api.post(root+'/paper/reset',{});note('New paper accounts allowed.');refresh(n=>n+1);})}>Reset paper lock</button>
    </div>}
    {lock?.data?.locked&&<article><h4>Paper entries locked</h4>
      <label>Reconciliation evidence<input value={reason} maxLength={400} onChange={e=>explain(e.target.value)}/></label>
      {Object.entries(lock.data.blockers).map(([account,text])=><p key={account}>{account} · {text}
        <button disabled={busy||reason.trim().length<8} onClick={()=>run(async()=>{
          await api.post(root+'/paper/resolve',{account,reason,session:active?capture?.id:null});
          refresh(n=>n+1);explain('');
        })}>Verify flat or continue exits on active recording</button></p>)}
    </article>}
    {report?.warning&&<p role="alert">{report.warning}</p>}
    </>}
    <fieldset disabled={busy}>
      {!builder&&<>
      <div className="md-inline">
        <label>First day<input type="date" value={start} onChange={e=>from(e.target.value)}/></label>
        <label>Last day<input type="date" value={end} onChange={e=>to(e.target.value)}/></label>
        <label>Holdout begins<input type="date" value={holdout} onChange={e=>cut(e.target.value)}/></label>
        <button disabled={preview||!start||!end||!stocks.length||stocks.length>12} onClick={()=>run(async()=>{
          note('Fetching missing days…');
          try {
            const data=await api.post<{status:string;symbol:string;day:string;reason?:string}[]>(root+'/fill/automatic',{venue,symbols:stocks,start,end,priority:policy(venue).daily});
            note(data.map(s=>[s.symbol,s.day,s.status,s.reason].filter(Boolean).join(' ')).join(' · '));
          } finally {refresh(x=>x+1);}
        })}>Fill history gaps</button>
      </div>
      {status&&<p className="mx-log">{status}</p>}
      {rows.some(s=>s.disputed)&&<details><summary>Quarantined history · excluded from research</summary>
        <p>Compare digests under Data and practice. Selecting one revision keeps all others blocked. For an ISIN conflict, enter a dated register below before selecting the matching Upstox revision.</p>
        <label>Reviewer<input value={reviewer} onChange={e=>identify(e.target.value)}/></label>
        <label>Source and rationale<input value={reason} onChange={e=>explain(e.target.value)}/></label>
        {rows.filter(s=>s.disputed).map(s=><p key={s.id} style={{overflowWrap:'anywhere'}}>{s.day} · {s.symbol} · {s.provider} · {s.id}
          <button disabled={reason.trim().length<12||reviewer.trim().length<2} onClick={()=>run(async()=>{
            await api.post(root+'/sessions/resolve',{selected:s.id,reviewer,rationale:reason,registry_id:registry||null});
            refresh(n=>n+1);explain('');choose([]);view(undefined);
          })}>Select this revision</button></p>)}
      </details>}
      {sources.length>1&&<p role="alert">Mixed providers · {sources.join(', ')}. Different price and session conventions may affect this backtest.</p>}
      {selected.length>ids.length&&<p role="alert">Some selected sessions are incomplete, disputed or unavailable and will be excluded.</p>}
      <details open><summary>{ids.length} selected · {rows.length} saved sessions</summary>
        <div className="md-inline">
          <button onClick={()=>{
            const seen=new Set<string>();
            choose(valid.filter(s=>{const k=s.day+s.symbol;if(seen.has(k))return false;seen.add(k);return true;}).slice(0,500).map(s=>s.id));
          }}>Select newest per stock and day</button><button onClick={()=>choose([])}>Clear</button>
        </div>
        <div className="mx-scroll">{rows.map(s=><label className="mx-check" key={s.id}>
          <input type="checkbox" disabled={!eligible.has(s.id)} checked={ids.includes(s.id)}
            onChange={e=>choose(e.target.checked?[...selected,s.id]:selected.filter(k=>k!==s.id))}/>
          {s.disputed?'Quarantined · ':''}{s.day} · {s.symbol} · {s.provider} · {s.count} bars · {s.missing} missing · {s.id.slice(0,8)}
          {s.through!==s.session_end?' · unfinished day':''}{s.basis!=='TRADE'?' · sample counts only':''}
        </label>)}</div>
      </details>
      </>}
      <div className="md-grid cash-fields">
        <label>Signal<select value={params.signal} onChange={e=>set({...params,signal:e.target.value})}>
          <option value="RANGE">Opening range</option><option value="VWAP">Rolling VWAP reclaim</option>
          <option value="TREND">Trend continuation</option></select></label>
        <label>Direction<select value={params.side} onChange={e=>set({...params,side:e.target.value})}>
          <option>BOTH</option><option>BUY</option><option>SELL</option></select></label>
        {keys.map(k=><label key={k}>{labels[k]}<input type="number" value={params[k]} min={0}
          onChange={e=>set({...params,[k]:Number(e.target.value)})}/></label>)}
        <label className="mx-check"><input type="checkbox" checked={params.partial} onChange={e=>set({...params,partial:e.target.checked})}/>Reduce half at 1R</label>
        <label className="mx-check"><input type="checkbox" checked={params.trailing} onChange={e=>set({...params,trailing:e.target.checked})}/>Trail by initial stop</label>
      </div>
      <div className="md-grid cash-registers">
        <label>Optional dated ISIN register · Upstox<input value={registry} maxLength={64} onChange={e=>setRegistry(e.target.value.trim())}/></label>
        {venue==='NSE'&&<label>Optional dated membership receipt<input value={membership} maxLength={64}
          onChange={e=>setMembership(e.target.value.trim())}/></label>}
      </div>
      <p>{membership?'Checks historical membership for each selected stock and day. Unavailable instruments can bias results.':'Selection may contain survivorship bias. A current watchlist cannot establish historical membership.'}</p>
      <CashLab expanded={builder} ruleId={ruleId()} bind={setPin} registry={registry} membership={membership||null} venue={venue} params={params} set={p=>set(p)} configuration={configuration}
        restore={v=>editFilters(JSON.stringify(v))} ids={ids}/>
      {!preview&&<details><summary>Draft entry rules with a local model</summary>
        <p>Describe an opening range, trend or VWAP setup. Review the proposed direction, window, volume and structure.
          Applying replaces those five fields. Existing risk settings and extra filters stay in place.</p>
        <textarea aria-label="Describe a paper setup" maxLength={1800} value={description} disabled={busy}
          onChange={e=>{describe(e.target.value);suggest(undefined);}}/>
        <button disabled={busy||description.trim().length<12||params.manual_paper} onClick={()=>run(async()=>{
          suggest(undefined);
          const revision=draftRevision.current;
          const response=await api.post<NonNullable<typeof suggestion>>(root+'/cash-rules/draft',{description,rules:configuration()});
          if(revision===draftRevision.current)suggest(response);
        })}>Draft entry conditions</button>
        {suggestion&&<div><p>{suggestion.model} · unverified draft</p>
          <pre className="mx-data">{JSON.stringify(suggestion.changes,null,2)}</pre>
          <button disabled={busy||params.manual_paper} onClick={()=>{
            const {signal,side,window,volume_pct,structure}=suggestion.changes;
            set({...params,signal,side,window,volume_pct,structure});setPin(undefined);view(undefined);suggest(undefined);
          }}>Apply to editor</button>
          <button onClick={()=>suggest(undefined)}>Discard</button>
          <p>Choose a separate holdout, then run a backtest and walk-forward validation before saving.</p>
        </div>}
      </details>}
      <details><summary>Custom entry rules</summary>
        <p>All conditions must pass. Use return_bps, range_bps, volume_pct, distance_vwap_bps or efficiency_pct.
          Operators are gt, gte, lt and lte with integer thresholds. Empty brackets disable the extra filter.</p>
        <textarea aria-label="Entry conditions JSON" value={filters} onChange={e=>editFilters(e.target.value)}/>
        <button onClick={()=>editFilters(JSON.stringify([{field:'efficiency_pct',op:'gte',threshold:40}]))}>Insert trend filter</button>
      </details>
      {!builder&&<>
      <div className="md-inline">
        <button className="md-primary" disabled={params.manual_paper||!ids.length||ids.length>500} onClick={()=>run(async()=>{
          view(undefined);view(await api.post<Report>(root+'/portfolio',{ids,rule_id:ruleId(),rules:configuration(),holdout,registry_id:registry||null,membership:membership||null}));refresh(x=>x+1);
        })}>Run backtest</button>
        <button disabled={params.manual_paper||!holdout||!ids.length||ids.length>100} onClick={()=>run(async()=>{
          view(undefined);
          const best=await api.post<Report>(root+'/discover',{ids,rule_id:ruleId(),rules:configuration(),holdout,registry_id:registry||null,membership:membership||null});
          view(best);setPin(undefined);set(best.request.rules);refresh(x=>x+1);
        })}>Compare 9 variants</button>
        <select aria-label="Saved portfolio reports" value="" onChange={e=>{
          const key=e.target.value;if(key)void run(async()=>{
            const data=await api.get<Report>(root+'/reports/'+key);if(data.venue!==venue)throw Error('Select a report for '+venue);
            view(data);setPin(data.matching_version?{id:data.matching_version,rules:JSON.stringify(data.request.rules)}:undefined);set(data.request.rules);editFilters(JSON.stringify((data.request.rules as {filters?:unknown}).filters??[]));
          });
        }}><option value="">Saved runs</option>{saved?.data?.map(s=><option value={s.id} key={s.id}>{stamp(venue,s.created,true)} · {s.id.slice(0,8)}</option>)}</select>
      </div>
      <p>Forward paper accounts follow the active recording's symbols. Only quotes received after a decision can fill an entry.
        A recording ending with open risk leaves net unavailable.</p>
      <label className="mx-check"><input type="checkbox" checked={!!params.manual_paper}
        onChange={e=>set({...params,manual_paper:e.target.checked})}/>Manual paper account · use the Feed chart instead of automatic signals</label>
      <button disabled={!active} onClick={()=>run(async()=>{
        await api.post(root+'/forward',{session:capture?.id,rule_id:ruleId(),rules:configuration()});refresh(x=>x+1);
      })}>Start forward paper account {active?'· '+capture?.symbols.join(', '):'· recording required'}</button>
      </>}
    </fieldset>
    {(error||sessions?.error||accounts?.error||saved?.error)&&<p role="alert">{error||sessions?.error||accounts?.error||saved?.error}</p>}
    {!builder&&<>
    {report&&report.version!==4&&<p role="alert">Earlier strategy semantics · inspection only. Run a new holdout to compare.</p>}
    {report&&<article><h3>{report.venue} · {report.request.rules.signal} · {report.id.slice(0,12)}</h3>{report.matching_version&&<p>Matching rule version · {report.matching_version}</p>}
      {report.selection&&<details><summary>Development ranking · net minus closed drawdown</summary>
        {report.selection.map(v=><p key={v.signal+v.window}>{v.signal} · {v.window} min · {v.summary.trades} trades · score {rupees(v.score)}</p>)}
        <p>At least three development trades required. A winning rank can still represent a loss.</p></details>}
      {Object.entries(report.periods).map(([k,b])=><div key={k}><h4>{k}</h4><SummaryCard value={b}/></div>)}
      <details><summary>Daily balances · {report.days.length}</summary>
        {report.days.map(d=><p key={d.day}>{d.day} · {d.period} · net {rupees(d.net)} · balance {rupees(d.balance)} {d.halted?'· halted':''}</p>)}
      </details><a href={'/research/api/markets/reports/'+report.id} download={report.id+'.json'}>Export full report</a>
    </article>}
    {accounts?.data?.filter(a=>a.venue===venue).map(a=>{
      const comparison=report?.version===4?report.periods.holdout:undefined;
      const compatible=!report?.warning&&report?.venue===venue&&Object.entries(report.request.rules).every(([k,v])=>JSON.stringify(a.rules[k as keyof typeof defaults])===JSON.stringify(v));
      return <article key={a.id}>
        <div className="md-title"><strong>Forward · {a.rules.signal} · {a.status} · {a.id.slice(0,8)}</strong>
          {a.status==='RUNNING'&&<button className="md-warn" disabled={busy} onClick={()=>run(async()=>{
            await api.post(root+'/forward/'+a.id+'/halt',{});refresh(x=>x+1);
          })}>Halt and exit on next quotes</button>}</div>
        <small>Sequence {a.cursor} · {a.ignored} excluded</small>
        {a.cursor>0&&<a download href={'/research/api/markets/forward/'+a.id+'/replay?session='+a.session+'&through='+a.cursor}>Recompute frozen ledger</a>}
        {a.matching_version&&<p>Matching rule version · {a.matching_version}</p>}
        <p>{Object.entries(a.decisions??{}).map(([s,r])=>s+" · "+r+" "+(a.traces?.[s]?.reason??"")).join(" / ")}</p><SummaryCard value={a}/>
        {a.marks?.map(m=><p key={m.symbol}>{m.symbol} · {m.exposure==null?'Unpriced or stale':'Exposure '+rupees(m.exposure)+' · gross unrealized '+rupees(m.gross_unrealized)+' before exit costs'}</p>)}
        {['COMPLETE','HALTED','RECONCILED'].includes(a.status)&&a.summary.trades>0&&
          <button disabled={busy} onClick={()=>run(async()=>showJournal(await api.post<NonNullable<typeof journal>>(root+'/forward/'+a.id+'/journal',{})))}>
            Verify outcome and link to journal</button>}
        {!preview&&['COMPLETE','HALTED','RECONCILED'].includes(a.status)&&
          <button disabled={busy} onClick={()=>run(async()=>inspect(await api.post<NonNullable<typeof audit>>(root+'/forward/'+a.id+'/audit',{})))}>
            Audit paper fills and feed quality</button>}
        {audit?.account===a.id&&<details open><summary>Reconciled paper ledger · simulated prices</summary>
          <a download href={'/research/api/markets/reports/'+audit.id}>Export audit</a>
          <pre className="mx-data">{JSON.stringify(audit,null,2).slice(0,16000)}</pre></details>}
        {journal?.account===a.id&&<div><p><JournalLink id={journal.journal}/> · independent paper scenario</p>
          {journal.flags.map((f,i)=><p key={i}>{f.symbol} · {f.flag} · {f.exercise}</p>)}</div>}
        {compatible&&comparison&&a.summary.expectancy!=null&&comparison.summary.expectancy!=null&&
          <p>Descriptive difference vs selected holdout · {rupees(a.summary.expectancy-comparison.summary.expectancy)}.
            Instruments, sampling and dates can differ.</p>}
      </article>;
    })}
    </>}
  </section>;
}
