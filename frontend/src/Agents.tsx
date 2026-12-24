import {useEffect,useRef,useState} from 'react';
import {Activity,ArrowDownWideNarrow,Bell,BookOpenCheck,ChartNoAxesCombined,ChevronRight,
  GitCompareArrows,Layers3,Pause,Play,Radio,RefreshCw,Search,ShieldCheck,Workflow} from 'lucide-react';
import {api} from './api';
import {readDeskSetting,saveDeskSetting,type Venue} from './markets/model';
import {combine,freshSelections,includesMarket,marketDay,markets,marketZone,replayDates,restoredMarket,retainReceipts,stateFor,status,time,words,
  type Agent,type Market,type Observation,type Snapshot} from './agentEvidence';
import {agentPages as pages,navigateAgentTab,readAgentTab} from './agentNavigation';
import {HistoryList,Results} from './AgentHistory';
import {AgentReplay} from './AgentReplay';
import {LiveAI} from './LiveAI';
import {ResearchLab} from './ResearchLab';
import './agents.css';

const catalog=[
  ['paper','Paper monitor',Radio,'Checks observations and risk controls before reserving a paper opportunity.'],
  ['trial','Strategy evaluator',Layers3,'Tests spread, movement and peer confirmation against frozen M1 inputs.'],
  ['rank','Evidence ranking',ArrowDownWideNarrow,'Ranks eligible signals by prior outcomes, uncertainty and exposure.'],
  ['shadow','Outcome review',GitCompareArrows,'Compares hypothetical trades against later quotes.'],
  ['walk','Walk-forward review',ChartNoAxesCombined,'Tests fixed challengers against later sessions and checks for drift.'],
  ['activation','Paper rule review',BookOpenCheck,'Tracks rule changes and reversals under the paper approval policy.'],
  ['smt','SMT monitor',Activity,'Checks the configured Forex pair for divergence. Review revisions in Signal Explorer.'],
] as const;
type Page=typeof pages[number];
const root='/markets/agents';

function useMonitor(paused:boolean,refresh:number){
  const [data,set]=useState<Snapshot>(),previous=useRef<Snapshot|undefined>(undefined);
  const [error,fail]=useState(''),[alerts,notify]=useState<Observation[]>([]);
  const [older,add]=useState<Observation[]>([]),[anchors,move]=useState<Record<string,string>>({});
  const [busy,loading]=useState(false),[historyError,warn]=useState('');
  const history=useRef<AbortController|null>(null);
  useEffect(()=>()=>history.current?.abort(),[]);
  useEffect(()=>{
    if(paused)return;
    const controller=new AbortController();
    let timer:number;
    async function poll(){
      try{
        const result=await api.get<Snapshot>(root,{signal:AbortSignal.any([controller.signal,AbortSignal.timeout(12000)])});
        if(controller.signal.aborted)return;
        const prior=previous.current;
        if(prior)add(old=>old.length?retainReceipts(prior.events,old):old);
        notify(prior?freshSelections(result.events,prior,result.now):[]);
        previous.current=result;
        set(result);fail('');
      }catch(e){if(!controller.signal.aborted)fail((e as Error).message)}
      finally{if(!controller.signal.aborted)timer=window.setTimeout(poll,5000)}
    }
    void poll();
    return ()=>{controller.abort();clearTimeout(timer)};
  },[paused,refresh]);
  const cursors={...data?.next,...anchors};
  async function load(){
    const controller=history.current=new AbortController();
    loading(true);warn('');
    try{
      const items=await Promise.all(Object.entries(cursors).filter(([,pin])=>pin).map(async ([stream,pin])=>{
        const page=await api.get<Snapshot>(root+'?'+new URLSearchParams({stream,before:pin}),
          {signal:AbortSignal.any([controller.signal,AbortSignal.timeout(15000)])});
        return {stream,page};
      }));
      if(controller.signal.aborted)return;
      add(old=>retainReceipts([...(data?.events??[]),...items.flatMap(x=>x.page.events)],old));
      move(old=>({...old,...Object.fromEntries(items.map(({stream,page})=>[stream,page.next[stream]??'']))}));
    }catch(e){if(!controller.signal.aborted)warn((e as Error).message)}
    finally{if(!controller.signal.aborted)loading(false)}
  }
  return {data,events:combine(data?.events??[],older),error,alerts,busy,historyError,
    load:older.length<3000&&Object.values(cursors).some(Boolean)?load:undefined};
}

