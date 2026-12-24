import {createContext,useContext,useLayoutEffect} from 'react';
import type {Venue} from './markets/model';

export const agentPages=['Overview','Live AI','Live activity','Session replay','Strategies','Decisions','Performance','Learning','Diagnostics','Cash lab'] as const;
type Page=typeof agentPages[number];
type Route={page:Page;venue:Venue};

// Links identify a parent workspace. The temporary filter inside Agents does not.
function agentRoute(query:URLSearchParams):Route|undefined {
  const cash=query.get('cashVenue');
  if(cash==='NSE'||cash==='BSE')return {page:'Cash lab',venue:cash};
  if(/^20\d\d-\d\d-\d\d$/.test(query.get('agentReplay')??'')){
    const market=query.get('agentMarket');
    const parent=query.get('agentVenue');
    if(parent==='FX'||parent==='BSE'||parent==='NSE')return {page:'Session replay',venue:parent};
    return {page:'Session replay',venue:market==='NSE'||market==='BSE'?market:market==='INDIA'?'NSE':'FX'};
  }
  if(query.get('agentLive')==='1')return {page:'Live AI',venue:'FX'};
  const venue=query.get('agentVenue');
  const page=agentPages.find(p=>p===query.get('agentTab'));
  if(page&&(venue==='FX'||venue==='NSE'||venue==='BSE'))return {page,venue};
}

export function readAgentTab(){
  return agentRoute(new URLSearchParams(location.search))?.page;
}

export function indiaAgentExchange(){
  const venue=agentRoute(new URLSearchParams(location.search))?.venue;
  return venue==='FX'?undefined:venue;
}

// Mark the other side of Back/Forward when a user leaves an agent URL.
// The workspace preferences alone can be overwritten by visiting the previous entry.
export function pushWorkspace(url:URL){
  history.pushState({...history.state,agentExit:{}},'',url);
}

export function workspaceEntry():{venue:Venue;section:string}|undefined{
  const entry=history.state?.agentExit;
  if(entry&&['FX','NSE','BSE'].includes(entry.venue)&&typeof entry.section==='string'&&!readAgentTab())return entry;
}

export const RestoreAgentHistory=createContext<(()=>void)|null>(null);

export function useAgentHistory(venue:Venue,section:string,enabled=true){
  const restore=useContext(RestoreAgentHistory);
  useLayoutEffect(()=>{
    if(!enabled||!restore)return;
    if(history.state?.agentExit&&!readAgentTab()){
      history.replaceState({...history.state,agentExit:{venue,section}},'');
    }
    // Ordinary chart and planner sessions never create agent history entries.
    if(section!=='agents'&&section!=='Agents'&&!history.state?.agentExit)return;
    function onPop(){
      if(readAgentTab()||history.state?.agentExit)restore?.();
    }
    window.addEventListener('popstate',onPop);
    return ()=>window.removeEventListener('popstate',onPop);
  },[enabled,restore,venue,section]);
}

export function clearAgentParams(params:URLSearchParams){
  for(const key of ['agents','agentTab','agentVenue','cashVenue','cashRun','cashPractice','cashLesson',
    'agentReplay','agentMarket','agentPace','agentAgreement','agentLive'])params.delete(key);
}

function tabUrl(page:Page,venue:Venue){
  const url=new URL(location.href);
  clearAgentParams(url.searchParams);
  url.searchParams.set('agentTab',page);
  url.searchParams.set('agentVenue',venue);
  return url;
}

export function navigateAgentTab(next:Page,venue:Venue){
  const current=readAgentTab();
  if(current===next)return;
  // Give the first entry an explicit destination before adding a Back entry.
  if(!current)history.replaceState(history.state,'',tabUrl('Overview',venue));
  history.pushState(history.state,'',tabUrl(next,venue));
}

export function leaveAgentTab(exchange?:'NSE'|'BSE'){
  const page=readAgentTab();
  if(!page)return;
  const url=new URL(location.href);
  if(!exchange){
    clearAgentParams(url.searchParams);
    pushWorkspace(url);
  }else if(page==='Session replay'&&url.searchParams.has('agentReplay')){
    url.searchParams.set('agentVenue',exchange);
    url.searchParams.set('agentMarket',exchange);
    history.pushState(history.state,'',url);
  }else{
    history.pushState(history.state,'',tabUrl(page,exchange));
  }
}
