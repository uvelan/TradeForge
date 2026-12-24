import {DataCenter} from '../DataCenter';
import {Agents} from '../Agents';
import {indiaAgentExchange,leaveAgentTab,rememberWorkspace,workspaceEntry} from '../agentNavigation';
import {EquityResearch,FilingImport} from './EquityResearch';
import {IndiaCharts} from './IndiaCharts';
import {OverviewRisk,IndiaPreferences} from './MarketSummary';
import './researchWorkspace.css';
import {StripNavigation} from '../StripNavigation';
import {useActiveStrip} from '../useActiveStrip';
import {ProviderSettings,QuoteMonitor} from './ProviderPanel';
import {DailyRecords,DailyOverview,ResearchStatus} from './DailyEvidence';
import {IndiaShell, IndiaOverview, IndiaPlan, IndiaReview, IndiaJournal, views, type IndiaNavigation} from './IndiaPages';
import {YahooDaily} from './YahooDaily';
import {KiteSettings, kiteLabel, type KiteStatus} from './KiteSettings';
import {UpstoxSettings} from './UpstoxSettings';
import {kiteReturn, watchKiteChanges} from './kiteCallback';
import { DataDesk } from './DataDesk';
import { InstrumentCheck } from './InstrumentCheck';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { readDeskSetting, root, price, saveDeskSetting, scale, stamp, useAction } from './model';
import type { Venue, Quote, Capture, Provider, Scope } from './model';
import { MarketHistory } from './MarketHistory';
import { PublicArchives } from './PublicArchives';
import { History } from './History';
import { Tickets } from './Tickets';
import { LiveChart } from './Chart';
import { Portfolio } from './Portfolio';
import {HoldingsButton} from './PaperHoldings';
import { Screener, Research } from './Intelligence';
import { RiskDesk, Settings } from './RiskDesk';
import { Alerts } from './Alerts';
import {useWorkspacePreference} from '../useWorkspacePreference';
import {MarketSwitch,type Market} from './MarketWorkspace';
import './markets.css';

const offlinePreview = typeof document !== 'undefined' &&
  document.querySelector('meta[name="tradeforge-preview"]')?.getAttribute('content') === 'isolated';
const mode = offlinePreview ? document.querySelector('meta[name="tradeforge-data"]')?.getAttribute('content') : null;
const watchKey = (venue: Venue) => mode ? 'markets.preview.' + mode + '.' + venue : 'markets.' + venue;
const lists = {
  BSE: mode === 'synthetic' ? ['SIM-DELTA','SIM-ECHO','SIM-FOXTROT'] : ['RELIANCE','TCS','INFY'],
  NSE: mode === 'synthetic' ? ['SIM-ALPHA','SIM-BETA','SIM-GAMMA'] :
    mode === 'public' ? ['RELIANCE','HDFCBANK','INFY','AXISBANK','HINDUNILVR','ICICIBANK','ITC','LT','SBIN','TCS'] : ['RELIANCE','HDFCBANK','INFY'],
  FX: mode === 'public' ? ['EURUSD', 'GBPUSD', 'USDJPY'] : ['EURUSD', 'GBPUSD'],
};
function watch(venue: Venue): string[] {
  try {
    const saved = JSON.parse(readDeskSetting(watchKey(venue)) ?? 'null');
    if (Array.isArray(saved) && saved.length && saved.length <= 12 &&
        saved.every((s) => typeof s === 'string' && /^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(s))) return saved;
  } catch { /* Use defaults when local storage is disabled. */ }
  return lists[venue];
}

