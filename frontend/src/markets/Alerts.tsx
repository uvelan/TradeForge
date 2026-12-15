import { useEffect, useRef, useState } from 'react';
import { useData } from '../useResearchData';
import { api } from '../api';
import type { Scope, Capture } from './model';
import { root, scale, price, stamp, useAction } from './model';

type Rule={id:string;symbol:string;edge:string;level:number;status:string;observed:number;price:number};
export function Alerts({scope,capture}:{scope:Scope;capture:Capture}) {
  const [level,change]=useState(''),[edge,side]=useState('ABOVE'),[revision,refresh]=useState(0);
  const [desktop,enable]=useState(false);
  const seen=useRef(new Set<string>());
  const {busy,error,run}=useAction();
  const session=capture.id;
  const feed=useData<Rule[]>(root+'/alerts?session='+session,revision,capture.state==='RUNNING');
  const rows=feed?.data;
  useEffect(()=>{
    for(const row of rows??[]){
      if(row.status!=='FIRED'||seen.current.has(row.id))continue;
      seen.current.add(row.id);
      if(desktop && 'Notification' in window && Notification.permission==='granted'){
        try{ new Notification('TradeForge · '+row.symbol,{body:row.edge+' '+price(row.level,scale(scope.venue,row.symbol)),tag:row.id}); }
        catch {enable(false);}
      }
    }
  },[rows,desktop,scope.venue]);
  return <details>
    <summary>Price alerts · {rows?.filter(r=>r.status==='FIRED').length??0} fired in this recording</summary>
    <p>One-shot thresholds use the next eligible {scope.venue==='FX'?'bid':'last price'}.
      Alerts persist while the recorder runs. Desktop notifications require the feed view to stay open.</p>
    <div className="md-inline">
      <label>{scope.symbol}<select value={edge} onChange={e=>side(e.target.value)}><option>ABOVE</option><option>BELOW</option></select></label>
      <label>Price<input inputMode="decimal" value={level} onChange={e=>change(e.target.value)}/></label>
      <button disabled={busy||capture.state!=='RUNNING'||!level} onClick={()=>run(async()=>{
        await api.post(root+'/alerts',{session,symbol:scope.symbol,edge,price:level});change('');refresh(n=>n+1);
      })}>Arm</button>
      {'Notification' in window&&<button aria-pressed={desktop} onClick={()=>run(async()=>{
        enable(!desktop&&await Notification.requestPermission()==='granted');
      })}>Desktop alerts</button>}
    </div>
    {(error||feed?.error)&&<p role="alert">{error||feed?.error}</p>}
    <div className="mx-scroll" aria-live="polite">
      {rows?.map(r=><p key={r.id}>{r.symbol} {r.edge} {price(r.level,scale(scope.venue,r.symbol))} · {r.status}
        {r.status==='FIRED'?' · '+stamp(scope.venue,r.observed,true):r.status==='ARMED'&&
          <button disabled={busy} onClick={()=>run(async()=>{await api.post(root+'/alerts/'+r.id+'/cancel',{});refresh(n=>n+1);})}>Cancel</button>}</p>)}
    </div>
  </details>;
}
