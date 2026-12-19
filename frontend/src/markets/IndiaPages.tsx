import {PriceView} from '../PriceView';
import {useWorkspaceNavigation} from '../useWorkspaceNavigation';
import {useEffect,useMemo,useState,type ReactNode} from 'react';
import {Building2,PanelsTopLeft,BriefcaseBusiness,Menu,ShieldCheck,TrendingUp,ArrowUpRight} from 'lucide-react';
import {api} from '../api';
import {EventInbox} from '../EventInbox';
import {ChartButton} from '../PaperCharts';
import {MethodLibrary} from '../MethodLibrary';
import {menu,type Section} from '../workspaceMenu';
import type {JournalEntry} from '../types';
import {useData} from '../useResearchData';
import {Assistant} from './Intelligence';
import {MarketSwitch,type Market} from './MarketWorkspace';
import {JournalLink} from './JournalLink';
import {decisionLink} from './DailyEvidence';
import {IndiaCharts} from './IndiaCharts';
import {MarketSummary} from './MarketSummary';
import {loadDaily} from './YahooDaily';
import {yahooTicker} from './daily';
import {readDeskSetting,saveDeskSetting,root,stamp,useAction,type CatalogItem,type Day,type Venue} from './model';
import './india.css';

type Destination=Section|'fundamentals'|'watchlists'|'positions';
const indiaMenu=[...menu.slice(0,3),{id:'fundamentals',name:'Fundamentals',icon:Building2} as const,{id:'watchlists',name:'Watchlists',icon:PanelsTopLeft} as const,{id:'positions',name:'Portfolio & Risk',icon:BriefcaseBusiness} as const,...menu.slice(3)] as const;
export const views:Record<Destination,string>={
  fundamentals:'Fundamentals',watchlists:'Watchlists',positions:'Broker',
  overview:'Overview',terminal:'Feed',signals:'Screener',plans:'Trade Planner',ai:'AI Review Center',
  lab:'Portfolio',builder:'Strategy Builder',journal:'Learning Journal',data:'Data and practice',settings:'Settings'
};
type Context={venue:Venue;symbol:string;navigate:(page:string)=>void};
export type IndiaNavigation={switchMarket:(market:Market)=>void;exchange:(code:'NSE'|'BSE')=>void};
export function IndiaShell({switchMarket,exchange,venue,tab,navigate,children,kite}:IndiaNavigation &
    Omit<Context,'symbol'> & {tab:string;children:ReactNode;kite?:string}) {
  const {open,setOpen:toggle,trigger,sidebar,main}=useWorkspaceNavigation(tab);
  const current=indiaMenu.find(item=>views[item.id]===tab)??indiaMenu.find(item=>item.id===(tab==='Research'?'fundamentals':'terminal'))!;
  function group(start:number,end:number){
    return <nav>{indiaMenu.slice(start,end).map(item=><button key={item.id}
      aria-current={item===current?'page':undefined} className={'nav-item '+(item===current?'selected':'')}
      onClick={()=>{navigate(views[item.id]);toggle(false);main.current?.focus();}}>
      <item.icon size={18} strokeWidth={1.8}/><span>{item.name}</span>
    </button>)}</nav>;
  }
  return <div className="app-shell india-shell" data-page={current.id} data-density="compact">
    <a className="skip-workspace" href="#workspace-content">Skip to workspace content</a>
    <aside className={'sidebar '+(open?'side-open':'')} ref={sidebar} id="india-navigation">
      <div className="brand"><div className="brand-mark"><TrendingUp size={20}/></div>
        <div><strong>Trade<span>Forge</span></strong><small>RESEARCH TERMINAL</small></div></div>
      <div className="workspace-name"><div className="workspace-avatar">IN</div>
        <div className="workspace-text"><strong>India workspace</strong><span>Cash equities · INR</span></div></div>
      <div className="nav-category">WORKSPACE</div>{group(0,8)}
      <div className="nav-category nav-category-second">LIBRARY &amp; CONFIG</div>{group(8,indiaMenu.length)}
      <div className="sidebar-bottom"><div className="risk-safety"><ShieldCheck size={18}/>
        <div><strong>Paper research only</strong><p>Live execution locked</p></div></div></div>
    </aside>
    {open&&<button className="mobile-shade" aria-label="Close navigation" onClick={()=>toggle(false)}/>}
    <main className="main" ref={main} tabIndex={-1}>
      <header className="topbar">
        <div className="topbar-start"><button className="icon-btn mobile-menu" aria-label="Open navigation" ref={trigger} aria-controls="india-navigation"
          aria-expanded={open} onClick={()=>toggle(true)}><Menu size={20}/></button>
          <MarketSwitch market="india" select={switchMarket}/></div>
        <EventInbox/>
        <div className="exchange-choice" role="group" aria-label="Indian exchange">
          {(['NSE','BSE'] as const).map(code=><button key={code} aria-pressed={venue===code} onClick={()=>exchange(code)}>{code}</button>)}
        </div>
      </header>
      <div id="workspace-content" className="page-content">
        <div className="in-title">
          <div className="in-page-name"><h1>{current.name}</h1><div className="in-heading"><h2>Indian equities</h2> · {venue} / INR / IST</div></div>
          <div className="in-page-tools">
            {['Feed','Overview','Data and practice'].includes(tab)&&<ChartButton/>}
            {tab==='Portfolio'&&<a href="#cash-portfolio">Portfolio lab</a>}
            {tab==='Data and practice'&&<a href="#cash-data">Practice tools</a>}
            {kite&&tab!=='Settings'&&<button className="in-kite" onClick={()=>navigate('Settings')}>Kite · {kite}</button>}
          </div>
        </div>
        {children}
      </div>
    </main>
  </div>;
}

