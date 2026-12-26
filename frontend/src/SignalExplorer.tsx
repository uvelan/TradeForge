import './signalExplorer.css';
import {DailyOverview,DailyRecords} from './markets/DailyEvidence';
import {replayTime} from './replayClock';
import {smtTime} from './smtClock';
import {Input, SelectControl} from './FormControls';
import type {DecisionLocation} from './SnapshotDetails';
import {downloadSignalPage} from './smtScanExport';
import {emptyFilters, columnViews, readScan, scanParams, savedScans, saveScan, type Scan, type ColumnView} from './smtScans';
import {SnapshotDetails} from './SnapshotDetails';
import {snapshotLane} from './snapshotLanes';
import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {Download, ListFilter, X} from 'lucide-react';
import {WorkspacePanels} from './WorkspacePanels';
import {api} from './api';
import {Badge, CandleChart, Empty, Notice, SectionTitle, Spinner} from './components';
import {frameMinutes} from './chartViews';
import {ReplayControls,visibleAt} from './ReplayControls';
import {type SmtEvent,type SmtRules,useSmt} from './smt';
import {useTimestampFormat,useTimezone} from './timezone';
import type {Candle,ReplaySession,Timeframe} from './types';

export type SignalStatus = SmtEvent['status'] | 'SMT_SOURCE_CORRECTED';
type SignalFeed = {symbol:string; source:string; feed_id:string; price_basis:string;
  dataset_id?:string; sha256?:string; partitions?:{id:string;sha256:string}[]};
export type SignalRecord = Omit<SmtEvent,'status'|'transitions'> & {
  source_correction?:{observed_at:number;changes:unknown[]}; watch_published_at?:number; chart_cutoff?:number; event_key:string; status:SignalStatus; version:number; rules:SmtRules;
  strategy_revision?:{id:string;available_at:number};
  transitions:{status:SignalStatus;time:number}[];
  provenance:{authority:string; timeframe:Timeframe; primary:SignalFeed; comparison:SignalFeed};
};
type Page = {total:number;items:SignalRecord[];next_cursor:string|null};
type Capture = {primary:Candle[]; comparison:Candle[]};
const labels:Record<SignalStatus,string> = {
  SMT_CANDIDATE:'Candidate', SMT_CONFIRMED:'Confirmed', SMT_INVALIDATED:'Invalidated',
  SMT_SOURCE_CORRECTED:'Source corrected',
};
export function readSignalLink(params:URLSearchParams) {
  const key=params.get('scan.event'), status=params.get('scan.revision');
  if(key && /^[0-9a-f]{64}$/.test(key) && status && Object.hasOwn(labels,status))return {key,status};
}

const statusTone:Record<SignalStatus,'amber'|'green'|'red'|'blue'> = {
  SMT_CANDIDATE:'amber', SMT_CONFIRMED:'green', SMT_INVALIDATED:'red',
  SMT_SOURCE_CORRECTED:'blue',
};
export function signalSummary(signal:SignalRecord) {
  const {primary,comparison,timeframe}=signal.provenance;
  return `SMT ${signal.direction} | ${primary.symbol} / ${comparison.symbol} ${timeframe} | ${labels[signal.status]} | ${signal.event_key}`;
}
const datetime = (value:string)=>{
  if(!value)return '';
  const ms=Date.parse(value+'Z');
  return Number.isFinite(ms)?String(ms/1000):'';
};
function apiQuery(scan:Scan){
  const params=new URLSearchParams({sort:scan.sort});
  for(const [key,value] of Object.entries(scan.filters)){
    const trimmed=value.trim();
    if(!trimmed)continue;
    const formatted=key==='start'||key==='end'?datetime(trimmed):trimmed;
    if(formatted)params.set(key,formatted);
  }
  return params.toString();
}

