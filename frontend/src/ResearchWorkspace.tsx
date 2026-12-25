import {useEffect,useRef,useState} from 'react';
import {api} from './api';
import {ResearchPractice,type Answer,type Prompt,type Reveal} from './ResearchPractice';

type Lesson={prompt:Prompt;reveal?:Reveal};
type Fill={at_ms:number;price_paise:number;quantity:number;side:string;fees_paise:Record<string,number>};
type Book={cash_paise:number;fees_paise:number;held_paise:number;locks:string[];orders:Record<string,{
  status:string;reason:string|null;fills:Fill[];net_paise:number|null;open_qty:number;plan:{symbol:string;side:string}
}>};
type Trial={book:Book|null;trial:{id:string;seal:unknown;result:{results:Record<string,{status:string;reason:string}>}|null}};
const base='/markets/research-lab';
const money=(value:number|null)=>value==null?'Unresolved':(value/100).toLocaleString('en-IN',{style:'currency',currency:'INR'});

export function PracticeDesk({venue}:{venue:string}){
  const [lesson,setLesson]=useState<Lesson>();
  const [busy,setBusy]=useState(false),[error,fail]=useState('');
  const ref=useRef<AbortController|null>(null);
  const key='cash-practice-v2-'+venue;
  async function load(source?:string,answer?:Answer){
    ref.current?.abort();
    const c=ref.current=new AbortController();
    fail('');setBusy(true);
    try{
      const route=base+'/practice-v2';
      const opts={signal:c.signal};
      let next:Lesson;
      if(answer&&lesson){
        next={prompt:lesson.prompt,reveal:await api.post<Reveal>(route+'/'+lesson.prompt.id,answer,opts)};
      }else if(source){
        next={prompt:await api.post<Prompt>(route+'?venue='+venue+'&source='+source,{},opts)};
      }else{
        const link=new URLSearchParams(location.search);
        const id=(link.get('cashVenue')===venue&&link.get('cashLesson'))||localStorage.getItem(key);
        if(!id||!/^[a-f0-9]{64}$/.test(id))return;
        next=await api.get<Lesson>(route+'/'+id+'?venue='+venue,opts);
      }
      if(!c.signal.aborted){
        if(source){
          const url=new URL(location.href);
          url.searchParams.delete('cashLesson');
          history.replaceState(history.state,'',url);
        }
        setLesson(next);
        localStorage.setItem(key,next.prompt.id);
      }
    }catch(e){if(!c.signal.aborted)fail((e as Error).message)}
    finally{if(!c.signal.aborted)setBusy(false)}
  }
  useEffect(()=>{void load();return ()=>ref.current?.abort()},[]);
  return <details className="ag-panel cash-lab" open={new URLSearchParams(location.search).has('cashPractice')||undefined}>
    <summary>Practice a cash decision</summary>
    <p>Guided example · A breakout with weak volume calls for abstention. Choose insufficient evidence, wait for confirmation and enter zero risk and cost. Score the process even when a rule violation would have made money.</p>
    <div className="ag-tools">
      <button disabled={busy} onClick={()=>load('thin')}>Guided example</button>
      <button disabled={busy} onClick={()=>load('blind')}>Blind exercise</button>
      <button disabled={busy} onClick={()=>load('saved')}>Practice saved minutes</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {lesson&&<ResearchPractice key={lesson.prompt.id} {...lesson} busy={busy} onAnswer={a=>load(undefined,a)}/>}
    {lesson?.reveal&&<div>
      <a href={'?cashVenue='+venue+'&cashPractice=1&cashLesson='+lesson.prompt.id}>Reopen answer and chart</a>
      <p>Source revision <code>{lesson.reveal.revision}</code></p>
      {!!lesson.reveal.start&&<p>Decision cutoff · {new Date(lesson.reveal.cutoff!).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})} IST</p>}
      <button disabled={busy} onClick={()=>load(lesson.reveal?.score===100?'short':'thin')}>Try the next exercise</button>
    </div>}
  </details>;
}

export function ExecutionChart({fills}:{fills:Fill[]}){
  if(!fills.length)return <p>No fills recorded.</p>;
  const prices=fills.map(f=>f.price_paise);
  const low=Math.min(...prices),span=Math.max(1,Math.max(...prices)-low);
  const points=fills.map((f,i)=>[16+288*i/Math.max(fills.length-1,1),72-54*(f.price_paise-low)/span]);
  return <>
    <svg viewBox="0 0 320 90" style={{maxWidth:460,width:'100%'}} aria-label="Fill prices in execution order" role="img">
      <polyline points={points.map(p=>p.join(',')).join(' ')} fill="none" stroke="currentColor"/>
      {points.map(([x,y],i)=><circle key={i} cx={x} cy={y} r={5} fill={fills[i].side==='BUY'?'#32ad93':'#cc683e'}>
        <title>{fills[i].side} · {money(prices[i])}</title></circle>)}
    </svg>
    {fills.map((f,i)=><p key={i}>{new Date(f.at_ms).toISOString()} · {f.side} {f.quantity} × {money(f.price_paise)}
      {' · fees '}{money(Object.values(f.fees_paise).reduce((a,b)=>a+b,0))}</p>)}
  </>;
}

export function ExperimentJournal(){
  const [id,setId]=useState(''),[report,setReport]=useState<Trial>(),[error,fail]=useState('');
  const req=useRef<AbortController|null>(null);
  useEffect(()=>()=>req.current?.abort(),[]);
  async function open(){
    req.current?.abort();
    const c=req.current=new AbortController();
    setReport(undefined);fail('');
    try{
      const data=await api.get<Trial>(base+'/experiments/'+id,{signal:c.signal});
      if(!c.signal.aborted)setReport(data);
    }catch(e){if(!c.signal.aborted)fail((e as Error).message)}
  }
  const book=report?.book;
  return <details className="ag-panel cash-lab"><summary>Synthetic execution journal</summary>
    <form className="ag-tools" onSubmit={e=>{e.preventDefault();void open()}}>
      <label>Registered trial ID <input required pattern="[a-f0-9]{64}" value={id} onChange={e=>{
        req.current?.abort(); setId(e.target.value);setReport(undefined);fail('');
      }}/></label><button>Open trial</button>
    </form>
    {error&&<p role="alert">{error}</p>}
    {report&&!book&&<p>{report.trial.result?'Evaluation failed or was discarded':report.trial.seal?'Sealed without result':'Registered'}</p>}
    {book&&<>
      <p>Cash {money(book.cash_paise)} · Reserved {money(book.held_paise)} · Fees {money(book.fees_paise)}</p>
      <p>Locks · {book.locks.join(', ')||'None'}</p>
      {Object.entries(book.orders).map(([name,o])=><article key={name}>
        <h3>{o.plan.symbol} · {o.plan.side} · {o.status}</h3>
        <p>{o.reason} · Open quantity {o.open_qty} · Net {money(o.net_paise)}</p>
        <ExecutionChart fills={o.fills}/>
      </article>)}
    </>}
  </details>;
}
