import { useEffect, useState } from 'react';
import {policy} from './providerPolicy';
import {mt5Disabled} from '../providerMode';
import { api } from '../api';
import { useData } from '../useResearchData';
import { price, readDeskSetting, root, saveDeskSetting, stamp, useAction } from './model';
import type { CatalogItem, Day, Scope } from './model';
import { Studies } from './Studies';

import { Chart } from './Chart';
import { Assistant } from './Intelligence';

function ReplayRule({day,index,pause}:{day:Day;index:number;pause:()=>void}) {
  const rules=useData<{id:string;name:string;revision:number}[]>(root+'/cash-rules?venue='+day.venue,0);
  const [version,select]=useState(''),[peers,setPeers]=useState('');
  const [signal,setSignal]=useState<{version:string;index:number;status:string;cutoff:number;source:string;peers:string[];trace:{reason:string;gates?:(boolean|null)[]}}>();
  const {run,busy,error}=useAction();
  return <details><summary>Replay saved cash rules here</summary>
    <p>Historical close only. Receipt timing and fills are unverified.</p>
    <label>Saved rule<select aria-label="Saved rule" value={version} onChange={e=>{select(e.target.value);setSignal(undefined);}}>
      <option value="">Choose a version</option>{rules?.data?.map(x=><option key={x.id} value={x.id}>{x.name} · v{x.revision}</option>)}
    </select></label>
    <label>SMT or PSP peer session digests, separated by commas<input value={peers} onChange={e=>{setPeers(e.target.value);setSignal(undefined);}}/></label>
    <button disabled={!version||busy} onClick={()=>run(async()=>{
      pause();setSignal(undefined);
      setSignal(await api.post<{version:string;index:number;status:string;cutoff:number;source:string;peers:string[];trace:{reason:string;gates?:(boolean|null)[]}}>(root+'/cash-rules/replay',
        {source:day.id,version,index,peers:peers.split(',').map(s=>s.trim()).filter(Boolean)}));
    })}>Evaluate at closed minute</button>
    {(error||rules?.error)&&<p role="alert">{error||rules?.error}</p>}
    {signal&&signal.source===day.id&&signal.peers.join()===peers.split(',').map(s=>s.trim()).filter(Boolean).join()&&signal.index===index&&signal.version===version&&<p>{signal.status} · {signal.trace.reason} · {signal.trace.gates?.map(x=>x==null?'unknown':x?'pass':'fail').join(" / ")} · {stamp(day.venue,signal.cutoff,true)} · {version.slice(0,12)}</p>}
  </details>;
}