export function SignalExplorer({selected,onSelect,onPlan,onJournal,onOpenPlan,onTerminal}: {
  onTerminal?:(location:DecisionLocation)=>void;
  selected?:SignalRecord; onSelect:(record:SignalRecord|undefined)=>void; onPlan:(record:SignalRecord,snapshot?:string)=>void; onJournal:(record:SignalRecord,snapshot?:string)=>void; onOpenPlan:(id:string,version:number)=>void;
}) {
  const selectionRequest=useRef(0);
  useEffect(()=>()=>{selectionRequest.current++;},[]);
  const [scan,setScan]=useState(()=>readScan(new URLSearchParams(location.search)));
  const [draft,setDraft]=useState(scan.filters);
  const [expanded,setExpanded]=useState(false);
  const [showDaily,setShowDaily]=useState(false);
  const [name,setName]=useState('');
  const [saved,setSaved]=useState(savedScans);
  const [saveMessage,setSaveMessage]=useState('');
  const query=apiQuery(scan);
  const opener=useRef<HTMLElement|null>(null);
  function choose(record:SignalRecord){
    opener.current=document.activeElement instanceof HTMLElement?document.activeElement:null;
    const url=new URL(location.href);
    url.searchParams.set('scan.event',record.event_key);url.searchParams.set('scan.revision',record.status);
    history.replaceState(null,'',url);onSelect(record);
  }
  function dismiss(){
    const url=new URL(location.href);url.searchParams.delete('scan.event');url.searchParams.delete('scan.revision');
    history.replaceState(null,'',url);selectionRequest.current++;dialog.current?.close();onSelect(undefined);opener.current?.focus({preventScroll:true});
  }
  function restore(next:Scan){
    selectionRequest.current++;onSelect(undefined);setScan(next);setDraft(next.filters);
    setCursor('');setPrevious([]);setSaveMessage('');
  }
  function apply(next:Scan){
    const url=new URL(location.href);
    for(const key of [...url.searchParams.keys()])if(key.startsWith('scan.'))url.searchParams.delete(key);
    scanParams(next).forEach((v,k)=>url.searchParams.set(k,v));
    if(url.href!==location.href)history.pushState(null,'',url);
    restore(next);setReload(n=>n+1);
  }
  useEffect(()=>{
    let controller:AbortController|undefined;
    function reopen(){
      const link=readSignalLink(new URLSearchParams(location.search));
      if(!link)return;
      const {key,status}=link;
      controller?.abort();
      const current=new AbortController();
      controller=current;
      const token=++selectionRequest.current;
      api.get<SignalRecord>('/indicators/signals/'+encodeURIComponent(key)+'?status='+encodeURIComponent(status),{signal:current.signal}).then(record=>{if(!current.signal.aborted&&selectionRequest.current===token)onSelect(record);})
        .catch(e=>{if(!current.signal.aborted&&selectionRequest.current===token)setError(e.message);});
    }
    reopen();
    const back=()=>{restore(readScan(new URLSearchParams(location.search)));reopen();};
    window.addEventListener('popstate',back);return()=>{controller?.abort();window.removeEventListener('popstate',back);};
  },[onSelect]);
  const [compact,setCompact]=useState(()=>matchMedia('(max-width: 960px)').matches);
  useEffect(()=>{
    const m=matchMedia('(max-width: 960px)'),change=()=>setCompact(m.matches);
    m.addEventListener('change',change);return()=>m.removeEventListener('change',change);
  },[]);
  const dialog=useRef<HTMLDialogElement>(null);
  useEffect(()=>{if(compact&&selected){dialog.current?.showModal();return()=>dialog.current?.close();}},[compact,selected]);
  // Opening the inspector turns table rows into compact records. Re-align the
  // originating row after both layout changes so selection stays in view.
  useLayoutEffect(()=>{
    const row=opener.current?.closest('.scan-table tbody tr');
    if(row?.isConnected&&!compact)row.scrollIntoView({block:'nearest'});
    if(!selected)opener.current=null;
  },[compact,selected]);

  const [cursor,setCursor]=useState('');
  const [previous,setPrevious]=useState<string[]>([]);
  const [result,setResult]=useState<Page>();
  const [error,setError]=useState('');
  const [reload,setReload]=useState(0);
  const format=useTimestampFormat();
  useEffect(()=>{
    const controller=new AbortController();
    setResult(undefined);setError('');
    const params=new URLSearchParams(query);
    if(cursor)params.set('cursor',cursor);
    api.get<Page>('/indicators/signals?'+params,{signal:controller.signal}).then(page=>{if(!controller.signal.aborted)setResult(page);})
      .catch(reason=>{if(!controller.signal.aborted)setError(reason.message);});
    return()=>{controller.abort();};
  },[query,cursor,reload]);
  function selectFilter(key:keyof typeof emptyFilters,label:string,options:[string,string][]) {
    return <label>{label}<SelectControl value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}>
      <option value="">All</option>{options.map(([value,text])=><option key={value} value={value}>{text}</option>)}
    </SelectControl></label>;
  }
  return <section className="signal-page" onKeyDown={event=>{
    if(event.key==='Escape'&&!event.defaultPrevented&&!compact&&selected){
      event.preventDefault();dismiss();
    }
  }}>
    <header className="signal-heading">
      <h1>Signal Explorer</h1>
      <button type="button" className="small-tool scan-daily-toggle" aria-expanded={showDaily}
        onClick={()=>setShowDaily(!showDaily)}>Daily FX</button>
      <DailyOverview venue="FX"/>
      <DailyRecords venue="FX"/>
    </header>
    <section className="card scan-toolbar" aria-label="Saved SMT scans">
      <div className="scan-presets">
        {['Confirmed','Bullish','Bearish'].map(label=><button key={label} className="small-tool" onClick={()=>{
          setName('');apply({...scan,filters:{...emptyFilters,...(label==='Confirmed'?{status:'SMT_CONFIRMED'}:{direction:label.toLowerCase()})}});
        }}>{label} SMT</button>)}
        <SelectControl aria-label="Saved scans" value="" onChange={e=>{
          const item=saved.find(x=>x.name===e.target.value);
          if(item){apply(item.scan);setName(item.name);}
        }}>
          <option value="">Open saved scan</option>{saved.map(s=><option key={s.name}>{s.name}</option>)}
        </SelectControl>
        <Input aria-label="Scan name" placeholder="Scan name" maxLength={80} value={name} onChange={e=>{setName(e.target.value);setSaveMessage('');}}/>
        <button className="small-tool" disabled={!name.trim()||!result||!!error||JSON.stringify(draft)!==JSON.stringify(scan.filters)} onClick={()=>{
          try{setSaved(saveScan(name.trim(),scan));setSaveMessage('Saved '+name.trim());}catch{setSaveMessage('Unable to store the scan on this profile.');}
        }}>Save scan</button>
      </div>
      <span role="status">{saveMessage}</span>
      <form className="scan-search" onSubmit={event=>{event.preventDefault();apply({...scan,filters:draft});}}>
        <Input aria-label="Signal, dataset or trade ID" value={draft.q} maxLength={128} placeholder="Signal, dataset or trade ID" onChange={e=>setDraft({...draft,q:e.target.value})}/>
        <Input aria-label="Instrument" value={draft.instrument} maxLength={64} placeholder="Instrument" onChange={e=>setDraft({...draft,instrument:e.target.value})}/>
        <button type="button" className="small-tool" aria-expanded={expanded} aria-controls="signal-filters" onClick={()=>setExpanded(!expanded)}>
          <ListFilter size={15} aria-hidden/> More filters
        </button>
        <button className="small-tool" type="button" onClick={()=>apply({...scan,filters:{...emptyFilters}})}>Reset filters</button>
        <button className="btn btn-primary" type="submit">Search signals</button>
        <div className="signal-filter-grid" id="signal-filters" hidden={!expanded}>
          {selectFilter('direction','Direction',[['bullish','Bullish'],['bearish','Bearish']])}
          {selectFilter('status','Current state',Object.entries(labels))}
          {selectFilter('timeframe','Timeframe',Object.keys(frameMinutes).map(value=>[value,value]))}
          {selectFilter('source','Source',[['MT5','MT5'],['MT5_SAVED','MT5 archive'],['DUKASCOPY_SAVED','Dukascopy archive']])}
          <label>From UTC<Input type="datetime-local" value={draft.start} onChange={e=>setDraft({...draft,start:e.target.value})}/></label>
          <label>Until UTC<Input type="datetime-local" value={draft.end} onChange={e=>setDraft({...draft,end:e.target.value})}/></label>
        </div>
      </form>
      <div className="scan-chips">{Object.entries(scan.filters).filter(([,v])=>v).map(([key,value])=><button className="small-tool" key={key}
        aria-label={'Remove '+key+' '+value} onClick={()=>apply({...scan,filters:{...scan.filters,[key]:''}})}>{key} · {value} ×</button>)}</div>
    </section>
    <WorkspacePanels inspectorOnly>
    <div className="scan-view">
      <h2>Recorded signals</h2>
      {result&&<Badge tone="neutral">{result.total??result.items.length} matching</Badge>}
      <SelectControl aria-label="Transition order" value={scan.sort} onChange={e=>apply({...scan,filters:draft,sort:e.target.value as Scan['sort']})}>
        <option value="newest">Newest first</option><option value="oldest">Oldest first</option>
      </SelectControl>
      <SelectControl aria-label="Columns" value={scan.view} onChange={e=>apply({...scan,filters:draft,view:e.target.value as ColumnView})}>
        {Object.keys(columnViews).map(v=><option key={v}>{v}</option>)}
      </SelectControl>
      {result&&!error&&(['csv','json'] as const).map(format=>
        <button key={format} aria-label={'Export page as '+format.toUpperCase()} title={'Export page as '+format.toUpperCase()} className="small-tool"
          onClick={()=>downloadSignalPage(format,scan,result.items,previous.length+1,result.total)}>
          <Download size={14} aria-hidden/>{format.toUpperCase()}
        </button>)}
    </div>
    <div className="signal-layout">
      <div className="card signal-results">
        {error?<Notice tone="red">{error}</Notice>:!result?<div className="loading-zone" role="status"><Spinner/><span>Loading signals…</span></div>:
          result.items.length===0?<Empty icon={<ListFilter size={20}/>} title={result.total>0?"No more signals on this page":"No recorded signals match these filters"} body="Adjust timeframe, source, or UTC window filters to inspect historical SMT events."/>:
          <div className="scan-table-wrap"><table className="scan-table"><thead><tr>{columnViews[scan.view].map(c=><th key={c} scope="col"
            aria-sort={c==='Latest transition'?(scan.sort==='newest'?'descending':'ascending'):undefined}>
            {c==='Latest transition'?<button onClick={()=>apply({...scan,filters:draft,sort:scan.sort==='newest'?'oldest':'newest'})}>{c} {scan.sort==='newest'?'↓':'↑'}</button>:c}</th>)}</tr></thead>
          <tbody>{result.items.map(record=>{
            const p=record.provenance, fields:Record<string,string>={Pair:p.primary.symbol+' / '+p.comparison.symbol,Direction:record.direction,
              Timeframe:p.timeframe,Source:p.primary.source,State:labels[record.status],'Confirmed at':record.confirmed_at==null?'—':smtTime(record,record.confirmed_at,format),
              'Latest transition':smtTime(record,record.transitions.at(-1)!.time,format,record.status)};
            return <tr key={record.event_key} data-direction={record.direction}>{columnViews[scan.view].map(c=><td key={c} data-label={c}>
              {c==='Pair'?<><button className="signal-row" aria-pressed={selected?.event_key===record.event_key}
                onKeyDown={e=>{if(e.key!=='ArrowDown'&&e.key!=='ArrowUp')return;e.preventDefault();
                  const row=e.currentTarget.closest('tr');const next=e.key==='ArrowDown'?row?.nextElementSibling:row?.previousElementSibling;
                  next?.querySelector<HTMLButtonElement>('.signal-row')?.focus();}}
                onClick={()=>{selectionRequest.current++;choose(record);}}>{fields.Pair}</button>
            {record.watch_published_at!=null&&<div className="signal-transitions">{record.transitions.map(t=><button className="text-button" key={t.status}
              onClick={()=>{const token=++selectionRequest.current;
                api.get<SignalRecord>('/indicators/signals/'+encodeURIComponent(record.event_key)+'?status='+encodeURIComponent(t.status))
                  .then(item=>{if(selectionRequest.current===token)choose(item);})
                  .catch(e=>{if(selectionRequest.current===token)setError(e.message);});}}>
              {labels[t.status]} · {smtTime(record,t.time,format,t.status)}</button>)}</div>}</>:fields[c]}</td>)}</tr>;
          })}</tbody></table></div>}
        <div className="research-controls">
          <button className="small-tool" disabled={!previous.length} onClick={()=>{setCursor(previous.at(-1)??'');setPrevious(previous.slice(0,-1));}}>Previous page</button>
          <button className="small-tool" disabled={!result?.next_cursor} onClick={()=>{if(result?.next_cursor){setPrevious([...previous,cursor]);setCursor(result.next_cursor);}}}>Next page</button>
        </div>
      </div>
      {selected?compact?<dialog ref={dialog} className="signal-drawer" aria-label="Signal match evidence" onCancel={dismiss}>
        <button className="small-tool" autoFocus onClick={dismiss}>Close evidence</button>
        <EvidenceInspector key={selected.event_key+selected.status} signal={selected} onTerminal={onTerminal} onPlan={onPlan} onJournal={onJournal} onOpenPlan={onOpenPlan}/></dialog>:
        <EvidenceInspector key={selected.event_key+selected.status} signal={selected} onTerminal={onTerminal} onPlan={onPlan} onJournal={onJournal} onOpenPlan={onOpenPlan} onClose={dismiss}/>:null}
    </div></WorkspacePanels>
  </section>;
}

