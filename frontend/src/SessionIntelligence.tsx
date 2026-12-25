import {Input} from './FormControls';
import {sessionLevels} from './sessionLevels';
import {createPortal} from 'react-dom';
import {useEffect,useMemo,useState} from 'react';
import {useTimestampFormat,useTimezone} from './timezone';
import {useWorkspacePreference} from './useWorkspacePreference';
import type {Candle} from './types';
import type {IndicatorSessionWindow} from './indicators';
import type {Drawing} from './Drawings';
import {classifyKillZone,isMarketSessionDay,marketSessionBounds,marketSessions,sessionBounds,sessionClock,type MarketSession} from './marketSessions';

export {sessionBounds} from './marketSessions';

function eligible(rows:Candle[],step:number,cutoff:number,bounds:[number,number]|undefined){
  return bounds?rows.filter(bar=>bar.time>=bounds[0]&&(bar.available_at??bar.time+step)<=cutoff&&bar.time+step<=bounds[1]):[];
}

function rangeText(rows:Candle[],digits:number){
  if(!rows.length)return 'Unavailable';
  const high=rows.reduce((level,bar)=>Math.max(level,bar.high),-Infinity);
  const low=rows.reduce((level,bar)=>Math.min(level,bar.low),Infinity);
  return `${high.toFixed(digits)} / ${low.toFixed(digits)} · ${rows.length} bars`;
}

function SessionRow({session,rows,step,cutoff,digits,onZone,strip,indicatorWindow}: {
  indicatorWindow?:IndicatorSessionWindow;
  session:MarketSession;rows:Candle[];step:number;cutoff:number;digits:number;
  onZone:(id:string,drawing?:Drawing)=>void; strip?:HTMLElement|null;
}) {
  const [hours,save]=useWorkspacePreference<string>('session-v1-'+session.id,session.hours);
  const [kill,saveKill]=useWorkspacePreference<string>('kill-v1-'+session.id,session.kill);
  const [overlay,setOverlay]=useWorkspacePreference('overlay-v1-'+session.id,'off',['on','off']);
  const {zone}=useTimezone();
  const format=useTimestampFormat();
  const bounds=marketSessionBounds(cutoff,session,hours);
  const killZone=classifyKillZone(cutoff,session,kill);
  const indicatorBounds=indicatorWindow&&sessionBounds(cutoff,indicatorWindow.timezone,indicatorWindow.start+'-'+indicatorWindow.end);
  const hasDifferentIndicatorWindow=Boolean(indicatorWindow&&(!bounds||!indicatorBounds||bounds[0]!==indicatorBounds[0]||bounds[1]!==indicatorBounds[1]));
  const observed=eligible(rows,step,cutoff,bounds);
  const killBars=eligible(rows,step,cutoff,killZone.bounds);
  let previous:Candle[]=[];
  let previousBounds:[number,number]|undefined;
  for(let day=-1;day>=-7&&!previous.length;day--){
    previousBounds=marketSessionBounds(cutoff,session,hours,day);
    previous=eligible(rows,step,cutoff,previousBounds);
  }
  const [showLevels,setShowLevels]=useWorkspacePreference('levels-v1-'+session.id,'off',['on','off']);
  const range=bounds&&cutoff>=bounds[1]?bounds:previousBounds;
  const from=range?.[0],untilLevel=range?.[1];
  const levels=useMemo(()=>showLevels==='on'&&from!==undefined&&untilLevel!==undefined?
    sessionLevels(rows,step,cutoff,[from,untilLevel]):undefined,[rows,step,cutoff,from,untilLevel,showLevels]);
  const high=levels?.high,low=levels?.low;
  const highAnchor=high?.state==='Active'?high.anchor:undefined,lowAnchor=low?.state==='Active'?low.anchor:undefined;
  const highPrice=high?.price,lowPrice=low?.price;
  useEffect(()=>{
    const ids=['high','low'].map(side=>session.id+'-'+side);
    for(const [i,anchor,price] of [[0,highAnchor,highPrice],[1,lowAnchor,lowPrice]] as const){
      if(anchor!==undefined&&price!==undefined){
        onZone(ids[i],{id:ids[i],kind:'horizontal',color:session.color,visible:true,locked:true,
          label:session.name+' '+(i===0?'high':'low'),anchors:[{time:anchor,price:price.toFixed(digits)}],created_at:0,updated_at:0});
      }else onZone(ids[i]);
    }
    return ()=>ids.forEach(id=>onZone(id));
  },[onZone,session,highAnchor,lowAnchor,highPrice,lowPrice,digits]);
  const overlayFirst=killBars[0]?.time;
  const overlayLast=killBars.at(-1)?.time;
  useEffect(()=>{
    const item=overlay==='on'&&overlayFirst!==undefined&&overlayLast!==undefined?{
      kind:'time-range' as const,id:session.id,color:session.color,visible:true,locked:true,label:session.name+' kill zone',
      anchors:[{time:overlayFirst,price:'1'},{time:overlayLast,price:'1'}],created_at:0,updated_at:0,
    }:undefined;
    onZone(session.id,item);
    return ()=>onZone(session.id);
  },[overlay,overlayFirst,overlayLast,onZone,session]);
  const weekend=!isMarketSessionDay(cutoff,session.zone);
  const until=bounds?(cutoff<bounds[0]?bounds[0]-cutoff:cutoff<bounds[1]?bounds[1]-cutoff:0):0;
  const duration=until?`${Math.floor(until/3600)}h ${Math.floor(until%3600/60)}m to ${cutoff<bounds![0]?'open':'close'}`:'Window ended';
  const active=Boolean(bounds&&cutoff>=bounds[0]&&cutoff<bounds[1]);
  const localClock=(at:number)=>sessionClock(at,zone);
  const offset=bounds?(()=>{const [h,m]=localClock(bounds[0]).split(':').map(Number);return (h*3600+m*60)/864;})():0;
  const killLabel=`Kill zone · ${killZone.bounds?killZone.bounds.map(at=>sessionClock(at,session.zone)).join('–')+' '+session.zone+' · ':''}${killZone.state}`;
  return <section>{strip&&createPortal(<span data-active={active} title={session.zone+' '+hours} style={{backgroundImage:bounds?`linear-gradient(90deg,transparent ${offset}%,#21735e55 ${offset}%,#21735e55 ${Math.min(100,offset+(bounds[1]-bounds[0])/864)}%,transparent 0)`:undefined}}>
    {session.name} <small>{bounds?localClock(bounds[0])+'–'+localClock(bounds[1])+' '+zone:weekend?'Weekend closure':'Hours unavailable'}</small>
    <b>{weekend?'Closed':!bounds?'Invalid hours':active?'In session':cutoff<bounds[0]?'Upcoming':'Ended'}</b>
    <small className="session-indicator-window" data-kill-state={killZone.state}>{killLabel}</small>
    {hasDifferentIndicatorWindow&&<small className="session-indicator-window">Range indicator · {indicatorBounds?localClock(indicatorBounds[0])+'–'+localClock(indicatorBounds[1])+' '+zone:'Hours unavailable'}</small>}
    </span>,strip)}<h3>{session.name}</h3>
    <label>{session.zone} hours <Input value={hours} maxLength={11} onChange={event=>save(event.target.value)}/></label>
    <p>{bounds?`${format(bounds[0]*1000)} to ${format(bounds[1]*1000)} · ${duration}`:weekend?'Weekend closure':'Use same-day HH:MM-HH:MM hours outside DST ambiguity.'}</p>
    {hasDifferentIndicatorWindow&&<p>Chart range indicator · {indicatorBounds?format(indicatorBounds[0]*1000)+" to "+format(indicatorBounds[1]*1000):"Hours unavailable"}</p>}
    <p>Observed high / low · {rangeText(observed,digits)}</p>
    <p>Previous observed window{previous.length&&previousBounds?` (${format(previousBounds[0]*1000)})`:''} · {rangeText(previous,digits)}</p>
    <label><Input type="checkbox" checked={showLevels==='on'} onChange={e=>setShowLevels(e.target.checked?'on':'off')}/> Track completed session high and low</label>
    {showLevels==='on'&&(levels?<div>{(['high','low'] as const).map(side=>{
      const level=levels[side];
      return <p key={side}>{session.name} {side} · {level.price.toFixed(digits)} · {level.state} · anchor {format(level.anchor*1000)}
        {level.available!==undefined&&' · first known '+format(level.available*1000)}</p>;
    })}</div>:<p>Complete session candles unavailable at this cutoff.</p>)}
    <label>Kill zone (local) <Input value={kill} maxLength={11} onChange={event=>saveKill(event.target.value)}/></label>
    <p>{killLabel}</p>
    <label><Input type="checkbox" checked={overlay==='on'} onChange={event=>setOverlay(event.target.checked?'on':'off')}/> Show kill zone</label>
  </section>;
}

