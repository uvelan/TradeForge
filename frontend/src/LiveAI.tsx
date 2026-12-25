import {useEffect,useRef,useState} from 'react';
import {Activity,ChevronRight,Pause,Play,RefreshCw} from 'lucide-react';
import {api} from './api';
import {time,words} from './agentEvidence';
import './liveAI.css';

type Route={
  path:number[];state:string;momentum_end:number;momentum?:number;buy?:boolean;
  zone?:string;lower?:number;upper?:number;confirmed?:number;expires?:number;trigger?:number;
  score?:number;strategy?:string;selected?:boolean;decision?:string;floor?:number;raw_score?:number;filter?:string;
};
type Market={symbol:string;model:string;bid:number;ask:number;at:number;cutoff:number;eligible:boolean;routes:Route[]};
type Trade={state:string;entry?:number;stop?:number;target?:number;mark?:number;exit?:number;
  filled_ms?:number;closed_ms?:number;net_r?:number};
type Event=Route&{decided_ms:number;symbol:string;model:string;cutoff:number;trade?:Trade};
type Shadow={status:string;session_ms?:number;updated_ms?:number;history_sessions?:number;
  latest?:Trade&{hour:number;side?:number;lower?:number;upper?:number;level?:number;crt?:number;
    expected_sweep?:string|null;actual_sweep?:string;sweep_boundary?:number;sweep_bid?:number;
    eur_move?:number;gbp_move?:number;eur_distance?:number;gbp_distance?:number;
    pace1?:number;pace5?:number;pace10?:number;required_pace?:number;fill_required_pace?:number;
    needed_points?:number;break_target?:number;pace_ratio?:number;
    history_count?:number;history_pool?:number;history_hits?:number;history_stops?:number;
    history_rate?:number;clock_rate?:number;history_stress?:number;history_verdict?:string;
    smt_source?:string;wick?:boolean;origin_ms?:number;raid_ms?:number;
    signal_ms?:number;filter?:string;primary_ref?:number;peer_ref?:number;primary_extreme?:number;peer_extreme?:number};
  studies?:{feed:string;passed:boolean;trades:number;net_r:number;stress_r:number;qualified:number;targets?:number}[]};
type Comparison={status:string;updated_ms:number;ready:number;setups:number;
  review_start_ms?:number;diagnostic_only?:boolean;order_authority?:boolean;
  rejections?:{source:string;at:number;close_ms:number|null;symbol:string;reason:string;detail:string}[];
  reviewers:Record<string,{count:number;approvals:number;errors:number;latency_ms:number|null}>;
  rows:{arm:'A'|'B'|'C'|'D'|'E'|'F';attempts:number;fills:number;pending:number;open:number;closed:number;
    wins:number;net_cents:number;drawdown_cents:number;
    latest:{symbol:string;status:string;reason:string|null;at:number}|null}[]};
type RejectedWatch={status:string;updated_ms:number;order_authority:boolean;diagnostic_only:boolean;
  tp:number;sl:number;open:number;net_cents:number;liquidation_cents:number;realized_cents:number;
  paper_status:string;paper_ms:number;
  paper:{arm:Comparison['rows'][number]['arm'];open:number;closed:number;realized_cents:number;floating_cents:number|null;net_cents:number|null}[];
  rows:{symbol:string;side:string;entry_ms:number;entry:number;sl:number;tp:number;outcome:string;
    mark_ms:number;mark:number;exit:number|null;net_cents:number}[]};
type Snapshot={status:string;now:number;scan_ms?:number;updated_ms?:number;end_ms?:number;comparison?:Comparison|null;rejected?:RejectedWatch|null;
  scans:number;open:number;fills:number;pending:number;markets:Market[];decisions:Event[];
  order_authority:false;diagnostic_only:true;reversal?:Shadow;candidate?:Shadow;structure?:Shadow;momentum?:Shadow;persistence?:Shadow;discovery?:Shadow};

const tf=(m:number)=>m>=60?'H'+m/60:'M'+m;
const path=(r:Route)=>r.path.map(tf).join(' → ');
const clock=(ms:number)=>time(ms).slice(11);
const minute=(m:number)=>clock(m*60000).slice(0,5);
const price=(n?:number)=>n==null?'—':(n/100000).toFixed(5);
const score=(n?:number)=>n==null?'—':(n>0?'+':'')+n.toFixed(4)+'R';
const area=(r:Route)=>r.lower!=null&&r.upper!=null?price(r.lower)+' – '+price(r.upper):'—';

