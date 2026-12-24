import {useMemo,useRef,useState,type RefObject} from 'react';
import {History,ChevronRight} from 'lucide-react';
import {includesMarket,type Market} from './agentEvidence';
import type {Day} from './markets/model';
import {useData} from './useResearchData';
import {applyRule,book,cash,currency,defaults,isPair,isPooled,usesScreen,pairKeys,pairLabels,type Rule,type Session,type Settings} from './replayTrades';
import {ReplayModel,DecisionLog,ModelComparison,type ModelResult} from './ReplayModel';
import {TradePlayback} from './TradePlayback';

type Replay={previous_model?:ModelResult['data'];saved_model?:ModelResult['data'];day:string;sessions:Session[];horizon:number;truncated:boolean};
type Accounts=typeof defaults;
const tone=(n:number)=>n>0?'SHADOW_WIN':n<0?'SHADOW_LOSS':'';
const name=(s:Session)=>s.symbol+' · '+s.venue;
const strategy=(s:Session)=>isPair(s.variant)?pairLabels[s.variant]:s.venue==='FX'?'Fair value gap':'Cash trend';
function Player({s,settings,horizon}:{s:Session;settings:Settings;horizon:number}){
  const data=useData<Day>('/markets/history/'+s.id,0);
  const ledger=useMemo(()=>book(s,horizon,settings),[s,horizon,settings]);
  if(data?.error)return <p role="alert">{data.error}</p>;
  if(!data?.data)return <p role="status">Loading captured prices…</p>;
  return <TradePlayback s={s} ledger={ledger} horizon={horizon} settings={settings} bars={data.data.bars}/>;
}

