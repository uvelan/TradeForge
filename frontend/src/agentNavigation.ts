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
    history.replaceState(history.state,'',url);
  }else if(page==='Session replay'&&url.searchParams.has('agentReplay')){
    url.searchParams.set('agentMarket',exchange);
    history.pushState(history.state,'',url);
  }else{
    history.pushState(history.state,'',tabUrl(page,exchange));
  }
}