const stages:Record<string,[string,string]>={
  WAIT_MOMENTUM:['Seeking direction','The last three higher candles do not show consistent momentum.'],
  WAIT_CONFIRMATION:['Confirming','Momentum is present. Waiting for a break, sweep or fair value gap on the middle chart.'],
  WAIT_RETEST:['Awaiting retest','Structure is confirmed. The entry candle must touch the area and close back through its midpoint in the direction of momentum.'],
  DATA_GAP:['Incomplete candles','There are missing minutes in this chart combination. The agent requires complete candles.'],
  BIAS_LOST:['Bias lost','A newer higher candle no longer supports the original direction.'],
  INVALIDATED:['Area broken','A candle closed beyond the far edge of the price area.'],
  USED:['Trigger passed','The first rejection already closed. The agent will not reuse it.'],
  CONFLICT:['Conflicting signals','Other qualifying charts point in the opposite direction.'],
  LEFT_ZONE:['Outside area','The quoted price or estimated fill moved outside the permitted range.'],
  NO_CONFIRMATION:['Unconfirmed','The chart evidence no longer matches the proposed entry.'],
  NO_EVIDENCE:['Insufficient data','The model score or comparison threshold is unavailable.'],
  NO_PATTERN:['No entry pattern','The retest completed, but none of the 12 trained patterns fired on the closed entry candle.'],
  OPPOSITE_PATTERN:['Opposite direction','The entry patterns pointed against the confirmed direction.'],
  COST_LIMIT:['Cost limit','Spread and slippage exceed the 15% entry cost limit.'],
  WIDE_SPREAD:['Wide spread','The opening spread exceeded 1.75 times its recent average.'],
  LOW_COVERAGE:['Low coverage','Fewer than 95% of the preceding hour’s minutes have quotes.'],
  TRIGGER_HISTORY:['Trigger unavailable','The entry candle did not meet the history or session requirements.'],
  MISSING_TRIGGER:['Missing quote','A matching opening quote was unavailable for the entry candle.'],
  NO_VOLATILITY:['No usable range','The entry chart has no usable average trading range.'],
  MISSING_FEATURES:['Missing inputs','Required model inputs were incomplete on the entry candle.'],
  MISSING_PEER:['Missing peer data','A comparison market lacked the earlier prices required to score this setup.'],
  RISK_FILTER:['Risk check','The setup failed the execution cost, coverage or holding time check.'],
  BELOW_CUTOFF:['Rejected','The adjusted score is below the saved model cutoff.'],
  BELOW_FLOOR:['Rejected','The adjusted score must exceed the rolling floor.'],
  SESSION_LIMIT:['Session limit','The full holding period would run past the session cutoff.'],
  BUSY:['Position active','This model already has an open or pending order.'],
  STALE:['Stale quote','The quote is too old for entry.'],
  GAP:['Missing exit','An earlier position could not be priced. Further entries are blocked today.'],
  LOSS_LIMIT:['Loss limit','The daily or weekly loss limit has been reached.'],
  ENTRY_LIMIT:['Entry limit','The model has reached its daily entry limit.'],
  COOLDOWN:['Cooling down','The waiting period after the previous trade is still active.'],
  PENDING:['Approved','The charts aligned, the score cleared both thresholds and risk checks passed. A later eligible tick is required for a fill.'],
};

function reason(r:Route):[string,string]{
  if(!r.decision&&r.filter&&stages[r.filter])return stages[r.filter];
  if(!r.decision&&r.state==='READY')return r.score==null
    ?['No model entry','The chart setup completed. No matching model signal cleared the entry filters.']
    :['Not selected','The model selected a different qualifying setup in this scan.'];
  const state=r.decision??r.state;
  return stages[state]??[words(state),'No additional explanation was recorded.'];
}

function priority(r:Route){
  return r.selected?7:r.state==='READY'?6:r.state==='WAIT_RETEST'?5:r.zone?4:
    r.state==='WAIT_CONFIRMATION'?3:r.state==='WAIT_MOMENTUM'?2:1;
}
function leading(m:Market){
  return m.routes.reduce((a,b)=>priority(b)>priority(a)||
    (priority(b)===priority(a)&&Math.abs(b.momentum??0)>Math.abs(a.momentum??0))?b:a);
}

type PanelCooldown={until:number;delay:number};

