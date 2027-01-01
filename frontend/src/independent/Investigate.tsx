import {useEffect,useRef,useState} from 'react';
import './evidence.css';

export type Market='INDIA'|'FX';
type Venue='NSE'|'BSE'|'FX';
type Horizon='intraday'|'swing'|'ownership'|'session';
export type Subject={market:Market;profile:string;venue:Venue;instrument:string;portfolio:string;horizon:Horizon;cutoff:number;id:string;version:number};
export type View='original'|'changes'|'latest';
export type Evidence={
  subject:Subject;view:View;lease:number;status:'unavailable'|'historical'|'current';revision:number;
  reason:string;alternative:string;changed:string[];missing:string[];references:string[];
  prior:string[];model:'offline'|'unavailable';series:{at:number;bid:number;ask:number}[];
};
export type Desk={
  clock():number;read(subject:Subject,view:View,signal:AbortSignal):Promise<Evidence>;
  listen(clear:()=>void):()=>void;
};
export function local(s:Subject,market:Market) {
  return s.market===market && (market==='FX'?s.venue==='FX'&&s.horizon==='session':
    ['NSE','BSE'].includes(s.venue)&&['intraday','swing','ownership'].includes(s.horizon));
}
const labels={original:'Original decision',changes:'What changed',latest:'Latest review'};
function matches(a:Subject,b:Subject) {
  return (Object.keys(a) as (keyof Subject)[]).every(k=>a[k]===b[k]) && Object.keys(a).length===Object.keys(b).length;
}
function tape(e:Evidence) {
  return e.series.length<=1000 && e.series.every(({at,ask,bid},i)=>Number.isSafeInteger(at) && at<=e.subject.cutoff &&
    (!i || e.series[i-1].at<at) && Number.isFinite(bid) && Number.isFinite(ask) && ask>=bid && bid>0);
}

export function Investigate({market,subject,desk}:{market:Market;subject:Subject;desk:Desk}) {
  const [tab,setTab]=useState<View>('original');
  const [epoch,reset]=useState(0);
  const [state,update]=useState<{data:Evidence;desk:Desk;epoch:number}>();
  const [note,message]=useState('Loading evidence…');
  const ticket=useRef(0);
  useEffect(()=>{
    const id=++ticket.current;
    const abort=new AbortController();
    let timer=0;
    function invalidate() {
      if(ticket.current!==id)return;
      abort.abort();update(undefined);message('Evidence unavailable. Refresh to retry.');
    }
    if(!local(subject,market)){invalidate();return}
    const unsubscribe=desk.listen(invalidate);
    window.addEventListener('offline',invalidate);
    if(!abort.signal.aborted)desk.read(subject,tab,abort.signal).then(data=>{
      if(id!==ticket.current||abort.signal.aborted)return;
      const now=desk.clock();
      if(!['historical','current'].includes(data.status)||!matches(subject,data.subject)||data.view!==tab||!Number.isSafeInteger(now)||!Number.isSafeInteger(data.lease)||
        subject.cutoff>now || data.lease<=now || data.status==='unavailable' || !tape(data))return invalidate();
      update({data,desk,epoch});message('');
      timer=window.setTimeout(invalidate,Math.min(30000,data.lease-now));
    }).catch(invalidate);
    return ()=>{++ticket.current;abort.abort();window.clearTimeout(timer);unsubscribe();window.removeEventListener('offline',invalidate)};
  },[subject,market,desk,epoch,tab]);
  const e=state?.epoch===epoch && state.desk===desk && local(subject,market) &&
    matches(state.data.subject,subject) && state.data.view===tab?state.data:undefined;
  const select=(v:View)=>{++ticket.current;update(undefined);message('Loading evidence…');setTab(v);reset(n=>n+1)};
  return <section className="tf-evidence">
    <h1>{market==='FX'?'Forex':'India'} decision review</h1>
    {local(subject,market) && <p>{subject.instrument} · {subject.venue} · {subject.horizon} · {subject.portfolio}</p>}
    <nav aria-label="Evidence version">
      {(Object.keys(labels) as View[]).map(v=><button key={v} aria-pressed={tab===v} onClick={()=>select(v)}>{labels[v]}</button>)}
      <button onClick={()=>select(tab)}>Refresh</button>
    </nav>
    <p role="status">{note}</p>
    {e && <article>
      <p>{e.status} · Revision {e.revision} · Model {e.model} · Delivery disabled</p>
      <h2>{e.reason}</h2>
      <p><strong>Alternative</strong> {e.alternative}</p>
      <h3>Changed assumptions</h3><p>{e.changed.join(' · ')||'None recorded'}</p>
      <h3>Missing evidence</h3><p>{e.missing.join(' · ')||'None reported'}</p>
      <details><summary>Investigate this decision</summary>
        <h3>Source references</h3><p>{e.references.join(' · ')||'No verified sources'}</p>
        <h3>Reason history</h3><ol>{e.prior.map((r,i)=><li key={i}>{r}</li>)}</ol>
        <table><caption>Recorded quotes in UTC</caption><thead><tr><th>Time</th><th>Bid</th><th>Ask</th></tr></thead>
        <tbody>{e.series.map(r=><tr key={r.at}><td>{new Date(r.at).toISOString().slice(0,19).replace('T',' ')}</td><td>{r.bid}</td><td>{r.ask}</td></tr>)}</tbody></table>
      </details>
    </article>}
  </section>
}
