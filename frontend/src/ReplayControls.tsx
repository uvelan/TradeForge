import {replayAvailability,replayTime} from './replayClock';
import {Input, SelectControl} from './FormControls';
import {useEffect, useState, useRef} from 'react';
import {markNormalizedCandles, normalizeCandles} from './candleSeriesSync';
import type {Candle, CandleResponse} from './types';

export function closedCandles(data: CandleResponse): Candle[] {
  return data.latest_unconfirmed ? data.candles.slice(0, -1) : data.candles.slice();
}

type VisibilityIndex = {
  normalized: Candle[];
  times: number[];
  monotonic: boolean;
  maxStep: number;
  strictPrefixByStep: Map<number, { cutoffs: number[] }>;
};

const visibilityIndexCache = new WeakMap<readonly Candle[], VisibilityIndex>();

function getVisibilityIndex(candles: readonly Candle[]): VisibilityIndex {
  let cached = visibilityIndexCache.get(candles);
  if (cached) return cached;
  const normalized = normalizeCandles(candles);
  const times = normalized.map(bar => bar.time);
  let hasExplicitAvailable = false;
  let maxAvailable = -Infinity;
  let availableMonotonic = true;
  for (const bar of normalized) {
    if (bar.available_at !== undefined) {
      hasExplicitAvailable = true;
      if (bar.available_at < maxAvailable) {
        availableMonotonic = false;
        break;
      }
      maxAvailable = bar.available_at;
    }
  }
  cached = {
    normalized,
    times,
    monotonic: !hasExplicitAvailable || availableMonotonic,
    maxStep: 0,
    strictPrefixByStep: new Map(),
  };
  visibilityIndexCache.set(candles, cached);
  return cached;
}

function stepCutoffs(index: VisibilityIndex, step: number): number[] | undefined {
  if (!index.monotonic) return undefined;
  const cached = index.strictPrefixByStep.get(step);
  if (cached) return cached.cutoffs;
  const cutoffs = new Array<number>(index.normalized.length);
  let prev = -Infinity;
  for (let i = 0; i < index.normalized.length; i++) {
    const bar = index.normalized[i];
    const cutoff = bar.available_at ?? bar.time + step;
    if (cutoff < prev) {
      index.strictPrefixByStep.set(step, { cutoffs: [] });
      return undefined;
    }
    prev = cutoff;
    cutoffs[i] = cutoff;
  }
  index.strictPrefixByStep.set(step, { cutoffs });
  return cutoffs;
}

export function visibleAt(candles: Candle[], cutoff: number, step: number): Candle[] {
  if (!candles.length) return candles;
  const index = getVisibilityIndex(candles);
  const cutoffs = stepCutoffs(index, step);
  if (cutoffs && cutoffs.length === index.normalized.length) {
    let lo = 0;
    let hi = cutoffs.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (cutoffs[mid] <= cutoff) lo = mid + 1;
      else hi = mid;
    }
    const sliced = lo === index.normalized.length ? index.normalized : index.normalized.slice(0, lo);
    return markNormalizedCandles(sliced);
  }
  return markNormalizedCandles(index.normalized.filter(bar => (bar.available_at ?? bar.time + step) <= cutoff));
}

