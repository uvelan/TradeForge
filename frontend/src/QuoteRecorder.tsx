import {useEffect, useState} from 'react';
import {api} from './api';
import {Badge, Card, Notice, SectionTitle} from './components';
import {Input, SelectControl} from './FormControls';
import './quoteRecorder.css';

const root = '/market/recordings';
type Mode = 'TICKS'|'SAMPLES';
type Progress = {
  parent_id:string|null; cursor_ms:number; from_ms:number; until_ms:number;
  attempts:number; retries:number; last_error:string|null;
  duplicates:number; empty_reads:number; recovered_windows:number;
};
type Run = {
  mode?:Mode;
  id:string; symbols:string[]; started_ms:number; deadline_ms:number; interval_seconds:number;
  state:'RUNNING'|'FAILED'|'INTERRUPTED'|'STOPPED'|'COMPLETE'; reason:string|null;
  samples:number; unavailable:number; missed_polls:number; feed_id:string|null;
};
type Sample = {
  symbol:string; bid:number|null; ask:number|null; received_utc_ms:number; market_utc_ms:number|null;
  ordinal?:number; late?:number; quality?:'CURRENT'|'STALE'|'CLOCK_UNKNOWN'|'UNAVAILABLE';
};
type Detail = Run & {latest:Sample[]; ticks?:Progress; recover_until_ms?:number; recovered_by?:string};
type History = {items:Run[]; next_cursor:number|null};
const utc = (ms:number) => new Date(ms).toISOString().replace('T',' ').slice(0,19);
const millis = (ms:number) => new Date(ms).toISOString().replace('T',' ').slice(0,23);
const reasons:Record<string,string> = {
  UNVERIFIED_CLOCK:'Tick history requires a verified server clock. Use the MetaQuotes-Demo feed.',
  AMBIGUOUS_CLOCK:'This range crosses an ambiguous broker clock interval.',
  TICK_CLOCK_MISMATCH:'The broker timestamps do not match the requested interval.',
  INVALID_TICK:'An invalid tick was returned. The affected interval was not saved.',
  UNORDERED_TICKS:'The terminal returned ticks out of order.',
  TICK_LIMIT:'The tick recording limit was reached.',
  HISTORY_CHANGED:'Previously recorded ticks changed or disappeared. Existing evidence is preserved.',
  SOURCE_UNAVAILABLE:'Tick history is unavailable. Check the connection and exact broker symbols.',
  NO_QUOTES:'No quotes for three polls. Check the MT5 terminal, connection and symbol spelling.',
  SOURCE_TIMEOUT:'The MT5 terminal did not respond in time.',
  FEED_CHANGED:'The broker feed changed. Start a separate recording.',
  SHUTDOWN:'The API stopped during recording.',
  LEASE_EXPIRED:'The recorder stopped responding. Previously committed samples are preserved.',
  CLOCK_DISCONTINUITY:'The computer clock changed during recording.',
  RECORDER_ERROR:'Recording stopped unexpectedly. Check the API log.',
};

