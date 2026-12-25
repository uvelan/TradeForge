import { mt5Disabled } from './providerMode';
import {Input, SelectControl} from './FormControls';
import {useEffect, useRef, useState} from 'react';
import {api} from './api';
import {Badge, Card, Notice, SectionTitle} from './components';
import type {CandleResponse, Dataset} from './types';

const endpoint = '/market/arrival';
type Mode = 'LEGACY_RESEARCH' | 'STRICT_RECORDED' | 'HISTORICAL_SIMULATION';
type Calendar = {kind: 'continuous' | 'forex_weekly' | 'unknown'};
type ScopeStatus = {feed_id?:string; price_basis?:string; state?:string; last_candle?:number; last_persisted_ms?:number;
  coverage_start?:number; coverage_end?:number; recorded?:number; missing_slots?:number[]; warning?:string; timestamp_policy?:string};
type Capture = {state:string; timeframe?:string; clock_policy?:string; warning?:string; scopes:Record<string, ScopeStatus>};
type Feed = {symbol:string; timeframe:string; feed_id:string; price_basis:string; source:string;
  start:number; end:number; partitions:{id:string; sha256:string}[]; calendar:Calendar;
  arrival_manifest?:string; delay_seconds:number};
type Manifest = Omit<Feed,'source'|'arrival_manifest'|'delay_seconds'> & {id:string; provider:string; cutoff:number; availability_policy?:string;
  aggregation_policy?:string; aggregation_sources?:{id:string; cutoff:number}[];
  data_quality?:{observations:number; corrections:number}};
type ModeResult = {status:string; eligible_candles:number; unverified_candles:number; missing_slots:number|null; blocking_reason:string|null};
type Assessment = {symbol:string; status:string; modes:Record<string, ModeResult>};
type Readiness = {primary:Assessment; comparison?:Assessment; joint_modes?:string[]};

function fromManifest(manifest:Manifest):Feed {
  const {id,provider,symbol,timeframe,feed_id,price_basis,start,end,partitions,calendar} = manifest;
  return {symbol,timeframe,feed_id,price_basis,start,end,partitions,calendar,
    source:provider+'_SAVED',arrival_manifest:id,delay_seconds:0};
}