export function Session({ day }: { day: Day }) {
  const storage='tf.replay.'+day.id;
  const [index, seek] = useState(()=>{
    const saved=Number(readDeskSetting(storage));
    return Number.isInteger(saved)&&saved>=0&&saved<day.bars.length?saved:0;
  });
  const [split,link]=useState(()=>readDeskSetting(storage+'.split')==='yes');
  useEffect(()=>{saveDeskSetting(storage+'.split',split?'yes':'no');},[storage,split]);
  useEffect(()=>{saveDeskSetting(storage,String(index));},[storage,index]);
  const [playing, play] = useState(false);
  const [adjusted, replace] = useState<Day>();
  const {run, busy, error} = useAction();
  const [speed, setSpeed] = useState('500');
  const last = day.bars.length - 1;
  const isIndex = day.basis === 'INDEX';
  const recorded=day.source?.closing?.[index];
  const bid = day.bars[index][4];
  const ask = day.provider === 'DUKASCOPY_MIRROR' ? day.source?.ask_close_units?.[index] : undefined;
  useEffect(() => {
    if (!playing) return;
    if (index >= last || day.bars[index+1][0] !== day.bars[index][0] + 60000) {
      play(false);
      return;
    }
    const timer = window.setTimeout(() => seek(index+1), Number(speed));
    return () => window.clearTimeout(timer);
  }, [day, index, last, speed, playing]);
  function jump(n: number) { play(false); seek(n); }
  useEffect(()=>{
    const key = (e:KeyboardEvent) => {
      if(e.target instanceof Element && e.target.closest('input,select,textarea,button,svg,summary,a,[contenteditable]'))return;
      if(e.code==='Space'){e.preventDefault();play(v=>!v);}
      if(e.key==='ArrowLeft')jump(Math.max(0,index-1));
      if(e.key==='ArrowRight')jump(Math.min(last,index+1));
    };
    window.addEventListener('keydown',key);
    return ()=>window.removeEventListener('keydown',key);
  },[index,last]);
  return <>
    <div className="md-title"><h3>{day.symbol} · {day.day} · {isIndex ? 'index points' : day.currency}</h3>
      <a download href={'/research/api/markets/history/' + day.id + '/candles.csv'}>Export M1 CSV</a>
    </div>
    {isIndex && <p>Reference only · volume combines index constituents. Paper positions are disabled.</p>}
    {recorded&&<div className="md-readout">
      <strong>Observed quote #{recorded.seq}</strong>
      <span>Bid {price(recorded.bid,day.scale)} × {recorded.buy_qty??'—'}</span>
      <span>Ask {price(recorded.ask,day.scale)} × {recorded.sell_qty??'—'}</span>
      <span>Received {stamp(day.venue,recorded.received,true)} · lag {recorded.received-recorded.observed} ms</span>
    </div>}
    {ask != null && <div className="md-readout">
      <strong>Last quote · {stamp(day.venue,day.bars[index][0])} UTC minute</strong>
      <span>Bid {price(bid,day.scale)}</span><span>Ask {price(ask,day.scale)}</span>
      <span>Spread {price(ask-bid,day.scale)}</span><span>{day.bars[index][5]} quotes</span>
    </div>}
    <p>{day.provider} · {day.basis} · {day.bars.length} bars · {ask != null
      ? '13:00–14:00 UTC only. Chart uses bid prices. No receipt timestamps.'
      : day.missing + ' missing minutes through the source cutoff.'}
      {' '}Amber lines mark gaps. Playback pauses at gaps.</p>
    {day.venue!=='FX'&&day.basis==='TRADE'&&<button disabled={busy} onClick={()=>run(async()=>{
      if(adjusted)replace(undefined);
      else replace(await api.get<Day>(root+'/adjust/'+day.id+'?through='+(Date.now()-1000)));
    })}>{adjusted?'Return to raw prices':'View split-adjusted prices'}</button>}
    {error&&<p role="alert">{error}</p>}
    {!adjusted&&day.venue!=='FX'&&day.basis==='TRADE'&&<button disabled={busy} onClick={()=>run(async()=>{
      play(false);replace(await api.get<Day>(root+'/adjust/'+day.id+'?total=true&through='+(Date.now()-1000)));
    })}>Include cited dividends and rights</button>}
    {adjusted&&<p>{adjusted.basis} · retrospective through today. This view can contain future events. Study entry disabled.</p>}
    <button aria-pressed={split} onClick={()=>link(!split)}>Linked timeframes</button>
    <div style={{display:'grid',gridTemplateColumns:split?'repeat(auto-fit,minmax(min(100%,32rem),1fr))':'minmax(0,1fr)',gap:12}}>
    <Chart key={adjusted?'adjusted':'raw'} day={adjusted?{...adjusted,id:day.id+'.'+adjusted.basis}:day} index={index} />
    {split&&<Chart key={'linked'+day.id+(adjusted?.basis??'raw')} pane="linked" day={adjusted?{...adjusted,id:day.id+'.'+adjusted.basis}:day} index={index}/>}
    </div>
    <input className="md-seek" aria-label="Replay M1 bars" type="range" min={0} max={last} value={index}
      onChange={(e) => jump(Number(e.target.value))} />
    <div className="md-inline">
      <button onClick={() => jump(0)}>First</button>
      <button disabled={!index} onClick={() => jump(index-1)}>Back</button>
      <button disabled={index === last} onClick={() => play(!playing)}>{playing ? 'Pause' : 'Play'}</button>
      <button disabled={index === last} onClick={() => jump(index+1)}>Next</button>
      <button onClick={() => jump(last)}>Last</button>
      <select aria-label="Replay speed" value={speed} onChange={(e) => setSpeed(e.target.value)}>
        <option value="1000">1 bar/s</option><option value="500">2 bars/s</option><option value="200">5 bars/s</option>
      </select>
      <span>{index + 1} / {last + 1}</span>
    </div>
    <small>Source digest · {day.id}</small>
    {!adjusted&&day.venue!=='FX'&&day.basis==='TRADE'&&<ReplayRule day={day} index={index} pause={()=>play(false)}/>}
    {!adjusted&&!isIndex&&<>
      {ask == null && <Studies day={day} index={index} pause={() => play(false)} jump={jump} />}
      <Assistant day={day} index={index} pause={()=>play(false)}/>
    </>}
  </>;
}

