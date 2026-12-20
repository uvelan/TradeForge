import {useEffect,useMemo,useRef,useState} from 'react';
import {Pause,Play,RotateCcw,StepBack,StepForward,SkipForward,MessagesSquare} from 'lucide-react';
import {PriceView,type Overlay} from './PriceView';
import {time} from './agentEvidence';
import type {Bar} from './markets/model';
import {cash,exitLabels,isPair,isPooled,usesScreen,lossReason,minute,pairLabels,price,timeline,type Book,type Frame,type Session,type Settings} from './replayTrades';

const tint=(n:number)=>n>0?'SHADOW_WIN':n<0?'SHADOW_LOSS':'';
type Props={s:Session;bars:Bar[];ledger:Book;settings:Settings;horizon:number};
function chartData(s:Session,bars:Bar[],frame:Frame,ledger:Book,horizon:number){
  const {bar,phase}=frame;
  let start=bar;
  // Keep synthetic charts anchored to the first complete ATR window of each
  // contiguous segment. PricePlot handles the visible window and pan controls.
  while(start>0&&bars[start][0]-bars[start-1][0]===minute)start--;
  const slice=bars.slice(start,bar+1);
  const prices=slice.map(([time,o,h,l,c])=>({time,open:o/s.scale,high:h/s.scale,low:l/s.scale,close:c/s.scale,partial:false}));
  const trade=ledger.trades[frame.open??frame.closed-1];
  const early=trade?.reason&&trade.reason!=='time';
  if(phase==='Entry'||(phase==='Exit'&&early)){
    const p=(phase==='Entry'?trade.entry:trade.exit)/s.scale;
    prices.push({time:frame.at,open:p,high:p,low:p,close:p,partial:true});
  }
  const overlays:Overlay[]=[];
  if(s.venue!=='FX'&&!isPair(s.variant)){
    for(const size of [5,6])overlays.push({label:'Prior SMA '+size,color:size===5?'#74b6ff':'#f4bc6c',
      values:prices.map((_,i)=>i<size?null:slice.slice(i-size,i).reduce((v,b)=>v+b[4],0)/size/s.scale)});
  }
  if(trade&&trade.at>=prices[0].time){
    overlays.push({label:'Entry',color:'#53dac1',markers:true,values:prices.map(b=>b.time===trade.at?trade.entry/s.scale:null)});
    if(frame.open==null)overlays.push({label:'Exit',color:'#ff98ab',markers:true,
      values:prices.map(b=>b.time===trade.end-(early?0:minute)?trade.exit/s.scale:null)});
  }
  const signal=frame.signal??trade?.at;
  const pair=signal==null?undefined:s.signals.find(e=>e.at===signal)?.pair;
  if(pair&&signal!=null){
    overlays.push({label:'Breakout level',color:'#74b6ff',values:prices.map(b=>b.time>=signal-minute?pair.edge/s.scale:null)});
  }else if(s.venue==='FX'&&signal!=null){
    const i=slice.findIndex(b=>b[0]===signal-minute);
    if(i>=2){
      const bull=slice[i][3]>slice[i-2][2];
      const levels=[slice[i-2][bull?2:3],slice[i][bull?3:2]];
      levels.forEach((level,j)=>overlays.push({label:j?'Third candle boundary':'First candle boundary',color:'#74b6ff',
        values:prices.map((_,k)=>k>=i-2&&k<=i+horizon?level/s.scale:null)}));
    }
  }
  return {bars:prices,overlays,marks:signal==null?[]:[{time:signal-minute,label:'Signal candle'}]};
}

function noPairEntries(s:Session){
  if(!s.checks||!isPair(s.variant))return 'Insufficient history for this pair.';
  const r=s[s.variant]!.rejected;
  if(usesScreen(s.variant)&&!s[s.variant]?.available)return 'This replay needs saved sector prices and five prior volume sessions for this listing.';
  if(isPooled(s.variant)){
    const filters:Record<string,string>={model_skip:'Model declined',session_gap:'Incomplete history',volume:'Missing volume',late:'Late entry',
      vwap:'Below VWAP',pullback:'No pullback',hours:'Outside overlap',quote_gap:'Missing quote or history',
      entry_impulse:'5m move below charges',quiet:'Low range',impulse:'Weak or stretched move',duplicate:'Merged signals',conflict:'Conflicting signals',
      sector_gap:'Sector data gap',sector_weak:'Lagged sector',volume_gap:'Incomplete reference volume',
      low_rvol:'Low relative volume',liquidity:'Low turnover or capacity',half_clearance:'Breakout below half of charges',clearance:'Breakout below charges',
      reward:'Net reward below minimum',reward_history:'Incomplete reward history',
      local_trend:'M15 and H1 alignment missing',vwap_extended:'Too far above VWAP',
      agreement:'Too few agreeing frames',paused:'Entry pause'};
    const counts=Object.entries(filters).filter(([k])=>r[k]).map(([k,v])=>v+' ('+r[k]+')');
    return 'No eligible entry · '+(counts.length?counts.join(' · '):'See Full session P&L for the filter breakdown.');
  }
  const reasons=[
    r.bias&&(s.venue==='FX'?'Flat higher candle':'No upward trend')+' ('+r.bias+')',
    r.trigger&&'Weak or opposing candle ('+r.trigger+')',
    r.edge&&'No breakout in the required direction ('+r.edge+')',
    r.agreement&&'Too few agreeing timeframes ('+r.agreement+')',
    r.cost&&'Range too small for charges ('+r.cost+')'
  ].filter(Boolean);
  return 'No eligible entries · '+reasons.join(' · ');
}