function useBook(refresh:number,paused:boolean){
  const [data,set]=useState<Snapshot>(),[error,fail]=useState('');
  const comparisonCooldown=useRef<PanelCooldown>({until:0,delay:0});
  const rejectedCooldown=useRef<PanelCooldown>({until:0,delay:0});
  useEffect(()=>{
    if(paused)return;
    let disposed=false;
    let controller:AbortController|null=null;
    let timer:number|undefined;
    let inFlight=false;
    const isHidden=()=>typeof document!=='undefined'&&document.hidden;
    const cancelPending=()=>{
      if(timer!==undefined){clearTimeout(timer);timer=undefined;}
      if(controller){controller.abort();controller=null;}
      inFlight=false;
    };
    const scheduleNext=()=>{
      if(disposed||isHidden())return;
      if(timer!==undefined)clearTimeout(timer);
      timer=window.setTimeout(()=>{timer=undefined;void read();},5000);
    };
    async function fetchDevPanel<T>(url:'/__fx-comparison'|'/__fx-rejected',cooldown:PanelCooldown,signal:AbortSignal):Promise<T|undefined>{
      if(Date.now()<cooldown.until)return undefined;
      const response=await fetch(url,{cache:'no-store',
        signal:AbortSignal.any([signal,AbortSignal.timeout(1500)])});
      if(response.status===404||response.status===403){
        const nextDelay=Math.min(cooldown.delay?cooldown.delay*2:30_000,300_000);
        cooldown.delay=nextDelay;
        cooldown.until=Date.now()+nextDelay;
        return undefined;
      }
      if(!response.ok)return undefined;
      cooldown.delay=0;
      cooldown.until=0;
      return (await response.json()) as T;
    }
    const isRecord=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
    const isValidComparison=(p:unknown):p is Comparison=>{
      if(!isRecord(p))return false;
      if(p.diagnostic_only!==true||p.order_authority!==false||typeof p.status!=='string'||
          !Number.isFinite(p.updated_ms)||!Number.isFinite(p.ready)||!Number.isFinite(p.setups)||
          !isRecord(p.reviewers)||!Array.isArray(p.rows))return false;
      if(p.rows.map(r=>isRecord(r)?r.arm:'').join('')!=='ABCDEF')return false;
      return p.rows.every(r=>isRecord(r)&&Number.isFinite(r.attempts)&&Number.isFinite(r.fills)&&
        Number.isFinite(r.pending)&&Number.isFinite(r.open)&&Number.isFinite(r.closed)&&
        Number.isFinite(r.wins)&&Number.isFinite(r.net_cents)&&Number.isFinite(r.drawdown_cents));
    };
    const isValidRejected=(w:unknown):w is RejectedWatch=>{
      if(!isRecord(w))return false;
      return w.diagnostic_only===true&&w.order_authority===false&&typeof w.status==='string'&&
        Number.isFinite(w.updated_ms)&&Array.isArray(w.rows)&&w.rows.length>0&&
        Array.isArray(w.paper)&&w.paper.map(p=>isRecord(p)?p.arm:'').join('')==='ABCDEF';
    };
    async function read(){
      if(disposed||isHidden()||inFlight)return;
      if(timer!==undefined){clearTimeout(timer);timer=undefined;}
      const runController=new AbortController();
      controller=runController;
      inFlight=true;
      try{
        const result=await api.get<Snapshot>('/markets/agents/live-ai',{
          signal:AbortSignal.any([runController.signal,AbortSignal.timeout(10000)])});
        if(result.order_authority!==false||result.diagnostic_only!==true)throw Error('Unexpected data source');
        // An older desktop API can keep recording open positions during a worker upgrade.
        if(import.meta.env.DEV&&(!result.comparison||!result.rejected)){
          const [comparisonSettled,rejectedSettled]=await Promise.allSettled([
            !result.comparison?fetchDevPanel<Comparison>('/__fx-comparison',comparisonCooldown.current,runController.signal):Promise.resolve(undefined),
            !result.rejected?fetchDevPanel<RejectedWatch>('/__fx-rejected',rejectedCooldown.current,runController.signal):Promise.resolve(undefined),
          ]);
          if(comparisonSettled.status==='fulfilled'&&isValidComparison(comparisonSettled.value)){
            const panel=comparisonSettled.value;
            const referenceNow=Number.isFinite(result.now)?result.now:Date.now();
            if(panel.status!=='STOPPED'&&Math.abs(referenceNow-panel.updated_ms)>30000)panel.status='STALE';
            result.comparison=panel;
          }
          if(rejectedSettled.status==='fulfilled'&&isValidRejected(rejectedSettled.value)){
            result.rejected=rejectedSettled.value;
          }
        }
        if(!runController.signal.aborted&&!disposed){set(result);fail('')}
      }catch(e){
        if(!runController.signal.aborted&&!disposed)fail((e as Error).message)
      }finally{
        if(controller===runController){
          controller=null;
          inFlight=false;
          scheduleNext();
        }
      }
    }
    const onVisibility=()=>{
      if(disposed)return;
      if(isHidden()){
        cancelPending();
      }else if(!inFlight&&timer===undefined){
        void read();
      }
    };
    if(typeof document!=='undefined')document.addEventListener('visibilitychange',onVisibility);
    if(!isHidden())void read();
    return ()=>{
      disposed=true;
      cancelPending();
      if(typeof document!=='undefined')document.removeEventListener('visibilitychange',onVisibility);
    };
  },[refresh,paused]);
  return {data,error};
}