export function History({ scope, recording }: { scope: Scope; recording?: string }) {
  const { venue, symbol, provider } = scope;
  const [date, setDate] = useState(() => new Date(Date.now() + (venue !== 'FX' ? 19800000 : 0)).toISOString().slice(0,10));
  const [file, setFile] = useState<File>();
  const [day, show] = useState<Day & {attempts?:string[]}>();
  const [epoch, refresh] = useState(0);
  const [before, cursor] = useState<number>();
  const query = new URLSearchParams({ venue, symbol });
  if (before) query.set('before', String(before));
  const catalog = useData<CatalogItem[]>(root + '/history?' + query, epoch);
  const { busy, error, run } = useAction();
  const load = (kind: 'csv' | 'provider' | 'automatic' | 'recording') => run(async () => {
    const input = { venue, symbol, day: date };
    if (kind === 'csv' && (!file || file.size > 240000)) throw Error('Choose a CSV up to 240 KB.');
    const extra = kind==='automatic'?{priority:policy(venue).daily.filter(p=>!mt5Disabled||p!=='MT5')}:kind === 'csv' ? { csv_text: await file!.text() } : kind === 'recording' ? { session: recording } : {};
    show(undefined);
    show(await api.post<Day>(root + '/history/' + kind, { ...input, ...extra }));
    cursor(undefined); refresh((e) => e + 1);
  });
  const rows = catalog?.data ?? [];
  return <section>
    <h3>History and replay · {symbol}</h3>
    <p>{venue !== 'FX' ? '09:15–15:30 IST · regular weekday cash session' : 'UTC calendar day · saved sessions show their price basis · CSV uses midpoints'}
      {' '}· completed minutes only. CSV columns in order are time,open,high,low,close,volume.
      Use ISO timestamps with offsets, sorted by minute. One instrument per file.</p>
    <fieldset disabled={busy}>
      <div className="md-inline">
        <label>Session date<input type="date" value={date} onChange={(e) => { setDate(e.target.value); show(undefined); }} /></label>
        {!document.querySelector('meta[name="tradeforge-preview"]')&&venue==='FX'&&['MT5','DUKASCOPY'].map(provider=><button key={provider} disabled={!date}
          onClick={()=>run(async()=>{
            show(undefined);show(await api.post<Day>(root+'/bridge?provider='+provider,{venue,symbol,day:date}));
            cursor(undefined);refresh(v=>v+1);
          })}>Use saved {provider}</button>)}
        {!document.querySelector('meta[name="tradeforge-preview"]')&&<button disabled={!date} onClick={()=>load('automatic')}>Fetch with fallback</button>}
        <button disabled={!provider.configured || !date} onClick={() => load('provider')}>Fetch provider history</button>
        <button disabled={!recording || !date} onClick={() => load('recording')}>Use stopped recording</button>
      </div>
      <div className="md-inline">
        <label className="md-grow">Local M1 file<input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0])} /></label>
        <button disabled={!file || !date} onClick={() => load('csv')}>Import CSV for {symbol}</button>
      </div>
      <div className="md-inline">
        <label className="md-grow">Saved sessions
          <select value="" onChange={(e) => {
            const id = e.target.value;
            if (id) void run(async () => {
              show(undefined);
              const opened = await api.get<Day>(root + '/history/' + id);
              setDate(opened.day); show(opened);
            });
          }}>
            <option value="">Select from {rows.length} sessions</option>
            {rows.map((r) => <option key={r.id} value={r.id}>{r.day} · {r.provider} · {r.basis} · {r.count} bars · {r.id.slice(0,8)}</option>)}
          </select>
        </label>
        {rows.length === 50 && <button onClick={() => cursor(rows[49].cursor)}>Older</button>}
        {before && <button onClick={() => cursor(undefined)}>Newest</button>}
      </div>
    </fieldset>
    {busy && <p role="status">Reading session…</p>}
    {(error || catalog?.error) && <p role="alert">{error || catalog?.error}</p>}
    {!!day?.attempts?.length&&<p role="status">{day.attempts.join(' · ')} · Using {day.provider}</p>}
    {day?.provider==='YAHOO'&&<p>Yahoo OHLC rounded to the nearest chart point. Check the session for gaps before testing.</p>}
    {day?.quarantined&&<p role="alert">Provider conflict. Compare both originals and review the selected revision in Portfolio.</p>}
    {day && !day.quarantined && <Session key={day.id} day={day} />}
  </section>;
}
