import {useEffect,useState} from 'react';
import {ChartCandlestick,ChevronRight,History} from 'lucide-react';
import {api} from './api';
import {PriceView} from './PriceView';
import type {PriceBar} from './priceProjection';
import {performance,risk,time,words,type Observation} from './agentEvidence';

type Chart={venue:string;symbol:string;at:number;scale:number;bars:PriceBar[]};
function FrozenChart({event}:{event:Observation}){
  const [chart,set]=useState<Chart>(),[error,fail]=useState('');
  useEffect(()=>{
    const controller=new AbortController();
    api.get<Chart>('/markets/agents/chart/'+event.trial,{signal:controller.signal}).then(c=>{
      if(c.symbol!==event.symbol||c.venue!==event.venue||c.at!==event.at)throw Error('Chart input does not match this decision.');
      if(!controller.signal.aborted)set(c);
    }).catch(e=>{if(!controller.signal.aborted)fail(e.message)});
    return ()=>controller.abort();
  },[event.trial,event.symbol,event.venue,event.at]);
  if(error)return <p role="alert">{error}</p>;
  if(!chart)return <p role="status">Reading frozen input…</p>;
  if(!chart.bars.length)return <p>No completed input bars.</p>;
  return <PriceView sourceFallback label={chart.symbol+' · M1 bid · UTC'} bars={chart.bars} digits={Math.log10(chart.scale)}
    scope={'agents.'+chart.venue+'.'+chart.symbol} marks={[{time:chart.bars.at(-1)!.time,label:'Last decision input'}]}/>;
}

export function EmptyHistory({children}:{children:string}){
  return <div className="ag-empty"><History size={24}/><strong>{children}</strong>
    <p>Check the market and date filters. New observations appear after the paper desk evaluates a monitored instrument.</p></div>;
}

function Details({event:e,all}:{event:Observation;all:Observation[]}){
  const [open,toggle]=useState(false);
  const trial=all.find(x=>x.id===e.trial);
  const outcome=all.find(x=>x.agent==='shadow'&&x.trial===e.trial);
  const m=e.metrics,review=e.report,scale=outcome?.scale;
  const price=(n?:number)=>n==null||!scale?'—':(n/scale).toFixed(Math.log10(scale));
  return <div className="ag-detail">
    <div className="ag-line"><strong>{e.symbol} · {e.side} {words(e.action)}</strong>
      {e.trial&&<button aria-expanded={open} onClick={()=>toggle(!open)}><ChartCandlestick size={15}/>{open?'Hide chart':'Decision chart'}</button>}</div>
    <p>{time(e.at)} UTC {e.version&&' · '+(e.agent==='trial'?'Rules '+e.version.slice(0,12):e.version)} {e.previous&&' from '+e.previous}</p>
    {e.agent==='smt'&&<a href={'/?scan.event='+encodeURIComponent(e.id)+'&scan.revision='+encodeURIComponent(e.action)}>
      Review {e.symbol} and {e.peer} in Signal Explorer</a>}
    {e.recorded!=null&&<p>Recorded {time(e.recorded)} UTC · {e.recorded-e.at} ms after the observation</p>}
    {open&&<FrozenChart event={e}/>}
    {m&&<>
      <p>{m.resolved} resolved in {m.sessions} sessions · {m.unknown} unknown · input quality {e.quality} / 10,000</p>
      <dl>{Object.entries({'Expectancy':m.expectancy_bps,'Baseline':m.baseline_bps,'Uncertainty':m.uncertainty_bps,
        'Drawdown':m.drawdown_bps,'Drawdown penalty':m.drawdown_penalty_bps,'Turnover penalty':m.turnover_penalty_bps,
        'Research score':m.score_bps,'Eligible score':e.score}).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{risk(value)}</dd></div>)}</dl>
      {m.min_resolved!=null&&<p>Minimum evidence · {m.min_resolved} resolved observations across {m.min_sessions} sessions</p>}
      <p>Selection uses a conservative return estimate and eligibility checks. A missing score means this variant did not qualify.</p></>}
    {review&&<>
      <p>{review.policy} · {review.resolved} resolved of {review.submitted} · {review.unknown} unknown · {review.sessions} sessions</p>
      <p>Development {risk(review.development?.expectancy_bps)} · Holdout {risk(review.holdout?.expectancy_bps)} · Baseline {risk(review.holdout?.baseline_bps)}</p>
      <p>{review.reasons.map(words).join(' · ')} {review.drift&&' · Performance drift detected'}</p></>}
    {outcome&&<p>Baseline shadow outcome · {words(outcome.action)} · {risk(outcome.net)}<br/>
      Entry {price(outcome.entry)} · Stop {price(outcome.stop)} · Target {price(outcome.target)} · Minimum reward/risk {outcome.rr==null?'—':outcome.rr/10000}</p>}
    {trial?.features&&<p>Frozen inputs in price units · {Object.entries(trial.features).map(([key,n])=>words(key)+' '+(n/trial.scale!).toFixed(Math.log10(trial.scale!))).join(' · ')}</p>}
    {trial?.variants&&<div className="ag-variants"><strong>Candidate rules · M1 {trial.peer&&' · Peer '+trial.peer}</strong>
      <p>{trial.variants.filter(v=>v.side==='BUY').length} buy · {trial.variants.filter(v=>v.side==='SELL').length} sell · {trial.variants.filter(v=>!v.side).length} without a direction</p>
      {trial.variants.map(v=><details key={v.version}><summary>{v.version} · {words(v.status)} {v.side}</summary>
        <p>{words(v.role)} · {words(v.reason)}</p>
        {v.grammar.setup&&<p>{words(v.grammar.setup)} → {words(v.grammar.trigger)}
          {v.grammar.confirmation?.map(c=>' + '+words(c))}<br/>{words(v.grammar.entry)} → {words(v.grammar.exit)}</p>}
        </details>)}</div>}
    {e.comparisons?.map(x=><p key={x.version}>{x.version} · {words(x.action)} · {risk(x.net)}</p>)}
    <small>Receipt · {e.id}</small>
  </div>;
}