function health(data:Snapshot|undefined,paused:boolean,error:string){
  if(paused)return 'Display paused';
  if(error)return 'Disconnected';
  if(!data)return 'Connecting';
  if(data.status==='NO_SESSION')return 'No session';
  if(data.status==='STOPPED'||data.status==='INTERRUPTED')return words(data.status);
  if(!data.updated_ms||data.now-data.updated_ms>45000)return 'Stale heartbeat';
  if(data.status==='WARMING_UP')return 'Warming up';
  if(data.status==='FEED_UNAVAILABLE')return 'Feed unavailable';
  if(!data.scan_ms||data.now-data.scan_ms>120000)return 'Waiting for a fresh scan';
  return data.status==='MONITORING'?'Monitoring':words(data.status);
}

function Zone({r,bid}:{r:Route;bid:number}){
  if(r.lower==null||r.upper==null)return null;
  const width=Math.max(1,r.upper-r.lower);
  const left=Math.min(bid,r.lower)-width*.5,right=Math.max(bid,r.upper)+width*.5;
  const pos=(v:number)=>(100*(v-left)/(right-left))+'%';
  return <div className="ai-zone">
    <div className="ag-line"><strong>{r.zone}</strong><span>Key area {area(r)}</span></div>
    <div className="ai-track" aria-hidden><div style={{left:pos(r.lower),width:pos(left+width)}}/><b style={{left:pos(bid)}}/></div>
    <div className="ag-line"><span>Bid {price(bid)} · {bid<r.lower?'Below area':bid>r.upper?'Above area':'Inside area'}</span>
      {r.expires!=null&&<span>Setup expires {minute(r.expires)} UTC</span>}</div>
  </div>;
}

function Metrics({r,cutoff}:{r:Route;cutoff:number}){
  return <div className="ai-metrics">
    <span>Score <b>{score(r.score)}</b></span>
    <span>Cutoff <b>{score(cutoff)}</b></span>
    <span>Floor <b>{score(r.floor)}</b></span>
  </div>;
}

function Analysis({market:m,pin}:{market:Market;pin:()=>void}){
  const [choice,select]=useState('');
  const current=m.routes.find(r=>path(r)===choice)??leading(m);
  const [title,why]=reason(current);
  return <section className="ag-panel ai-analysis" aria-label="Chart analysis">
    <div className="ag-line">
      <h2><Activity size={18}/>{m.symbol} <small>{m.model} model · {m.eligible?'Eligible':'Ineligible'}</small></h2>
      <span>Bid {price(m.bid)}　Ask {price(m.ask)} · {clock(m.at)} UTC</span>
    </div>
    <div className="ai-columns" aria-hidden><span>Momentum</span><span>Confirmation</span><span>Entry</span><span>Decision</span></div>
    {m.routes.map(r=><button className="ai-route" key={path(r)} aria-pressed={r===current}
      aria-label={'Inspect '+path(r)+' · '+reason(r)[0]} onClick={()=>{pin();select(path(r))}}>
      <span><b>{tf(r.path[0])}</b> <span className={r.momentum==null?'':r.buy?'ag-gain':'ag-loss'}>{r.momentum==null?'—':r.buy?'Bullish':'Bearish'}</span>
        <small>{r.momentum==null?'No bias':Math.abs(r.momentum).toFixed(2)+'× range'}</small></span>
      <span><b>{tf(r.path[1])}</b> {r.zone??'—'}<small>{r.confirmed!=null?minute(r.confirmed)+' UTC':r.state==='WAIT_CONFIRMATION'?'Pending':'Unconfirmed'}</small></span>
      <span><b>{tf(r.path[2])}</b><small>{r.trigger!=null?minute(r.trigger)+' UTC':r.state==='WAIT_RETEST'?'Waiting':'—'}</small></span>
      <span className={r.decision==='PENDING'?'ag-gain':r.decision?'ag-loss':''}>{reason(r)[0]}<small>{r.score!=null?score(r.score):area(r)}</small></span>
    </button>)}
    <div className="ai-verdict">
      <div className="ag-line"><h2>{title}</h2>
        {choice?<button onClick={()=>select('')}>Follow leading setup</button>:<span>Following leading setup</span>}</div>
      <strong>{path(current)}{current.strategy&&' · '+current.strategy}</strong>
      <p>{why}</p>
      <Zone r={current} bid={m.bid}/>
      <Metrics r={current} cutoff={m.cutoff}/>
      <small>Score must meet the cutoff and exceed the rolling floor. R is the initial risk of the trade.</small>
    </div>
  </section>;
}

const outcomes:Record<string,string>={
  PENDING:'Waiting for a later tick',OPEN:'Paper position open',EXPIRED:'No valid fill in the entry window',
  UNPRICED:'Exit price unavailable',TARGET:'Target reached',STOP:'Stopped out',TIME:'Holding period ended',
  PROTECTED:'Protected stop reached',
};

