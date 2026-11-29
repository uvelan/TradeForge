import type {Candle} from './types';

export type SessionLevel={
  price:number;anchor:number;state:'Active'|'Swept and reclaimed'|'Pierced without reclaim'|'Coverage unavailable';
  observation?:number;available?:number;
};

// These are observed candle levels. A missing slot cannot establish what happened to an active level.
export function sessionLevels(rows:Candle[],step:number,cutoff:number,bounds:[number,number]){
  const [start,end]=bounds;
  if(step<=0||end<=start||cutoff<end||(end-start)%step)return;
  const visible=new Map(rows.filter(r=>Math.max(r.time+step,r.available_at??0)<=cutoff).map(r=>[r.time,r]));
  let high:SessionLevel|undefined,low:SessionLevel|undefined,known=end;
  for(let t=start;t<end;t+=step){
    const bar=visible.get(t);
    if(!bar)return;
    known=Math.max(known,bar.available_at??t+step);
    if(!high||bar.high>high.price)high={price:bar.high,anchor:t,state:'Active'};
    if(!low||bar.low<low.price)low={price:bar.low,anchor:t,state:'Active'};
  }
  if(!high||!low)return;
  for(let t=end;t+step<=cutoff;t+=step){
    if(high.state!=='Active'&&low.state!=='Active')break;
    const bar=visible.get(t);
    if(!bar){
      for(const level of [high,low])if(level.state==='Active')level.state='Coverage unavailable';
      break;
    }
    known=Math.max(known,bar.time+step,bar.available_at??0);
    for(const [level,hit,reclaimed] of [[high,bar.high>high.price,bar.close<high.price],
      [low,bar.low<low.price,bar.close>low.price]] as const){
      if(level.state==='Active'&&hit){
        level.state=reclaimed?'Swept and reclaimed':'Pierced without reclaim';
        level.observation=t;level.available=known;
      }
    }
  }
  return {high,low};
}
