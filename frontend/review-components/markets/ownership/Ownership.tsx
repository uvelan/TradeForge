import {useEffect,useRef,useState} from 'react';
import {bound,intent,queues,type Client,type Panel,type Decision} from './review';
import './ownership.css';

const names={'review-required':'Needs review',buy:'Buy',add:'Add',hold:'Hold','partial-sell':'Partial sale',sell:'Sell',research:'Research'};
const money=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'});
const when=(ms:number)=>new Date(ms).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'})+' IST';
const pct=(n:number|null)=>n===null?'Unknown':Math.round(100*n)+'%';

export function Ownership({client}:{client:Client}) {
  const [rows,setRows]=useState<Panel[]>([]);
  const [chosen,choose]=useState(0);
  const [notice,say]=useState('Loading holdings…');
  const [busy,setBusy]=useState(false);
  const [cycle,refresh]=useState(0);
  const active=useRef<AbortController|null>(null);
  const owner=useRef(client);

  useEffect(()=>{
    const controller=new AbortController();
    active.current=controller;
    owner.current=client;
    let timer=0;
    const clear=()=>{
      controller.abort();
      setRows([]); setBusy(false); say('Access changed. Refresh to review current evidence.');
    };
    const unsubscribe=client.subscribe(clear);
    window.addEventListener('offline',clear);
    setRows([]); choose(0); setBusy(false);
    if(!controller.signal.aborted) client.load(controller.signal).then(data=>{
      if(controller.signal.aborted)return;
      const now=client.now();
      if(!data.every(p=>bound(p,now)))return clear();
      setRows(data);
      if(data.length) timer=window.setTimeout(clear,Math.min(30000,...data.map(p=>p.case.snapshot.expires_ms-now)));
      say(last=>data.length?(last.startsWith('Review saved')?last:''):'No holdings match this review.');
    }).catch(()=>{if(!controller.signal.aborted)clear()});
    return ()=>{controller.abort();unsubscribe();window.clearTimeout(timer);window.removeEventListener('offline',clear)};
  },[client,cycle]);

  const p=owner.current===client?rows[chosen]:undefined;
  async function decide(decision:Decision) {
    const signal=active.current?.signal;
    if(!p || busy || !signal || signal.aborted)return;
    if(!bound(p,client.now())){setRows([]);say('Evidence expired. Refresh before reviewing.');return}
    const request=intent(p,decision);
    setBusy(true);
    try {
      const r=await client.review(request,signal);
      if(signal.aborted)return;
      if(r.key!==request.key || r.decision!==decision || r.review_version!==request.review_version+1 ||
          !bound(p,client.now()))throw Error();
      say('Review saved · '+decision);
      setRows([]);refresh(n=>n+1);
    } catch {
      if(!signal.aborted){setRows([]);say('Review unconfirmed. Refresh and check history before retrying.')}
    } finally {if(!signal.aborted)setBusy(false)}
  }
  return <section className="tf-own" aria-label="Long-term holdings">
    <header><h1>Ownership review</h1><button disabled={busy} onClick={()=>{setRows([]);refresh(n=>n+1)}}>Refresh</button></header>
    <p role="status">{notice}</p>
    {p && <div className="own-desk">
      <nav aria-label="Watchlist">{queues.map(q=>{
        const list=rows.filter(r=>r.queue===q);
        return <section key={q}><h2>{names[q]} <span>{list.length}</span></h2>
        {list.map(r=><button key={r.vector} disabled={busy} aria-current={r===p} onClick={()=>choose(rows.indexOf(r))}>
          {r.issuer} <span>{r.case.snapshot.scope.venue}</span></button>)}</section>
      })}</nav>
      <article key={p.vector}>
        <h2>{p.issuer} · {names[p.queue]}</h2>
        <p>{p.shares??'Unknown'} shares held · {when(p.case.snapshot.scope.cutoff_ms)}</p>
        <h3>Investment thesis</h3><p>{p.thesis.summary}</p>
        <p><strong>Counterpoint</strong> {p.thesis.contrary}</p>
        <p><strong>Reconsider if</strong> {p.thesis.invalidation}</p>
        <p>{p.thesis.indicators.join(' · ')} · Governance {p.thesis.governance}</p>
        <h3>Quality and value</h3>
        <dl>{([['Quality',p.factor.quality],['Value',p.factor.value],['Score',p.factor.score]] as const).map(([name,v])=>
          <div key={name}><dt>{name}</dt><dd>{pct(v)}</dd></div>)}</dl>
        <p>{p.factor.reason} · {money.format(p.thesis.low_paise/100)} – {money.format(p.thesis.high_paise/100)}</p>
        <h3>What changed</h3><p>{p.case.changed.join(', ')||'No recorded changes'}</p>
        {p.case.missing.length>0 && <p>Missing evidence · {p.case.missing.join(', ')}</p>}
        {p.case.claims.map((item,i)=><details key={i}><summary>{item.title}</summary>
          <p>{item.citation} · revision {item.version} · {when(item.published_ms)}</p></details>)}
        <h3>Review history</h3>{p.history.length===0 && <p>No reviews yet</p>}
        {p.history.map((h,i)=><p key={i}>{h.decision} · {when(h.recorded_ms)}</p>)}
      </article>
      <aside><h2>{p.urgent?'Priority review':'Your review'}</h2>
        <p>Next review<br/>{when(p.thesis.next_review_ms)}</p>
        <p>{p.review_quantity} shares for review · ₹0 allocated</p>
        <p>Reason · {p.allocation_reason}</p>
        <p>Record your view in the journal. No order will be placed.</p>
        {(['accept','reject','defer'] as const).map(d=><button key={d} disabled={busy} onClick={()=>void decide(d)}>{d[0].toUpperCase()+d.slice(1)}</button>)}
      </aside>
    </div>}
  </section>
}
