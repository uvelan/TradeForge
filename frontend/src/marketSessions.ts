export const marketSessions=[
  {id:'asia',name:'Asia',zone:'Asia/Tokyo',hours:'09:00-18:00',kill:'09:00-11:00',color:'#658dba'},
  {id:'london',name:'London',zone:'Europe/London',hours:'08:00-17:00',kill:'08:00-10:00',color:'#74bcb3'},
  {id:'new-york',name:'New York',zone:'America/New_York',hours:'08:00-17:00',kill:'08:00-10:00',color:'#a383b9'},
] as const;
export type MarketSession = typeof marketSessions[number];
const wallFormats=new Map<string,Intl.DateTimeFormat>();
function wallTime(epoch:number,zone:string) {
  let format=wallFormats.get(zone);
  if(!format){
    format=new Intl.DateTimeFormat('en-GB',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
    wallFormats.set(zone,format);
  }
  const parts=format.formatToParts(new Date(epoch*1000));
  const part=(type:string)=>Number(parts.find(item=>item.type===type)?.value);
  return Date.UTC(part('year'),part('month')-1,part('day'),part('hour'),part('minute'))/1000;
}

export function sessionBounds(epoch:number,zone:string,hours:string,dayOffset=0,nextDay=false):[number,number]|undefined {
  if(!/^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$/.test(hours))return;
  let local: number;
  try { local=wallTime(epoch,zone); } catch { return; }
  const day=(Math.floor(local/86400)+dayOffset)*86400;
  const targets=hours.split('-').map(value=>{
    const [hour,minute]=value.split(':').map(Number);return day+hour*3600+minute*60;
  });
  if(nextDay)targets[1]+=86400;
  if(targets[1]<=targets[0]||targets[1]-targets[0]>=86400)return;
  const utc=targets.map(target=>{
    let guess=target;
    for(let i=0;i<4;i++)guess+=target-wallTime(guess,zone);
    return guess;
  });
  if(utc.some((value,i)=>wallTime(value,zone)!==targets[i] ||
      [1800,3600,7200].some(offset=>wallTime(value-offset,zone)===targets[i]||wallTime(value+offset,zone)===targets[i])))return;
  return [utc[0],utc[1]];
}


export type MarketSessionId = 'asia' | 'london' | 'new-york';

export const modelClocks={
  Asia:'20:00-00:00',London:'02:00-05:00','NY AM':'07:00-11:00',
  'SB London':'03:00-04:00','SB AM':'10:00-11:00','SB PM':'14:00-15:00',
} as const;

export function modelBounds(epoch:number,name:keyof typeof modelClocks){
  return sessionBounds(epoch,'America/New_York',modelClocks[name],0,name==='Asia');
}

export function marketSessionBounds(epoch:number,session:MarketSession,hours:string,dayOffset=0) {
  if(!isMarketSessionDay(epoch,session.zone,dayOffset))return;
  return sessionBounds(epoch,session.zone,hours,dayOffset);
}

export function isMarketSessionDay(epoch:number,zone:string,dayOffset=0) {
  const localDay=Math.floor(wallTime(epoch,zone)/86400)+dayOffset;
  const weekday=new Date(localDay*86400000).getUTCDay();
  return weekday>=1&&weekday<=5;
}

export function classifyKillZone(epoch:number,session:MarketSession,hours:string) {
  if(!isMarketSessionDay(epoch,session.zone))return {state:'Closed',bounds:undefined} as const;
  const bounds=sessionBounds(epoch,session.zone,hours);
  if(!bounds)return {state:'Invalid hours',bounds} as const;
  const state=epoch<bounds[0]?'Upcoming':epoch<bounds[1]?'Active':'Ended';
  return {state,bounds};
}

export function activeKillZones(epoch:number,hours:Record<MarketSessionId,string>) {
  return marketSessions.flatMap(session=>{
    const zone=classifyKillZone(epoch,session,hours[session.id]);
    return zone.state==='Active'&&zone.bounds?[{session,bounds:zone.bounds}]:[];
  });
}

export const sessionClock=(epoch:number,zone:string)=>new Intl.DateTimeFormat('en-GB',{
  timeZone:zone,hour:'2-digit',minute:'2-digit',hourCycle:'h23',
}).format(new Date(epoch*1000));
