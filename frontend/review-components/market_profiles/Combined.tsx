import {useEffect,useState} from 'react';
import type {Market,Subject} from '../independent/Investigate';
import {local} from '../independent/Investigate';
import '../independent/evidence.css';

export type Status={
  market:Market; profile:string; observed:number; expires:number;
  reviews:{subject:Subject;title:string}[];
};
export type Reader={
  market:Market;profile:string;
  clock():number;summary(signal:AbortSignal):Promise<Status>;
  listen(clear:()=>void):()=>void;
};
export function link(s:Subject) {
  if(!local(s,s.market)||!/^[A-Za-z0-9][A-Za-z0-9_.&-]{0,127}$/.test(s.id))throw Error('Invalid scope');
  return '/'+(s.market==='FX'?'forex':'india')+'/review?'+new URLSearchParams({id:s.id,version:String(s.version),
    horizon:s.horizon,venue:s.venue,cutoff:String(s.cutoff)})+'#'+new URLSearchParams({
      profile:s.profile,portfolio:s.portfolio,instrument:s.instrument});
}

export function StatusView({reader}:{reader:Reader}) {
  const [attempt,retry]=useState(0);
  const [record,setCut]=useState<{reader:Reader;cut:Status}>();
  const cut=record?.reader===reader?record.cut:undefined;
  const [observed,last]=useState<{reader:Reader;at:number}>();
  const seen=observed?.reader===reader?observed.at:undefined;
  const [unavailable,fail]=useState(false);
  useEffect(()=>{
    setCut(undefined);fail(false);last(previous=>previous?.reader===reader?previous:undefined);
    const ctl=new AbortController();
    let timeout=0;
    function offline(){ctl.abort();setCut(undefined);fail(true)}
    const unsubscribe=reader.listen(offline);
    window.addEventListener('offline',offline);
    if(!ctl.signal.aborted){
      timeout=window.setTimeout(offline,3000);
      reader.summary(ctl.signal).then(data=>{
        if(ctl.signal.aborted)return;
        const now=reader.clock();
        if(data.market!==reader.market||data.profile!==reader.profile||!Number.isSafeInteger(data.observed)||
          !Number.isSafeInteger(data.expires)||!(data.observed<=now && now<data.expires)||
          !data.reviews.every(({subject:s})=>local(s,reader.market)&&s.profile===reader.profile&&s.cutoff<=data.observed&&link(s)))
          return offline();
        window.clearTimeout(timeout);
        timeout=window.setTimeout(offline,Math.min(30000,data.expires-now));
        setCut({reader,cut:data});last({reader,at:data.observed});fail(false);
      }).catch(()=>{if(!ctl.signal.aborted)offline()});
    }
    return ()=>{ctl.abort();unsubscribe();window.removeEventListener('offline',offline);window.clearTimeout(timeout)};
  },[reader,attempt]);
  return <section aria-label={reader.market}>
    <h2>{reader.market==='INDIA'?'India':'Forex'}</h2>
    <p role="status">{unavailable?'Unavailable':cut?'Read only':'Checking'} · Last seen {seen===undefined?'unknown':new Date(seen).toISOString()}</p>
    {cut?.reviews.map(({subject:s,title})=><p key={link(s)}><a style={{color:'var(--tf-accent)'}} href={link(s)}>{title}</a></p>)}
    <button onClick={()=>{setCut(undefined);fail(false);retry(i=>i+1)}}>Refresh {reader.market==='FX'?'Forex':'India'}</button>
  </section>
}

export function Combined({india,forex}:{india:Reader;forex:Reader}) {
  return <main className="tf-evidence">
    <h1>Market reviews</h1>
    {india.market==='INDIA' && <StatusView key={'India-'+india.profile} reader={india}/>}
    {forex.market==='FX' && <StatusView key={'FX-'+forex.profile} reader={forex}/>}
  </main>
}

/** Resolve only a case already in the selected authenticated local inbox. */
export function resolveReview(url:string,market:Market,profile:string,portfolio:string,available:Subject[]) {
  const matches=available.filter(s=>local(s,market)&&s.profile===profile&&s.portfolio===portfolio&&link(s)===url);
  return matches.length===1?matches[0]:undefined;
}

export function preference(storage:Pick<Storage,'getItem'|'setItem'>,market:Market,profile:string,tab?:'inbox'|'chart'|'journal') {
  const key='tf-review.view.'+market+'.'+profile;
  try {
    if(tab!==undefined)storage.setItem(key,tab);
    const choice=storage.getItem(key);
    if(choice==='chart'||choice==='journal')return choice;
  } catch { /* An unavailable preference store must not block a market. */ }
  return 'inbox';
}