function useSessions({venue,symbol}:Context) {
  const catalog=useData<(CatalogItem & {disputed:number})[]>(root+'/sessions?venue='+venue,0);
  const rows=catalog?.data?.filter(s=>s.symbol===symbol&&!s.disputed&&s.count>0).sort((a,b)=>b.day.localeCompare(a.day));
  return {rows,error:catalog?.error};
}
function useDay(id?:string){return useData<Day>(id?root+'/history/'+encodeURIComponent(id):null,0);}
export function IndiaOverview(props:Context & {symbols:string[];select:(s:string)=>void;recordings?:number}) {
  const {venue,symbol,navigate,symbols,recordings}=props;
  const {rows,error}=useSessions(props);
  const latest=useDay(rows?.[0]?.id);
  const day=latest?.data;
  const query=new URLSearchParams({venue,symbol});
  const saved=useData<{kind:string;id:string}[]>(root+'/daily/catalog?'+query,0);
  const id=saved?.data?.find(r=>r.kind==='HISTORY')?.id;
  const server=useData<{data:{bars:{date:string;close:number}[];provider:string;basis:string}}>(id?root+'/daily/item/'+id+'?kind=HISTORY&'+query:null,0);
  const local=useMemo(()=>loadDaily(yahooTicker(venue,symbol),venue),[venue,symbol]);
  const daily=server?.data?.data.bars??local;
  const useDaily=!!daily.length&&!day;
  const rules=useData<unknown[]>(root+'/cash-rules?venue='+venue,0);
  const metrics=[['Watchlist',symbols.length,'Feed'],[symbol+' sessions',rows?.length,'Replay'],
    ['Recordings',recordings,'Feed'],['Saved strategies',rules?.data?.length,'Strategy Builder']] as const;
  return <>
    <MarketSummary venue={venue} symbol={symbol} symbols={symbols} select={props.select} navigate={navigate}
        stats={metrics} source={useDaily?(server?.data?.data.provider||'Yahoo Finance')+' · 1D':day?day.provider+' · M1':''}/>
    {(error||latest?.error)&&<p role="alert">{error||latest?.error}</p>}
  </>;
}