export function Agents({venue,refresh=0,exchange}:{venue:Venue;refresh?:number;exchange?:(next:'NSE'|'BSE')=>void}){
  const key='tf.agents.'+venue;
  const [page,show]=useState<Page>(()=>readAgentTab()??'Overview'),[query,search]=useState('');
  const linkedDay=page==='Session replay'?new URLSearchParams(location.search).get('agentReplay'):null;
  const [chosenDay,setDay]=useState(linkedDay);
  const [scope,filter]=useState<Market>(()=>{
    if(linkedDay){
      const market=new URLSearchParams(location.search).get('agentMarket');
      return market&&Object.hasOwn(markets,market)?market as Market:'ALL';
    }
    return restoredMarket(venue,readDeskSetting(key));
  });
  const dates=replayDates(scope,Date.now());
  const day=chosenDay??dates.weekday;
  const [decision,choose]=useState('All decisions');
  const [paused,pause]=useState(false),[revision,reload]=useState(0);
  const [agent,inspect]=useState<Agent>(),[health,match]=useState(''),[sort,order]=useState('Workflow');
  const [days,period]=useState('0'),[enabled,enable]=useState(false);
  const replay=page==='Session replay';
  const live=page==='Live AI';
  const lab=page==='Cash lab';
  const monitor=useMonitor(paused||replay||live||lab,revision+refresh);
  const {data,error,events}=monitor;
  const now=data?.now??0;
  const rows=events.filter(r=>includesMarket(scope,r.venue)&&(!+days||r.at>=now-(+days*86400000)));
  const lanes=data?.lanes?.filter(r=>includesMarket(scope,r.venue))??[];
  const reviews=data?.reviews?.filter(r=>includesMarket(scope,r.venue))??[];
  const matches=(value:string)=>value.toLowerCase().includes(query.trim().toLowerCase());
  const agents=catalog.filter(([id])=>id!=='smt'||includesMarket(scope,'FX')).map(([id,title,Icon,description])=>{
    const state=stateFor(data?.health[id]??'OFF',scope);
    const latest=rows.find(r=>r.agent===id);
    return {id,title,Icon,description,state,label:status(state),latest};
  });
  const active=agents.filter(a=>a.label==='Active').length;
  const current=agents.find(a=>a.id===agent);
  const list=agents.filter(a=>(!health||health===a.label)&&matches([a.title,a.description,a.latest?.symbol,a.state].join(' ')));
  if(sort==='Name')list.sort((a,b)=>a.title.localeCompare(b.title));
  if(sort==='Latest')list.sort((a,b)=>(b.latest?.at??0)-(a.latest?.at??0));
  const ranked=rows.filter(e=>e.agent==='rank');
  const selected=ranked.filter(e=>e.action==='SELECTED').length;
  const todayKey=marketDay(scope,now);
  const isToday=(e:Observation)=>marketDay(scope,e.at)===todayKey;
  const today=ranked.filter(isToday).length;
  const variants=new Set(rows.flatMap(e=>e.variants?.filter(v=>v.role==='COMBINATION').map(v=>v.version)??[]));
  const found=rows.filter(e=>(!current||e.agent===current.id)&&matches([e.symbol,e.venue,e.action,e.reason,e.version,e.side,
    agents.find(a=>a.id===e.agent)?.title,...(e.variants??[]).map(v=>v.version)].join(' ')));
  const overview=page==='Overview';
  function navigate(next:Page){
    navigateAgentTab(next,venue);
    show(next);search('');match('');inspect(undefined);choose('All decisions');
  }
  function changeMarket(next:Market){
    const persisted=restoredMarket(venue,next);
    filter(next);saveDeskSetting(key,persisted);inspect(undefined);
    const limits=replayDates(next,Date.now());
    const reset=chosenDay&&chosenDay>limits.max;
    if(reset)setDay(limits.weekday);
    if(linkedDay){
      const url=new URL(location.href);
      url.searchParams.set('agentVenue',venue);
      url.searchParams.set('agentMarket',persisted);
      if(reset)url.searchParams.set('agentReplay',limits.weekday);
      history.replaceState(history.state,'',url);
    }
  }
  return <section className="ag" aria-label="Agent workspace">
    <header className="ag-line ag-heading">
      <div><h1>Agents</h1>{venue!=='FX'&&<span className="in-heading">Workspace · {venue} / INR / IST</span>}
        <span><ShieldCheck size={14}/> Read-only research</span>{live&&venue==='FX'&&<span>Forex and metals · Paper only</span>}</div>
      {!lab&&!live&&<div className="ag-tools">
        <select aria-label="Agent market" value={scope} onChange={e=>{
          changeMarket(e.target.value as Market);
        }}>{Object.entries(markets).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
        {scope!==venue&&<><span>Viewing {markets[scope]}</span>
          <button onClick={()=>changeMarket(venue)}>Use {markets[venue]}</button></>}
        {replay?<input type="date" aria-label="Replay date" value={day} max={dates.max}
          onChange={e=>{
            const value=e.target.value;setDay(value);
            if(linkedDay&&value){
              const url=new URL(location.href);url.searchParams.set('agentReplay',value);history.replaceState(history.state,'',url);
            }
          }}/>:<><select aria-label="Observation period" value={days} onChange={e=>period(e.target.value)}>
          <option value="0">Loaded history</option>{[1,7,30,90].map(n=><option key={n} value={n}>{n===1?'Last 24 hours':'Last '+n+' days'}</option>)}</select>
        <button onClick={()=>pause(!paused)} disabled={!data}>{paused?<Play size={14}/>:<Pause size={14}/>}{paused?'Resume':'Pause'}</button>
        </>}
        <button disabled={paused&&!replay} aria-label="Refresh agents" title={replay?'Reload session and reset playback':paused?'Resume updates to refresh':'Refresh agents'} onClick={()=>reload(n=>n+1)}><RefreshCw size={15}/></button>
      </div>}
    </header>
    {!lab&&!live&&!replay&&error&&<p role="alert">Updates unavailable · {error} {data&&'Showing the last successful snapshot.'}</p>}
    {!lab&&!live&&!replay&&!data&&!error&&<p role="status">Reading worker health and observation history…</p>}
    {!lab&&!live&&!replay&&data&&
      <div className="ag-line ag-meta">
        <span data-status={error?'Check':paused?'Paused':'Active'}><i/>{error?'Stale':paused?'Paused':'Connected'} · {time(now).slice(11)} UTC</span>
        <span>{rows.length} loaded events · {new Set(rows.map(e=>e.symbol)).size} instruments</span>
        {paused?<span>Resume to refresh worker status and selection alerts.</span>:!error&&!rows.length&&
          <button onClick={()=>navigate('Session replay')}>View saved sessions</button>}
      </div>}
      <div className="ag-tabs" role="group" aria-label="Agent views">{pages.map(p=><button key={p} aria-pressed={page===p}
        onClick={()=>navigate(p)}>{p}</button>)}</div>
    {(overview||replay)&&<div className="ag-markets" role="group" aria-label="Replay agents">
      <button aria-pressed={replay&&scope==='INDIA'} onClick={()=>{changeMarket('INDIA');navigate('Session replay')}}>
        <Layers3 size={19}/><span><strong>India agent</strong><small>Sector strength, relative volume and stop risk</small></span><ChevronRight size={16}/>
      </button>
      <button aria-pressed={replay&&scope==='FX'} onClick={()=>{changeMarket('FX');navigate('Session replay')}}>
        <Activity size={19}/><span><strong>Forex agent</strong><small>Spread, breakout strength and reversal risk</small></span><ChevronRight size={16}/>
      </button>
    </div>}
    {live&&venue!=='FX'&&<section className="ag-panel ag-empty" aria-label={venue+' research'}>
      <h2>{venue} · Research only</h2>
      <p>No paper feed connected for this exchange.</p>
      <button onClick={()=>navigate('Cash lab')}>Open {venue} Cash lab</button>
    </section>}
    {live&&venue==='FX'&&<LiveAI refresh={refresh}/>}
    {lab&&<ResearchLab initial={venue==='BSE'?'BSE':'NSE'} exchange={exchange}/>}
    {replay&&<AgentReplay key={day+':'+(revision+refresh)} scope={scope} day={day}/>}
    {!live&&!lab&&!replay&&data&&<>
      {overview&&<div className="ag-summary">
        {([['Workers',agents.length,'Overview'],['Active',active,'Diagnostics'],['Combinations',variants.size,'Strategies'],
          ['Decisions today',today,'Decisions'],['Selected',selected,'Decisions'],['Not selected',ranked.length-selected,'Decisions']] as const)
          .map(([label,n,p])=><button key={label} onClick={()=>{
            navigate(p);
            if(p==='Decisions')choose(label);
            if(label==='Active')match('Active');
          }}><span>{label}</span><b>{n}</b></button>)}
      </div>}
      <div className="ag-line ag-filters">
        <label><Search size={16}/><input type="search" placeholder={overview?'Find an agent or instrument':'Search activity and decisions'}
          aria-label="Search agents and observations" value={query} onChange={e=>search(e.target.value)}/></label>
        <div className="ag-tools">
          {page==='Decisions'&&<select value={decision} aria-label="Decision outcome" onChange={e=>choose(e.target.value)}>
            {['All decisions','Decisions today','Selected','Not selected'].map(label=><option key={label}>{label}</option>)}</select>}
          {overview?<><select value={health} onChange={e=>match(e.target.value)} aria-label="Worker status">
            <option value="">All statuses</option>{['Active','Idle','Paused','Off','Check'].map(v=><option key={v}>{v}</option>)}</select>
            <select value={sort} onChange={e=>order(e.target.value)} aria-label="Sort workers">
              {['Workflow','Name','Latest'].map(v=><option key={v}>{v}</option>)}</select></>:
            page==='Live activity'&&<select value={agent??''} aria-label="Activity by agent" onChange={e=>inspect(e.target.value as Agent||undefined)}>
              <option value="">All agents</option>{agents.map(a=><option key={a.id} value={a.id}>{a.title}</option>)}</select>}
          <button aria-pressed={enabled} onClick={()=>enable(!enabled)} title="In-page alerts for new selections while this page is open"><Bell size={14}/>Selection alerts {enabled?'on':'off'}</button>
        </div>
      </div>
      {enabled&&!paused&&!error&&<div role="status">{monitor.alerts.filter(e=>includesMarket(scope,e.venue)).map(e=>
        <p key={e.id}>New shadow selection · {e.venue} · {e.symbol} · {e.side} · {e.version}</p>)}</div>}
      {lanes.length>0&&(page==='Performance'||page==='Live activity'||current?.id==='paper')&&(!current||current.id==='paper')&&
        <div className="ag-panel">
          <div className="ag-line"><h2>Current paper sessions</h2><span>Simulated fills · local book</span></div>
          {lanes.filter(r=>matches(r.symbol+' '+r.venue+' '+r.status)).map(r=><div className="ag-line" key={r.venue+r.symbol}>
            <strong>{r.venue} · {r.symbol}</strong><span>{words(r.status)} {r.reason&&' · '+words(r.reason)}</span>
            <span>{r.wins} wins · {r.attempts} attempts</span>
            <code>{(r.net/100).toLocaleString('en-IN',{style:'currency',currency:r.currency})}</code>
            {r.evaluation&&<p>{time(r.evaluation.cutoff_ms)} UTC · {r.evaluation.side??'Wait'} · {words(r.evaluation.reason)}
              {r.evaluation.members.map(m=>' · '+m.version+' '+words(m.disposition))}</p>}
          </div>)}
        </div>}
      {reviews.length>0&&(page==='Learning'||current?.id==='walk')&&<div className="ag-panel">
        <div className="ag-line"><h2>Open walk-forward reviews</h2><span>Eligible sessions only</span></div>
        {reviews.filter(r=>matches(r.symbol+' '+r.venue+' '+r.version)).map(r=><div className="ag-line" key={r.id}>
          <strong>{r.venue} · {r.symbol}</strong><span>{r.version}</span>
          <progress value={r.count} max={r.target} aria-label={r.symbol+' admitted sessions'}/>
          <code>{r.count} / {r.target} sessions</code>
          <span>{r.updated?'Last sample '+time(r.updated):'Registered '+time(r.registered)} UTC</span>
        </div>)}
      </div>}
      {overview?<div className="ag-grid">
        <div className="ag-panel">
          <div className="ag-line"><h2>Agent registry</h2><span>{list.length} workers</span></div>
          {list.map(({id,title,Icon,description,label,latest})=><button key={id} className="ag-worker"
            aria-pressed={current?.id===id} onClick={()=>{inspect(current?.id===id?undefined:id);search('')}}>
            <Icon size={20}/><span><b>{title}</b><small>{latest?latest.symbol+' · '+words(latest.action):description.split('.')[0]}</small></span>
            <span className="ag-status" data-status={label}><i/>{label}</span><ChevronRight size={15}/></button>)}
          {!list.length&&<p>No workers match these filters.</p>}
        </div>
        <div className="ag-side">
          {current&&<div className="ag-panel ag-inspect"><h2><current.Icon size={18}/>{current.title}</h2>
            <p>{current.description}</p><div className="ag-line"><span>Worker state</span><b>{words(current.state)}</b></div>
            <div className="ag-line"><span>Latest observation</span><b>{current.latest?time(current.latest.at):'No evidence'}</b></div>
            <button onClick={()=>{navigateAgentTab('Live activity',venue);show('Live activity')}}>View activity <ChevronRight size={14}/></button></div>}
          <HistoryList title="Latest activity" rows={found.slice(0,5)} all={rows}/>
          {!current&&<div className="ag-panel ag-inspect"><h2><Workflow size={18}/>Research workflow</h2>
            <p>Paper observations feed strategy trials and ranking. Outcome review checks later prices. Walk-forward reports compare rules across sessions.</p>
            <button onClick={()=>navigate('Learning')}>Review learning <ChevronRight size={14}/></button></div>}
        </div>
      </div>:page==='Diagnostics'?<div className="ag-panel">
        <div className="ag-line"><h2>Worker health</h2><span>Shared across supported venues</span></div>
        {health&&<button onClick={()=>match('')}>Show all workers</button>}
        {!list.length&&<p>No matching workers.</p>}
        {list.map(a=><div key={a.id} className="ag-line ag-diagnostic"><strong>{a.title}</strong><code data-status={a.label}>{a.state}</code>
          <span>{a.id==='smt'&&data.smt_poll?time(data.smt_poll*1000):a.latest?time(a.latest.recorded??a.latest.at):'No observation'}</span></div>)}
        <p>Health is polled every five seconds. Idle workers are waiting for eligible evidence. An off worker has no active monitor. Check indicates a feed, control or evidence issue.</p>
      </div>:<>
        {page==='Performance'&&<Results key={scope+days+query} rows={found}/>}
        {page==='Learning'&&<p>Fixed-rule validation · Reviews compare development and holdout results. These workers do not train a model or approve live orders.</p>}
        <HistoryList key={page} title={page} all={rows} rows={found.filter(e=>page==='Live activity'||
          (page==='Decisions'&&e.agent==='rank'&&(decision==='All decisions'||
            (decision==='Decisions today'?isToday(e):(decision==='Selected')===(e.action==='SELECTED'))))||
          (page==='Strategies'&&e.agent==='trial')||
          (page==='Performance'&&e.agent==='shadow')||(page==='Learning'&&['walk','activation'].includes(e.agent)))}/>
      </>}
      <footer className="ag-line"><span>Counts cover loaded records only · Today in {marketZone(scope)} · Event times in UTC · No live orders</span>
        {monitor.load&&<button disabled={monitor.busy} onClick={monitor.load}>{monitor.busy?'Loading…':'Load earlier events'}</button>}</footer>
      {monitor.historyError&&<p role="alert">{monitor.historyError}</p>}
    </>}
  </section>;
}
