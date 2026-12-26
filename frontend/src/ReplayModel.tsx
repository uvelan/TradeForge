import {useState} from 'react';
import {BrainCircuit} from 'lucide-react';
import {useData} from './useResearchData';
import {api} from './api';
import {applyRule,book,cash,currency,pairLabels,type Session,type Settings} from './replayTrades';
import type {Market} from './agentEvidence';

type Provider='ollama'|'openai';
type Service=Record<Provider,{model:string;state:string}>;
type Status=Service&{agents?:Record<'INDIA'|'FX',Service>;limit:number};
type Output={version?:number;provider:Provider;model:string;saved_at:number;schedules:Record<string,NonNullable<Session['model']>>};
export type ModelResult={key:string;name:string;data?:Output;error?:string};

export function ReplayModel({scope,query,rows,truncated,result,set,back,active}:{
  scope:Market;query:URLSearchParams;rows:Session[];truncated:boolean;result?:ModelResult;
  set:(value:ModelResult)=>void;back:()=>void;active:boolean;
}){
  const [revision,refresh]=useState(0),[provider,select]=useState<Provider>(result?.data?.provider??'ollama');
  const status=useData<Status>('/markets/agents/models',revision);
  const agents=(['INDIA','FX'] as const).filter(k=>scope==='ALL'||(scope==='FX')===(k==='FX'));
  const services=agents.map(k=>(status?.data?.agents?.[k]??status?.data)?.[provider]);
  const cloud=provider==='openai';
  const providerReady=services.every(s=>s?.state===(cloud?'Configured':'Ready'));
  const incomplete=truncated||!rows.length||rows.some(s=>!s.adaptive?.available);
  const ready=providerReady&&!incomplete;
  const agentName=scope==='ALL'?'Both agents':scope==='FX'?'Forex agent':'India agent';
  const running=result&&!result.data&&!result.error;
  const count=rows.reduce((n,s)=>n+(s.model?.decisions?.length??0),0);
  async function run(){
    if(!ready||running)return;
    const key=scope+'?'+query,name=(cloud?'OpenAI':'Ollama')+' · '+[...new Set(services.map(s=>s?.model))].join(' / ');
    const payload=Object.fromEntries(Array.from(query).filter(([k])=>k!=='agreement'));
    set({key,name});
    try{
      const data=await api.post<Output>('/markets/agents/model-replay',{...payload,scope,provider,cloud_consent:cloud});
      if(!rows.every(s=>data.schedules[s.id]))throw Error('The saved session changed. Refresh the replay.');
      set({key,name,data});
    }catch(e){set({key,name,error:(e as Error).message})}
  }
  return <section className="ag-panel" aria-label="Decision engine">
    <div className="ag-line">
      <h2><BrainCircuit size={17}/>{agentName} · {active&&result?.data?result.name:active?'Model replay':'Rules only'}</h2>
      <div className="ag-tools">
        <select aria-label="Decision provider" disabled={!!running} value={provider} onChange={e=>select(e.target.value as Provider)}>
          <option value="ollama">Ollama · Local</option><option value="openai">GPT · OpenAI</option>
        </select>
        {services.map((service,i)=><span key={agents[i]}>{agents.length>1?(agents[i]==='FX'?'Forex · ':'India · '):''}
          {service?[service.model,service.state].filter(Boolean).join(' · '):status?.error?'Status unavailable':'Checking model…'}</span>)}
        <button disabled={!!running} onClick={()=>refresh(r=>r+1)}>Check connection</button>
        <button className="ag-play" disabled={!ready||!!running} onClick={run}>{cloud?'Send to OpenAI and run':'Run local model'}</button>
      </div>
    </div>
    {incomplete&&<p>{truncated?'Choose a narrower market for model replay.':'Model replay requires five timeframe pairs and participation history for every selected listing.'}</p>}
    {cloud&&<p>{!providerReady&&'Set TRADEFORGE_OPENAI_API_KEY on the backend and restart it. '}Running GPT sends normalized signal features to OpenAI for up to {status?.data?.limit??20} paid requests. Account details and symbols stay local.</p>}
    {active&&running?<p role="status">Running {result.name} on completed candles. Waiting for decisions…</p>:
      active&&result?.error?<p role="alert">{result.error}</p>:
      active&&result?.data?<p>Decision policy v{result.data.version??1} · Saved locally {new Date(result.data.saved_at).toLocaleString()} · {count?count+' model decisions · Quick takes a smaller gain. Range aims for a wider move. Skip declines entry.':'No setup passed the risk checks. No model calls were made.'} Risk limits and fills remain deterministic.</p>:
      <p>Run a model to choose entries and profit targets after five-timeframe screening. Decisions apply only to this historical session.</p>}
    {active&&!running&&<button onClick={back}>Return to rules</button>}
  </section>;
}