export function QuoteRecorder() {
  const [symbols,setSymbols] = useState('EURUSD, GBPUSD');
  const [mode,setMode] = useState<Mode>('SAMPLES');
  const [seconds,setSeconds] = useState(1);
  const [minutes,setMinutes] = useState('30');
  const [history,setHistory] = useState<History>();
  const [selected,setSelected] = useState('');
  const [run,setRun] = useState<Detail>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [offline,setOffline] = useState(false);
  const [older,setOlder] = useState<Run[]>([]);
  const [cursor,setCursor] = useState<number|null>(null);
  const [loadingMore,setLoadingMore] = useState(false);
  const names = symbols.split(',').map(s=>s.trim());
  const valid = names.length<=8 && names.every(s=>/^[A-Za-z0-9][A-Za-z0-9._#+-]{0,31}$/.test(s))
    && new Set(names.map(s=>s.toLowerCase())).size===names.length;
  const running = run?.state==='RUNNING';
  const ticks = run?.ticks;
  const tickMode = running ? !!ticks : mode==='TICKS';

  useEffect(()=>{
    if(busy)return;
    let active=true;
    let timer:number;
    async function refresh(){
      let delay=5000;
      try {
        const page=await api.get<History>(root);
        if(!active)return;
        const owner=page.items.find(item=>item.state==='RUNNING');
        const key=owner?.id || selected || page.items[0]?.id;
        const detail=key ? await api.get<Detail>(root+'/'+key) : undefined;
        if(!active)return;
        setHistory(page);
        setRun(detail);
        setOffline(false);
        if(detail?.state==='RUNNING')delay=1000;
      } catch {if(active)setOffline(true);}
      if(active)timer=window.setTimeout(refresh,delay);
    }
    void refresh();
    return ()=>{active=false;window.clearTimeout(timer);};
  },[selected,busy]);

  async function change(recover=false){
    setBusy(true);
    setError('');
    try {
      const result=recover && run
        ? await api.post<Detail>(root+'/'+run.id+'/recover',{})
        : running
        ? await api.post<Detail>(root+'/'+run.id+'/stop',{})
        : await api.post<Detail>(root,{mode,symbols:names,interval_seconds:seconds,minutes:Number(minutes)});
      setSelected(result.id);
      setRun(result);
      setOlder([]);
      setCursor(null);
    } catch(e){setError((e as Error).message);}
    finally {setBusy(false);}
  }

  const next=older.length ? cursor : history?.next_cursor;
  async function more(){
    setLoadingMore(true);
    try {
      const page=await api.get<History>(root+'?before='+next);
      setOlder(items=>items.concat(page.items));
      setCursor(page.next_cursor);
    } catch(e){setError((e as Error).message);}
    finally {setLoadingMore(false);}
  }
  const choices=new Map([...older,...(history?.items??[])].map(item=>[item.id,item]));
  if(run)choices.set(run.id,run);

  return <Card className="quote-recorder">
    <SectionTitle eyebrow="Read-only MT5" title="Live quote recorder" action={
      <Badge tone={offline||run?.reason?'amber':running?'green':'neutral'}>{offline?'OFFLINE':run?.state??'IDLE'}</Badge>}/>
    <p>{tickMode?'Read MT5 tick history between polls. Requires a verified server clock. A successful read cannot prove the broker supplied every tick.':
      'Sample bid and ask while the API runs. Polls can repeat a price or miss ticks.'} For research only.</p>
    {!running && <div className="quote-fields">
      <label className="field">Recording mode<SelectControl value={mode} onChange={e=>setMode(e.target.value as Mode)}>
        <option value="SAMPLES">Sampled quotes</option><option value="TICKS">Tick history</option>
      </SelectControl></label>
      <label className="field">Quote symbols<Input value={symbols} onChange={e=>setSymbols(e.target.value)}
        error={valid?undefined:'Enter 1–8 distinct MT5 symbol names separated by commas.'}/></label>
      <label className="field">Poll interval<SelectControl value={seconds} onChange={e=>setSeconds(Number(e.target.value))}>
        {[1,2,5,10].map(s=><option key={s} value={s}>{s} s</option>)}
      </SelectControl></label>
      <label className="field">Duration (minutes)<Input type="number" min={1} max={480} value={minutes}
        onChange={e=>setMinutes(e.target.value)}/></label>
    </div>}
    <div className="quote-actions">
      <button className="btn btn-primary" disabled={busy||loadingMore||(!running&&(!history||offline||!valid||
        !Number.isInteger(Number(minutes))||Number(minutes)<1||Number(minutes)>480))} onClick={()=>void change()}>
        {running?'Stop recording':'Start recording'}</button>
      {!running && choices.size>0 && <label className="field">Recording history (UTC)
        <SelectControl disabled={busy} value={run?.id??''} onChange={e=>setSelected(e.target.value)}>
          {[...choices.values()].sort((a,b)=>b.started_ms-a.started_ms).map(item=>
            <option key={item.id} value={item.id}>{item.mode==='TICKS'?'Ticks':'Samples'} · {utc(item.started_ms)} · {item.symbols.join(', ')} · {item.id.slice(0,6)}</option>)}
        </SelectControl></label>}
      {!running && next && <button className="btn btn-secondary" disabled={loadingMore||busy} onClick={()=>void more()}>Older recordings</button>}
      {run?.recover_until_ms&&!running&&<button className="btn btn-secondary" disabled={busy||offline||loadingMore}
        onClick={()=>void change(true)}>Recover unread interval</button>}
      {run&&!running&&<a className="btn btn-secondary" download href={'/research/api'+root+'/'+run.id+'/download'}>Download JSONL</a>}
    </div>
    {offline&&<Notice>Recorder status unavailable. Displayed values may be out of date.</Notice>}
    {error&&<Notice tone="red">{error}</Notice>}
    {run && <>
      <p><strong>{ticks?'Tick history':'Sampled quotes'}</strong> · {run.symbols.join(' · ')} · Every {run.interval_seconds} s · Started {utc(run.started_ms)} UTC
        {running&&!ticks?.parent_id?' · Auto-stop '+utc(run.deadline_ms)+' UTC':''}</p>
      {ticks ? <>
        <p>{run.samples} ticks · {ticks.duplicates} repeated rows skipped · {ticks.recovered_windows} retries recovered
          {' · '}{ticks.empty_reads} empty symbol reads{run.feed_id?' · '+run.feed_id:''}</p>
        <p>Read interval (UTC) · {millis(ticks.from_ms)} to {millis(ticks.cursor_ms)} (exclusive)
          {ticks.parent_id?' · Recovery of '+ticks.parent_id.slice(0,8):''}</p>
        {run.recovered_by&&<p>Linked recovery · {run.recovered_by.slice(0,8)}</p>}
        {run.recover_until_ms&&<p>Unread until {millis(run.recover_until_ms)} UTC. Recovery creates a separate recording on the same feed.</p>}
        {running&&ticks.last_error&&<Notice>History unavailable. Retrying from the last saved interval ({ticks.retries}/5).</Notice>}
        {ticks.empty_reads>0&&<Notice>Some intervals returned no new ticks. Coverage is unverified.</Notice>}
      </> : <p>{run.samples} observations · {run.unavailable} unavailable · {run.missed_polls} missed polls
        {run.feed_id?' · '+run.feed_id:''}</p>}
      {run.reason&&<Notice>{reasons[run.reason]??run.reason}</Notice>}
      {run.latest.length>0 && <div className="table-scroll"><table aria-label="Latest recorded quotes">
        <thead><tr><th>Symbol</th><th>Bid</th><th>Ask</th><th>Market UTC</th><th>Received UTC</th><th>At capture</th></tr></thead>
        <tbody>{run.latest.map(q=><tr key={q.symbol}><td>{q.symbol}</td><td>{q.bid??'—'}</td><td>{q.ask??'—'}</td>
          <td>{q.market_utc_ms===null?'—':millis(q.market_utc_ms)}</td><td>{millis(q.received_utc_ms)}</td>
          <td>{ticks?<Badge tone={q.late?'amber':'blue'}>{q.late?'Late arrival':'History'}</Badge>:
            <Badge tone={q.quality==='CURRENT'?'green':'amber'}>{q.quality?.replace('_',' ')}</Badge>}</td></tr>)}</tbody>
      </table></div>}
    </>}
  </Card>;
}
