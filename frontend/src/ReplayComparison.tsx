import {useEffect,useState} from 'react';
import {api} from './api';
import './replayComparison.css';

type Projection={decision:string;reason:string;decision_ms:number;fill_ms:number|null;price:number|null;scale:number};
type Case={ref:string;case:string;receipt:string;inputs:string;contract:string;title:string;history:Projection;
  stream:Projection;native_reasons?:string[]};
type Report={version:number;mode:string;order_authority:boolean;root:string;implementation:string;items:Case[]};
const clock=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',hourCycle:'h23',day:'numeric',month:'short',
  year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',fractionalSecondDigits:3});
const date=(ms:number|null)=>ms===null?'No fill':clock.format(ms);
const readable=(s:string)=>s.toLowerCase().replaceAll('_',' ');
function price(p:Projection){
  return p.price===null?'—':(p.price/p.scale).toFixed(Math.log10(p.scale));
}
function Evidence({item}:{item:Case}){
  const h=item.history;
  return <article>
    <h3>{item.title}</h3>
    <p>{item.case} · {item.ref}</p>
    <div className="rc-outcome">
      <strong>{h.decision.replaceAll('_',' ')}</strong>
      <span>{readable(h.reason)}</span>
      {h.fill_ms!==null&&<span>{(h.fill_ms-h.decision_ms).toLocaleString('en-US')} ms to fill</span>}
    </div>
    <div className="rc-pair">{[item.history,item.stream].map((v,i)=>
      <section key={i} aria-label={i?'Streamed comparison':'Historical comparison'}>
        <h4>{i?'Streamed prefix':'Historical replay'}</h4>
        <dl>{[['Decision',v.decision],['Decision time · IST',date(v.decision_ms)],['Fill price',price(v)],
            ['Fill time · IST',date(v.fill_ms)],['Reason',readable(item.native_reasons?.[i]||v.reason)]].map(([name,value])=>
          <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
      </section>)}</div>
    {item.native_reasons&&item.native_reasons[0]!==item.native_reasons[1]&&
      <p>The two engines label missing peer evidence differently. Both withheld the signal.</p>}
    <details><summary>Inputs and receipt</summary>
      {([['Fixture',item.inputs],['Contract',item.contract],['Receipt',item.receipt]]).map(([label,key])=>
        <div key={label}>{label}<code>{key}</code></div>)}
      <pre>{JSON.stringify({history:item.history,stream:item.stream},null,2)}</pre>
    </details>
  </article>;
}
export function ReplayComparison(){
  const [data,show]=useState<Report>();
  const [error,fail]=useState(false);
  const [attempt,retry]=useState(0);
  const [ref,select]=useState('');
  const [id,choose]=useState('');
  useEffect(()=>{
    let active=true;
    const timer=window.setTimeout(()=>void api.get<Report>('/markets/strategies/parity').then(r=>{
      if(r.version!==1||r.mode!=='SYNTHETIC'||r.order_authority!==false||!r.items.length||
         r.items.some(x=>!x.history||!x.stream||JSON.stringify(x.history)!==JSON.stringify(x.stream)))throw Error();
      if(active)show(r);
    }).catch(()=>{if(active)fail(true);}),0);
    return ()=>{active=false;window.clearTimeout(timer);};
  },[attempt]);
  if(error)return <div role="alert">This release has no matching replay evidence. <button type="button"
    onClick={()=>{fail(false);retry(attempt+1);}}>Check again</button></div>;
  if(!data)return <p role="status">Checking replay receipts…</p>;
  const methods=new Map(data.items.map(item=>[item.ref,item.title]));
  const active=ref||data.items[0].ref;
  const cases=data.items.filter(row=>row.ref===active);
  const item=cases.find(row=>row.receipt===id)??cases[0];
  return <div className="rc-report">
    <small>Synthetic · {data.items.length} matching examples · {methods.size} versions</small>
    <h3>Was the same trade possible?</h3>
    <p>Compare a historical calculation with a stream that reveals observations in order.
      Each example uses fixed inputs. A match here doesn’t establish live eligibility or predict performance.</p>
    <div className="ml-fields">
      <label>Strategy version<select aria-label="Strategy version" value={active} onChange={e=>{select(e.target.value);choose('');}}>
        {[...methods].map(([key,title])=><option key={key} value={key}>{title} · {key}</option>)}</select></label>
      <label>Example<select aria-label="Example" value={item.receipt} onChange={e=>choose(e.target.value)}>
        {cases.map(row=><option key={row.receipt} value={row.receipt}>{row.case}</option>)}</select></label>
    </div>
    <Evidence key={item.receipt} item={item}/>
    <details><summary>Release evidence</summary>Replay implementation<code>{data.implementation}</code>
      Comparison set<code>{data.root}</code></details>
  </div>;
}