export function ModelComparison({rows,previous,accounts,horizon,currentVersion}:{currentVersion:number;rows:Session[];previous:Output;accounts:Record<'INR'|'USD',Settings>;horizon:number}){
  return <section aria-label="Model comparison">
    <h2>Model comparison</h2>
    <div className="ag-ledger"><table><thead><tr>{['Market','Policy','Model','Decisions','Trades','Gross','Charges','Net'].map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{(['INR','USD'] as const).map(unit=>{
        const group=rows.filter(s=>currency(s)===unit),money=(v:number)=>cash(v,unit==='USD');
        if(!group.length)return null;
        return [previous.version??1,currentVersion].map(version=>{
          const results=group.map(s=>version!==currentVersion?applyRule({...s,model:previous.schedules[s.id]},'model'):s);
          const decisions=results.flatMap(s=>s.model?.decisions??[]);
          const trades=results.flatMap(s=>book(s,horizon,accounts[unit]).trades);
          const gross=trades.reduce((n,t)=>n+t.gross,0),cost=trades.reduce((n,t)=>n+t.cost,0);
          return <tr key={unit+version}><td>{unit==='INR'?'India':'Forex'}</td><td>v{version}</td>
            <td>{decisions[0]?.model??'—'}</td><td>{decisions.length}</td><td>{trades.length}</td>
            <td>{money(gross)}</td><td>{money(cost)}</td><td>{money(gross-cost)}</td></tr>;
        });
      })}</tbody></table></div>
  </section>;
}

export function DecisionLog({rows}:{rows:Session[]}){
  const decisions=rows.flatMap(s=>s.model?.decisions?.map(d=>({s,d}))??[]).sort((a,b)=>a.d.at-b.d.at);
  if(!decisions.length)return null;
  return <section aria-label="Model decisions"><h2>Model decisions</h2>
    {decisions.map(({s,d})=>{
      const fx=s.venue==='FX',time=new Date(d.at+(fx?0:19800000)).toISOString().slice(11,16);
      return <div key={s.id+d.at} className="ag-report-line">
        <strong>{time} {fx?'UTC':'IST'} · {s.symbol} · {pairLabels[d.key]}</strong>
        <span>{fx?'Forex agent':'India agent'} · {d.model} · {d.side} · {d.action}{d.target!=null?' · Gross target '+cash(d.target,fx):''}</span>
        {d.review?.sector_edge_costs!=null&&<p>Sector lead {d.review.sector_excess_bps} bps · {d.review.sector_edge_costs}× costs · Relative volume {d.review.relative_volume}×{d.review.thin_breakout?' · Both sector lead and breakout below costs':''}</p>}
        {d.review?.room_in_costs!=null&&<p>Unused portion of typical 5m range · {d.review.room_in_costs}× costs{d.review.limited_room?' · Limited room after spread and commission':''}</p>}
        {d.review&&<p>5m move {d.review.move_pct_of_typical_5m}% of typical range · Prior closes reached Quick in {d.review.quick_hits}/4 windows and Range in {d.review.range_hits}/4
          {d.review.exhaustion?' · Near full range':''}{d.review.whipsaw?' · Sharp reversal':''}
          {!d.review.range_available?' · Wider target exceeds forecast with limited prior support':''}</p>}
        {d.review?.stop_before_quick!=null&&<p>First close to reach a threshold · Quick first in {d.review.quick_before_stop}/4 windows · Stop first in {d.review.stop_before_quick}/4
          {d.review.last_bar_drove_move?' · Final candle accounted for the full 5m rise':''}{d.review.fragile_entry?' · Weak follow-through':''}</p>}
        {d.review?.declined_at!=null&&<p>Same direction declined at {new Date(d.review.declined_at).toISOString().slice(11,16)} UTC · Range target reduced from {cash(d.review.original_target!,true)} to {cash(d.review.protective_target!,true)}</p>}
        <p>Model comment · {d.reason}</p>
      </div>;
    })}
    <p>Model comments may misstate a signal. Use the measured values above to check the explanation.</p>
  </section>;
}
