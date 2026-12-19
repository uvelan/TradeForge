import {useState} from 'react';
import {api} from './api';
import {Badge, Notice, SectionTitle, Spinner} from './components';
import {Input, SelectControl} from './FormControls';
import {CrtForward} from './CrtForward';
import {ExampleJournal,ResearchTable,SessionRules,SessionStudies,type ResearchRow,type SessionResult} from './CrtResearch';

type Mode='MSS'|'CISD';
type Kind='FVG'|'OB'|'IFVG'|'BREAKER';
type Filter='BASE'|'SMT'|'MTF'|'BOTH'|'NESTED';
type Study={symbol:string;broker:string;frames:string;start:string;end:string;phase2:boolean;phase3:boolean;extra_cost_points:number};
const peers:Record<string,string>={GBPUSD:'EURUSD',EURUSD:'GBPUSD',AUDUSD:'NZDUSD',NZDUSD:'AUDUSD'};
type Candle={t:number;h:number;l:number;c:number};
type Attempt={
  session:string;start:number;direction:string;key:number;first:Candle;raid:Candle;
  confirmed?:number;entry?:number;fill_ms?:number;stop:number;target:number;
  status:string;exit_ms?:number;exit_price?:number;r?:number;
  armed?:number;confirmation_price?:number;
  intermediate?:number;touched?:number;parent_zone?:{kind:string};range_gap?:{formed:number};
  smt?:{event?:{confirmed_at:number;leader:string}};
  zone?:{lower:number;upper:number;source:number;formed:number;failed?:number;
    structure?:string;failure_break?:string;gap_low:number;gap_high:number};
};
type Summary={setups:number;confirmed:number;fills:number;closed:number;win_pct:number|null;
  matched_closed?:number;matched_delta_r?:number|null;
  same_entry_closed?:number;same_entry_delta_r?:number|null;
  net_r:number;drawdown_r:number;profit_factor:number|null;pips:number;armed?:number;outcomes?:Record<string,number>};
type Branch={summary:Summary;cases:Attempt[]};
type Result={version:string;request:Study;feed:string;manifest_sha256:string;
  comparisons?:Record<Mode,Record<string,ResearchRow>>;
  coverage:{slots:number;gaps:number;history_ready:number;quotes:number};
  confluence_version?:string;child_frame?:string;peer?:{symbol:string;available:boolean};
  confluence?:Partial<Record<Filter,Record<Mode,Record<Kind|'LEVEL',Branch>>>>;
  branches:Record<Mode,Branch>;zone_version?:string;entries?:Record<Mode,Record<Kind,Branch>>};
type NyResult={feed:string;peer:string;version:string;reference:ResearchRow;
  variants:{intrabar:ResearchRow;close:ResearchRow};
  request:Pick<Study,'symbol'|'broker'|'start'|'end'|'extra_cost_points'>};

const modes:Mode[]=['MSS','CISD'];
const kinds:Kind[]=['FVG','OB','IFVG','BREAKER'];
const entries={LEVEL:'Level retest',FVG:'Fair value gap',OB:'Order block',IFVG:'Inversion gap',BREAKER:'Breaker block'};
const filters={BASE:'Entry models',SMT:'Prior SMT',MTF:'Third timeframe',BOTH:'SMT + third timeframe',NESTED:'Nested zones'};
const price=(v?:number)=>v===undefined?'—':(v/100000).toFixed(5);
const utc=(ms?:number)=>ms===undefined?'—':new Date(ms).toISOString().slice(0,16).replace('T',' ');
const labels:Record<string,string>={
  no_confirmation:'No confirmation',level_passed:'Stop or target passed',data_gap:'Quote gap',
  cancelled:'Cancelled',expired:'Expired',unresolved_fill:'Unresolved fill',invalid_geometry:'Invalid levels',
  stop:'Stop',target:'Target',time:'Time exit',
  no_zone:'No eligible zone',block_used:'Block already tested',
  peer_gap:'Incomplete peer history',clock_mismatch:'Reference candle mismatch',no_prior_smt:'No prior SMT',
  no_parent_gap:'No defended range gap',no_parent_touch:'No parent zone retest',
};

