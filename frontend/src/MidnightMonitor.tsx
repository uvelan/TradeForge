import {useEffect, useState} from 'react';
import {api} from './api';
import {SelectControl} from './FormControls';
import {patternName} from './MidnightLearning';
import './midnightMonitor.css';

const brokers:Record<string,string> = {'brokers-mt5':'MetaQuotes Demo',exness:'Exness Standard',dukascopy:'Dukascopy'};
const policies:Record<string,string> = {
  control:'Phase 5 control',forward:'Phase 6 confirmation',continuation:'Phase 7 continuation',
  regime:'Phase 8 regime',confirmed:'Cross-broker confirmation',paper:'Paper with rollback'
};
type Score = {orders:number;filled:number;closed:number;days:number;wins:number;stale:number;
  unresolved:number;win_pct:number|null;net:number;drawdown:number};
type Ticket = {case:string;day:string;decision:number;side:string;pattern:string;entry:number;stop:number;
  target:number;units:number;risk_usd:number;net_r:number|null;reason:string;state:string;route?:string;peers?:string[]};
type Portfolio = {equity_usd:number;drawdown_usd:number;weekly_limit_usd:number;drawdown_limit_usd:number;
  accepted:number;blocked:number;closed:number;halt:string|null;pending?:boolean;last?:string|null;
  ledger:{pair:string;case:string;day:string;blocked:string|null;pnl_usd:number|null}[]};
type Result = {portfolio:Portfolio;sessions:number;complete:number;last:string|null;first_session:string;next_session:string;
  peers:string[];missing:string[];waiting:boolean;review_days:number;review:string[];run:string;
  next_policy:string;stops:Record<string,{day:string;reason:string}>;scores:Record<string,Score>;
  ledger:Ticket[];confirmed:Ticket[]};
const ny = new Intl.DateTimeFormat('en-GB',{timeZone:'America/New_York',hour:'2-digit',minute:'2-digit'});
const price = (value:number)=>(value/100000).toFixed(5);
const usd = (value:number)=>value.toLocaleString('en-US',{style:'currency',currency:'USD'});
const net = (value:number|null)=>value===null?'—':(value>0?'+':'')+value.toFixed(2)+'R';
const names = (ids:string[])=>ids.map(id=>brokers[id]).join(' or ');