const emptyPlan={side:'Long',capital:'',risk:'1',entry:'',stop:'',target:'',thesis:''};
type Plan=typeof emptyPlan;
const draftKey=({venue,symbol}:Context)=>'tf.cash.plan.'+venue+'.'+symbol;
function readPlan(props:Context):Plan{
  try{
    const plan=JSON.parse(readDeskSetting(draftKey(props))||'null');
    if(plan&&Object.keys(emptyPlan).every(k=>typeof plan[k]==='string'))return plan;
  }catch{}
  return emptyPlan;
}
function describe(plan:Plan) {
  return plan.thesis||plan.entry?[plan.side+' · entry ₹'+plan.entry+' · stop ₹'+plan.stop+' · target ₹'+plan.target,
    'Capital ₹'+plan.capital+' · risk '+plan.risk+'%',plan.thesis].join('\n'):'';
}
const inr=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'});
// Intraday model v1 in paise, matching markets.portfolio.fees without a custom tariff.
function estimatedFee(venue:Venue,buy:boolean,amount:number){
  const brokerage=Math.min(2000,Math.round(amount*3/10000));
  const exchange=Math.round(amount*(venue==='NSE'?307:375)/10000000);
  const subtotal=brokerage+exchange+Math.round(amount/1000000);
  return subtotal+Math.round(subtotal*18/100)+(buy?Math.round(amount*3/100000):100*Math.round(amount/400000));
}
export function IndiaPlan(props:Context){
  const {symbol,venue,navigate}=props;
  const [picking,pick]=useState<'entry'|'stop'|'target'>('entry');
  const [plan,set]=useState(()=>readPlan(props));
  const [persisted,save]=useState(true);
  const [journal,linked]=useState('');
  const [saved,setSaved]=useState<number>();
  const records=useData<{kind:string;name:string;revision:number}[]>(root+'/daily/catalog?'+new URLSearchParams({venue,symbol}),0);
  const expected=saved??records?.data?.find(r=>r.kind==='PLAN'&&r.name==='Paper plan')?.revision??0;
  const {busy,error,run}=useAction();
  function update(key:keyof Plan,value:string){
    const next={...plan,[key]:value};set(next);linked('');
    save(saveDeskSetting(draftKey(props),JSON.stringify(next)));
  }
  const {side,thesis}=plan;
  const [capital,entry,stop,target]=[plan.capital,plan.entry,plan.stop,plan.target].map(x=>Math.round(Number(x)*100));
  const risk=Number(plan.risk),direction=side==='Long'?1:-1;
  const loss=direction*(entry-stop),gain=direction*(target-entry);
  const valid=[plan.capital,plan.entry,plan.stop,plan.target,plan.risk].every(v=>/^\d+(?:\.\d{1,2})?$/.test(v))&&
    [capital,entry,stop,target].every(x=>Number.isSafeInteger(x)&&x>0)&&risk>0&&risk<=100&&loss>0&&gain>0;
  const shares=valid?Math.floor(Math.min(capital/entry,capital*(risk/100)/loss)):0;
  const fees=estimatedFee(venue,direction===1,shares*entry)+estimatedFee(venue,direction!==1,shares*stop);
  const ready=shares>0&&thesis.trim().length>=5;
  return <><details className="in-pick"><summary>Pick levels from chart</summary><div className="ic-line">{(["entry","stop","target"] as const).map(k=><button key={k} aria-pressed={picking===k} onClick={()=>pick(k)}>{k} · {plan[k]||"—"}</button>)}<small>Select a price on a time-based chart.</small></div><IndiaCharts symbol={symbol} venue={venue} choose={p=>{update(picking,p.toFixed(2));pick(picking==="entry"?"stop":picking==="stop"?"target":"entry")}}/></details><div className="in-columns"><section>
    <h3>{venue} · {symbol} · paper plan</h3>
    <p>Whole shares, cash limited. Short scenarios are intraday only. Sizing excludes charges, gaps and slippage.</p>
    <fieldset disabled={busy}><div className="md-grid cash-fields">
      <label>Direction<select value={side} onChange={e=>update('side',e.target.value)}><option>Long</option><option>Short</option></select></label>
      {([['capital','Capital (INR)'],['risk','Risk (%)'],['entry','Entry (INR)'],['stop','Stop (INR)'],['target','Target (INR)']] as const).map(([key,label])=>
        <label key={key}>{label}<input type="number" step=".01" min=".01" value={plan[key]} onChange={e=>update(key,e.target.value)}/></label>)}
    </div>
    <label>Setup and invalidation<textarea rows={4} maxLength={3000} value={thesis} onChange={e=>update('thesis',e.target.value)}/></label>
    </fieldset>
    {persisted?<p>Drafts stay in this browser for each stock and exchange.</p>:<p role="alert">Browser storage unavailable. Copy your plan before leaving.</p>}
  </section><section>
    <h3>Position size</h3>
    {valid?<><h4>{shares} shares</h4><p>Capital used {inr.format(shares*entry/100)}</p>
      <p>Planned loss {inr.format(shares*loss/100)} · reward {(gain/loss).toFixed(2)}R</p>
      {shares>0&&<p>Estimated intraday fees at stop {inr.format(fees/100)} · loss including fees {inr.format((shares*loss+fees)/100)} · default paper tariff</p>}
      {!shares&&<p>Budget is below one share.</p>}</>:<p>Enter positive prices with {direction===1?'stop below entry and target above':'stop above entry and target below'}. Use up to two decimal places. Risk must be above 0 and at most 100%.</p>}
    {thesis.trim().length<5&&<p>Add at least five characters of reasoning to save a plan.</p>}
    <div className="md-inline">
      <button className="md-primary" disabled={!ready||busy||!!journal||!records?.data} onClick={()=>run(async()=>{
        const record=await api.post<{journal:string;revision:number}>(root+'/daily/plans',{
          venue,symbol,expected,action:side==='Long'?'LONG':'SHORT',thesis,capital:capital/100,risk,
          entry:entry/100,stop:stop/100,target:target/100
        });
        linked(record.journal);setSaved(record.revision);
      })}>Save plan to journal</button>
      <button disabled={!persisted||!ready||busy} onClick={()=>navigate('AI Review Center')}>Review plan</button>
      {journal&&<JournalLink id={journal}/>}
    </div>
    {!!expected&&<p>Saved plan v{expected} · open the decision archive for earlier revisions.</p>}
    {(error||records?.error)&&<p role="alert">{error||records?.error}</p>}
  </section></div></>;
}