export function ReplayControls({candles,cutoffs,utcCutoffs,brokerClock=false,index,onSeek,onExit,step,initialBookmarks,onCheckpoint,jumps=[],pauseRequested=false,active=true}: {
  brokerClock?:boolean; active?:boolean; pauseRequested?:boolean; candles:Candle[]; cutoffs?:number[]; utcCutoffs?:(number|null)[]; index:number; onSeek:(index:number)=>void; onExit?:()=>void; step:number; initialBookmarks?:number[]; onCheckpoint?:(index:number,bookmarks:number[])=>Promise<void>;
  jumps?:{label:string;time:number}[];
}) {
  const [playing,setPlaying] = useState(false);

  const [clock,setClock]=useState<'bars'|'elapsed'>('bars');
  const anchor=useRef<{wall:number;market:number}|null>(null);
  const [speed,setSpeed] = useState(1);
  const [jump,setJump] = useState('');
  const [jumpError,setJumpError] = useState('');
  const [bookmarks,setBookmarks] = useState<number[]>(initialBookmarks??[]);
  const [checkpointStatus,setCheckpointStatus]=useState("");
  const [saving,setSaving]=useState(false);
  const count = cutoffs?.length ?? candles.length;
  const last = count - 1;
  const seek = (next:number) => {setPlaying(false);onSeek(Math.max(0,Math.min(last,next)));};
  useEffect(()=>{
    if (!active || pauseRequested || !playing || index>=last) {
      anchor.current=null;
      if(playing)setPlaying(false);
      return;
    }
    if(clock==='bars'){
      const timer=window.setTimeout(()=>onSeek(index+1),750/speed);
      return ()=>window.clearTimeout(timer);
    }
    const timeAt=(i:number)=>cutoffs?.[i]??candles[i].available_at??candles[i].time+step;
    const origin=anchor.current??{wall:performance.now(),market:timeAt(index)};
    anchor.current=origin;
    let timer:number;
    function schedule(){
      const now=origin.market+(performance.now()-origin.wall)*speed/1000;
      let due=index;
      while(due<last && timeAt(due+1)<=now)due++;
      if(due>index){onSeek(due);return;}
      timer=window.setTimeout(schedule,Math.min(2_000_000_000,Math.ceil((timeAt(index+1)-now)*1000/speed)));
    }
    schedule();
    return ()=>window.clearTimeout(timer);
  },[active,pauseRequested,playing,index,last,speed,onSeek,clock,cutoffs,candles,step]);
  useEffect(()=>{
    if(!active)return;
    function shortcut(event:KeyboardEvent) {
      if (event.repeat || event.defaultPrevented || (event.target instanceof Element &&
        event.target.closest('input,textarea,select,button,summary,[contenteditable],dialog,[role="dialog"],[role="separator"]'))) return;
      if (event.code==='Space' && index<last) {event.preventDefault();setPlaying(value=>!value);}
      if (event.shiftKey && ['ArrowRight','ArrowLeft'].includes(event.key)) {
        event.preventDefault();
        onSeek(Math.max(0,Math.min(last,index+(event.key==='ArrowRight'?1:-1))));
        setPlaying(false);
      }
    }
    window.addEventListener('keydown',shortcut);
    return ()=>window.removeEventListener('keydown',shortcut);
  },[active,index,last,onSeek]);
  const canBookmark = Number.isInteger(index)&&index>=0&&index<=last;
  const cutoff = cutoffs ? cutoffs[index] : candles[index] && (candles[index].available_at ?? candles[index].time+step);
  const positionTime=(i:number)=>{
    const native=cutoffs?.[i]??candles[i]?.time;
    if(native===undefined)return 'Position unavailable';
    if(cutoffs&&brokerClock){
      const utc=utcCutoffs?.[i];
      return utc==null?replayTime(undefined,native,true):new Date(utc*1000).toISOString();
    }
    return brokerClock?replayTime(candles[i],native,true):new Date(native*1000).toISOString();
  };
  const quickInstant=replayAvailability(candles[index],step,brokerClock);
  const verified=brokerClock&&(cutoffs?utcCutoffs?.some(t=>t!=null):candles.some(b=>replayAvailability(b,step,true)!=null));
  function positionAt(time:number){
    if (!cutoffs) return visibleAt(candles,time,step).length-1;
    for (let cursor=cutoffs.length-1;cursor>=0;cursor--) if (cutoffs[cursor]<=time) return cursor;
    return -1;
  }
  return <div className="research-controls" role="region" aria-label="Historical replay">
    {onExit && <button className="small-tool" onClick={onExit}>Exit replay</button>}
    <button className="small-tool" disabled={index===0} onClick={()=>seek(0)}>Restart</button>
    <button className="small-tool" disabled={index===0} onClick={()=>seek(index-1)}>Previous candle</button>
    <button className="small-tool" disabled={index>=last} onClick={()=>setPlaying(index<last&&!playing)}>{playing&&index<last?'Pause':'Play'}</button>
    <button className="small-tool" disabled={index>=last} onClick={()=>seek(index+1)}>Next candle</button>
    <button className="small-tool" disabled={index>=last} onClick={()=>seek(last)}>Last candle</button>
    <label>Playback clock <SelectControl value={clock} onChange={event=>{
      setPlaying(false);setClock(event.target.value==='elapsed'?'elapsed':'bars');
    }}><option value="bars">Step by observation</option><option value="elapsed">Elapsed market time</option></SelectControl></label>
    <label>Speed <SelectControl value={speed} onChange={event=>{if(clock==='elapsed')setPlaying(false);setSpeed(Number(event.target.value));}}>{[0.5,1,2,5,10].map(rate=><option key={rate}>{rate}</option>)}</SelectControl></label>
    <label className="replay-seek">Replay timeline <Input type="range" min={0} max={last} value={index} onChange={event=>seek(Number(event.target.value))}/></label>
    <output>{index+1} / {count} {cutoff!==undefined&&(brokerClock?(cutoffs?positionTime(index):quickInstant==null?replayTime(undefined,cutoff,true):new Date(quickInstant*1000).toISOString()):new Date(cutoff*1000).toISOString())}</output>
    {cutoffs && index===last && count>candles.length && <span>End of the requested range</span>}
    <label>{brokerClock&&!verified?'Jump to broker time':'Jump to UTC'} <Input type="datetime-local" value={jump} onChange={event=>{setJump(event.target.value);setJumpError('');}}/></label>
    <button className="small-tool" disabled={!jump} onClick={()=>{
      const upto=Date.parse(jump+'Z')/1000;
      if(!Number.isFinite(upto))return;
      const position=verified&&cutoffs?cutoffs.reduce((last,_t,i)=>{const t=utcCutoffs?.[i];return t!=null&&t<=upto?i:last;},-1):verified?candles.reduce((last,b,i)=>{
        const t=replayAvailability(b,step,true);return t!=null&&t<=upto?i:last;
      },-1):positionAt(upto);
      if(position>=0)seek(position);
      else setJumpError('No completed candle is available at that time.');
    }}>Seek</button>
    {jumpError&&<span role="alert">{jumpError}</span>}
    {jumps.length>0&&<label>Jump to event <SelectControl value="" onChange={event=>{
      if(event.target.value){const item=jumps[Number(event.target.value)];seek(positionAt(item.time));}
    }}><option value="">Choose event</option>{jumps.map((item,itemIndex)=>{
      const position=positionAt(item.time);
      return <option key={item.label} value={itemIndex} disabled={position<0}>{item.label}</option>;
    })}</SelectControl></label>}
    {onCheckpoint&&<button className="small-tool" disabled={saving} onClick={()=>{
      setSaving(true);setCheckpointStatus('');
      void onCheckpoint(index,bookmarks).then(()=>setCheckpointStatus('Replay position saved'))
        .catch(reason=>setCheckpointStatus(reason.message)).finally(()=>setSaving(false));
    }}>Save replay position</button>}
    {checkpointStatus&&<span role="status">{checkpointStatus}</span>}
    <button className="small-tool" disabled={!canBookmark||bookmarks.includes(index)||bookmarks.length>=50}
      onClick={()=>setBookmarks(current=>!canBookmark||current.includes(index)||current.length>=50
        ?current:[...current,index].sort((a,b)=>a-b))}>Bookmark candle</button>
    {bookmarks.length>0&&<label>Bookmarks <SelectControl value="" onChange={event=>{if(event.target.value)seek(Number(event.target.value)-1);}}>
      <option value="">Choose candle</option>{bookmarks.map(value=><option key={value} value={value+1}>{positionTime(value)}</option>)}
    </SelectControl></label>}
  </div>;
}