function RuleReview({original,accounts,horizon,rule}:{original:Session[];accounts:Accounts;horizon:number;rule:Rule}){
  const cooldown=original[0].paced?.cooldown;
  if(!cooldown||!original.every(s=>s.paced?.cooldown===cooldown))return null;
  const raw=original.reduce((n,s)=>n+(isPair(rule)?s[rule]!.slots:s.signals.length),0);
  const variants:Rule[]=['original','paced'];
  if(original.every(s=>s.mtf))variants.push('mtf');
  if(original.every(s=>s.selective))variants.push('selective');
  if(original.every(s=>s.refined))variants.push('refined');
  const pairs=pairKeys.filter(key=>original.every(s=>s[key]));
  variants.push(...pairs);
  const labels={...pairLabels,original:'Original',paced:cooldown+'m cooldown',mtf:'M1 + M5 + M15',selective:'MTF + cost filter',refined:'Market-specific MTF'};
  const overlap=original.reduce((n,s)=>n+(rule==='original'?s.signals.filter(e=>e.skip==='Overlap').length:s[rule]!.overlapping),0);
  const cooling=rule==='original'?0:original.reduce((n,s)=>n+s[rule]!.cooling,0);
  const filters={history:'insufficient history',direction:'failed M5 direction',breakout:'failed M15 breakout',
    failed_hold:'lost breakout level',cost:'range too small for charges',momentum:'weak M1 close',retest:'no FX retest',
    bias:'flat or disallowed direction',trigger:'weak or opposing trigger',edge:'no breakout',agreement:'too few agreeing timeframes',
    late:'too late for exit',model_skip:'declined by model',session_gap:'incomplete session history',volume:'no volume',vwap:'below session VWAP',
    pullback:'no VWAP pullback',hours:'outside London and New York overlap',quote_gap:'missing quote or history',
    entry_impulse:'5m move below charges',quiet:'recent range too small',impulse:'weak or stretched move',duplicate:'duplicate signals merged',conflict:'conflicting signals',
    participation_missing:'missing sector or volume history',sector_gap:'incomplete sector window',sector_weak:'failed sector comparison',
    volume_gap:'missing volume reference',low_rvol:'low relative volume',liquidity:'insufficient turnover or capacity',
    half_clearance:'breakout below half of charges',clearance:'breakout smaller than charges',reward:'below minimum net reward',reward_history:'incomplete reward history',
    local_trend:'M15 and H1 alignment missing',vwap_extended:'more than one 15m range above VWAP',
    extended:'too far from breakout',body:'weak M5 body',paused:'after two losses'};
  const rejected=Object.entries(filters).map(([key,label])=>({label,count:original.reduce((n,s)=>{
    if(isPair(rule)&&key==='history')return n+s[rule]!.slots-s[rule]!.checks;
    const reasons:Record<string,number>|undefined=rule==='mtf'||rule==='selective'||rule==='refined'||isPair(rule)?s[rule]?.rejected:undefined;
    return n+(reasons?.[key]??0);
  },0)})).filter(r=>r.count);
  return <section aria-label="Rule comparison">
    <div className="ag-report-line"><strong>{labels[rule]}</strong>
      <span>{raw} {isPair(rule)?'scheduled closes':'raw matches'}</span>
      {rejected.map(r=><span key={r.label}>{r.count} {r.label}</span>)}
      <span>{overlap} during a position window</span>
      {rule!=='original'&&<span>{cooling} during cooldown</span>}
      <strong>{raw-overlap-cooling-rejected.reduce((n,r)=>n+r.count,0)} eligible signals</strong>
    </div>
    <div className="ag-ledger"><table>
      <thead><tr><th>Market</th><th>Rule</th><th>Checks</th><th>Trades</th><th>Wins</th><th>Gross P&amp;L</th><th>Costs</th><th>Net P&amp;L</th></tr></thead>
      <tbody>{(['INR','USD'] as const).map(unit=>{
        const group=original.filter(s=>currency(s)===unit);
        const money=(n:number)=>cash(n,unit==='USD');
        return group.length>0&&variants.map(variant=>{
          const sessions=group.map(s=>applyRule(s,variant));
          const checks=sessions.reduce((n,s)=>n+s.checks,0);
          const trades=sessions.flatMap(s=>book(s,horizon,accounts[unit]).trades);
          const net=trades.reduce((v,t)=>v+t.net,0),costs=trades.reduce((v,t)=>v+t.cost,0);
          const missing=usesScreen(variant)?sessions.filter(s=>!s[variant]?.available).length:0;
          return <tr key={unit+variant} aria-current={rule===variant}><td>{unit==='USD'?'Forex':'India'}</td>
            <td>{labels[variant]}{missing>0&&missing<sessions.length?' (partial)':''}</td><td>{checks}</td>{missing===sessions.length||isPair(variant)&&!checks?<td colSpan={5}>Insufficient history</td>:<>
            <td>{trades.length}</td>
            <td>{trades.filter(t=>t.net>0).length}</td><td>{money(net+costs)}</td>
            <td>{money(costs)}</td><td data-outcome={tone(net)}>{money(net)}</td></>}</tr>;
        });
      })}</tbody>
    </table></div>
    {pairs.includes('combined')&&<p>Each five-pair rule shares one position, cooldown and loss pause per symbol across timeframes and both Indian exchanges. Individual tests can overlap.</p>}
    {pairs.length>0&&<p>{original[0].m15_m1?.required?'Individual pairs require 3 of 5 frames in India and 4 of 5 in Forex. ':''}
      Each pair tests higher-frame direction at lower-frame closes. Checks exclude incomplete windows.
      Each row runs separately. {pairs.length<5&&'Daily and weekly tests need saved prior sessions for every listing in view.'}</p>}
    <p>Filtered rules wait {cooldown} minutes after each holding window.
      Managed exits may occur before the 15m Indian or 5m Forex limit. Other rules use fixed holding periods.
      Gaps, session ends and insufficient funds can prevent entries. This is a fixed replay rule. Live workers stay unchanged.</p>
  </section>;
}