function DecisionLog({data}:{data:Snapshot}){
  const [symbol,filter]=useState('');
  const rows=data.decisions.filter(r=>!symbol||r.symbol===symbol);
  return <section className="ag-panel ai-log" aria-label="Model decisions">
    <div className="ag-line"><h2>Recent model decisions</h2>
      <span>This week · {data.scans} scans · {data.pending} pending · {data.fills} fills · {data.open} open</span>
      <select aria-label="Filter model decisions" value={symbol} onChange={e=>filter(e.target.value)}>
        <option value="">All instruments</option>{data.markets.map(m=><option key={m.symbol}>{m.symbol}</option>)}
      </select>
    </div>
    {!rows.length&&<p>No matching model decisions in the latest results. The chart view shows what each market is waiting for.</p>}
    {rows.map(r=>{
      const order=r.trade;
      return <article key={r.decided_ms+r.symbol+path(r)}>
        <div><strong>{r.symbol} {r.buy?'long':'short'}</strong><small>{time(r.decided_ms)} UTC</small></div>
        <div><strong className={r.decision==='PENDING'?'ag-gain':r.decision?'ag-loss':'ag-missing'}>{reason(r)[0]}</strong>
          <span> · {path(r)} · {r.zone}</span>
          <small>{area(r)}{r.strategy&&' · '+r.strategy}</small>
          <p>{reason(r)[1]}</p></div>
        <Metrics r={r} cutoff={r.cutoff}/>
        {order&&<div className="ai-fill"><b>{outcomes[order.state]??words(order.state)}</b>
          {order.filled_ms!=null&&<span>Filled {clock(order.filled_ms)} UTC at {price(order.entry)} · Stop {price(order.stop)} · Target {price(order.target)}</span>}
          {order.exit!=null&&<span>Exit {price(order.exit)} · {score(order.net_r)}</span>}</div>}
      </article>;
    })}
  </section>;
}