function download(result:Result|NyResult) {
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));
  const {symbol,start,end,broker}=result.request;
  const name='branches' in result
    ? [result.comparisons?'CRT-combined-'+result.child_frame:result.confluence?'CRT-phase3-'+result.child_frame:result.entries?'CRT-zones':'CRT',broker,symbol,result.request.frames.replace('/','-')]
    : ['CRT-NY',broker,symbol];
  a.download=[...name,start,end].join('-')+'.json';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}

function Comparison({result}:{result:Result}) {
  const [mode,setMode]=useState<Mode>('MSS');
  const [kind,setKind]=useState<Kind|'LEVEL'>('LEVEL');
  const [all,setAll]=useState(false);
  const [filter,setFilter]=useState<Filter>('BASE');
  const [integrated,setIntegrated]=useState(Boolean(result.comparisons));
  const {coverage,branches,request}=result;
  const variant=result.confluence?.[filter]?.[mode];
  const zones=variant??result.entries?.[mode];
  const child=filter==='MTF'||filter==='BOTH'||filter==='NESTED';
  const paired=filter==='SMT'||filter==='BOTH';
  const level=variant?.LEVEL??branches[mode];
  const original=(k:Kind|'LEVEL')=>k==='LEVEL'?branches[mode]:result.entries![mode][k];
  const rows:{label:string;kind:Kind|'LEVEL';data:Branch}[]=zones
    ? [{label:child?result.child_frame+' level':entries.LEVEL,kind:'LEVEL',data:level},
      ...kinds.map(k=>({label:entries[k],kind:k,data:zones[k]}))]
    : modes.map(m=>({label:m,kind:'LEVEL',data:branches[m]}));
  const selected=kind==='LEVEL'||!zones?level:zones[kind];
  const cases=selected.cases.filter(c=>all||c.fill_ms!==undefined);
  const unresolved=rows.some(({data})=>data.summary.closed<data.summary.fills);
  return <>
    <div className="strategy-heading">
      <h3>{request.symbol} · {request.frames} · {result.feed}</h3>
      <button className="small-tool" type="button" onClick={()=>download(result)}>Download evidence JSON</button>
    </div>
    <div className="strategy-actions">
      {modes.map(m=><button key={m} type="button" aria-pressed={mode===m} className={mode===m?'btn btn-primary':'small-tool'}
        onClick={()=>setMode(m)}>{m} ledger</button>)}
      {result.comparisons&&<button type="button" className="small-tool" onClick={()=>setIntegrated(!integrated)}>{integrated?'Inspect entries':'Show combined filters'}</button>}
      {!integrated&&result.entries&&<span className="muted">Select an entry below to inspect its trades.</span>}
    </div>
    {result.confluence&&!result.peer?.available&&<Notice>Same-feed {result.peer?.symbol} history unavailable for these dates. SMT and the full combination are omitted.</Notice>}
    {integrated&&result.comparisons?<ResearchTable key={mode} title={'Combined studies · '+mode} rows={{
      'Level retest':branches[mode],
      'Fair value gap':result.entries![mode].FVG,
      ...(result.confluence?.BOTH?{'SMT + child FVG':result.confluence.BOTH[mode].FVG}:{}),
      ...Object.fromEntries(Object.entries(result.comparisons[mode]).map(([k,v])=>[k==='All phases'?'All filters':k,v])),
    }}/>:<>
    {result.confluence&&<>
      <div className="strategy-actions" role="group" aria-label="Confirmation filters">
        {(Object.keys(filters) as Filter[]).filter(f=>f==='BASE'||result.confluence?.[f]).map(f=>
          <button key={f} type="button" aria-pressed={filter===f} className={filter===f?'btn btn-primary':'small-tool'}
            onClick={()=>setFilter(f)}>{filters[f]}</button>)}
      </div>
      {variant&&<p className="muted">
        {paired&&`Active divergence with ${result.peer?.symbol} must precede the first ${mode}. `}
        {filter==='NESTED'&&'The range gap must hold and a later candle must retest the middle-frame gap or block. '}
        {child&&`Wait for a new ${result.child_frame} ${mode} before entry. `}
        Original R shows the same entry without these filters.
      </p>}
    </>}
    <div className="table-scroll">
      <table aria-label="Three-candle results" className="crt-models">
        <thead><tr>{[result.entries?mode+' entry':'Confirmation','Net R','Closed',...(variant?['Original R','Original closed']:[]),'Win rate','Setups','Confirmed',...(result.entries?['Armed']:[]),'Filled','Max DD (R)','Profit factor','Pips'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map(({label,kind:k,data})=>{
          const s=data.summary;
          return <tr key={label} className={result.entries&&k===kind?'crt-selected':''}>
            <th scope="row">{result.entries?<button type="button" className="small-tool" aria-pressed={k===kind} onClick={()=>setKind(k)}>{label}</button>:label}</th>
            <td><Badge tone={s.net_r>0?'green':s.net_r<0?'red':'neutral'}>{s.closed?s.net_r.toFixed(2):'—'}</Badge></td>
            <td>{s.closed}</td>
            {variant&&<><td>{original(k).summary.closed?original(k).summary.net_r.toFixed(2):'—'}</td><td>{original(k).summary.closed}</td></>}
            <td>{s.win_pct===null?'—':s.win_pct.toFixed(1)+'%'}</td>
            <td>{s.setups}</td><td>{s.confirmed}</td>
            {result.entries&&<td>{s.armed??s.confirmed-(s.outcomes?.invalid_geometry??0)}</td>}
            <td>{s.fills}</td>
            <td>{s.closed?s.drawdown_r.toFixed(2):'—'}</td><td>{s.profit_factor?.toFixed(2)??'—'}</td>
            <td>{s.closed?s.pips.toFixed(1):'—'}</td></tr>;
        })}</tbody>
      </table>
    </div>
    <p className="muted">R measures closed returns in units of initial risk. Each row tests the same setups independently.
      {result.entries&&' Armed counts eligible limits after confirmation. A dash means no closed trades or no losses for profit factor.'}</p>
    {unresolved&&<Notice>Some fills have no verified exit. Totals exclude them. Inspect the ledger before comparing results.</Notice>}
    <div className="strategy-actions">
      <h3>{mode} · {child&&kind==='LEVEL'?result.child_frame+' level':entries[kind]}{variant&&' · '+filters[filter]}</h3>
      <label><Input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/> Include unfilled setups</label>
    </div>
    {variant&&<p className="muted">{selected.summary.same_entry_delta_r==null
      ? 'No shared closes with the original entry.'
      : `On ${selected.summary.same_entry_closed} shared closes, the change from the original entry was ${selected.summary.same_entry_delta_r.toFixed(2)}R.`}
      {paired&&` Missing or mismatched peer windows excluded: ${(selected.summary.outcomes?.peer_gap??0)+(selected.summary.outcomes?.clock_mismatch??0)}.`}</p>}
    {kind!=='LEVEL'&&!variant&&<p className="muted">{selected.summary.matched_delta_r==null
      ? 'No setups closed in both this model and the level retest.'
      : `On ${selected.summary.matched_closed} setups closed by both models, this entry returned ${selected.summary.matched_delta_r>=0?'+':''}${selected.summary.matched_delta_r.toFixed(2)}R relative to the level retest.`}</p>}
    {cases.length===0?<p>No {all?'setups':'fills'} in this selection.</p>:
      <div className="table-scroll" style={{maxHeight:'23rem'}}>
        <table aria-label={mode+' three-candle ledger'}>
          <thead><tr>{['C3 open (UTC)','Side','Outcome','R',...(paired?['SMT (UTC)','Leader']:[]),...(child?['Middle (UTC)']:[]),
            ...(filter==='NESTED'?['Range gap (UTC)','Parent','Touch (UTC)']:[]),'Confirmed (UTC)',...(kind==='LEVEL'?[]:['Zone','Armed (UTC)','Formation (UTC)','Structure','Flip (UTC)']),'Limit','Stop','Target','Filled (UTC)','Exit (UTC)','Exit price','Key','C1 low / high','C2 close'].map(h=><th key={h}>{h}</th>)}</tr></thead>
          <tbody>{cases.map(c=><tr key={c.start}>
            <td>{utc(c.start*1000)}</td><td>{c.direction}</td><td>{labels[c.status]??c.status}</td>
            <td>{c.r?.toFixed(2)??'—'}</td>
            {paired&&<><td>{utc(c.smt?.event&&c.smt.event.confirmed_at*1000)}</td>
              <td>{c.smt?.event?(c.smt.event.leader==='primary'?request.symbol:result.peer?.symbol):'—'}</td></>}
            {child&&<td>{utc(c.intermediate&&c.intermediate*1000)}</td>}
            {filter==='NESTED'&&<><td>{utc(c.range_gap&&c.range_gap.formed*1000)}</td><td>{c.parent_zone?.kind??'—'}</td><td>{utc(c.touched&&c.touched*1000)}</td></>}
            <td>{utc(c.confirmed&&c.confirmed*1000)}</td>
            {kind!=='LEVEL'&&<>
              <td>{c.zone?price(c.zone.lower)+' – '+price(c.zone.upper):'—'}</td>
              <td>{utc(c.armed&&c.armed*1000)}</td><td>{utc(c.zone&&c.zone.formed*1000)}</td>
              <td>{[c.zone?.structure,c.zone?.failure_break].filter(Boolean).join(' → ')||'—'}</td>
              <td>{utc(c.zone?.failed&&c.zone.failed*1000)}</td>
            </>}
            <td>{price(c.entry)}</td>
            <td>{price(c.stop)}</td><td>{price(c.target)}</td><td>{utc(c.fill_ms)}</td>
            <td>{utc(c.exit_ms)}</td><td>{price(c.exit_price)}</td><td>{price(c.key)}</td>
            <td>{price(c.first.l)} / {price(c.first.h)}</td><td>{price(c.raid.c)}</td>
          </tr>)}</tbody>
        </table>
      </div>}
    </>}
    <p className="muted">{coverage.quotes.toLocaleString()} quotes · {coverage.history_ready} of {coverage.slots} windows had enough prior bars · {coverage.gaps} interrupted windows · archived spread + {(request.extra_cost_points??0)/10} pip per round trip · {result.confluence_version??result.zone_version??result.version} · archive {result.manifest_sha256.slice(0,12)}</p>
  </>;
}

export function ThreeCandleCrt(){
  const [form,setForm]=useState<Study>({symbol:'GBPUSD',broker:'mt5',frames:'D1/H1',start:'2024-01-01',end:'2026-12-15',phase2:true,phase3:false,extra_cost_points:0});
  const [result,setResult]=useState<Result>();
  const [view,setView]=useState('CRT');
  const [sessions,setSessions]=useState<SessionResult>();
  const [ny,setNy]=useState<NyResult>();
  const [rules,setRules]=useState({smt_reference:'hourly',require_daily:false,use_fvg:true,first_hour:6});
  function configure(changes:Partial<typeof rules>){
    setRules({...rules,...changes});setNy(undefined);setError('');
  }
  const [nyCost,setNyCost]=useState(5);
  const standalone=view==='Sessions';
  const reversal=view==='NY reversal';
  const forward=view==='EURUSD forward';
  const full=view==='Combined filters';
  const [intraday,setIntraday]=useState('M3');
  const child=form.frames==='H4/M15'?intraday:'M5';
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  function edit<K extends keyof Study>(key:K,value:Study[K]){
    setForm({...form,[key]:value,...(key==='phase2'&&!value?{phase3:false}:{})});setResult(undefined);setSessions(undefined);setNy(undefined);setError('');
  }
  async function run(){
    setBusy(true);setError('');setResult(undefined);setSessions(undefined);setNy(undefined);
    try{
      const {symbol,broker,start,end}=form;
      if(reversal){
        setNy(await api.post<NyResult>('/three-candle-crt/ny-reversal',{symbol,broker,start,end,extra_cost_points:nyCost,...rules}));
      }else if(standalone){
        setSessions(await api.post<SessionResult>('/three-candle-crt/sessions',{symbol,broker,start,end}));
      }else{
        const request=full?{...form,phase2:true,phase3:true,expanded:true,child_frame:child}:form.phase3?{...form,child_frame:child}:form;
        setResult(await api.post<Result>('/three-candle-crt/backtest',request));
      }
    }
    catch(e){setError(e instanceof Error?e.message:String(e));}
    finally{setBusy(false);}
  }
  return <section className="card strategy-block three-candle" aria-label="Three-Candle CRT">
    <SectionTitle eyebrow="MYTREADE / LESSON 11" title="Three-Candle CRT" action={<Badge tone="blue">{forward?'Paper only':'Historical replay'}</Badge>}/>
    <div className="strategy-actions" role="group" aria-label="Research mode">
      {['CRT','Sessions','Combined filters','NY reversal','EURUSD forward'].map(v=><button key={v} type="button" disabled={busy} aria-pressed={view===v}
        className={view===v?'btn btn-primary':'small-tool'} onClick={()=>{setView(v);setResult(undefined);setSessions(undefined);setNy(undefined);setError('');}}>{v}</button>)}
    </div>
    {forward?<CrtForward/>:<>
    {reversal?<p>Compare an intrabar break with a five-minute close on the same H4 and H1 reclaims. Both use SMT with {peers[form.symbol]} and a 2R target.</p>:
      standalone?<SessionRules/>:full?<p>Compare sessions, 62% retracement and 20/40/60-day sweeps. The full combination requires prior SMT, a child FVG after a second shift, a New York model window and the correct half of candle one.</p>:
      <div className="strategy-actions"><span>1 · Tap support or resistance</span><span>2 · Sweep one side and close inside</span><span>3 · Confirm and retest</span></div>}
    <form onSubmit={e=>{e.preventDefault();void run();}}>
      {view==='CRT'&&<div className="crt-comparisons">
      <label className="crt-compare"><Input type="checkbox" disabled={busy} checked={form.phase2} onChange={e=>edit('phase2',e.target.checked)}/>
        Compare entry zones with the level retest</label>
      {form.phase2&&<label className="crt-compare"><Input type="checkbox" disabled={busy} checked={form.phase3} onChange={e=>edit('phase3',e.target.checked)}/>
        Compare confirmation filters · {form.broker==='mt5'?`SMT with ${peers[form.symbol]} and `:''}{form.frames.replace('/',' → ')} → {child}</label>}
      </div>}
      <fieldset disabled={busy} className="strategy-fields">
        <label>Tick archive<SelectControl value={form.broker} onChange={e=>edit('broker',e.target.value)}>
          <option value="mt5">MetaQuotes</option><option value="exness">Exness</option>
        </SelectControl></label>
        <label>Pair<SelectControl value={form.symbol} onChange={e=>edit('symbol',e.target.value)}>
          <option>GBPUSD</option><option>AUDUSD</option><option>EURUSD</option><option>NZDUSD</option>
        </SelectControl></label>
        {reversal&&<>
          <label>SMT reference<SelectControl value={rules.smt_reference} onChange={e=>configure({smt_reference:e.target.value,first_hour:e.target.value==='session'?7:6})}>
            <option value="hourly">Prior hourly extremes</option><option value="session">Pre-NY range</option>
          </SelectControl></label>
          <label>First sweep hour (NY)<SelectControl value={rules.first_hour} onChange={e=>configure({first_hour:Number(e.target.value)})}>
            {rules.smt_reference==='hourly'&&<option value="6">06:00</option>}<option value="7">07:00</option>
          </SelectControl></label>
          <label>Retest price<SelectControl value={rules.use_fvg?'gap':'level'} onChange={e=>configure({use_fvg:e.target.value==='gap'})}>
            <option value="gap">Fresh FVG or level</option><option value="level">Broken level only</option>
          </SelectControl></label>
          <label className="crt-compare"><Input type="checkbox" checked={rules.require_daily} onChange={e=>configure({require_daily:e.target.checked})}/>Require daily sweep</label>
        </>}
        {!standalone&&!reversal&&<label>Range → entry<SelectControl value={form.frames} onChange={e=>edit('frames',e.target.value)}>
          <option value="D1/H1">D1 → H1</option><option value="H4/M15">H4 → M15</option>
        </SelectControl></label>}
        {!standalone&&!reversal&&(form.phase3||full)&&form.frames==='H4/M15'&&<label>Third timeframe<SelectControl value={intraday} onChange={e=>{
          setIntraday(e.target.value);setResult(undefined);setError('');
        }}>
          <option value="M3">M3 · HW-12</option><option value="M1">M1 · MyTreade</option>
        </SelectControl></label>}
        <label>First FX day<Input type="date" required value={form.start} max={form.end} onChange={e=>edit('start',e.target.value)}/></label>
        <label>Last FX day<Input type="date" required value={form.end} min={form.start} onChange={e=>edit('end',e.target.value)}/></label>
        {!standalone&&<label>Extra round-trip cost<SelectControl value={reversal?nyCost:form.extra_cost_points} onChange={e=>{
          if(reversal){setNyCost(Number(e.target.value));setNy(undefined);setError('');}
          else edit('extra_cost_points',Number(e.target.value));
        }}>
          <option value="0">Spread only</option><option value="2">+0.2 pip</option>
          <option value="5">+0.5 pip</option><option value="10">+1.0 pip</option>
        </SelectControl></label>}
        <button type="submit" className="btn btn-primary">{busy?'Running…':reversal?'Compare entries':standalone?'Backtest sessions':full?'Run combined filters':'Backtest CRT'}</button>
      </fieldset>
    </form>
    {reversal&&<details>
      <summary>New York rules and execution</summary>
      <p>At the H1 close, compare the paired extremes over the prior two to six hours or use the 17:00–07:00 range. One pair must sweep while the other holds. The session reference needs a full hour after 07:00.</p>
      <p>Use the first eligible setup each day. Compare the first bid beyond the MSS or CISD level with the first M5 close beyond it. Both orders wait for a later retest. If the H1 closes beyond the level, both can arm together.</p>
      <p>Limits expire at 11:00 New York. The stop sits one point beyond the H1 sweep. Exit at 2R or from 16:55. Spreads and the selected cost apply. The original benchmark keeps its daily sweep, session SMT and M5 shift rules fixed.</p>
    </details>}
    {!standalone&&!reversal&&<>
    {(form.phase3||full)&&form.broker==='exness'&&<Notice>Exness has no matching peer archive. Studies that require SMT are omitted.</Notice>}
    {form.frames==='D1/H1'&&
      <Notice>Daily setups need five complete FX days. The first quote may arrive up to 15 minutes after the 17:00 New York open. Later gaps over five minutes reset history.</Notice>}
    <details>
      <summary>Rules and execution assumptions</summary>
      {full&&<p>Session filters require arming and filling in the same window. Asia runs 20–00, London 02–05 and NY AM 07–11 in New York. Silver Bullet hours are tested separately. IPDA uses complete prior FX days. The 62% leg runs from the sweep extreme to the best price through confirmation.</p>}
      {(form.phase3||full)&&<p>SMT compares matching swings on two markets after a sweep. Both swings need two bars on each side, a two-bar matching window and one additional close. Same-time signals are excluded. The third timeframe requires another shift of the same type. Nested zones also require a defended higher-frame gap and a later test of an intermediate gap or order block.</p>}
      <p>FX days close at 17:00 New York. Candle one tests a previously confirmed swing from up to 20 bars. Candle two must finish strictly inside after taking one boundary.</p>
      <p>A market structure shift (MSS) breaks a lower swing high or higher swing low with a body at least half the range. A change in state of delivery (CISD) closes through the first open of the preceding opposite run. Each uses the broken level as a retest limit.</p>
      {form.phase2&&<p>Zone entries wait for the first matching zone at or after confirmation. A fair value gap requires a directional impulse. An unused order block also needs a linked structure break. A close through a prior gap or block can flip its role. Breakers require another structure break. Each limit uses the near edge on a later quote.</p>}
      {(form.phase3||full)&&<p>A missing child candle stops new entries. An open position still uses executable quotes until a gap exceeds five minutes.</p>}
      <p>The stop sits one price point beyond candle two and the target is the opposite edge of candle one. Orders expire five minutes before candle three ends. Open trades exit on the next available quote within the candle. Archived bid/ask spreads apply. The extra cost is deducted once per closed trade. Maximum study length is five years.</p>
    </details></>}
    <ExampleJournal/>
    {busy&&<div role="status" className="strategy-actions"><Spinner/>Verifying daily files and replaying quotes…</div>}
    {error&&<Notice tone="red">{error}</Notice>}
    {result&&<Comparison result={result}/>}
    {ny&&<>
      <div className="strategy-actions"><span>{ny.feed} · {ny.peer} peer · archived spread + {ny.request.extra_cost_points/10} pip per trade</span>
        <button className="small-tool" type="button" onClick={()=>download(ny)}>Download NY evidence</button></div>
      <ResearchTable rows={{'Intrabar break':ny.variants.intrabar,'M5 candle close':ny.variants.close,'Original session rules':ny.reference}} title={ny.request.symbol+' · New York reversal'} timing/>
    </>}
    {sessions&&<SessionStudies result={sessions}/>}
    </>}
  </section>;
}