function Cutoff({day,draft}:{day:Day;draft:string}){
  const [index,seek]=useState(0);
  if(!day.bars.length||day.quarantined)return <p>No eligible candles in this session.</p>;
  return <>
    <label>Decision cutoff · {stamp(day.venue,day.bars[index][0]+60000)} IST · candle {index+1}
      <input type="range" className="md-seek" min={0} max={day.bars.length-1} value={index} onChange={e=>seek(+e.target.value)}/>
    </label>
    <PriceView scope={day.venue+day.symbol+".review"} label="Through cutoff · INR" format={t=>stamp(day.venue,t,true)} bars={day.bars.slice(0,index+1).map(([time,o,h,l,c])=>({time,open:o/day.scale,high:h/day.scale,low:l/day.scale,close:c/day.scale,partial:day.incomplete?.includes(time)}))}/>
    <Assistant expanded initialPlan={draft} day={day} index={index} pause={()=>{}}/>
  </>;
}
export function IndiaReview(props:Context) {
  const {venue,symbol,navigate}=props;
  const {rows,error}=useSessions(props);
  const [id,select]=useState('');
  const current=useDay(id||rows?.[0]?.id);
  const draft=describe(readPlan(props));
  return <section>
    <div className="md-title"><h3>{symbol} · decision evidence</h3><button onClick={()=>navigate('Trade Planner')}>Edit paper plan</button></div>
    <div className="ic-line"><button onClick={()=>navigate("Fundamentals")}>View financial evidence</button><button onClick={()=>navigate("Research")}>Check disclosures</button></div>
    <p>Choose a saved {venue} minute session and a candle. Check evidence locally, or request a review if a local model is configured. Daily CSVs cannot supply minute evidence.</p>
    {(error||current?.error)&&<p role="alert">{error||current?.error}</p>}
    {rows?.length?<label>Review session<select value={id||rows[0].id} onChange={e=>select(e.target.value)}>
      {rows.map(row=><option key={row.id} value={row.id}>{row.day} · {row.provider} · {row.count} bars · {row.id.slice(0,8)}</option>)}
    </select></label>:rows&&<><p>No eligible session for {symbol}.</p><button onClick={()=>navigate('Replay')}>Import minute history</button></>}
    {current?.data?<Cutoff key={current.data.id} day={current.data} draft={draft}/>:
      draft&&<article><h3>Planner draft</h3><p className="in-note">{draft}</p></article>}
  </section>;
}

export function IndiaJournal({venue,symbol}:Context){
  const [stack,turn]=useState<string[]>([]);
  const [revision,bump]=useState(0);
  const [note,write]=useState('');
  const {busy,error,run}=useAction();
  const [only,filter]=useState(false);
  const qs=new URLSearchParams({venue,...(only?{symbol}:{})});
  if(stack.length)qs.set('before',stack.at(-1)!);
  const data=useData<{items:(JournalEntry & {reference?:string;record_kind?:string;symbol?:string})[];next_cursor:string|null}>(root+'/daily/journal?'+qs,revision);
  const entries=data?.data?.items;
  const next=data?.data?.next_cursor;
  return <section>
      <MethodLibrary/>
      <h3>{venue} · lessons and paper trades</h3>
    <p>Notes, plans and paper records across {venue} stocks. Each new note uses the selected symbol.</p>
    <label className="mx-check"><input type="checkbox" checked={only} onChange={e=>{filter(e.target.checked);turn([]);}}/>Only {symbol}</label>
    <label>Lesson for {symbol}<textarea rows={3} maxLength={5000} disabled={busy} value={note} onChange={e=>write(e.target.value)}/></label>
    <button className="md-primary" disabled={busy||note.trim().length<5} onClick={()=>run(async()=>{
      await api.post(root+'/daily/notes',{venue,symbol,text:note.trim()});write('');turn([]);bump(n=>n+1);
    })}>Save lesson</button>
    {(error||data?.error)&&<p role="alert">{error||data?.error}</p>}
    {entries?.map(item=><article key={item.id}><div className="md-title"><strong>{item.title}</strong><span>{new Date(item.created_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})} IST</span></div>
      <p className="in-note">{item.content}</p><JournalLink id={item.id}/>
      {item.record_kind==='PLAN'&&item.reference&&item.symbol&&<a href={decisionLink({venue,symbol:item.symbol},item.reference)}
        target="_blank" rel="noreferrer"> Open exact revision</a>}</article>)}
    {entries?.length===0&&<p>No {venue} entries on this page.</p>}
    <div className="md-inline">
      {!!stack.length&&<button onClick={()=>turn(stack.slice(0,-1))}>Newer entries</button>}
      {next&&<button onClick={()=>turn([...stack,next])}>Older entries</button>}
    </div>
  </section>;
}