const pairName=(symbol?:string|null)=>symbol==='EURUSD'?'EUR/USD':symbol==='GBPUSD'?'GBP/USD':'Unclear';
const pace=(points?:number)=>points==null?'—':(points/10).toFixed(3);
const rejection:Record<string,string>={
  GBP_LED_SMT:'Only GBP/USD swept its H1 reference',
  NO_M5_PAUSE:'First break arrived before a full M5 pause',
  STRUCTURE_UNCLEAR:'H1 distance and momentum gave no clear choice',
  SWEEP_MISMATCH:'The other pair swept its H1 reference',
  NO_FRESH_SWEEP:'The expected pair did not sweep the previous hour’s extreme',
  NO_PAIR_RECLAIM:'The expected pair had not reclaimed the previous hour’s level at the break',
  MOMENTUM_GAP:'Insufficient continuous ticks to measure pace',
  SLOW_5M:'Five-minute pace fell short of 3R',
  SLOW_10M:'Ten-minute pace fell short of 3R',
  FADING_MOVE:'The latest minute stalled or reversed',
  ONE_MINUTE_SPIKE:'A single minute accounted for the entire five-minute gain',
  SHORT_HISTORY:'Fewer than 100 comparable dates',
  LOW_PERSISTENCE:'3R hits did not cover stop losses in matched sessions',
  HISTORY_COST:'Matched returns were flat or negative under higher costs',
  HISTORY_GAP:'Missing quotes for the historical comparison',
  HISTORY_UNAVAILABLE:'Historical evidence unavailable at fill',
  FILL_HISTORY_GAP:'Missing comparison quotes at fill',
  FILL_SHORT_HISTORY:'Too few matched dates at fill',
  FILL_LOW_PERSISTENCE:'3R hits no longer covered stops at fill',
  FILL_HISTORY_COST:'Higher costs erased the estimated return at fill',
  FILL_PACE:'The next executable quote required a faster move'
};
function Reversal({shadow,candidate,structure,momentum,persistence,discovery,now}:{shadow:Shadow;candidate?:Shadow;structure?:Shadow;momentum?:Shadow;persistence?:Shadow;discovery?:Shadow;now:number}){
  const views={Original:shadow,Filtered:candidate,Structure:structure,'3R pace':momentum,Persistence:persistence,Discovery:discovery};
  const [mode,selectMode]=useState<keyof typeof views>('Original');
  const showPace=mode==='3R pace'||mode==='Persistence';
  const s:Shadow=views[mode]??{status:'UNAVAILABLE'};
  const last=s.latest;
  const offline=s.status==='UNAVAILABLE'||s.status==='STOPPED';
  const label=offline?words(s.status):!s.updated_ms||now-s.updated_ms>45000?'Stale update':
    s.status==='OUTSIDE_LONDON'?'Outside London session':words(s.status);
  const failed=s.studies?.some(item=>!item.passed);
  return <section className="ag-panel" aria-label="London reversal">
    <div className="ag-line">
      <h2>EUR/USD reversal <small>London · 3R · Shadow only</small></h2>
      {(candidate||structure||momentum||persistence||discovery)&&<div className="ag-tools" role="group" aria-label="Reversal entry rule">
        {(Object.keys(views) as (keyof typeof views)[]).map(key=>views[key]&&
          <button key={key} aria-pressed={mode===key} onClick={()=>selectMode(key)}>{key}</button>)}
      </div>}
      <span>{label}{s.status==='OUTSIDE_LONDON'&&s.session_ms?' · Next '+time(s.session_ms)+' UTC':''}</span>
    </div>
    <div className="ai-verdict">
      <div className="ag-line"><strong>H1 fair value gap · GBP/USD SMT · CRT sweep · First M5 intrabar break</strong>
        <span className={failed?'ag-missing':''}>{failed?'Validation failed':'No order authority'}</span></div>
      {mode==='Filtered'&&<small>EUR/USD must sweep its H1 reference while GBP/USD holds. At least one full M5 candle must finish after the sweep before the first break.</small>}
      {mode==='Structure'&&<small>H1 distance and momentum must agree on the sweep pair. It must reclaim the previous hour’s level by the first EUR/USD break, after a full M5 pause.</small>}
      {mode==='3R pace'&&<small>After structure confirms, both the five-minute and ten-minute moves must keep pace with the cost-adjusted 3R target. A single spike cannot qualify.</small>}
      {mode==='Discovery'&&<>
        <small>Checks both pairs against the displacement hour or the previous H1. A sweep can reverse through the last opposing M5 open before the current candle closes.</small>
        {last?.signal_ms!=null&&<div className="ai-metrics">
          <b>{last.wick?'Intrabar wick reversal':'Completed M5 sweep'}</b>
          {last.smt_source&&<span>SMT reference · {last.smt_source==='PRIOR_H1'?'Previous H1':'Displacement H1'}</span>}
          {last.origin_ms!=null&&<span>M5 origin {clock(last.origin_ms)} UTC</span>}
          {last.raid_ms!=null&&<span>Sweep {clock(last.raid_ms)} UTC</span>}
        </div>}
      </>}
      {mode==='Persistence'&&<>
        <small>After the pace check, compare 100 similar sessions at the same London time. Historical frequencies are unvalidated. {s.history_sessions!=null&&<>{s.history_sessions} prior weekdays loaded.</>}</small>
        {last?.history_pool!=null&&<div className="ai-metrics">
          <span>{last.history_pool} usable dates</span>
          {last.history_rate!=null&&last.clock_rate!=null&&<>
            <b>3R first {(100*last.history_rate).toFixed(1)}% · Same time {(100*last.clock_rate).toFixed(1)}%</b>
            <span>{last.history_hits} targets · {last.history_stops} stops · {(last.history_count??0)-(last.history_hits??0)-(last.history_stops??0)} time exits</span>
            <span>Mean at higher costs {score(last.history_stress)}</span>
          </>}
          {last.history_verdict&&last.history_verdict!==last.filter&&<span>History at break · {rejection[last.history_verdict]??words(last.history_verdict)}</span>}
        </div>}
      </>}
      {showPace&&last?.required_pace!=null&&<>
        <div className="ai-metrics">
          <b>Required {pace(last.required_pace)} pips/min</b>
          <span>1m {pace(last.pace1)} · 5m {pace(last.pace5)} · 10m {pace(last.pace10)}</span>
          {last.fill_required_pace!=null&&<span>At next quote {pace(last.fill_required_pace)} pips/min</span>}
        </div>
        <small>At break · Estimated target {price(last.break_target)} · {((last.needed_points??0)/10).toFixed(1)} pips to go · Positive values point toward target</small>
      </>}
      {(mode==='Structure'||showPace)&&last&&'expected_sweep' in last&&<>
        <div className="ai-metrics">
          <b>Expected sweep {pairName(last.expected_sweep)}</b>
          {last.actual_sweep&&<span>Observed {pairName(last.actual_sweep)}</span>}
          {last.sweep_boundary!=null&&<span>Prior H1 {price(last.sweep_boundary)} · Bid at break {price(last.sweep_bid)}</span>}
        </div>
        {last.gbp_move!=null&&<small>Directional distance / three-hour move in H1 ranges · EUR/USD {last.eur_distance?.toFixed(2)} / {last.eur_move?.toFixed(2)} · GBP/USD {last.gbp_distance?.toFixed(2)} / {last.gbp_move.toFixed(2)}</small>}
      </>}
      {last&&<>
        <div className="ai-metrics">
          <span>{time(last.hour*60000)} UTC</span><b>{last.side===1?'Long ':last.side===-1?'Short ':''}{words(last.state)}</b>
          {last.lower!=null&&<span>H1 area {price(last.lower)} – {price(last.upper)}</span>}
          {last.crt!=null&&<span>CRT {price(last.crt)}</span>}
          {last.level!=null&&<span>CISD {price(last.level)}</span>}
          {last.signal_ms!=null&&<span>Break {clock(last.signal_ms)} UTC</span>}
          {last.filter&&<span>{rejection[last.filter]??words(last.filter)}</span>}
        </div>
        {last.primary_extreme!=null&&<p>EUR/USD {price(last.primary_ref)} → {price(last.primary_extreme)} · GBP/USD {price(last.peer_ref)} → {price(last.peer_extreme)}</p>}
        {last.stop!=null&&<p>Entry {price(last.entry)} · Stop {price(last.stop)} · Target {price(last.target)} · Result {score(last.net_r)}</p>}
      </>}
      {s.studies?.map(item=><small key={item.feed}>{item.feed==='exness:standard'?'Exness':'MetaQuotes-Demo'} · Five-year simulation · {item.trades} trades · {item.trades?<>{item.targets!=null&&<>3R hits {item.targets} · </>}{score(item.net_r)} · Higher costs {score(item.stress_r)}</>:'No performance estimate'} · {item.qualified}/36 months qualified</small>)}
      <small>Independent observations only. These results do not enter the momentum paper book.</small>
    </div>
  </section>;
}