export function SessionIntelligence({rows,step,cutoff,digits,onZone,strip,indicatorWindows=[]}: {
  rows:Candle[];step:number;cutoff:number;digits:number;onZone:(id:string,drawing?:Drawing)=>void; strip?:HTMLElement|null;
  indicatorWindows?:Array<{id:string;window:IndicatorSessionWindow;enabled:boolean}>;
}) {
  const {zone}=useTimezone();
  const format=useTimestampFormat();
  const bounds=useMemo(()=>{
    const date=new Date(cutoff*1000);
    const day=Math.floor(cutoff/86400)*86400;
    return {day,week:day-((date.getUTCDay()+6)%7)*86400};
  },[cutoff]);
  const daily=rows.find(bar=>bar.time===bounds.day);
  const weekly=rows.find(bar=>bar.time===bounds.week);
  const [opened,setOpened]=useState(false);
  return <details className="data-trust" onToggle={event=>setOpened(event.currentTarget.open)}>
    <summary>Sessions · {zone}</summary>
    {opened&&<><p>Chart cutoff · {format(cutoff*1000)} {zone}</p>
      <p>00:00 UTC open {daily?.open.toFixed(digits)??'Unavailable'} · Monday UTC open {weekly?.open.toFixed(digits)??'Unavailable'}</p></>}
    <div className="evidence-pairs">{marketSessions.map(session=><SessionRow key={session.id} session={session}
      rows={rows} step={step} cutoff={cutoff} digits={digits} onZone={onZone} strip={strip}
      indicatorWindow={indicatorWindows.find(item=>item.enabled&&item.id==='session_'+session.id.replace('-','_'))?.window}/>)}</div>
  </details>;
}