export function ArrivalPanel({datasets}:{datasets:Dataset[]}) {
  const [capture,setCapture] = useState<Capture>();
  const [manifests,setManifests] = useState<Manifest[]>([]);
  const [symbols,setSymbols] = useState('EURUSD, GBPUSD');
  const [frame,setFrame] = useState('M5');
  const [schedule,setSchedule] = useState<Calendar['kind']>('forex_weekly');
  const [mode,setMode] = useState<Mode>('LEGACY_RESEARCH');
  const [primary,setPrimary] = useState('');
  const [secondary,setSecondary] = useState('');
  const [delay,setDelay] = useState('0');
  const [secondDelay,setSecondDelay] = useState('0');
  const [cutoff,setCutoff] = useState('');
  const [assessment,setAssessment] = useState<Readiness>();
  const [analysis,setAnalysis] = useState<unknown>();
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const selection = useRef(0);

  useEffect(() => {
    let active = true;
    const manifestController = new AbortController();
    let pollController: AbortController | undefined;
    let pollSequence = 0;
    const status = () => {
      if (document.hidden) return;
      pollController?.abort();
      const current = new AbortController();
      pollController = current;
      const sequence = ++pollSequence;
      const isCurrent = () => active && !current.signal.aborted && sequence === pollSequence;
      void api.get<Capture>(endpoint+'/capture',{signal:current.signal})
        .then(value => {if (isCurrent()) setCapture(value);})
        .catch(() => {if (isCurrent()) setCapture(undefined);});
    };
    const onVisibility = () => {if (!document.hidden) status();};
    status();
    void api.get<Manifest[]>(endpoint+'/manifests',{signal:manifestController.signal})
      .then(value => {if (active && !manifestController.signal.aborted) setManifests(value);})
      .catch(() => {});
    const timer = window.setInterval(status,3000);
    document.addEventListener('visibilitychange',onVisibility);
    return () => {active=false; manifestController.abort(); pollController?.abort(); window.clearInterval(timer); document.removeEventListener('visibilitychange',onVisibility);};
  },[]);

  async function run(action:()=>Promise<void>) {
    setError(''); setBusy(true);
    try {await action();}
    catch (reason) {
      const message = reason instanceof Error ? reason.message : 'Arrival request unavailable';
      setError(message==='STALE_OR_INCOMPARABLE_AGGREGATE_SOURCE'
        ? 'Aggregate rejected. The selected M1 manifest contains stale or incomparable revisions.'
        : message);
    }
    finally {setBusy(false);}
  }

  function selectionChanged(setter:(value:string)=>void,value:string) {
    selection.current++;
    setter(value); setAssessment(undefined); setAnalysis(undefined);
  }

  async function freeze(symbol:string,scope:ScopeStatus) {
    const selected = selection.current;
    const value = await api.post<Manifest>(endpoint+'/manifests',{
      symbol,timeframe:capture?.timeframe,feed_id:scope.feed_id,price_basis:scope.price_basis,
      start:scope.coverage_start,end:scope.coverage_end,
    });
    setManifests(await api.get<Manifest[]>(endpoint+'/manifests'));
    if (selected!==selection.current) return;
    selection.current++;
    setMode('STRICT_RECORDED'); setPrimary(value.id); setSecondary(''); setCutoff(String(value.cutoff));
    setAssessment(undefined); setAnalysis(undefined);
  }

  async function publishAggregate(manifest:Manifest) {
    const selected = selection.current;
    const result = await api.post<Manifest>(endpoint+'/manifests/'+encodeURIComponent(manifest.id)+'/aggregate-m5',{});
    setManifests(current=>[result,...current.filter(item=>item.id!==result.id)]);
    if(selected!==selection.current) return;
    selectionChanged(setPrimary,result.id);
    setSecondary(''); setCutoff(String(result.cutoff));
  }

  async function resolveFeed(id:string,seconds:string):Promise<{feed:Feed;cutoff:number}> {
    const manifest = manifests.find(item=>item.id===id);
    if (mode==='STRICT_RECORDED' && manifest) return {feed:fromManifest(manifest),cutoff:manifest.cutoff};
    const dataset = datasets.find(item=>item.id===id);
    const decoded = await api.get<CandleResponse>('/datasets/'+encodeURIComponent(id)+'/coverage');
    if (!dataset?.timeframe || !decoded.coverage || !decoded.feed_id || !decoded.partitions) throw new Error('Archive scope unavailable');
    const {start,end}=decoded.coverage;
    return {cutoff:end+(mode==='HISTORICAL_SIMULATION'?Number(seconds):0),feed:{
      start,end,symbol:dataset.symbol,timeframe:dataset.timeframe,source:decoded.source,
      feed_id:decoded.feed_id,price_basis:decoded.price_basis,partitions:decoded.partitions,
      calendar:{kind:schedule},delay_seconds:mode==='HISTORICAL_SIMULATION'?Number(seconds):0,
    }};
  }

  async function examine(evaluate:boolean,exact=false) {
    const selected = selection.current;
    setAnalysis(undefined);
    const first = await resolveFeed(primary,delay);
    const second = secondary ? await resolveFeed(secondary,secondDelay):undefined;
    const asOf = cutoff!=='' ? Number(cutoff) : !second ? first.cutoff :
      mode==='STRICT_RECORDED' ? Math.min(first.cutoff,second.cutoff):Math.max(first.cutoff,second.cutoff);
    const pair={primary:first.feed,comparison:second?.feed,cutoff:asOf};
    const readiness = await api.post<Readiness>(endpoint+'/readiness',pair);
    if (selected!==selection.current) return;
    setAssessment(readiness);
    if (!evaluate) return;
    let result:unknown;
    if (second && mode!=='LEGACY_RESEARCH') {
      result=exact?await api.post(endpoint+'/exact-pair',pair):await api.post('/indicators/smt/strict',{...pair,availability_mode:mode});
    } else {
      const {start,end,...feed}=first.feed;
      result=await api.post('/indicators/evaluate',{
        ...feed,cutoff:asOf,availability_start:start,availability_mode:mode,frozen:true,candles:[],
        indicators:[{id:'market_structure',structure:{algorithm_version:2,market_schedule:feed.calendar,
          history_bars:10000,history_start:start}},{id:'fair_value_gap',fvg:{
          history_bars:10000,history_start:start,market_schedule:feed.calendar}}],
      });
    }
    if (selected===selection.current) setAnalysis(result);
  }

  function download() {
    const content = new Blob([JSON.stringify({availability_mode:mode,assessment,analysis},null,2)],
                             {type:'application/json'});
    const url = URL.createObjectURL(content);
    const link = document.createElement('a');
    link.href=url; link.download='tradeforge-frozen-evidence.json'; link.click();
    window.setTimeout(()=>URL.revokeObjectURL(url),0);
  }

  const selectedManifest = mode==='STRICT_RECORDED' ? manifests.find(item=>item.id===primary) : undefined;
  const options = mode==='STRICT_RECORDED' ? manifests.map(value=>({id:value.id,
    label:`${value.symbol} · ${value.timeframe} · ${new Date(value.end*1000).toISOString()}${value.availability_policy==='SERVER_RECORDED_ARRIVAL_V1' ? ' - Legacy receipt, audit only' : ''}`})) :
    datasets.filter(value=>value.kind==='candles').map(value=>({id:value.id,
      label:`${value.symbol} · ${value.timeframe} · ${value.id.slice(0,10)}`}));
  const running = capture && !['STOPPED','FAILED'].includes(capture.state);
  const validDelay = [delay,secondDelay].every(value=>value!=='' && Number.isInteger(Number(value)) && Number(value)>=0 && Number(value)<=86400);
  return <Card>
    <SectionTitle eyebrow="ARRIVAL & READINESS" title="Recorded candle capture and readiness" action={<Badge tone={running?'green':'neutral'}>{capture?.state??'UNAVAILABLE'}</Badge>}/>
    <small role="status">{capture?.state??'Capture status unavailable'}</small>
    {capture?.clock_policy && <p>Local clock guard {capture.clock_policy}
      {capture.warning && <span> · {capture.warning}</span>}</p>}
    <div className="two-column">
      <div>
        <label className="field">MT5 symbols <Input disabled={Boolean(running)} value={symbols} onChange={event=>setSymbols(event.target.value)}/></label>
        <label className="field">Capture timeframe <SelectControl disabled={Boolean(running)} value={frame} onChange={event=>setFrame(event.target.value)}>
          <option>M1</option><option>M5</option>
        </SelectControl></label>
        <label className="field">Market hours <SelectControl value={schedule} onChange={event=>selectionChanged(
          value=>setSchedule(value as Calendar['kind']),event.target.value)}>
          <option value="forex_weekly">Forex weekly · New York</option><option value="continuous">Continuous</option>
          <option value="unknown">Unknown</option>
        </SelectControl></label>
        {running ? <button type="button" className="btn btn-secondary" disabled={busy}
          onClick={()=>void run(async()=>setCapture(await api.post<Capture>(endpoint+'/capture/stop',{})))}>Stop candle capture</button> :
          <button type="button" className="btn btn-primary" disabled={mt5Disabled || busy || !symbols.trim() || schedule==='unknown'}
            onClick={()=>void run(async()=>setCapture(await api.post<Capture>(endpoint+'/capture/start',{
              symbols:symbols.split(',').map(value=>value.trim()).filter(Boolean),timeframe:frame,calendar:{kind:schedule},
            })))}>Start read-only candle capture</button>}
        {Object.entries(capture?.scopes??{}).map(([symbol,scope])=><div key={symbol}>
          <strong>{symbol} · {scope.state??'STARTING'}</strong>
          <p>{scope.feed_id && <span>Feed {scope.feed_id} · {scope.price_basis} · </span>}
          {scope.recorded??0} recorded slots · {scope.missing_slots?.length??0} overdue slots {scope.warning && ` · ${scope.warning}`}</p>
          {scope.last_candle!==undefined && scope.last_candle!==null && <p>Last candle {new Date(scope.last_candle*1000).toISOString()}</p>}
          {scope.last_persisted_ms && <p>Receipt committed by {new Date(scope.last_persisted_ms).toISOString()}</p>}
          {scope.timestamp_policy==='UTC_EPOCH_VERIFIED_V1' && <p>Verified provider time {scope.timestamp_policy}</p>}
          {scope.timestamp_policy==='UNVERIFIED_TIMESTAMP_DOMAIN' && <p>The broker timestamp domain
            needs verification before this feed can publish recorded evidence.</p>}
          {scope.recorded!==undefined && scope.recorded>0 && <button type="button" className="small-tool" disabled={busy}
            onClick={()=>void run(()=>freeze(symbol,scope))}>Freeze {symbol} coverage</button>}
        </div>)}
      </div>
      <div>
        <label className="field">Availability mode <SelectControl value={mode} onChange={event=>{
          selection.current++;
          setMode(event.target.value as Mode); setPrimary(''); setSecondary(''); setCutoff('');
          setAssessment(undefined); setAnalysis(undefined);
        }}>
          <option value="LEGACY_RESEARCH">Legacy research</option>
          <option value="STRICT_RECORDED">Strict recorded</option>
          <option value="HISTORICAL_SIMULATION">Historical simulation · assumed availability</option>
        </SelectControl></label>
        <label className="field">Primary frozen evidence <SelectControl value={primary}
          onChange={event=>selectionChanged(setPrimary,event.target.value)}>
          <option value="">Choose evidence</option>{options.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}
        </SelectControl></label>
        {selectedManifest?.timeframe==='M1' && selectedManifest.provider==='MT5' &&
          selectedManifest.availability_policy==='SERVER_RECORDED_ARRIVAL_V2' &&
          <button type="button" className="small-tool" disabled={busy}
            onClick={()=>void run(()=>publishAggregate(selectedManifest))}>Publish recorded M5</button>}
        {selectedManifest?.aggregation_policy && <details>
          <summary>Aggregate revision lineage</summary>
          <p>{selectedManifest.aggregation_policy} · {selectedManifest.data_quality?.corrections??0} revised observations</p>
          <ul>{selectedManifest.aggregation_sources?.map(source=><li key={source.id}>
            {source.id} · source cutoff {new Date(source.cutoff*1000).toISOString()}</li>)}</ul>
        </details>}
        {mode!=='LEGACY_RESEARCH' && <label className="field">Comparison frozen evidence <SelectControl value={secondary}
          onChange={event=>selectionChanged(setSecondary,event.target.value)}>
          <option value="">No comparison</option>{options.filter(item=>item.id!==primary).map(item=>
            <option key={item.id} value={item.id}>{item.label}</option>)}
        </SelectControl></label>}
        {mode==='HISTORICAL_SIMULATION' && <>
          <label className="field">Primary modeled delay (seconds) <Input type="number" min={0} max={86400}
            value={delay} onChange={event=>selectionChanged(setDelay,event.target.value)}/></label>
          {secondary && <label className="field">Comparison modeled delay (seconds) <Input type="number" min={0} max={86400}
            value={secondDelay} onChange={event=>selectionChanged(setSecondDelay,event.target.value)}/></label>}
        </>}
        <label className="field">As-of cutoff (UTC epoch seconds) <Input type="number" min={0} value={cutoff}
          onChange={event=>selectionChanged(setCutoff,event.target.value)} placeholder="Frozen cutoff"/></label>
        <button type="button" className="small-tool" disabled={busy || !primary || !validDelay}
          onClick={()=>void run(()=>examine(false))}>Assess data readiness</button>
        <button type="button" className="small-tool" disabled={busy || !primary || !validDelay}
          onClick={()=>void run(()=>examine(true))}>Evaluate frozen evidence</button>
        {mode==='STRICT_RECORDED'&&primary&&secondary&&<button type="button" className="small-tool" disabled={busy} onClick={()=>void run(()=>examine(true,true))}>Scan exact-bar SMT</button>}
        {analysis!==null&&typeof analysis==='object'&&'eligible' in analysis&&Array.isArray(analysis.eligible)&&<p>Exact-bar SMT · {analysis.eligible.length} currently eligible · strict recorded evidence</p>}
        {assessment && [assessment.primary,assessment.comparison].filter(Boolean).map(item=>item && <div key={item.symbol}>
          <p><strong>{item.symbol} · {item.status}</strong></p>
          {Object.entries(item.modes).map(([key,result])=><small key={key}>{key} · {result.eligible_candles} eligible candles · {
            result.missing_slots??'Unknown'} missing slots {result.blocking_reason && ` · ${result.blocking_reason}`}<br/></small>)}
        </div>)}
        {assessment?.joint_modes && <p>Joint availability · {assessment.joint_modes.join(', ') || 'Incompatible'}</p>}
        {analysis!==undefined && <details><summary>Analytical evidence · {mode}</summary>
          <button type="button" className="small-tool" onClick={download}>Download evidence JSON</button>
          <pre>{JSON.stringify(analysis,null,2)}</pre></details>}
      </div>
    </div>
    {error && <Notice tone="red">{error}</Notice>}
  </Card>;
}