export function MidnightMonitor({pair,label,close}:{pair:string;label?:string;close:()=>void}){
  const [broker,chooseBroker]=useState(label?.startsWith('Exness')?'exness':label?.startsWith('Dukascopy')?'dukascopy':'brokers-mt5');
  const [symbol,choosePair]=useState(pair);
  const [scope,chooseScope]=useState('historical');
  const [audit,chooseAudit]=useState('ledger');
  const [revision,reload]=useState(0);
  const [state,show]=useState<{key:string;data?:Result;error?:string}>();
  const path='/midnight-monitor/performance?'+new URLSearchParams({broker,symbol,scope});
  const key=path+'#'+revision;
  useEffect(()=>{
    const controller=new AbortController();
    const load=()=>api.get<Result>(path,{signal:controller.signal}).then(data=>{
      if(!controller.signal.aborted)show({key,data});
    }).catch(e=>{if(!controller.signal.aborted)show({key,error:e.message});});
    void load();
    const timer=scope==='prospective'?window.setInterval(load,60000):undefined;
    return ()=>{controller.abort();window.clearInterval(timer);};
  },[key,path,scope]);
  const data=state?.key===key?state.data:undefined;
  const book=data?.portfolio;
  const history=scope==='historical';
  const tickets=audit==='ledger'?data?.ledger:data?.confirmed;
  return <section className="midnight-replay midnight-learning terminal-suite paper-monitor" aria-label="Midnight paper validation">
    <header className="midnight-heading"><h1>Paper validation</h1><button onClick={close}>Return to replay</button></header>
    <div className="midnight-toolbar">
      <label>Broker<SelectControl value={broker} onChange={e=>chooseBroker(e.target.value)}>
        {Object.entries(brokers).map(([id,name])=><option key={id} value={id}>{name}</option>)}</SelectControl></label>
      <label>Pair<SelectControl value={symbol} onChange={e=>choosePair(e.target.value)}><option>AUDUSD</option><option>GBPUSD</option></SelectControl></label>
      <label>Sample<SelectControl value={scope} onChange={e=>chooseScope(e.target.value)}>
        <option value="historical">Historical rehearsal</option><option value="prospective">Independent forward</option></SelectControl></label>
      <button onClick={()=>reload(x=>x+1)}>Refresh</button>
    </div>
    {state?.key===key&&state.error?<p role="alert">{state.error}</p>:!data?<p role="status">Checking study receipts…</p>:<>
      <div className="paper-route" role="status">
        <strong>{history?'Historical rehearsal':'Independent forward'} · {data.sessions.toLocaleString('en-US')} sessions{data.last?' through '+data.last:''}</strong>
        {data.sessions>0&&<span>{data.complete.toLocaleString('en-US')} with complete coverage · {data.stops.confirmed?
          'Switched to control after '+data.stops.confirmed.day+' · '+data.stops.confirmed.reason:'Cross-broker confirmation active in simulation'}</span>}
        {!history&&<span>{data.next_session} · {data.waiting?'Waiting for the New York session to close':data.missing.length?
          'Awaiting verified results from '+data.missing.map(id=>brokers[id]).join(', '):'Awaiting monitor sync'}</span>}
      </div>
      <p>Confirmation requires {names(data.peers)} to submit the same setup, direction and pair at the same decision time. This simulation cannot send broker orders or promote a model.</p>
      {book&&<section aria-label="USD portfolio" className="paper-book">
        <h2>{brokers[broker]} · AUDUSD and GBPUSD</h2>
        {book.halt&&<p role="alert">Paper orders stopped · {book.halt}</p>}
        {book.pending&&<p>Waiting for verified portfolio entries. The pair results below may be newer.</p>}
        <dl>{[['Paper equity',usd(book.equity_usd)],['Max drawdown',usd(book.drawdown_usd)],
          ['Accepted',book.accepted],['Blocked',book.blocked],['Closed',book.closed]].map(([k,v])=>
          <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <p>Both pairs share one USD order per New York day. Planned risk stays within 0.5% of equity, a {usd(book.weekly_limit_usd)} weekly loss budget and a {usd(book.drawdown_limit_usd)} drawdown budget.</p>
      </section>}
      {data.sessions>0&&<>
        <h2>{symbol} before portfolio limits</h2>
        <div className="learning-scroll"><table aria-label="Policy performance">
          <thead><tr>{['Policy','Orders','Stale','Filled','Closed','Wins','Win rate','Drawdown','Net R','Monitor'].map(h=><th key={h}>{h}</th>)}</tr></thead>
          <tbody>{Object.entries(policies).map(([id,name])=>{
            const s=data.scores[id], stop=data.stops[id];
            return <tr key={id} className={id==='paper'?'paper-total':''}>
              <th>{name}</th><td>{s.orders}</td><td>{s.stale}</td><td>{s.filled}</td><td>{s.closed}</td><td>{s.wins}</td>
              <td>{s.win_pct===null?'—':s.win_pct.toFixed(2)+'%'}</td><td>{s.closed?s.drawdown.toFixed(2)+'R':'—'}</td>
              <td className={s.net<0?'paper-loss':s.net>0?'paper-gain':''}>{net(s.closed?s.net:null)}</td>
              <td>{id==='paper'?(data.stops.confirmed?'Rolled back':'Simulation'):id==='control'?'Baseline':stop?
                stop.reason+' · '+stop.day:data.review.includes(id)?'Review required':s.days+' days with closes'}</td>
            </tr>;
          })}</tbody>
        </table></div>
        <details><summary>How rollback and review work</summary>
          <p>The paper route starts with cross-broker confirmation. An unresolved execution, a 3R drawdown or a deficit of 2R after five days with closes on either side switches it to the control from the next session. Each comparison keeps running separately.</p>
          <p>Manual review requires at least {data.review_days} forward days with closes for each policy, positive net R above the control, no deeper drawdown and no lower win rate. Historical results never qualify.</p>
        </details>
        <div className="midnight-heading"><h2>{symbol} order history</h2>
          <label>Show<SelectControl value={audit} onChange={e=>chooseAudit(e.target.value)}>
            <option value="ledger">Paper with rollback</option><option value="confirmed">All confirmations</option></SelectControl></label></div>
        {!tickets?.length?<p>No orders in this sample.</p>:<div className="learning-scroll"><table aria-label="Simulated orders">
          <thead><tr>{['New York time','Setup','Side','Confirmed by',...(audit==='ledger'?['Portfolio']:[]),'Entry','Stop','Target','Units','Risk USD','Pair outcome','Pair R'].map(h=><th key={h}>{h}</th>)}</tr></thead>
          <tbody>{[...tickets].reverse().map(t=>{
            const decision=book?.ledger.find(row=>row.pair===symbol&&row.day===t.day&&row.case===t.case);
            const time=t.day+' '+ny.format(t.decision*1000);
            const url='/?midnight='+symbol+'/'+t.day+'/adaptive&policy=regime&case='+t.case+'&at='+t.decision+'&run='+data.run;
            return <tr key={t.day+t.case}>
              <td>{history?<a href={url} target="_blank" rel="noopener">{time}</a>:time}</td>
              <td>{patternName(t.pattern)}</td><td>{t.side}</td><td>{t.peers?.map(id=>brokers[id]).join(', ')??'Control'}</td>
              {audit==='ledger'&&<td>{decision?decision.blocked??(decision.pnl_usd===null?'Accepted':usd(decision.pnl_usd)):book?.halt?'Stopped':'Pending'}</td>}
              <td>{price(t.entry)}</td><td>{price(t.stop)}</td><td>{price(t.target)}</td>
              <td>{t.units.toLocaleString('en-US')}</td><td>{t.risk_usd.toFixed(2)}</td><td>{(t.reason??t.state).replaceAll('_',' ').toLowerCase()}</td>
              <td>{net(t.net_r)}</td></tr>;
          })}</tbody>
        </table></div>}
      </>}
    </>}
  </section>;
}