function RewardReview({rows,rule}:{rows:Session[];rule:'managed'|'targeted'|'adaptive'|'model'}){
  const checks=rows.flatMap(s=>s[rule]?.reward_checks?.map(c=>({s,c}))??[]).sort((a,b)=>a.c.at-b.c.at);
  if(!checks.length)return <p>No signals reached the net reward check.</p>;
  return <section aria-label="Net reward checks">
    <div className="ag-report-line"><strong>Net reward checks</strong><span>Four completed holding windows · Before merging signals, cooldown and position limits</span></div>
    <p>Estimated net reward uses the lower of the average move and cap, less estimated costs. India uses directional returns and caps at the median favourable close excursion. Forex samples exits at one charge down or two up, capped at half the median range. Estimates can be wrong.</p>
    <div className="ag-ledger"><table><thead><tr>{['Time','Listing','Pair','Side','Average move','Cap','Cost','Net estimate','Minimum',...((rule==='adaptive'||rule==='model')?[rule==='model'?'Base target':'Gross target']:[]),'Result'].map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{checks.map(({s,c})=>{
        const fx=s.venue==='FX',money=(v?:number)=>v==null?'—':cash(v,fx);
        return <tr key={s.id+c.at+c.key}>
          <td>{new Date(c.at+(fx?0:19800000)).toISOString().slice(11,16)} {fx?'UTC':'IST'}</td>
          <td>{name(s)}</td><td>{pairLabels[c.key]}</td><td>{c.side}</td>
          <td>{money(c.average_move)}</td><td>{money(c.reward_cap)}</td><td>{money(c.estimate)}</td>
          <td>{money(c.expected_net)}</td><td>{money(c.minimum_net)}</td>{(rule==='adaptive'||rule==='model')&&<td>{money(c.gross_target)}</td>}
          <td>{c.reason==='reward_history'?'History gap':c.reason?'Below minimum':'Passed'}</td></tr>;
      })}</tbody></table></div>
  </section>;
}

function ParticipationReview({rows,rule}:{rows:Session[];rule:'model'|'adaptive'|'targeted'|'managed'|'aligned'|'screened'}){
  const candidates=rows.flatMap(s=>s[rule]?.candidates?.map(c=>({s,c}))??[]).sort((a,b)=>a.c.at-b.c.at);
  if(!candidates.length)return null;
  const reasons:Record<string,string>={sector_gap:'Sector gap',sector_weak:'Sector comparison',volume_gap:'Volume gap',
    impulse:'Stretched 5m move',entry_impulse:'5m move below cost',half_clearance:'Below half of cost',low_rvol:'Low volume',liquidity:'Turnover or size',clearance:'Breakout below cost',reward:'Low net reward',reward_history:'Missing reward history'};
  return <section aria-label="India entry checks">
    <div className="ag-report-line"><strong>India entry checks</strong><span>First failed check before merging signals and applying cooldown</span></div>
    <div className="ag-ledger"><table>
      <thead><tr>{['IST','Listing','Pair','Sector','Excess · 15m','Relative volume','Turnover / min','Order share',...((rule==='adaptive'||rule==='model')?['5m move / median range']:[]),'Breakout / cost','Result'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{candidates.map(({s,c})=><tr key={s.id+c.at+c.key}>
        <td>{new Date(c.at+19800000).toISOString().slice(11,16)}</td><td>{name(s)}</td>
        <td>{pairLabels[c.key]}</td><td>{s[rule]?.sector}</td>
        <td>{c.excess_bps==null?'—':c.excess_bps.toFixed(2)+' bps'}</td><td>{c.rvol==null?'—':c.rvol.toFixed(2)+'×'}</td>
        <td>{c.turnover==null?'—':cash(c.turnover,false)}</td><td>{c.participation==null?'—':c.participation.toPrecision(2)+'%'}</td>
        {(rule==='adaptive'||rule==='model')&&<td>{c.impulse==null?'—':(c.impulse/s.scale).toFixed(2)+' / '+(c.typical_range!/s.scale).toFixed(2)}</td>}
        <td>{c.clearance==null?'—':cash(c.clearance,false)} / {cash(c.estimate,false)}</td>
        <td>{c.reason?reasons[c.reason]??c.reason:'Passed'}</td>
      </tr>)}</tbody>
    </table></div>
  </section>;
}

function SessionReport({rows,original,active,select,accounts,horizon,report,previous,version}:{version:number;previous?:ModelResult['data'];rows:Session[];original:Session[];active:Session;select:(id:string)=>void;accounts:Accounts;horizon:number;report:RefObject<HTMLDetailsElement|null>}){
  const results=rows.map(s=>({s,b:book(s,horizon,accounts[currency(s)])}));
  return <details className="ag-panel ag-replay" ref={report}>
    <summary>Full session results · {rows.length} listings · {rows.reduce((n,s)=>n+s.signals.length,0)} signals</summary>
    <p>Includes future results beyond the playback clock. Each listing has its own simulated balance. Select a row to replay it.</p>
    <RuleReview original={original} accounts={accounts} horizon={horizon} rule={active.variant??'original'}/>
    {(active.variant==='managed'||active.variant==='targeted'||active.variant==='adaptive'||active.variant==='model')&&<RewardReview rows={rows} rule={active.variant}/>}
    {active.variant==='model'&&previous&&<ModelComparison currentVersion={version} rows={rows} accounts={accounts} previous={previous} horizon={horizon}/>}
    {active.variant==='model'&&<DecisionLog rows={rows}/>}
    {usesScreen(active.variant)&&<ParticipationReview rows={rows} rule={active.variant}/>}
    {(['INR','USD'] as const).map(unit=>{
      const group=results.filter(({s})=>currency(s)===unit);
      if(!group.length)return null;
      const total=group.reduce((sum,{b})=>sum+b.net,0),money=(n:number)=>cash(n,unit==='USD');
      return <div className="ag-report-line" key={unit}>
        <strong>{unit==='USD'?'Forex':'India'} · {group.reduce((sum,{b})=>sum+b.trades.length,0)} trades</strong>
        <span className="ag-gain">Gross profit {money(group.reduce((sum,{b})=>sum+b.gains,0))}</span>
        <span className="ag-loss">Gross loss {money(group.reduce((sum,{b})=>sum+b.losses,0))}</span>
        <span>Costs {money(group.reduce((sum,{b})=>sum+b.costs,0))}</span>
        <strong data-outcome={tone(total)}>Net P&amp;L {money(total)}</strong>
      </div>;
    })}
    <div className="ag-replay-row"><span>Instrument</span><span>Strategy</span><span>Bars</span><span>Signals</span><span>Peak invested</span><span>Net P&L</span></div>
    {results.map(({s,b})=>{
      const fx=s.venue==='FX',money=(v:number)=>cash(v,fx);
      const wins=b.trades.filter(t=>t.net>0).length;
      return <div key={s.id}>
        <button className="ag-replay-row" aria-pressed={active.id===s.id} onClick={()=>select(s.id)}>
          <span><b>{name(s)}</b><small>{s.provider} · {s.basis}</small></span>
          <span>{strategy(s)}<small>{s.checks.toLocaleString('en-US')} checks</small></span>
          <span>{s.count.toLocaleString('en-US')}{s.missing>0&&<small className="ag-missing">{s.missing} missing</small>}</span>
          <span>{s.signals.length}<small>{b.trades.length} trades</small></span>
          <code>{money(b.peak)}</code>
          <b data-outcome={tone(b.net)}>{money(b.net)}</b><ChevronRight size={15}/>
        </button>
        <div className="ag-report-line"><span data-outcome={tone(b.gains)}>Gross profit {money(b.gains)}</span><span data-outcome={tone(b.losses)}>Gross loss {money(b.losses)}</span>
          <span>Costs {money(b.costs)}</span><span>Final balance {money(b.balance)}</span>
          <span>{wins} wins · {b.trades.filter(t=>t.net===0).length} flat · {b.trades.filter(t=>t.net<0).length} losses · {b.skipped.size} skipped</span></div>
      </div>;
    })}
  </details>;
}

export function AgentReplay({day,scope}:{day:string;scope:Market}){
  const [preference,choose]=useState<Rule|undefined>(()=>{
    const value=new URLSearchParams(location.search).get('agentPace');
    const pair=pairKeys.find(k=>k===value);
    if(pair)return pair;
    return value==='on'?'paced':value==='original'?'original':value==='mtf'?'mtf':value==='selective'?'selective':value==='refined'?'refined':undefined;
  });
  const [model,record]=useState<ModelResult>();
  const [selected,select]=useState(''),[accounts,configure]=useState(defaults);
  const [agreement,setAgreement]=useState(()=>new URLSearchParams(location.search).get('agentAgreement')==='on');
  const [restart,reset]=useState(0);
  const report=useRef<HTMLDetailsElement>(null);
  const query=new URLSearchParams({day,shares:String(accounts.INR.quantity),units:String(accounts.USD.quantity),
    inr:String(accounts.INR.capital),usd:String(accounts.USD.capital)});
  if(accounts.INR.cost!=null)query.set('inr_fee',String(accounts.INR.cost));
  if(accounts.USD.cost!=null)query.set('usd_fee',String(accounts.USD.cost));
  if(agreement)query.set('agreement','true');
  const result=useData<Replay>(day?'/markets/agents/replay?'+query+'&model_scope='+scope:null,0);
  if(!day)return <p>Choose a previous trading day.</p>;
  if(result?.error)return <p role="alert">{result.error}</p>;
  if(!result?.data)return <p role="status">Checking saved minute bars and evaluating strategy rules…</p>;
  const {sessions,horizon,truncated}=result.data;
  const saved=result.data.saved_model??result.data.previous_model;
  const current=model?.key===scope+'?'+query?model:saved?{
    key:scope+'?'+query,name:'Saved · '+(saved.provider==='ollama'?'Ollama':'OpenAI')+' · '+saved.model,data:saved
  }:undefined;
  const version=current?.data?.version??1;
  const previous=[result.data.saved_model,result.data.previous_model].find(run=>run&&(run.version??1)<version);
  const preferred=preference??(saved?'model':'adaptive');
  const original=sessions.filter(s=>includesMarket(scope,s.venue)).map(s=>({...s,model:current?.data?.schedules[s.id]}));
  const engine=<ReplayModel scope={scope} query={query} rows={original} truncated={truncated} result={current} active={preferred==='model'}
    set={run=>{record(run);choose('model');select('');reset(n=>n+1);
      const url=new URL(location.href);
      if(url.searchParams.has('agentReplay')){url.searchParams.set('agentPace','model');history.replaceState(history.state,'',url)}}}
    back={()=>{choose('adaptive');const url=new URL(location.href);
      if(url.searchParams.has('agentReplay')){url.searchParams.set('agentPace','adaptive');history.replaceState(history.state,'',url)}}}/>;
  if(preferred==='model'&&!current?.data)return <>{engine}{!current&&<p>Run the model for this selection. No saved model result is active.</p>}</>;
  const canCompare=original.every(s=>s.paced);
  const hasMtf=canCompare&&original.every(s=>s.mtf);
  const hasSelective=hasMtf&&original.every(s=>s.selective);
  const hasRefined=hasSelective&&original.every(s=>s.refined);
  const pairs=pairKeys.filter(key=>original.every(s=>s[key]));
  const requested=isPair(preferred)&&!pairs.includes(preferred)?pairs.find(isPooled)??'refined':preferred;
  const available=requested==='refined'&&!hasRefined?'selective':requested;
  const choice=available==='selective'&&!hasSelective?'mtf':available;
  const rule=canCompare&&(choice!=='mtf'||hasMtf)?choice:'original';
  const rows=original.map(s=>applyRule(s,rule));
  const active=rows.find(s=>s.id===selected)??rows.find(s=>s.venue==='NSE'&&s.signals.length)??rows.find(s=>s.signals.length)??rows[0];
  const date=new Date(day+'T00:00:00Z').toLocaleDateString('en-GB',{weekday:'long',day:'numeric',month:'long',year:'numeric',timeZone:'UTC'});
  if(!active)return <p>No eligible saved sessions for this market and date. {scope==='FX'
    ?'Choose a day with MT5 bid bars (UTC).'
    :scope==='ALL'?'Choose a day with MT5 bid bars or Indian trade bars.'
    :`Choose a day with ${scope==='INDIA'?'NSE or BSE':scope} cash trade bars (IST).`}</p>;
  const fx=active.venue==='FX',unit=currency(active),a=accounts[unit],step=fx?1000:1;
  return <>
    <div className="ag-line"><h2><History size={18}/>{date}</h2><span>Historical simulation · No orders</span></div>
    {engine}
    {truncated&&<p role="alert">Showing the most complete sessions from the first 100 eligible captures.</p>}
    <div className="ag-line">
      <div className="ag-tools">
        <select aria-label="Replay instrument" value={active.id} onChange={e=>select(e.target.value)}>
          {rows.map(s=><option key={s.id} value={s.id}>{name(s)}</option>)}
        </select>
        {canCompare&&<select aria-label="Replay rule" value={rule} onChange={e=>{
          const next=e.target.value as Rule;choose(next);
          const url=new URL(location.href);
          if(url.searchParams.has('agentReplay')){
            if(next==='original'&&!hasMtf)url.searchParams.delete('agentPace');
            else url.searchParams.set('agentPace',next==='paced'?'on':next);
            history.replaceState(history.state,'',url);
          }
        }}>
          {pairs.filter(isPooled).map(k=><option key={k} value={k}>{pairLabels[k]}</option>)}
          {hasRefined&&<option value="refined">Market-specific MTF</option>}
          {pairs.length>0&&<optgroup label="Individual tests · direction → entry">{pairs.filter(k=>!isPooled(k)).map(k=><option key={k} value={k}>{pairLabels[k]}</option>)}</optgroup>}
          {hasSelective&&<option value="selective">MTF + cost filter</option>}
          {hasMtf&&<option value="mtf">M1 + M5 + M15</option>}
          <option value="original">Original rule</option>
          <option value="paced">{active.paced!.cooldown} min cooldown</option>
        </select>}
        {isPair(rule)&&!isPooled(rule)&&<select aria-label="Timeframe filter" value={agreement?'on':'off'} onChange={e=>{
          const enabled=e.target.value==='on';
          setAgreement(enabled);
          const url=new URL(location.href);
          if(url.searchParams.has('agentReplay')){
            if(enabled)url.searchParams.set('agentAgreement','on');
            else url.searchParams.delete('agentAgreement');
            history.replaceState(history.state,'',url);
          }
        }}>
          <option value="off">Independent pairs</option>
          <option value="on">Require agreement</option>
        </select>}
        <span>{strategy(active)} · {active.provider} {active.basis.toLowerCase()}</span>
      </div>
      <div className="ag-tools"><span>{a.quantity.toLocaleString('en-US')} {fx?'units':a.quantity===1?'share':'shares'} · {active.horizon??horizon}m {rule==='managed'||rule==='targeted'||(rule==='adaptive'||rule==='model')?'limit':'exit'} · {a.cost!=null?cash(a.cost,fx)+' per trade':fx?
        (active.spread_minutes===active.count?'MT5 spread + commission':'Spread estimate + commission'):'Intraday fees + taxes'}</span>
        <button onClick={()=>{
          if(report.current){report.current.open=true;report.current.scrollIntoView({block:'start'})}
        }}>Full session P&amp;L</button></div>
    </div>
    {rule==='mtf'&&<p className="ag-mtf">M1 trigger · M5 must close in the same direction · M15 must close beyond the previous high or low · {active.cooldown}m cooldown</p>}
    {rule==='selective'&&<p className="ag-mtf">M1 momentum · M5 direction · M15 breakout holds{fx?' after a retest':''} · median of three M5 ranges ≥ twice estimated cost · {active.cooldown}m cooldown · pause after two net losses</p>}
    {rule==='refined'&&<p className="ag-mtf">{fx?
      'M15 breakout retested · M5 body at least half its range · M1 close within one typical M5 range of the breakout · median M5 range covers twice the cost':
      'M1 momentum · M5 direction · M15 breakout holds · both completed M15 ranges cover twice the cost'} · {active.cooldown}m cooldown · pause after two net losses</p>}
    {rule==='model'&&<p className="ag-mtf">The model can decline an eligible trade or choose its profit target. Check Full session P&amp;L for every decision. Early exits use the next minute open.</p>}
    {rule==='adaptive'&&<p className="ag-mtf">{fx?
      'Take profit at 75% of the median 5m range, with a floor of costs plus minimum net reward. Minimum net reward is 1.5× charges for three votes or 1× for four or five. Exit if the breakout fails or a gain fades back to costs.':
      'The 5m rise must cover charges and stay within the median 5m range. Require 50% of charges in net reward if the breakout falls short of costs, otherwise 25%. Take profit at costs plus that minimum. Stop at one charge of adverse movement.'} Early exits fill at the next minute open.</p>}
    {rule==='targeted'&&<p className="ag-mtf">{fx?
      'Minimum net reward is 1.5× charges with three votes or 1× with four or five. Exit if the breakout fails or a gain falls back to estimated charges.':
      'The 5m rise must cover charges and stay within the median 5m range. Minimum net reward is 25% of charges. Take profit at 1.25× charges or stop at a loss of 1× charges.'} Early exits use the next open after a minute closes.</p>}
    {rule==='managed'&&<p className="ag-mtf">{fx?
      'Minimum net reward equals estimated charges · Exit on a close back through the breakout level':
      'Minimum net reward is 25% of estimated charges · Stop at one charge of adverse movement · Trail by one charge after a gain of two charges'}</p>}
    {usesScreen(rule)&&<p className="ag-mtf">{(rule==='aligned'||rule==='managed'||rule==='targeted'||(rule==='adaptive'||rule==='model'))&&'Closed M15 and H1 candles must agree · '}Breakout must cover {(rule==='adaptive'||rule==='model')&&!fx?'at least half of ':''}estimated round-trip charges{!fx&&active[rule]?.available&&
      <> · Beat {active[rule].sector} over 15m · 5m volume ≥ 1.2× the median for that window over five prior sessions · Liquidity proxy uses median turnover ≥ ₹10 lakh/min and order size ≤ 1% of each minute’s volume</>}</p>}
    {isPooled(rule)&&<p className="ag-mtf">{fx?
      'Forex · At least '+active[rule]?.required+' of 5 frames agree · London and New York overlap · Directional 5m move within the median range · Range covers twice the estimated cost':
      (rule==='aligned'||rule==='managed'||rule==='targeted'||(rule==='adaptive'||rule==='model'))?'India · 3 of 5 frames agree · Buy above estimated VWAP by at most one recent 15m range · Exit at least 15 minutes before the close':
      'India · 3 of 5 frames agree · Buy above estimated session VWAP after a pullback in the last 15 minutes · Exit at least 15 minutes before the close'}
      {' · '}One trade per symbol at a time · 15m cooldown · Pause after two consecutive net losses</p>}
    {isPair(rule)&&!isPooled(rule)&&<p className="ag-mtf">{active.checks} of {active[rule]!.slots} closes checked · {active[rule]!.required&&
      <>At least {active[rule]!.required} of M15, H1, H4, D1 and W1 must agree · Missing candles have no vote · </>}
      Follow the last completed higher candle {fx?'in either direction':'long only'} · Lower candle closes beyond its predecessor with a body ≥ 50% of range · Higher range covers twice the cost · {active.cooldown}m cooldown · Pause after two net losses</p>}
    <Player key={active.id+':'+restart+':'+rule} s={active} settings={a} horizon={active.horizon??horizon}/>
    <details className="ag-panel ag-settings" key={unit} open={restart>0}>
      <summary>Replay settings · {unit} · {cash(a.capital,fx)} per listing</summary>
      <form className="ag-tools" onSubmit={e=>{
        e.preventDefault();
        const form=new FormData(e.currentTarget);
        configure({...accounts,[unit]:{capital:Math.round(Number(form.get('capital'))*100),
          quantity:Number(form.get('quantity')),cost:form.get('cost')===''?null:Math.round(Number(form.get('cost'))*100)}});
        reset(n=>n+1);
        e.currentTarget.closest('.ag')?.scrollIntoView({block:'start'});
      }}>
        <label>Starting capital ({unit})<input type="number" name="capital" required min="1" max="100000000" step="0.01" defaultValue={a.capital/100}/></label>
        <label>{fx?'Base units (steps of 1,000)':'Shares'}<input type="number" name="quantity" required min={step} max="1000000" step={step} defaultValue={a.quantity}/></label>
        <label>Round-trip cost ({unit})<input type="number" name="cost" placeholder="Auto" min="0" max="1000000" step="0.01" defaultValue={a.cost==null?'':a.cost/100}/></label>
        <button>Apply &amp; restart</button>
      </form>
      <p>Leave cost blank for automatic estimates. Enter a fixed amount to replace all charges for {unit}.
        {fx?' Automatic costs use the MT5 ask spread on the buy leg plus $3.50 per 100,000 units per side, rounded up to cents. Missing spreads use one pip.':
          ' Automatic estimates include brokerage, exchange fees, SEBI fees, GST, stamp duty and STT, allocated in paise.'}
        Full notional and estimated charges are reserved at entry. Open P&amp;L excludes costs.</p>
    </details>
    <SessionReport version={version} previous={previous} report={report} rows={rows} original={original} active={active} accounts={accounts} select={id=>{
      select(id);reset(n=>n+1);
      if(report.current)report.current.open=false;
      report.current?.closest('.ag')?.scrollIntoView({block:'start'});
    }} horizon={horizon}/>
    <p>Entries and early exits use the next open. Time exits use the final close of the holding window. Gross P&amp;L uses Indian trade prices or FX bids. Net P&amp;L deducts modeled charges. Slippage is excluded.</p>
    <small>{isPair(rule)?pairLabels[rule]:active.rule} · {active.missing} missing minutes {fx?'in UTC day':'in session'} · Capture {active.id}</small>
  </>;
}