export function HistoryList({rows,all,title}:{rows:Observation[];all:Observation[];title:string}){
  const [selected,choose]=useState(''),[limit,more]=useState(20);
  return <div className="ag-panel">
    <div className="ag-line"><h2>{title}</h2><span>{rows.length} events · UTC</span></div>
    {!rows.length&&<EmptyHistory>No matching events</EmptyHistory>}
    {rows.slice(0,limit).map(e=><div key={e.id}>
      <button className="ag-event" aria-expanded={selected===e.id} onClick={()=>choose(selected===e.id?'':e.id)}>
        <time title={time(e.recorded??e.at)+' UTC'}>{time(e.recorded??e.at).slice(5)}</time>
        <span><b>{e.symbol}</b> · {e.venue}<small>{words(e.agent)}</small></span>
        <span data-outcome={e.action}>{e.side} {words(e.action)}<small>{words(e.reason)}</small></span>
        <code>{risk(e.score??e.net)}</code><ChevronRight size={15}/>
      </button>
      {selected===e.id&&<Details event={e} all={all}/>}
    </div>)}
    {rows.length>limit&&<button className="ag-more" onClick={()=>more(limit+20)}>Show more</button>}
  </div>;
}

export function Results({rows}:{rows:Observation[]}){
  const [variant,select]=useState('');
  const variants=[...new Set(rows.flatMap(r=>r.comparisons?.map(c=>c.version)??[]))];
  const selected=variants.includes(variant)?variant:'';
  useEffect(()=>{if(variant&&!selected)select('')},[variant,selected]);
  const data=rows.filter(r=>r.agent==='shadow').flatMap(r=>{
    if(!selected)return [r];
    const v=r.comparisons?.find(c=>c.version===selected);
    return v&&v.action!=='NO_ACTION'?[{...r,net:v.net}]:[];
  });
  const p=performance(data),max=Math.max(...p.series),min=Math.min(...p.series);
  return <div className="ag-panel">
    <div className="ag-line"><h2>Shadow performance</h2><select aria-label="Strategy performance" value={selected} onChange={e=>select(e.target.value)}>
      <option value="">Baseline</option>{variants.map(v=><option key={v}>{v}</option>)}</select></div>
    {!p.n?<EmptyHistory>No resolved shadow trades</EmptyHistory>:<div className="ag-detail">
      <dl>{Object.entries({'Resolved':p.n,'Net':risk(p.total),'Win rate':p.winRate,'Average':risk(p.expectancy),
        'Profit factor':p.factor,'Max drawdown':risk(p.drawdown),'Current streak':p.streak}).map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <svg viewBox="0 0 700 130" role="img" aria-label="Cumulative shadow results in R">
        <path d={'M0 '+(10+max*110/(max-min||1))+'h700'} stroke="currentColor" strokeDasharray="3 4"/>
        <polyline fill="none" stroke="var(--tf-accent)" strokeWidth="2" points={p.series.map((v,i)=>i*700/p.n+','+(10+(max-v)*110/(max-min||1))).join(' ')}/>
      </svg>
      <p>Cumulative R · {p.n} resolved observations in decision order. Each opportunity counts once. Overlapping observations are possible.</p>
      {[...new Set(data.map(e=>e.venue+' · '+e.symbol))].map(key=>{
        const stats=performance(data.filter(e=>e.venue+' · '+e.symbol===key));
        return <div className="ag-line" key={key}><b>{key}</b><span>{stats.n} resolved · {stats.winRate} wins · {risk(stats.total)}</span></div>;
      })}
    </div>}
  </div>;
}
