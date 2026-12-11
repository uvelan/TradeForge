import type {Candle} from './types';

export function replayInstant(bar:Pick<Candle,'time'|'session_utc_open'>|undefined, label:number, broker:boolean) {
  return broker ? bar?.session_utc_open==null ? null : bar.session_utc_open+label-bar.time : label;
}

export function replayTime(bar:Pick<Candle,'time'|'session_utc_open'>|undefined,label:number,broker:boolean) {
  const instant=replayInstant(bar,label,broker);
  return instant==null ? new Date(label*1000).toISOString().slice(0,-1)+' broker time (UTC unverified)'
    : new Date(instant*1000).toISOString();
}


export function replayAvailability(bar:Candle|undefined,step:number,broker:boolean):number|null {
  if(!bar)return null;
  if(broker&&bar.session_utc_available_at!==undefined)return bar.session_utc_available_at;
  const native=bar.available_at??bar.time+step;
  return replayInstant(bar,native,broker);
}
