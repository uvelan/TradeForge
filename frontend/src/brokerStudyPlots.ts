import {useEffect,useMemo,useState} from 'react';
import type {Candle,Timeframe} from './types';
import type {IndicatorResult} from './indicators';

export type BrokerStudy={id:string;unit:IndicatorResult['unit'];period:number};
type Calculation=Pick<IndicatorResult,'id'|'render'|'warmup_bars'> & {
  series:Record<string,{time:number;value:number;pivot_time?:number}[]>
};

// The chart shares the broker's bar axis. These prices carry no UTC availability claim.
export function useBrokerStudyPlots(bars:Candle[]|undefined,timeframe:Timeframe,feedKey:string,
  studies:BrokerStudy[],evidence:IndicatorResult[]){
  const request=useMemo(()=>bars && studies.length ? {bars:bars.slice(-2000),timeframe,studies,feedKey}:undefined,
    [bars,timeframe,studies,feedKey]);
  const [response,setResponse]=useState<{request:typeof request;plots:IndicatorResult[];failed:string[]}>();
  useEffect(()=>{
    if(!request)return;
    const input=request.bars;
    const controller=new AbortController();
    async function calculate(study:BrokerStudy):Promise<IndicatorResult>{
      const result=await fetch('/research/api/indicators/calculate',{method:'POST',signal:controller.signal,
        headers:{'Content-Type':'application/json'},body:JSON.stringify({indicator:study.id,
          period:study.period,
          source:'MT5',timeframe,candles:input})});
      if(!result.ok)throw Error(study.id);
      const calculated:Calculation=await result.json();
      return {...calculated,unit:study.unit,warnings:[],series:Object.fromEntries(Object.entries(calculated.series)
        .map(([name,points])=>[name,points.map(point=>({...point,status:'broker_closed' as const}))]))};
    }
    void Promise.allSettled(request.studies.map(calculate)).then(results=>{
      if(controller.signal.aborted)return;
      const plots:IndicatorResult[]=[],failed:string[]=[];
      results.forEach((r,i)=>{if(r.status==='fulfilled')plots.push(r.value);else failed.push(request.studies[i].id);});
      setResponse({request,plots,failed});
    });
    return ()=>controller.abort();
  },[request,timeframe]);
  const current=request && response?.request===request ? response : undefined;
  const data=useMemo(()=>{
    if(!current)return evidence;
    const byId=new Map(current.plots.map(p=>[p.id,p]));
    return [...evidence.map(p=>byId.get(p.id)??p),...current.plots.filter(p=>!evidence.some(e=>e.id===p.id))];
  },[evidence,current]);
  return {data,failed:current?.failed};
}