export function TradePlayback({s,bars,ledger,settings,horizon}:Props){
  const frames=useMemo(()=>timeline(s,bars,ledger,settings,horizon),[s,bars,ledger,settings,horizon]);
  const [index,seek]=useState(()=>Math.max(0,frames.findIndex(f=>f.phase==='Signal'||(s.variant==='model'&&f.phase==='Skip'))));
  const [until,run]=useState<number>(),[speed,rate]=useState(1);
  const log=useRef<HTMLDivElement>(null);
  const playing=until!=null&&index<until;
  useEffect(()=>{
    if(!playing)return;
    const timer=window.setTimeout(()=>seek(index+1),1200/speed);
    return ()=>window.clearTimeout(timer);
  },[playing,index,speed]);
  useEffect(()=>{if(log.current)log.current.scrollTop=log.current.scrollHeight},[index]);
  if(!frames.length)return <p role="alert">The saved bars and signals do not match. Refresh the replay.</p>;
  const fx=s.venue==='FX',zone=fx?'UTC':'IST',clock=(at:number)=>time(at+(fx?0:19800000)).slice(11,16);
  const money=(v:number)=>cash(v,fx),frame=frames[index],last=frames.length-1;
  const current=frame.open!=null?ledger.trades[frame.open]:undefined;
  const closed=ledger.trades.slice(0,frame.closed);
  const balance=closed.at(-1)?.balance??settings.capital;
  const nextSignal=frames.findIndex((f,i)=>i>index&&f.phase==='Signal');
  const nextExit=frames.findIndex((f,i)=>i>index&&f.phase==='Exit');
  const stopped=s.pausedAt!=null&&frame.at>=s.pausedAt;
  const blockedReason=stopped?'Entry pause · two consecutive net losses on this listing. Playback can continue.':
    index===last?'Session complete. Choose Replay to start again.':
    !s.signals.length&&isPair(s.variant)?noPairEntries(s):
    !s.signals.length&&(s.variant==='selective'||s.variant==='refined')?'No eligible entries. '+(s[s.variant]?.rejected.cost??0)+' setups failed the cost check. See Full session P&L for all filters.':
    !s.signals.length?'No signals on the available bars. Play through the price history or select another instrument.':
    !ledger.trades.length?'No trades qualify. Check skipped signals in the feed and review quantity, capital and costs.':
    nextExit<0?'No more exits in this session.':nextSignal<0?'No more signals in this session.':'';
  const messages=frames.slice(0,index+1).filter((f,i)=>f.phase!=='Scan'||i===index||i===0).slice(-40);
  const chart=chartData(s,bars,frame,ledger,horizon);
  function jump(i:number){run(undefined);seek(i)}
  function replay(at:number){
    jump(frames.findIndex(f=>f.phase==='Signal'&&f.at===at));
    log.current?.closest('.ag-player')?.scrollIntoView({block:'start'});
  }
  const stats=[
    ['Starting capital',settings.capital],['Invested now',current?.invested??0],['Open P&L',frame.unrealized],
    ['Realized P&L',balance-settings.capital],['Balance',balance],['Equity',balance+frame.unrealized]
  ] as const;
  return <>
    <div className="ag-panel ag-player">
      <div className="ag-line">
        <div className="ag-tools">
          <button className="ag-play" onClick={()=>{
            if(playing)run(undefined);
            else{if(index===last)seek(0);run(last)}
          }}>{playing?<Pause size={15}/>:<Play size={15}/>}{playing?'Pause':index===last?'Replay':'Play'}</button>
          <button onClick={()=>jump(0)} title="Restart session" aria-label="Restart session"><RotateCcw size={15}/></button>
          <button disabled={index===0} onClick={()=>jump(index-1)} title={index?'Step back':'First candle reached'} aria-label="Step back"><StepBack size={15}/></button>
          <button disabled={index===last} title={index===last?blockedReason:'Advance one event'} onClick={()=>jump(index+1)}><StepForward size={15}/>Step</button>
          <button disabled={nextSignal<0} title={nextSignal<0?'No later signal':'Jump to the next signal'} onClick={()=>jump(nextSignal)}>Next signal</button>
          <button disabled={nextExit<0} title={nextExit<0?blockedReason:'Pause after the next exit'} onClick={()=>run(nextExit)}>Play to exit</button>
          <button disabled={index===last} title={index===last?blockedReason:'Jump to the final candle'} onClick={()=>jump(last)}><SkipForward size={15}/>End</button>
          <select aria-label="Playback speed" value={speed} onChange={e=>rate(+e.target.value)}>
            {[0.5,1,2,5,10,20].map(n=><option key={n} value={n}>{n}×</option>)}
          </select>
        </div>
        <strong data-phase={frame.phase}>{clock(frame.at)} {zone} · {index===last?'Complete':frame.phase}</strong>
      </div>
      <input type="range" aria-label="Session timeline" min={0} max={last} value={index}
        style={{backgroundSize:(last?100*index/last:100)+'% 5px, 100% 5px'}}
        aria-valuetext={clock(frame.at)+' '+zone+' · '+frame.phase} onChange={e=>jump(+e.target.value)}/>
      {blockedReason&&<p className="ag-guidance" role="status">{blockedReason}</p>}
      <dl className="ag-account">{stats.map(([name,v],i)=><div key={name}><dt>{name}</dt>
        <dd data-outcome={i===2||i===3?tint(v):''}>{money(v)}</dd></div>)}</dl>
      <div className="ag-stage">
        <div className="ag-chart">
          <PriceView sourceFallback {...chart} scope={'agentReplay.'+s.venue+'.'+s.symbol} format={clock}
            digits={Math.log10(s.scale)} label={s.symbol+' · M1 '+s.basis.toLowerCase()+' · '+zone}/>
          <div className="ag-line ag-key"><span className="ag-source-key"><i/>{isPair(s.variant)?'Breakout level':fx?'Gap boundaries':'Prior SMA 5'}{!fx&&!isPair(s.variant)&&<> · <i/>Prior SMA 6</>} · Signal candle · <i/>Entry · <i/>Exit</span>
            <span className="ag-box-key">Synthetic prices · Switch to candles or line for signals and fills</span>
            <span>{frame.bar+1} / {bars.length} closed bars</span></div>
          <div className="ag-position">
            {current?<><strong>{current.side==='BUY'?'Long':'Short'} · {settings.quantity.toLocaleString('en-US')} at {price(current.entry,s)}</strong>
              <span>Time limit {clock(current.at+horizon*minute)} {zone} · Free funds {money(balance-current.invested-current.reserve)}</span></>:
            <><strong>{index===last?'Session complete':'No open position'}</strong>
              <span>{closed.length} closed · {index===last?money(balance-settings.capital)+' realized':frame.phase==='Signal'?'Checking position and funds':frame.phase==='Size'?'Waiting for next open':frame.phase==='Exit'?exitLabels[closed.at(-1)?.reason??'time']:'Watching completed candles'}</span></>}
          </div>
        </div>
        <div className="ag-conversation">
          <h2><MessagesSquare size={17}/>Agent feed</h2>
          <div role="log" tabIndex={0} aria-label="Replay messages" ref={log}>
            {messages.map(m=><div key={m.at+'-'+m.phase} data-phase={m.phase}>
              <div className="ag-line"><b>{m.phase==='Signal'?(isPair(s.variant)?pairLabels[s.variant]:fx?'Fair value gap':'Cash trend'):m.phase}</b>
                <time>{clock(m.at)} {zone}</time></div>
              {m.text}
            </div>)}
          </div>
        </div>
      </div>
    </div>
    <details className="ag-panel ag-trades">
      <summary>Closed trades · {closed.length} · Realized P&L {money(balance-settings.capital)}</summary>
      {!closed.length?<p>{nextExit<0?'No trades closed with these settings.':'Use Play to exit to follow the first trade through settlement.'}</p>:<>
        <p>Choose a trade to replay its signal. Times in {zone}.</p>
        <div className="ag-ledger"><table><thead><tr>{['Trade','Side','Quantity','Entry','Invested','Exit','Gross','Cost','Net P&L','Balance','Outcome'].map(k=><th key={k}>{k}</th>)}</tr></thead>
          <tbody>{closed.slice().reverse().map((t,i)=><tr key={t.at}>
            <td><button onClick={()=>replay(t.at)}><Play size={12}/>#{closed.length-i}</button></td>
            <td data-side={t.side}>{t.side}</td><td>{settings.quantity}</td><td>{clock(t.at)} · {price(t.entry,s)}</td>
            <td>{money(t.invested)}</td><td>{clock(t.end)} · {price(t.exit,s)}</td>
            <td data-outcome={tint(t.gross)}>{money(t.gross)}</td><td>{money(t.cost)}</td>
            <td data-outcome={tint(t.net)}>{money(t.net)}</td><td>{money(t.balance)}</td>
            <td>{t.reason&&exitLabels[t.reason]+' · '}{lossReason(s,bars,t)}</td>
          </tr>)}</tbody></table></div>
      </>}
    </details>
  </>;
}
