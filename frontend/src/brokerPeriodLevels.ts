import {useEffect,useMemo,useState} from 'react';
import type {Candle,CandleResponse} from './types';
import type {IndicatorResult} from './indicators';

// A later native period open confirms its predecessor, including across weekends.
function previousLevels(times:number[], periods:Candle[], duration:number, id:string):IndicatorResult {
  const series:IndicatorResult['series']={High:[],Low:[]};
  let current=-1;
  for(const time of times){
    while(current+1<periods.length && periods[current+1].time<=time)current++;
    if(current<1 || time>=periods[current].time+duration)continue;
    const prior=periods[current-1];
    series.High.push({time,value:prior.high,status:'broker_closed'});
    series.Low.push({time,value:prior.low,status:'broker_closed'});
  }
  return {id,render:'overlay',unit:'price',warmup_bars:null,warnings:[],series};
}

export function useBrokerPeriodLevels(period:'D1'|'W1',enabled:boolean,times:number[],symbol:string,
  feedId:string|undefined,priceBasis:string|undefined){
  const id=period==='D1'?'previous_day':'previous_week';
  const duration=period==='D1'?86400:604800;
  const last=times.at(-1);
  const limit=last===undefined?0:Math.min(1000,Math.max(10,Math.ceil((last-times[0])/duration)+4));
  const scope=enabled?JSON.stringify([symbol,feedId,priceBasis,period,limit]):undefined;
  const [response,setResponse]=useState<{scope:string;periods?:Candle[];error?:string}>();
  useEffect(()=>{
    if(!scope || last===undefined)return;
    const controller=new AbortController();
    async function load(){
      const params=new URLSearchParams({symbol,timeframe:period,source:'MT5',include_latest:'true',limit:String(limit)});
      const result=await fetch('/research/api/market/candles?'+params,{signal:controller.signal});
      if(!result.ok)throw Error('Broker history unavailable');
      const feed:CandleResponse=await result.json();
      if(!feedId || !priceBasis || feed.source!=='MT5' || feed.feed_id!==feedId || feed.price_basis!==priceBasis)
        throw Error('Reference feed does not match the chart');
      const bars=feed.candles;
      if(!feed.latest_unconfirmed || bars.length<2)throw Error('Insufficient broker history');
      if(!bars.every((b,i)=>Number.isFinite(b.time) && (!i || bars[i-1].time<b.time) &&
        Number.isFinite(b.high) && Number.isFinite(b.low) && b.high>=b.low))throw Error('Invalid broker period candles');
      return bars;
    }
    load().then(periods=>{if(!controller.signal.aborted)setResponse({scope,periods});})
      .catch(error=>{if(!controller.signal.aborted)setResponse({scope,error:error.message});});
    return ()=>controller.abort();
  },[scope,last,limit,symbol,feedId,priceBasis,period]);
  const current=scope && response?.scope===scope ? response : undefined;
  const levels=useMemo(()=>current?.periods?previousLevels(times,current.periods,duration,id):undefined,
    [times,current,duration,id]);
  const status=current?.error ?? (!levels?'Loading broker history':
    levels.series.High.at(-1)?.time===last?'Using completed '+period+' candles':'Reference period unavailable at this bar');
  return {id,enabled,levels,status};
}