const arms={A:'Rules',B:'Rules + LightGBM',C:'Rules + LightGBM + Gemma',D:'Rules + LightGBM + Gemma + Bonsai',
  E:'Rules + Gemma only',F:'Rules + Bonsai only'};
const reviewerNames:Record<string,string>={ml:'LightGBM',gemma:'Gemma 3',bonsai:'Bonsai 2'};
const usd=(cents:number)=>(cents<0?'−':'')+'$'+(Math.abs(cents)/100).toFixed(2);
function RejectedMonitor({watch:w,now}:{watch:RejectedWatch;now?:number}){
  const referenceNow=now!==undefined&&Number.isFinite(now)?now:Date.now();
  const stale=w.status!=='COMPLETE'&&Math.abs(referenceNow-w.updated_ms)>30000;
  const stamp=(ms:number)=>time(ms).slice(5);
  return <section className="ag-panel ai-comparison" aria-label="Rejected setup replay">
    <div className="ag-line"><h2>Rejected setups · hypothetical entries</h2>
      <span>{stale?'Stale':words(w.status)} · {stamp(w.updated_ms)} UTC</span>
    </div>
    <div className="ag-report-line">
      <b>{w.open} open · {w.tp} TP · {w.sl} SL</b>
      <span>Net {usd(w.net_cents)}</span><span>Realized {usd(w.realized_cents)}</span>
      <span>After exit costs {usd(w.liquidation_cents)}</span>
    </div>
    <div className="ag-ledger"><table>
      <thead><tr>{['Entry UTC','Pair','Side','Entry','SL','TP','Mark or exit','Quote UTC','Result','Net P&L'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{w.rows.map(r=><tr key={r.symbol+r.entry_ms}>
        <td>{stamp(r.entry_ms)}</td><td>{r.symbol}</td><td>{r.side}</td>
        <td>{price(r.entry)}</td><td>{price(r.sl)}</td><td>{price(r.tp)}</td>
        <td>{price(r.exit??r.mark)}</td><td>{stamp(r.mark_ms)}</td><td>{r.outcome}</td><td>{usd(r.net_cents)}</td>
      </tr>)}</tbody>
    </table></div>
    <p>{w.rows.length} independent {w.rows.length===1?'entry':'entries'} on the first executable quote, without retest or model approval.
      Open trades use the last bid for buys and ask for sells. The first TP or SL touch fixes each result.</p>
    <div className="ag-line"><h3>Paper P&amp;L at the same check</h3>
      <span>{stale?'Stale':words(w.paper_status)} · {stamp(w.paper_ms)} UTC</span></div>
    <div className="ag-ledger"><table>
      <thead><tr>{['Strategy','Open','Closed','Realized','Floating','Net P&L'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{w.paper.map(r=><tr key={r.arm}><td><b>{r.arm}</b> · {arms[r.arm]}</td><td>{r.open}</td><td>{r.closed}</td>
        <td>{usd(r.realized_cents)}</td><td>{r.floating_cents==null?'Unpriced':usd(r.floating_cents)}</td>
        <td>{r.net_cents==null?'Unpriced':usd(r.net_cents)}</td></tr>)}</tbody>
    </table></div>
  </section>;
}
function PaperComparison({book}:{book:Comparison}){
  return <section className="ag-panel ai-comparison" aria-label="FX paper comparison">
    <div className="ag-line"><h2>FX paper comparison</h2>
      <span>{words(book.status)} · {book.ready}/4 pairs ready · {book.setups} {book.setups===1?'setup':'setups'} · {clock(book.updated_ms)} UTC</span>
    </div>
    <div className="ag-ledger"><table>
      <thead><tr>{['Strategy','Last decision · UTC','Attempts','Pending','Open','Win rate','Net P&L','Max drawdown'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{book.rows.map(r=><tr key={r.arm}>
        <td><b>{r.arm}</b> · {arms[r.arm]}</td>
        <td>{r.latest?clock(r.latest.at)+' · '+r.latest.symbol+' · '+words(r.latest.reason??r.latest.status):'Watching'}</td>
        <td>{r.attempts}</td><td>{r.pending}</td><td>{r.open}</td>
        <td>{r.closed?Math.round(r.wins/r.closed*100)+'% ('+r.wins+'/'+r.closed+')':'—'}</td>
        <td>{usd(r.net_cents)}</td><td>{usd(r.drawdown_cents)}</td>
      </tr>)}</tbody>
    </table></div>
    <div className="ag-report-line">{Object.entries(book.reviewers).map(([key,r])=><small key={key}>
      <b>{reviewerNames[key]??key}</b>
      {' · '}{r.approvals}/{r.count} passed{r.latency_ms!=null?' · '+(r.latency_ms/1000).toFixed(2)+'s avg':''}
      {r.errors>0?' · '+r.errors+' errors':''}
    </small>)}</div>
    <p>All books require a gap and retest. P&amp;L includes closed trades only.
      {book.review_start_ms&&<> Setup and review counts start at {clock(book.review_start_ms)} UTC.</>}</p>
    {!!book.rejections?.length&&<details className="ai-rejections">
      <summary>Recent rejections · {book.rejections.length}</summary>
      <div className="ag-ledger"><table>
        <thead><tr>{['UTC','Pair','Reviewer or book','Reason','Evidence'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{book.rejections.map((r,i)=><tr key={r.at+'-'+r.source+'-'+i}>
          <td>{clock(r.at)}</td><td>{r.symbol}</td><td>{reviewerNames[r.source]??r.source}</td>
          <td>{words(r.reason)}</td><td>{r.detail}</td>
        </tr>)}</tbody>
      </table></div>
    </details>}
  </section>;
}

export function LiveAI({refresh}:{refresh:number}){
  const [paused,pause]=useState(false),[revision,reload]=useState(0);
  const {data,error}=useBook(refresh+revision,paused);
  const [symbol,select]=useState('');
  const status=health(data,paused,error);
  const market=data?.markets.find(m=>m.symbol===symbol)??data?.markets.find(m=>leading(m).selected)??
    data?.markets.find(m=>leading(m).zone)??data?.markets[0];
  return <div className="ai-live">
    <div className="ag-line">
      <div className="ag-line ag-meta">
        <span role="status" data-status={status==='Monitoring'?'Active':'Check'}><i/>{status}</span>
        <span>MetaQuotes-Demo</span>
        {data?.scan_ms&&<span>Last scan {time(data.scan_ms)} UTC</span>}
        {data?.updated_ms&&<span>Heartbeat {clock(data.updated_ms)}</span>}
      </div>
      <div className="ag-tools">
        <button onClick={()=>pause(!paused)} disabled={!data}>{paused?<Play size={14}/>:<Pause size={14}/>}{paused?'Resume display':'Pause display'}</button>
        <button disabled={paused} aria-label="Refresh AI monitor" onClick={()=>reload(n=>n+1)}><RefreshCw size={15}/></button>
      </div>
    </div>
    {error&&<p role="alert">{error} {data&&'Showing the last successful snapshot.'}</p>}
    {paused&&<p>Display updates are paused. Paper trading continues independently.</p>}
    {data?.rejected&&<RejectedMonitor watch={data.rejected} now={data.now}/>}
    {data?.comparison&&<PaperComparison book={data.comparison}/>}
    {data?.reversal&&<Reversal shadow={data.reversal} candidate={data.candidate} structure={data.structure} momentum={data.momentum} persistence={data.persistence} discovery={data.discovery} now={data.now}/>}
    {!market&&data&&!error&&<p>No three-chart scan is available this week. This view checks the paper monitor every five seconds.</p>}
    {data&&market&&<>
      <div className="ai-grid">
        <section className="ag-panel ai-watch" aria-label="Instrument watchlist">
          <div className="ag-line"><h2>Markets</h2><span>{data.markets.length} instruments</span></div>
          <div className="ai-symbols">{data.markets.map(m=>{
            const top=leading(m);
            return <button key={m.symbol} aria-pressed={m===market} onClick={()=>select(m.symbol)}>
              <span><strong>{m.symbol}</strong><small>{path(top)}</small></span>
              <span>{price(m.bid)}<small>{reason(top)[0]}</small></span>
              <ChevronRight size={14}/>
            </button>
          })}</div>
        </section>
        <Analysis key={market.symbol} market={market} pin={()=>select(market.symbol)}/>
      </div>
      <DecisionLog data={data}/>
    </>}
    <p>Paper simulation only. Model eligibility is unchanged. The agent scans once per minute and the display checks for updates every five seconds.</p>
  </div>;
}
