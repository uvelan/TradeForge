import {readDeskSetting,saveDeskSetting,type Venue} from './model';

export type Policy={yahooFallback:boolean;live:string[];daily:string[];extended:string[];threshold:number};
export function defaults(venue:Venue):Policy{
  return venue==='FX'
    ?{yahooFallback:false,live:['MT5','Swissquote'],daily:['MT5','Dukascopy','Yahoo'],extended:['Dukascopy','Yahoo'],threshold:1}
    :{yahooFallback:true,live:['Kite','Upstox'],daily:['Kite','Yahoo'],extended:[],threshold:5};
}

export function checkedPolicy(venue:Venue,input:unknown):Policy{
  const fallback=defaults(venue);
  if(!input||typeof input!=='object')return fallback;
  const p=input as Policy;
  for(const key of ['live','daily','extended'] as const){
    const order=p[key];
    if(!Array.isArray(order)||order.length!==fallback[key].length||
       !fallback[key].every(name=>order.includes(name)))return fallback;
  }
  if(!Number.isFinite(p.threshold)||p.threshold<=0||p.threshold>10000)return fallback;
  return {...p,yahooFallback:venue!=='FX'&&(typeof p.yahooFallback==='boolean'?p.yahooFallback:true)};
}

export const policyKey=(venue:Venue)=>'tf.provider.order.v1.'+venue;
export function policy(venue:Venue){
  try{return checkedPolicy(venue,JSON.parse(readDeskSetting(policyKey(venue))??'null'));}
  catch{return defaults(venue);}
}
export function savePolicy(venue:Venue,p:Policy){
  return saveDeskSetting(policyKey(venue),JSON.stringify(p));
}

export type Sample={provider:string;observed:number;midpoint:number};
export function appendSample(samples:Sample[],next?:Sample){
  if(!next)return [];
  const last=samples.at(-1);
  if(!last||last.provider!==next.provider||next.observed-last.observed>15000)return [next];
  if(next.observed<=last.observed)return samples;
  return [...samples.slice(-119),next];
}