function LondonWorkspaceLink({id,onOpen}:{id:string;onOpen:(location:DecisionLocation)=>void}){
  const current=useRef(true);
  useEffect(()=>{current.current=true;return()=>{current.current=false;};},[]);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function open(){
    setBusy(true);setError('');
    try{
      const decision=await api.post<DecisionLocation['decision']>('/replay/sessions/'+encodeURIComponent(id)+'/london-workspace',{});
      if(current.current)onOpen({symbol:'EURUSD',timeframe:'M1',source:'DUKASCOPY_SAVED',decision});
    }catch(e){if(current.current)setError((e as Error).message);}
    finally{if(current.current)setBusy(false);}
  }
  return <div><button className="small-tool" disabled={busy} onClick={()=>void open()}>{busy?'Checking paired M1 archive…':'Inspect London setup on M1'}</button>
    {error&&<p role="alert">{error}</p>}</div>;
}

export function EvidenceInspector({signal,onPlan,onJournal,onOpenPlan,onTerminal,onClose}: {onClose?:()=>void;onTerminal?:(location:DecisionLocation)=>void;signal:SignalRecord;onPlan:(record:SignalRecord,snapshot?:string)=>void;onJournal:(record:SignalRecord,snapshot?:string)=>void;onOpenPlan:(id:string,version:number)=>void}) {
  const format=useTimestampFormat();
  const {zone}=useTimezone();
  const at=(time:number|null|undefined)=>time==null?'—':format(time*1000);
  const {timeframe,primary,comparison,authority}=signal.provenance;
  const step=frameMinutes[timeframe]*60;
  const [capture,setCapture]=useState<Capture>();
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(false);
  const [index,seek]=useState<number>();
  const [frozenReplay,setFrozenReplay]=useState<ReplaySession>();
  const [showLines,setShowLines]=useState(true);
  const [snapshot,setSnapshot]=useState<string>();
  const [captures,setCaptures]=useState<{id:string;created_at:string}[]>([]);
  useEffect(()=>{
    const controller=new AbortController();
    api.get<{id:string;created_at:string}[]>('/chart-snapshots?'+new URLSearchParams({event_key:signal.event_key,status:signal.status}),{signal:controller.signal})
      .then(items=>{if(!controller.signal.aborted)setCaptures(items);}).catch(()=>{});
    return ()=>{controller.abort();};
  },[signal.event_key,signal.status]);
  const [copied,setCopied]=useState(false);
  const [focus,setFocus]=useState<{epoch:number;sequence:number}>();
  const [related,setRelated]=useState<{trade_id:string;version:number;strategy:string;evidence_status:string}[]>();
  const [relatedError,setRelatedError]=useState('');
  const relatedKey=signal.event_key;
  function openRelated(){
    setRelatedError('');
    api.get<NonNullable<typeof related>>('/indicators/signals/'+encodeURIComponent(relatedKey)+'/plans').then(setRelated)
      .catch(error=>setRelatedError(error.message));
  }
  const replay=index!==undefined&&Boolean(capture);
  const bar=replay?capture?.primary[index!]:undefined;
  const cutoff=bar?(bar.available_at??bar.time+step):undefined;
  const left=capture?(cutoff===undefined?capture.primary:visibleAt(capture.primary,cutoff,step)):[];
  const right=capture?(cutoff===undefined?capture.comparison:visibleAt(capture.comparison,cutoff,step)):undefined;
  const brokerReplay=authority==='VERIFIED_MT5_CAPTURE';
  const archiveWatch=signal.chart_cutoff!=null && Boolean(signal.strategy_revision);
  const captureFeed=(feed:SignalFeed)=>feed.source==='MT5'?{...feed,source:'MT5' as const}:undefined;
  const recordedRules:SmtRules={...signal.rules,relationship:signal.relationship??signal.rules.relationship??'POSITIVE'};
  const calculated=useSmt(left,right,timeframe,replay&&!archiveWatch,recordedRules,captureFeed(primary),captureFeed(comparison),true,0,step);
  const transitions=signal.transitions.filter((t):t is SmtEvent['transitions'][number]=>
    t.status!=='SMT_SOURCE_CORRECTED' && (cutoff===undefined || t.time<=cutoff));
  const latest=transitions.at(-1);
  const confirmation=transitions.find(t=>t.status==='SMT_CONFIRMED');
  const recorded:SmtEvent|undefined=signal.status!=='SMT_SOURCE_CORRECTED' && latest ? {
    ...signal,
    relationship:signal.relationship, pivot_fields:signal.pivot_fields,
    primary:signal.primary, comparison:signal.comparison, status:latest.status, transitions, timing:signal.timing,
    confirmed_at:confirmation?.time??null, confirmation_bar_time:confirmation?confirmation.time-step:null,
  } : undefined;
  const visibleEvent=replay&&!archiveWatch
    ? calculated.events?.find(event=>event.id===signal.id&&event.confirmed_at!==null)
    : recorded && (archiveWatch || recorded.confirmed_at!==null) ? recorded : undefined;
  const events=showLines&&visibleEvent?[visibleEvent]:[];
  async function open() {
    if(capture||loading)return;
    setLoading(true);setError('');
    try {
      const data=await api.get<Capture>('/indicators/signals/'+encodeURIComponent(signal.event_key)+'/candles?status='+encodeURIComponent(signal.status)+(primary.source.endsWith('_SAVED') && signal.chart_cutoff==null?'&view=retrospective':''));
      if(!data.primary.length||!data.comparison.length)throw new Error('Recorded candles are unavailable');
      setCapture(data);
    }catch(reason){setError((reason as Error).message);}finally{setLoading(false);}
  }
  const hasPins=(feed:SignalFeed)=>Boolean(feed.partitions?.length&&feed.partitions.every(p=>p.id&&p.sha256)||feed.dataset_id&&feed.sha256);
  const exactClock=signal.chart_cutoff;
  const transition=signal.transitions.find(t=>t.status===signal.status);
  const exactAvailable=exactClock!=null&&transition?.time===exactClock&&hasPins(primary)&&hasPins(comparison)&&primary.source.endsWith('_SAVED')&&comparison.source.endsWith('_SAVED');
  async function replayEvidence(exact=false){
    setLoading(true);setError('');
    try{
      const session=await api.post<ReplaySession>('/replay/sessions',{
        symbol:primary.symbol,timeframe,source:primary.source,
        signal_reference:{event_key:signal.event_key,status:signal.status},
      });
      const peer=session.views.comparison;
      if(!peer||'error' in peer)throw new Error('Original comparison capture unavailable');
      let position=session.checkpoint?.position??0;
      if(exact){
        if(!exactAvailable)throw new Error('Exact replay requires the recorded cutoff and both archive pins.');
        position=session.market.candles.findIndex(b=>(b.available_at??b.time+step)===exactClock&&b.time===exactClock-step);
        if(position<0||!peer.candles.some(b=>b.time===exactClock-step&&(b.available_at??b.time+step)<=exactClock))
          throw new Error('The exact paired decision candle is unavailable at the recorded cutoff.');
      }
      setFrozenReplay(session);setCapture({primary:session.market.candles,comparison:peer.candles});
      setFocus(exact?{epoch:exactClock!-step,sequence:1}:undefined);seek(position);
    }catch(reason){setError((reason as Error).message);}
    finally{setLoading(false);}
  }
  const move=(epoch:number)=>setFocus(previous=>({epoch,sequence:(previous?.sequence??0)+1}));
  const chartAt=(label:number|null|undefined)=>smtTime(signal,label,format);
  const moveLabel=(epoch:number)=>capture?<button className="text-button" onClick={()=>move(epoch)}>{chartAt(epoch)}</button>:chartAt(epoch);
  const eligible=['EURUSD','GBPUSD','USDJPY','XAUUSD'].includes(primary.symbol);
  const shownStatus=replay?visibleEvent?.status:signal.status;
  return <aside className="card signal-evidence" aria-label="Evidence Inspector">
    <SectionTitle title="Evidence Inspector" action={<><Badge tone={shownStatus?statusTone[shownStatus]:'neutral'}>{shownStatus?labels[shownStatus]:'No visible revision'}</Badge>{onClose&&<button className="icon-btn" aria-label="Close evidence" onClick={onClose}><X size={16}/></button>}</>}/>
    <p className="muted">{replay?`${primary.symbol} / ${comparison.symbol} ${timeframe}`:signalSummary(signal).split(' | ').slice(0,3).join(' · ')}</p>
    {!replay&&<section><h3>Why it matched</h3><p>{signal.direction} SMT · {labels[signal.status]} · {primary.symbol} / {comparison.symbol} {timeframe}.</p>
      <p>{signal.leader==='primary'?primary.symbol:comparison.symbol} led the divergence. Compare the two pivot sequences below.</p>
      <button className="btn btn-primary" disabled={!exactAvailable||loading} onClick={()=>void replayEvidence(true)}>Open exact replay</button>
      {!exactAvailable&&<p>Exact replay unavailable. {exactClock==null?'This historical revision has no recorded decision cutoff.':transition?.time!==exactClock?'The recorded chart cutoff does not match this revision’s transition.':'A pinned archive lane is missing.'}</p>}
    </section>}
    {replay&&bar&&<p role="status">Primary pane · {primary.symbol} / {comparison.symbol} {timeframe} · Candle {replayTime(bar,bar.time,brokerReplay)} · {brokerReplay?'Market close':'Cutoff'} {replayTime(bar,cutoff!,brokerReplay)}{brokerReplay&&` · Revision known at ${signal.knowledge_available_at_utc==null?'unverified time':new Date(signal.knowledge_available_at_utc*1000).toISOString()}`}</p>}
    {onTerminal&&frozenReplay&&replay&&exactAvailable&&cutoff===exactClock&&primary.symbol==='EURUSD'&&comparison.symbol==='GBPUSD'&&
      <LondonWorkspaceLink key={frozenReplay.id} id={frozenReplay.id} onOpen={onTerminal}/>}
    <div className="research-controls">
      <button className="small-tool active" disabled={loading||Boolean(capture)} onClick={()=>void open()}>{loading?'Loading chart…':capture?'Recorded chart loaded':'Open recorded chart'}</button>
      {!replay&&<button className="small-tool" onClick={()=>onJournal(signal,snapshot)}>Record lesson</button>}
      {eligible&&!replay&&<button className="small-tool" onClick={()=>onPlan(signal,snapshot)}>Create plan draft</button>}
      {!replay&&<button className="small-tool" onClick={()=>void navigator.clipboard.writeText(
        [signalSummary(signal), JSON.stringify(signal,null,2)].join('\n')
      ).then(()=>setCopied(true)).catch(()=>setError('Clipboard unavailable'))}>{copied?'Copied':'Copy evidence'}</button>}
    </div>
    {error&&<Notice tone="red">{error}</Notice>}
    {!replay&&<><dl className="evidence-grid">
      {signal.watch_published_at!=null&&<div><dt>Watch publication</dt><dd>{at(signal.watch_published_at)}</dd></div>}{signal.chart_cutoff!=null&&<div><dt>Frozen chart cutoff</dt><dd>{at(signal.chart_cutoff)}</dd></div>}
      <div><dt>Signal ID</dt><dd className="evidence-id">{signal.event_key}</dd></div>
      {archiveWatch&&signal.strategy_revision&&<><div><dt>Strategy revision ID</dt><dd className="evidence-id">{signal.strategy_revision.id}</dd></div>
        <div><dt>Last contributing candle open</dt><dd>{at(signal.chart_cutoff!-step)}</dd></div>
        <div><dt>Modeled availability</dt><dd>{at(signal.strategy_revision.available_at)}</dd></div></>}
      <div><dt>Leading instrument</dt><dd>{(signal.leader==='primary'?primary:comparison).symbol}</dd></div>
      <div><dt>Confirmed at ({zone})</dt><dd>{signal.confirmed_at==null?'—':capture?<button className="text-button" onClick={()=>move(signal.confirmed_at!-step)}>{chartAt(signal.confirmed_at)}</button>:chartAt(signal.confirmed_at)}</dd></div>
      <div><dt>Matching window closed</dt><dd>{chartAt(signal.transitions[0]?.time)}</dd></div>
      <div><dt>Invalidated / corrected</dt><dd>{signal.source_correction?at(signal.source_correction.observed_at):chartAt(signal.transitions.find(t=>t.status==='SMT_INVALIDATED')?.time)}</dd></div>
      <div><dt>Allowed / actual offsets</dt><dd>{signal.rules.alignment_bars} / {Math.abs(signal.primary.previous.time-signal.comparison.previous.time)/step}, {Math.abs(signal.primary.current.time-signal.comparison.current.time)/step} bars</dd></div>
      <div><dt>Authority / rule version</dt><dd>{authority.replaceAll('_',' ')} · v{signal.version}</dd></div>
    </dl>
    <div className="evidence-pairs">{(['primary','comparison'] as const).map(side=>{
      const market=signal.provenance[side];const pivots=signal[side];
      const relationship=(pivots.current.price>pivots.previous.price?'Higher ':'Lower ')+(signal.pivot_fields?.[side]??(signal.direction==='bearish'?'high':'low'));
      return <section key={side}><h3>{market.symbol} · {relationship}</h3>
        <p className="muted small">{market.source} · {market.feed_id} · {market.price_basis}</p>
        {(['previous','current'] as const).map(point=><p key={point}>
          {point==='previous'?'Previous':'Current'} <span className="mono">{pivots[point].price}</span> · {moveLabel(pivots[point].time)} · pivot confirmed {chartAt(pivots[point].confirmed_at)}
        </p>)}
        {(market.partitions??(market.dataset_id?[{id:market.dataset_id,sha256:market.sha256}]:[])).map(part=><details key={part.id}><summary>Dataset {part.id.slice(0,12)}</summary><p className="evidence-id">{part.id}<br/>{part.sha256}</p></details>)}
      </section>;
    })}</div></>}
    {!replay&&signal.source_correction&&<details><summary>Changed source observations</summary>
      <pre>{JSON.stringify(signal.source_correction.changes,null,2)}</pre></details>}
    {!replay&&captures.length>0&&<label className="field"><span>Chart capture evidence</span><div className="select-wrap"><SelectControl value={snapshot??''}
      onChange={event=>setSnapshot(event.target.value||undefined)}>
      <option value="">Choose a capture to attach</option>
      {captures.map(item=><option key={item.id} value={item.id}>{format(item.created_at)} · {item.id.slice(0,12)}</option>)}
    </SelectControl></div></label>}
    {!replay&&snapshot&&<><p><a className="text-button" href={`/research/api/chart-snapshots/${encodeURIComponent(snapshot)}/image`} target="_blank" rel="noreferrer">Open saved chart capture</a></p><SnapshotDetails id={snapshot}/></>}
    {!replay&&<details onToggle={event=>{if(event.currentTarget.open)openRelated();}}>
      <summary>Related plans</summary>
      {relatedError?<p role="alert">{relatedError}</p>:!related?<p>Loading plan links</p>:!related.length?<p>No plans are linked to this record.</p>:
        related.map(item=><p key={item.trade_id+item.version}><button className="text-button" onClick={()=>onOpenPlan(item.trade_id,item.version)}>
          {item.trade_id} · v{item.version} · {item.strategy}</button> · {item.evidence_status}</p>)}
    </details>}
    {capture&&<div className="evidence-chart">
      {!replay&&signal.chart_cutoff==null&&primary.source.endsWith('_SAVED')&&<p>Retrospective archive chart. Signal transition: {at(signal.transitions.at(-1)?.time)}.</p>}
      <div className="research-controls">
        {!replay&&<button className="small-tool" disabled={loading} onClick={()=>void replayEvidence()}>Replay recorded evidence</button>}
        <label><Input type="checkbox" checked={showLines} onChange={e=>setShowLines(e.target.checked)}/> SMT lines</label>
        {replay&&<span role="status">{visibleEvent?labels[visibleEvent.status]:archiveWatch?'No visible signal at this cutoff':'No visible confirmation at this cutoff'}</span>}
      </div>
      <CandleChart onSaveSnapshot={replay?undefined:async png=>{
        const saved=await api.saveSnapshot(png,primary.symbol,timeframe,primary.source,signal.chart_cutoff,
          {event_key:signal.event_key,status:signal.status},primary.source.endsWith('_SAVED')?[
            snapshotLane('primary',primary.symbol,timeframe,primary,left),
            snapshotLane('comparison',comparison.symbol,timeframe,comparison,right??[]),
          ]:undefined);
        setSnapshot(saved.id);
        setCaptures(items=>[{id:saved.id,created_at:new Date().toISOString()},...items.filter(item=>item.id!==saved.id)]);
      }} candles={left} symbol={primary.symbol} timeframe={timeframe} focus={focus} height={360}
        comparison={{symbol:comparison.symbol,candles:right??[],placement:'New pane',precision:comparison.symbol.includes('JPY')?3:5,onPlacementChange:()=>{},fixedPlacement:true,smt:events}}/>
      {replay&&<ReplayControls brokerClock={brokerReplay} candles={capture.primary} index={index!} onSeek={seek} onExit={()=>seek(undefined)} step={step} initialBookmarks={frozenReplay?.checkpoint?.bookmarks}
        onCheckpoint={frozenReplay?async(position,bookmarks)=>{
          await api.saveCheckpoint(frozenReplay.id,position,bookmarks);
        }:undefined}
        jumps={[{label:archiveWatch?'Selected receipt’s primary pivot close':'Primary pivot close',time:signal.primary.current.time+step},
          ...(signal.confirmed_at===null?[]:[{label:archiveWatch?'Selected receipt’s confirmation':'Signal confirmation',time:signal.confirmed_at}])]}/>}
    </div>}
  </aside>;
}
