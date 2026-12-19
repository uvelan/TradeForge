import {useEffect,useState} from 'react';
import {api} from './api';
import {instant,PracticePlot,type Plot} from './PracticePlot';

const methods:Record<string,string>={'indicator.fair_value_gap':'FX gap','trade.rr':'Reward after costs',
  'cash.signal.trend':'Cash trend','cash.signal.vwap':'Cash VWAP','invest.split':'Split evidence',
  'agent.abstain':'Agent abstention'};
type Reading=Plot&{order_authority:false;method:string;mode:string;view:string;quality:string;at_ms:number;
  observed_ms?:number;decision_ms?:number;conditions:{label:string;state:string;detail:string}[]};
type Feed={mode:'PAPER'|'OBSERVATION';order_authority:false;selected?:string;projection?:Reading;receipt?:string;
  options:{identity:string;symbol:string;venue:string}[]};

export function FollowPractice({method,demo}:{method:string;demo:(rule:string)=>void}){
  const [rule,pick]=useState(Object.hasOwn(methods,method)?method:'indicator.fair_value_gap');
  const [identity,choose]=useState('');
  const [receipt,rewind]=useState('');
  const [response,show]=useState<{query:string;data?:Feed;failed?:boolean}>();
  const query=new URLSearchParams({method:rule,...(identity?{identity}:{}),...(receipt?{receipt}:{})}).toString();
  const current=response?.query===query?response:undefined;
  const page=current?.data,v=page?.projection;
  useEffect(()=>{
    const controller=new AbortController();
    let timer:number;
    let timeout:number;
    let active:AbortController|undefined;
    async function fetchFrame(){
      const request=new AbortController();
      active=request;
      timeout=window.setTimeout(()=>request.abort(),8000);
      try{
        const data=await api.get<Feed>('/markets/methods/practice/observe?'+query,{signal:request.signal});
        const frame=data.projection;
        if(data.order_authority!==false||!['OBSERVATION','PAPER'].includes(data.mode)||
          (identity&&data.selected&&data.selected!==identity)||
          (frame&&(frame.order_authority!==false||frame.method!==rule||frame.mode!==data.mode||
            (frame.view==='REPLAY')!==!!receipt||(receipt&&receipt!==data.receipt)||
            frame.bars.some(b=>b.at_ms>frame.at_ms))))throw Error();
        if(controller.signal.aborted)return;
        if(!identity&&data.selected){choose(data.selected);return;}
        show({query,data});
      }catch{
        if(!controller.signal.aborted)show({query,failed:true});
      }finally{
        window.clearTimeout(timeout);
        if(!controller.signal.aborted&&!receipt)timer=window.setTimeout(fetchFrame,4000);
      }
    }
    void fetchFrame();
    return ()=>{controller.abort();active?.abort();window.clearTimeout(timer);window.clearTimeout(timeout);};
  },[query,rule,identity,receipt]);
  return <section aria-label="Read-only observation">
    <p>Uses existing observation or paper data. Opening this view never starts a feed or places an order.</p>
    <div className="ml-fields">
      <label>Observe method<select value={rule} onChange={e=>{pick(e.target.value);choose('');rewind('');}}>
        {Object.entries(methods).map(([k,s])=><option key={k} value={k}>{s}</option>)}
      </select></label>
      <label>Follow instrument<select disabled={!!receipt||!page?.options.length} value={page?.selected??''}
        onChange={e=>choose(e.target.value)}>
        {!page?.selected&&<option value="">Select an available instrument</option>}
        {page?.options.map(o=><option key={o.identity} value={o.identity}>{o.venue} · {o.symbol}</option>)}
      </select></label>
    </div>
    <div className="ml-tags">
      {receipt?<button type="button" onClick={()=>rewind('')}>Return to current observation</button>:
        page?.receipt&&<button type="button" onClick={()=>rewind(page.receipt!)}>Last recorded paper decision</button>}
      <button type="button" onClick={()=>demo(rule)}>{rule==='agent.abstain'?'Try agent practice':'Play guided demo'}</button>
    </div>
    {!current?<p role="status">Checking evidence…</p>:current.failed?<p role="alert">Evidence unavailable.
      {receipt?' Return to the feed to check current data.':' Checking again in four seconds.'}</p>:!v?
      <p className="ml-context">No matching observation. Choose an approved instrument or try a synthetic example.</p>:
      <><div className="lp-meta"><b>{receipt?'Recorded paper decision':page!.mode==='PAPER'?'Paper observation':'Read-only observation'}</b>
        <span>{instant(v.at_ms)}</span></div>
        <p>{v.quality}</p>
        <small>Quote {v.observed_ms?instant(v.observed_ms):'unavailable'}
          {v.decision_ms?' · Decision '+instant(v.decision_ms):''}</small>
        <PracticePlot data={v}/>
        <dl className="lp-facts">{v.conditions.map((c,i)=><div key={i}><dt>{c.label}</dt>
          <dd data-state={c.state}>{c.state.toLowerCase()}</dd><small>{c.detail}</small></div>)}</dl></>}
  </section>;
}