function Quotes({ venue, symbols, quotes, current, select, clock }: {
  venue: Venue; symbols: string[]; quotes: Quote[]; current?: string; select?: (symbol: string) => void; clock: number;
}) {
  return <div className="md-table">
    <table><thead><tr>{['Instrument', 'Bid', 'Ask', 'Last', 'Volume', 'Quote time', 'Receipt lag', 'Quality']
      .map((t) => <th key={t}>{t}</th>)}</tr></thead>
      <tbody>{symbols.map((s) => {
        const q = quotes.find((item) => item.symbol === s);
        const factor = scale(venue, s);
        const observed = q !== undefined && !['UNAVAILABLE', 'INTERRUPTED'].includes(q.quality);
        const stale = q?.quality === 'OBSERVED' && (clock - q.observed > 10000||q.fresh===false);
        return <tr key={s} data-selected={s === current}>
          <td>{select ? <button type="button" onClick={() => select(s)}>{s}</button> : s}</td>
          <td>{price(q?.bid ?? null, factor)} × {q?.buy_qty??"—"}</td><td>{price(q?.ask ?? null, factor)} × {q?.sell_qty??"—"}</td>
          <td>{price(q?.last ?? null, factor)}</td><td>{q?.volume?.toLocaleString('en-IN') ?? '—'}</td>
          <td>{observed ? stamp(venue, q.observed, true) : '—'}</td>
          <td>{observed ? q.received - q.observed + ' ms' : '—'}</td>
          <td>{stale ? 'STALE' : q?.quality ?? '—'}</td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

function Recording({ id, refresh, scope }: { id: string; refresh: () => void; scope:Scope }) {
  const [poll, setPoll] = useState(true);
  const session = useData<Capture>(root + '/captures/' + id, 0, poll);
  const { busy, error, run } = useAction();
  const data = session?.data;
  useEffect(() => {
    if (data && data.state !== 'RUNNING') setPoll(false);
  }, [data]);
  if (data && data.venue!==scope.venue) return <p role="alert">Recording belongs to another venue.</p>;
  if (!data) return <p>{session?.error || 'Loading recording…'}</p>;
  return <div>
    <p>{data.mode} · {data.state} · {data.observations.toLocaleString()} observations · {data.gaps} flagged · {data.reason}</p>
    <Quotes venue={data.venue} symbols={data.symbols} quotes={data.quotes} clock={data.server_ms} />
    {data.venue===scope.venue&&data.symbols.includes(scope.symbol)&&<>
      <LiveChart scope={scope} id={id}/>
      <Alerts scope={scope} capture={data}/>
    </>}
    {data.state === 'RUNNING'
      ? <button disabled={busy} onClick={() => run(async () => {
          await api.post(root + '/captures/' + id + '/stop', {}); refresh();
        })}>Stop this recording</button>
      : <a download href={'/research/api/markets/captures/' + id + '/quotes.jsonl'}>Export observations · JSONL</a>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

function Desk({venue, provider, refreshProviders, india}: {india?:IndiaNavigation;venue:Venue; provider:Provider; refreshProviders:()=>void}) {
  const pages=mode==='public'
    ? venue==='FX' ? ['Public archives','Replay','Research','Feed']
      : ['Public archives','Market history','Calendar','Replay','Screener','Portfolio','Research','Feed']
    : offlinePreview
    ? (venue==='FX'?['Replay','Research','Feed']:['Replay','Screener','Portfolio','Research','Feed'])
    : venue==='FX'?['Feed','Replay','Research','Broker']:['Feed','Replay','Screener','Portfolio','Research','Broker','Settings'];
  pages.push('Data and practice');
  const tabKey=mode?'tf.preview.'+mode+'.desk.'+venue:'tf.desk.'+venue;
  const [tab,switchTab]=useState(()=>{
    if(kiteReturn&&pages.includes('Settings'))return 'Settings';
    if(india&&indiaAgentExchange()===venue)return 'Agents';
    const entry=india&&workspaceEntry();
    const last=entry?.venue===venue?entry.section:readDeskSetting(tabKey);
    return last&&(pages.includes(last)||(india&&Object.values(views).includes(last)))?last:india?'Overview':pages[0];
  });
  useEffect(()=>{if(india)rememberWorkspace(venue,tab)},[!!india,venue,tab]);
  const deskNav = useActiveStrip<HTMLElement>(tab, 'button[aria-pressed="true"]:not(:last-child)');
  const compactKey=tabKey+'.compact';
  const [compact,toggle]=useState(()=>(readDeskSetting(compactKey)??readDeskSetting('tf.desk.compact'))==='1');
  const [kiteRevision,updateKite]=useState(0);
  const refreshKite=useCallback(()=>{updateKite(n=>n+1);refreshProviders();},[refreshProviders]);
  const kite=useData<KiteStatus>(venue!=='FX'&&!offlinePreview?root+'/kite/status':null,kiteRevision);
  useEffect(()=>{
    if(venue==='FX'||offlinePreview)return;
    const timer=window.setInterval(()=>{if(!document.hidden)refreshKite();},30000);
    const stop=watchKiteChanges(refreshKite);
    window.addEventListener('focus',refreshKite);
    return ()=>{stop();window.clearInterval(timer);window.removeEventListener('focus',refreshKite);};
  },[venue,refreshKite]);
  const prefs=useData<{direct:boolean;locked:boolean;calendar:Record<string,string>[]}>
    (root+'/preferences',0);
  const [unsaved,setUnsaved]=useState(false);
  function remember(key:string,value:string) {
    if(!saveDeskSetting(key,value))setUnsaved(true);
  }
  function navigate(name:string) {
    if(india&&tab==='Agents'&&name!=='Agents')leaveAgentTab();
    remember(tabKey,name);switchTab(name);
  }
  const [symbols, setSymbols] = useState(() => watch(venue));
  const [symbol, select] = useState(()=>symbols.find(s=>s===readDeskSetting('tf.selection.'+venue))??symbols[0]);
  useEffect(()=>{remember('tf.selection.'+venue,symbol);},[venue,symbol]);
  const instruments = useActiveStrip<HTMLDivElement>(symbol + ':' + tab, 'button[aria-pressed="true"]');
  const [draft, setDraft] = useState(symbols.join(', '));
  const connection=venue==='FX'?'FX':kite?.data?.connection;
  const [snapshot,setSnapshot]=useState<{connection:string;quotes:Quote[];server_ms:number}>();
  const current=connection&&snapshot?.connection===connection?snapshot:undefined;
  const quotes=current?.quotes??[];
  const readTime=current?.server_ms??0;
  const brokerReady=provider.configured && !!connection;
  const access=venue==='FX'?undefined:kite?.data?.venues[venue];
  const feedReady=brokerReady && access!=='denied' && access!=='disabled';
  const [revision, bump] = useState(0);
  const [minutes, duration] = useState('60');
  const [session, choose] = useState('');
  const { busy, error, run } = useAction();
  const refresh = () => bump((n) => n + 1);
  const captures = useData<Capture[]>(root + '/captures?venue=' + venue, revision);
  const rows = (captures?.data ?? []).filter(row=>row.venue===venue);
  const selected = rows.find(row=>row.id===session)?.id ?? rows.find(row=>row.state==='RUNNING')?.id ?? rows[0]?.id;
  const scope = { venue, symbol, provider };
  const item=rows.find(r=>r.id===selected);
  const layoutKey=mode?tabKey+'.layout':'tf.desk.layout.'+venue;
  const [layout,reorder]=useState<string[]>(()=>{
    try{
      const order:string[]=JSON.parse(readDeskSetting(layoutKey)??'[]');
      if(order.length===pages.length&&pages.every(p=>order.includes(p)))return order;
    }catch{}
    return pages;
  });
  function open(name:string){
    if(!symbols.includes(name)){
      const next=[name,...symbols].slice(0,12);
      setSymbols(next);setDraft(next.join(', '));setSnapshot(undefined);
      remember(watchKey(venue),JSON.stringify(next));
    }
    select(name);navigate('Replay');
  }
  function replace(next:string[]){
    if(!next.length)return;
    remember(watchKey(venue),JSON.stringify(next));setSymbols(next);setDraft(next.join(', '));select(next[0]);setSnapshot(undefined);
  }
  const context={venue,symbol,navigate};
  const researchDesk={...context,select,symbols,replace};
  const related:Record<string,string[]>={
    Overview:pages,Feed:['Feed','Replay','Broker','Data and practice'],Replay:['Feed','Replay','Data and practice'],
    Broker:['Broker','Feed','Portfolio'],Screener:['Screener','Research'],Research:['Fundamentals','Research'],
    'Data and practice':['Data and practice','Feed','Replay','Research'],Portfolio:['Portfolio','Replay','Data and practice'],
    'Trade Planner':['Feed','Replay'], 'Strategy Builder':['Portfolio','Replay'],
  };
  const links=india?(related[tab]??[]):layout;
  const [lookup,find]=useState('');
  const [lookupError,report]=useState('');
  function chooseStock(){
    const name=lookup.trim().toUpperCase();
    if(!/^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(name)){report('Enter an exchange symbol.');return;}
    if(symbols.includes(name))select(name);else if(symbols.length<12)replace([name,...symbols]);else {report('List is full. Remove a symbol before adding another.');return;}
    report('');find('');
  }
  const kiteState=venue!=='FX'&&kite?.data?kiteLabel(kite.data,venue):'Connection settings';
  const desk=<div className={'mx-work '+(compact?'mx-compact':'')}>
    {lookupError&&<p role="alert">{lookupError}</p>}
    {unsaved&&<p role="status">Browser storage is unavailable. Changes to desk settings may be lost when you leave.</p>}
    {(!india||tab!=="Settings")&&<div className="mx-navigation">
      {india&&<form className="ic-search" onSubmit={e=>{e.preventDefault();chooseStock()}}><input type="search" aria-label="Find stock by symbol" placeholder="Find symbol" value={lookup} maxLength={20} onChange={e=>find(e.target.value)}/></form>}
      {links.length>0&&<StripNavigation strip={deskNav}>
        <nav ref={deskNav} aria-label="Market desk navigation">
          {links.filter(name=>!india||name!=='Settings').map(name=><button key={name} draggable={!india} aria-pressed={tab===name}
            onDragStart={e=>e.dataTransfer.setData('text/plain',name)}
            onDragOver={e=>e.preventDefault()} onDrop={e=>{
              e.preventDefault();const from=e.dataTransfer.getData('text/plain');
              if(!layout.includes(from))return;
              const next=layout.filter(t=>t!==from);next.splice(layout.indexOf(name),0,from);
              reorder(next);remember(layoutKey,JSON.stringify(next));
            }} onClick={()=>navigate(name)}>{name}</button>)}
          <button aria-pressed={compact} onClick={()=>{remember(compactKey,compact?'0':'1');toggle(!compact);}}>Compact</button>
        </nav>
      </StripNavigation>}
      {!['Public archives','Market history','Calendar','Settings'].includes(tab)&&<div ref={instruments} className="mx-strip">{symbols.map(s=><button key={s} aria-pressed={s===symbol} onClick={()=>select(s)}>{s}</button>)}</div>}
    </div>}
    {india&&(tab==='Fundamentals'||tab==='Watchlists'||tab==='Screener')&&<EquityResearch key={tab} view={tab} desk={researchDesk}/>}
    {india&&tab==='Settings'&&<IndiaPreferences venue={venue}/>}
    {india&&tab==='Broker'&&<OverviewRisk venue={venue} symbols={symbols}/>}
    {india&&tab==='Data and practice'&&<FilingImport key={"filing."+symbol} venue={venue} symbol={symbol} after={refresh}/>}
    {(tab==='Market history'||tab==='Calendar')&&<MarketHistory calendar={tab==='Calendar'}/>}
    {tab==='Public archives'&&<PublicArchives venue={venue}/>}
    {prefs?.error&&<p role="alert">{prefs.error}</p>}
    {india&&['Overview','Screener','Trade Planner','AI Review Center','Learning Journal'].includes(tab)&&
      <div className="mx-daily">
        {(tab==='Overview'||tab==='Screener')&&<DailyOverview venue={venue}/>}
        {tab!=='Overview'&&<DailyRecords venue={venue} symbol={symbol}/>}
      </div>}
    {india&&tab==='Overview'&&<IndiaOverview {...context} select={select} symbols={symbols} recordings={captures?.data?.length}/>}
    {india&&tab==='Settings'&&<ResearchStatus venue={venue}/>}
    {!offlinePreview&&venue!=='FX'&&tab==='Settings'&&<ProviderSettings key={venue} venue={venue}/>}
    {!offlinePreview&&venue!=='FX'&&tab==='Feed'&&(kite?
      <QuoteMonitor key={JSON.stringify([venue,symbol,connection,access])} venue={venue} symbol={symbol}/>:
      <p role="status">Checking feeds…</p>)}
    {india&&tab==='Feed'&&<IndiaCharts symbol={symbol} venue={venue} symbols={symbols} selectPrimary={select}
        capture={item?.state==='RUNNING'&&item.symbols.includes(symbol)?item.id:undefined}/>}
    {india&&tab==='Trade Planner'&&<IndiaPlan key={symbol} {...context}/>}
    {india&&tab==='AI Review Center'&&<IndiaReview key={"review."+symbol} {...context}/>}
    {india&&tab==='Learning Journal'&&<IndiaJournal key={symbol} {...context}/>}
    {india&&tab==='Portfolio'&&!offlinePreview&&<HoldingsButton/>}
    {tab==='Data and practice'&&!offlinePreview&&<InstrumentCheck key={venue+':'+symbol} venue={venue} symbol={symbol}/>}
    {india&&(tab==='Data and practice'||tab==='Portfolio')&&<YahooDaily key={'daily:'+symbol} venue={venue} symbol={symbol} lab={tab==='Portfolio'} navigate={navigate}/>}
    {tab==='Data and practice'&&<DataDesk key={symbol} scope={scope} preview={offlinePreview} onCapture={id=>{choose(id);refresh();navigate('Feed');}}/>}
    {(tab==='Feed'||tab==='Overview')&&<section>
      <div className="md-title"><h3>{venue !== 'FX' ? venue+' cash equities · IST' : 'Forex practice · UTC'}</h3>
        {india?<span>Watchlist and recordings</span>:venue!=='FX'&&!offlinePreview?<button onClick={()=>navigate('Settings')}>
          Kite · {kiteState}
        </button>:<span>{provider.provider} · {provider.configured ? 'Credentials configured' : 'Local files only'}</span>}
      </div>
      <p>{offlinePreview ? 'Saved sessions and CSV imports only. Live feeds are disabled.' : venue !== 'FX'
        ? 'Kite full stream · switches to sampled quotes during reconnects. The recording follows the saved watchlist.'
        : 'EURUSD, GBPUSD, USDJPY, AUDUSD, USDCHF, USDCAD and NZDUSD. The practice stream can omit intervening prices.'}</p>
      <fieldset disabled={busy} className="md-inline">
        <label className="md-grow">Watchlist · up to 12
          <input value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={280} />
        </label>
        <button onClick={() => run(async () => {
          const next = Array.from(new Set(draft.toUpperCase().split(/[,\s]+/).filter(Boolean)));
          if (!next.length || next.length > 12 || next.some((s) => !/^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(s)
              || (venue === 'FX' && !['EURUSD','GBPUSD','USDJPY','AUDUSD','USDCHF','USDCAD','NZDUSD'].includes(s))))
            throw Error('Check the symbol list.');
          remember(watchKey(venue), JSON.stringify(next));
          setSymbols(next); setDraft(next.join(', ')); select(next[0]); setSnapshot(undefined);
        })}>Save list</button>
        <button disabled={!feedReady} onClick={() => run(async () => {
          if(!connection)return;
          setSnapshot(undefined);
          const data = await api.post<{ server_ms: number; quotes: Quote[] }>(root + '/quotes', { venue, symbols });
          setSnapshot({...data,connection});
        })}>Get snapshot</button>
      </fieldset>
      {readTime > 0 && <p>Snapshot at {stamp(venue, readTime, true)} · quality at receipt</p>}
      <Quotes venue={venue} symbols={symbols} quotes={quotes} clock={readTime} current={symbol} select={select} />
      <fieldset disabled={busy} className="md-inline">
        <label>Minutes<input type="number" min="1" max="480" value={minutes} onChange={(e) => duration(e.target.value)} /></label>
        <button className="md-primary" disabled={!feedReady} onClick={() => run(async () => {
          const { id } = await api.post<{id:string}>(root + '/captures', { venue, symbols, minutes: Number(minutes) });
          choose(id); refresh();
        })}>Record saved watchlist</button>
        <label className="md-grow">Recordings · {venue}
          <select value={selected ?? ''} onChange={(e) => choose(e.target.value)}>
            {!rows.length && <option value="">No recordings</option>}
            {rows.map((r) => <option key={r.id} value={r.id}>{r.venue} · {stamp(r.venue, r.started, true)} · {r.symbols.join(', ')}</option>)}
          </select>
        </label>
        <button onClick={refresh}>Refresh</button>
      </fieldset>
      {(error || captures?.error) && <p role="alert">{error || captures?.error}</p>}
      {selected && <Recording key={selected + ':' + revision} id={selected} refresh={refresh} scope={scope} />}
    </section>}
    {tab==='Replay'&&<History key={'day:' + symbol} scope={scope} recording={selected} />}
    {tab==='Screener'&&<Screener scope={scope} symbols={symbols} open={open}/>}
    {(tab==='Portfolio'||tab==='Strategy Builder')&&<Portfolio builder={tab==='Strategy Builder'} onTest={()=>navigate('Portfolio')} preview={offlinePreview} scope={scope} symbols={symbols} capture={item}/>}
    {tab==='Research'&&<Research key={symbol} scope={scope}/>}
    {tab==='Broker'&&<>
      {venue!=='FX'&&<RiskDesk key={"risk."+symbol+':'+(connection??'off')}
        scope={{...scope,provider:{...provider,configured:brokerReady}}}/>}
      {venue==='FX'&&<Tickets key={'ticket:' + symbol} scope={scope} />}
    </>}
    {tab==='Settings'&&!offlinePreview&&venue!=='FX'&&<>
      {kite?.error?<p role="alert">{kite.error} <button onClick={refreshKite}>Retry</button></p>
        :<KiteSettings info={kite?.data} refresh={refreshKite}/>}
      <UpstoxSettings/>
      {prefs?.data&&<Settings scope={scope} prefs={prefs.data}/>}
    </>}
  </div>;
  return india?<IndiaShell {...india} venue={venue} kite={kiteState} tab={tab} navigate={navigate}>
    {tab==='AI Data Center'?<DataCenter key={venue} workspace={venue}/>:tab==='Agents'?<Agents venue={venue} exchange={india.exchange}/>:<div className="market-desk">{desk}</div>}
  </IndiaShell>:desk;
}

export default function MarketDesk({market,switchMarket}: {market: Market;switchMarket?:(market:Market)=>void}) {
  const previous=workspaceEntry()?.venue;
  const requested=indiaAgentExchange()??(previous==='FX'?undefined:previous);
  const [exchange,select]=useWorkspacePreference<'NSE'|'BSE'>(offlinePreview?'preview-exchange':'india-exchange','NSE',['NSE','BSE'],
    switchMarket&&!kiteReturn?requested:undefined);
  const venue:Venue=market==='forex'?'FX':exchange;
  const [revision,bump]=useState(0);
  const refreshProviders=useCallback(()=>bump(n=>n+1),[]);
  const capabilities = useData<Record<Venue, Provider>>(root + '/capabilities', revision);
  if(switchMarket) {
    const india={switchMarket,exchange:(next:'NSE'|'BSE')=>{
      if(next===exchange)return;
      leaveAgentTab(next);
      select(next);
    }};
    if(!capabilities?.data)return <div className="india-loading">
      <MarketSwitch market={market} select={switchMarket}/>
      <p role="status">{capabilities?.error||'Reading local configuration…'}</p>
      {capabilities?.error&&<button onClick={refreshProviders}>Retry connection</button>}
    </div>;
    return <Desk key={venue} india={india} venue={venue} provider={capabilities.data[venue]} refreshProviders={refreshProviders}/>;
  }
  return <div className="market-desk">
    <div className="md-title">
      <h2>{market==='india'?'Indian equities':offlinePreview?'Forex archives':'Forex practice'}</h2>
      {market==='india'&&<div className="exchange-choice" role="group" aria-label="Indian exchange">
        {(['NSE','BSE'] as const).map(code=>
          <button key={code} aria-pressed={venue===code} onClick={()=>select(code)}>{code}</button>)}
      </div>}
    </div>
    {offlinePreview&&<p>{mode==='synthetic' ? 'Synthetic data · 10–14 November 2025. Choose 13 November for a holdout.'
      : mode==='csv' ? 'Import a local M1 CSV for the selected venue, stock or currency pair and date.'
      : venue==='BSE' ? 'SENSEX is available for index replay. Import a separate BSE cash stock CSV in Replay.'
      : venue==='FX' ? 'HistData bid candles and archived bid/ask quotes · 14–16 November 2017 UTC. Additional Dukascopy hours appear when available.'
      : 'NIFTY 50, Bank Nifty and community NSE stock history. 10 stocks · 1–5 February 2021 · IST. Minute labels assumed to mark the end of each bar. Select a saved session or choose 4 February for a portfolio holdout.'}</p>}
    {capabilities?.data ? <Desk key={venue} venue={venue} provider={capabilities.data[venue]} refreshProviders={refreshProviders} /> :
      <p>{capabilities?.error || 'Reading local configuration…'}</p>}
  </div>;
}
