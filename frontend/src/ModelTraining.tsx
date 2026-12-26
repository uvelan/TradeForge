import {BrainCircuit,CheckCircle2,Play,Repeat2} from 'lucide-react';
import {useState} from 'react';
import './ModelTraining.css';

type Month={month:string;trades:number;mean_bps:number|null;total_r?:number};
type Segment={label:string;trades:number;wins:number;total_r:number;mean_bps:number|null};
type Policy=Segment&{stress_total_r?:number|null;eligible:boolean;management?:string;stress:number|null;unpriced:number;candidates:number;
  sufficient?:boolean;available?:{train:number;early:number;calibration:number;test:number};
  recovery?:{total_r:number;drawdown_r:number;trades:number;paused:boolean};
  sizing?:{total_r:number;drawdown_r:number;reduced:number};
  ambiguous:number;drawdown_r:number;profit_factor:number|null;cutoff:number;
  timeframes:Segment[];regimes:Segment[];strategy:Segment[];plans:Segment[];exits:Segment[];instruments:Segment[]};
type Scores={accuracy:number;baseline:number;logloss:number;trades:number;wins:number;
  mean_bps:number|null;gross_bps:number|null};
const methods={downside:'Loss-weighted regression',distribution:'Outcome probabilities vs gold',ranking:'Cross-pair ranking · LambdaRank'};
type Model={name:string;entry_model?:keyof typeof methods;symbols:string[];stage:string;percent:number;rows:number;excluded:number;
  iteration?:number;features?:number;threshold?:number;validation_loss?:number;
  splits?:{train:number;validation:number;test:number};top?:string[];result?:Scores;monthly?:Month[];error?:string;
  policy?:Policy;coverage?:Record<string,number>};
type CheckRow=Pick<Policy,'eligible'|'trades'|'unpriced'|'mean_bps'|'stress'|'stress_total_r'|'total_r'|'drawdown_r'|'sizing'|'sufficient'|'recovery'|'available'>&{
  early_close?:Pick<Policy,'trades'|'unpriced'|'stress_total_r'|'total_r'|'drawdown_r'>};
type Replication={feed?:string;missing?:number;start:string;end:string;test:string;validation:string;target_r:number;ticks:number;
  prior_engine?:string;engine?:string;previous:Record<string,CheckRow>;updated:Record<string,CheckRow>};
export type Training={model_format?:string;run?:string;running?:boolean;models?:Model[];error?:string;engine?:string;target_r?:number;
  start?:string;end?:string;test?:string;validation?:string;rounds?:number;updated?:string;replication?:Replication;studies?:Replication[]};

const count=(n:number)=>n.toLocaleString('en-US');
const pct=(value:number)=>(100*value).toFixed(2)+'%';
const signed=(n:number|null)=>n==null?'—':(n>0?'+':'')+n.toFixed(2);
const tone=(n:number|null)=>n===null||n===0?'':n>0?'mt-gain':'mt-loss';

type Trial={trades:number;net_r?:number;stress_r?:number;drawdown_r?:number;unpriced:number;passed?:boolean};
type SearchState={enabled:boolean;running?:boolean;passed?:boolean;next_end?:string;error?:string;test?:string;end?:string};
type WalkMarket={name:string;stage:string;fits:number;checks:number;days?:number;
  diagnostic?:Trial;validated?:Trial;folds:{start:string;end:string;eligible:boolean;diagnostic?:Trial;validated?:Trial}[]};
type WalkJob=SearchState&{periods:number;models:WalkMarket[];daily_models?:WalkMarket[]};
export type SearchJob=WalkJob|SearchState&{per_market?:number;models?:{name:string;stage:string;fitted:number;qualified:number;
    validation?:Trial;result?:Trial;attempts:number}[]};

function WalkForward({job,busy,toggle,daily}:{job:WalkJob;busy:boolean;toggle:()=>void;daily:boolean}){
  const [showDaily,selectDaily]=useState<boolean>();
  const online=!!job.daily_models?.length&&(showDaily??true);
  const models=online?job.daily_models!:job.models;
  const fitted=models.reduce((n,m)=>n+m.fits,0);
  const status=job.running?'Retraining':job.passed?'Research checks passed':job.error?'Interrupted':
    !job.enabled?'Paused':daily?'Repeats on new data':'Waiting for manual sync';
  return <section className="dc-panel mt" aria-label="Walk-forward retraining">
    <div className="dc-top dc-pad">
      <div><h2><Repeat2 size={19}/>Walk-forward retraining</h2>
        <p role="status">{status} · {fitted} fits · 1:2 target · Test {job.test} to {job.end}</p></div>
      <div className="dc-actions">
        {!!job.daily_models?.length&&<label>Refit frequency <select value={online?'daily':'quarterly'}
          onChange={e=>selectDaily(e.target.value==='daily')}>
          <option value="daily">Daily</option><option value="quarterly">Quarterly</option>
        </select></label>}
        {!job.passed&&<button disabled={busy} onClick={toggle}>{job.enabled?'Pause future runs':'Resume on new data'}</button>}
      </div>
    </div>
    {job.error&&<p role="alert" className="dc-warn dc-pad">{job.error}</p>}
    <div className="mt-list">{models.map(m=><article key={m.name} className="mt-model">
      <div className="dc-top"><strong>{m.name}</strong>
        <span className={m.stage==='Rejected'?'dc-warn':'mt-done'}>{m.stage}</span></div>
      <p>{m.folds.length}/{job.periods} windows · {m.folds.filter(f=>f.eligible).length} qualified</p>
      {m.folds.length<job.periods&&<div className="mt-progress">
        <progress value={m.folds.length} max={job.periods} aria-label={m.name+' walk-forward progress'}/></div>}
      {m.diagnostic&&<table><thead><tr><th>Simulation</th><th>Diagnostic</th><th>Qualified</th></tr></thead>
        <tbody>{([['Net R','net_r'],['Stress net R','stress_r'],['Drawdown R','drawdown_r'],['Trades','trades'],['Unpriced','unpriced']] as const)
          .map(([label,key])=><tr key={key}><td>{label}</td>{[m.diagnostic,m.validated].map((trial,i)=>{
            const value=trial?.[key];
            const pnl=key==='net_r'||key==='stress_r';
            return <td key={i} className={pnl?tone(value??null):''}>{value==null?'—':key==='trades'||key==='unpriced'?value:
              !trial?.trades?'—':pnl?signed(value):value.toFixed(2)}</td>;
          })}</tr>)}</tbody></table>}
      {m.folds.length===job.periods&&<details><summary>Window results · {count(m.checks)} checks</summary>
        <table><thead><tr><th>Start</th><th>Diagnostic R</th><th>Qualified R</th></tr></thead><tbody>
          {m.folds.map(f=><tr key={f.start}><td>{f.start}</td>{[f.diagnostic,f.validated].map((s,i)=>
            <td className={tone(s?.net_r??null)} key={i}>{s?.trades?signed(s.net_r??null):'—'}</td>)}</tr>)}
        </tbody></table></details>}
    </article>)}</div>
    <footer className="dc-pad">
      <p>Diagnostic results include every window’s top candidate. Qualified results include only candidates that passed on earlier data. Both are simulations.</p>
      <details><summary>How the loop works</summary>
        <p>{online?'Daily estimates use 63 and 252 calendar days of prior outcomes grouped by setup, trend, instrument and session.':'Quarterly fits compare four models trained on expanding history. Scores update from completed days.'} After two years of initial history, the preceding year selects the next model, trading profile and threshold every 30 or 31 days. Drawdown carries across windows.</p>
        <p>Each test year requires 60 priced trades across 36 days, at least eight per quarter, three profitable quarters and no missing exits. Profit must cover drawdown under higher costs and after removing the best quarter. Maximum drawdown across all three years is 10R.</p>
        <p>The local API repeats the study after a complete sync with newer quotes for all nine instruments. Test dates overlap across runs. The loop stops when all three markets pass at the same refit frequency. No live orders or automatic promotion.</p>
      </details>
    </footer>
  </section>;
}

export function ModelSearch({job,busy,toggle,daily}:{job:SearchJob;busy:boolean;toggle:()=>void;daily:boolean}){
  if('periods' in job)return <WalkForward job={job} busy={busy} toggle={toggle} daily={daily}/>;
  const models=job.models??[];
  const fitted=models.reduce((n,m)=>n+m.fitted,0);
  const next=job.next_end?' from '+job.next_end:'';
  return <section className="dc-panel mt" aria-label="Retraining loop">
    <div className="dc-top dc-pad">
      <div><h2><Repeat2 size={19}/>Retraining loop</h2>
        <p role="status">{job.running?'Searching':job.passed?'Research checks passed':job.enabled?
          (daily?'Waiting for new quotes':'Waiting for manual sync')+next:'Paused'}
          {job.per_market?' · '+fitted+' models fitted · 1:2 target':''}</p>
      </div>
      {!job.passed&&<button disabled={busy} onClick={toggle}>{job.enabled?'Pause future runs':'Enable weekly runs'}</button>}
    </div>
    {job.error&&<p role="alert" className="dc-warn dc-pad">Last search failed · {job.error}</p>}
    {models.length>0&&<div className="mt-list">
      {models.map(m=><article className="mt-model" key={m.name}>
        <div className="dc-top"><strong>{m.name}</strong>
          <span className={m.stage==='Rejected'?'dc-warn':'mt-done'}>{m.stage}</span></div>
        <p>{m.qualified} of {m.fitted} passed validation</p>
        {m.result?<table><thead><tr><th>Finalist</th><th>Validation</th><th>Test</th></tr></thead>
          <tbody>{([['Net R','net_r'],['Stress net R','stress_r'],['Drawdown R','drawdown_r'],['Trades','trades'],['Unpriced','unpriced']] as const)
            .map(([label,key])=><tr key={key}><td>{label}</td>{[m.validation,m.result].map((trial,i)=>{
              const value=trial?.[key];
              const pnl=key==='net_r'||key==='stress_r';
              return <td key={i} className={pnl?tone(value??null):''}>{value==null?'—':pnl?signed(value):key==='drawdown_r'?value.toFixed(2):value}</td>;
            })}</tr>)}</tbody></table>:
          <div className="mt-progress"><progress value={m.attempts} max={job.per_market} aria-label={m.name+' search'}/></div>}
      </article>)}
    </div>}
    <footer className="dc-pad">
      <p>{job.test?'Test '+job.test+' to '+job.end+' · ':''}Research only. No live orders or automatic model deployment.</p>
      <details><summary>How the loop works</summary>
        <p>Each market compares four trading profiles and four training configurations. The strongest validation candidate gets one test on the following year. Rejected candidates are shown for diagnosis.</p>
        <p>Each year needs at least 60 priced trades across 36 days, eight per quarter, three profitable quarters and no missing exits. Maximum drawdown is 10R. Gains must cover drawdown after stress costs and after dropping the best quarter.</p>
        <p>While the local API is running, a successful sync can start another search after seven calendar days with new quotes for every instrument. Rolling test years overlap. The loop stops when all three markets pass together.</p>
      </details>
    </footer>
  </section>;
}

function Monthly({months,risk=false}:{months:Month[];risk?:boolean}){
  const value=(m:Month)=>risk?m.total_r??0:m.mean_bps??0;
  const limit=Math.max(.01,...months.map(m=>Math.abs(value(m))));
  return <><div className="mt-bars" role="img" aria-label={risk?"Monthly net R after costs. See Model details for values.":"Monthly average return. See Model details for values."}>
    {months.map(m=>{
      const n=value(m);
      const height=n===0?0:Math.max(1,23*Math.abs(n)/limit);
      return <span key={m.month} title={m.month+' · '+signed(value(m))+(risk?'R · ':' bp · ')+count(m.trades)+' trades'}>
        <span className={tone(n)} style={{height,top:n>=0?24-height:24}}/>
      </span>;
    })}
  </div>
  <div className="mt-labels"><span>{months[0].month}</span><span>{risk?'Monthly net R':'Avg bp / trade'}</span><span>{months.at(-1)?.month}</span></div></>;
}

function Segments({name,rows}:{name:string;rows:Pick<Segment,'label'|'trades'|'total_r'>[]}){
  return <table><thead><tr><th>{name}</th><th>Trades</th><th>Net R</th></tr></thead><tbody>
    {rows.map(a=><tr key={a.label}><td>{a.label}</td><td>{count(a.trades)}</td>
      <td className={tone(a.total_r)}>{a.trades?signed(a.total_r):'—'}</td></tr>)}
  </tbody></table>;
}

function ReplicationResults({studies}:{studies:Replication[]}){
  const [selected,setSelected]=useState('');
  const r=studies.find(s=>s.test===selected)??studies[0];
  return <section aria-label="Independent historical test" className="mt-check dc-pad">
    <div className="dc-top"><h2>{r.feed?'Independent quote feed':'Independent historical test'}</h2>
      <label>Test period <select value={r.test} onChange={e=>setSelected(e.target.value)}>
        {studies.map(s=><option key={s.test} value={s.test}>{s.test} – {s.end}</option>)}
      </select></label>
    </div>
    <p>{r.test} to {r.end} · {count(r.ticks)} quotes {r.feed?'including warm-up':'across all splits'} · 1:{r.target_r} target</p>
    <div className="mt-comparison">{Object.entries(r.updated).map(([name,v])=>
      <div key={name}><strong>{name}</strong>
        {v.available&&r.previous[name].available?<div>
          <p className="dc-warn">Insufficient data for either version</p>
          <p>{v.available.train} training setups · {v.available.early} early validation · {v.available.calibration} calibration</p>
          <p>Neither version was fitted for this historical test.</p>
        </div>:<table><thead><tr><th>Metric</th><th>{r.prior_engine?.split('-').at(-1)??'v2'}</th><th>{r.engine?.split('-').at(-1)??'v3'}</th></tr></thead>
          <tbody>
            <tr><td>{r.feed?'Exness validation':'Validation'}</td>{[r.previous[name],v].map((x,i)=><td key={i} className={x.eligible?'':'dc-warn'}>{x.sufficient===false?'Sparse':x.eligible?'Passed':'Skip'}</td>)}</tr>
            <tr><td>Simulations</td><td>{count(r.previous[name].trades)}</td><td>{count(v.trades)}</td></tr>
            <tr><td>Net R</td>{[r.previous[name],v].map((x,i)=><td key={i} className={tone(x.total_r)}>{x.trades?signed(x.total_r):'—'}</td>)}</tr>
            <tr><td>Drawdown R</td>{[r.previous[name],v].map((x,i)=><td key={i}>{x.trades?x.drawdown_r.toFixed(2):'—'}</td>)}</tr>
            {r.feed&&<tr><td>Stress net R</td>{[r.previous[name],v].map((x,i)=><td key={i}>{signed(x.stress_total_r??null)}</td>)}</tr>}
            <tr><td>Scaled net R</td>{[r.previous[name],v].map((x,i)=><td key={i}>{x.trades&&x.sizing?signed(x.sizing.total_r):'—'}</td>)}</tr>
            <tr><td>Scaled drawdown R</td>{[r.previous[name],v].map((x,i)=><td key={i}>{x.trades&&x.sizing?x.sizing.drawdown_r.toFixed(2):'—'}</td>)}</tr>
            <tr><td>Avg bp</td><td>{signed(r.previous[name].mean_bps)}</td><td>{signed(v.mean_bps)}</td></tr>
            <tr><td>Stress bp</td><td>{signed(r.previous[name].stress)}</td><td>{signed(v.stress)}</td></tr>
            <tr><td>Unpriced</td><td>{count(r.previous[name].unpriced)}</td><td>{count(v.unpriced)}</td></tr>
            {v.early_close&&r.previous[name].early_close&&<>
              <tr><th colSpan={3}>19:55 UTC close · sensitivity</th></tr>
              <tr><td>Net R</td>{[r.previous[name].early_close,v.early_close].map((x,i)=><td key={i} className={tone(x.total_r)}>{signed(x.total_r)}</td>)}</tr>
              <tr><td>Drawdown R</td><td>{r.previous[name].early_close.drawdown_r.toFixed(2)}</td><td>{v.early_close.drawdown_r.toFixed(2)}</td></tr>
              <tr><td>Stress net R</td><td>{signed(r.previous[name].early_close.stress_total_r??null)}</td><td>{signed(v.early_close.stress_total_r??null)}</td></tr>
              <tr><td>Priced / unpriced</td>{[r.previous[name].early_close,v.early_close].map((x,i)=><td key={i}>{x.trades} / {x.unpriced}</td>)}</tr>
            </>}
          </tbody>
        </table>}
      </div>)}</div>
    {r.feed?<p>{r.feed} · Frozen models on separate bid/ask quotes over previously studied dates. Warm-up from {r.start}. Missing weekdays across instruments, including warm-up — {r.missing}. This checks price-feed sensitivity using Exness cost assumptions. It does not test future dates.</p>:<p>History starts {r.start}, with validation from {r.validation}.</p>}
    {r.updated.Silver?.early_close&&<p>Metals stopped quoting at 20:00 UTC on several days. The separate 19:55 check closes positions at the opening bid or ask using the original entry list. We tested this after observing the gaps.</p>}
    <p>Skip and Sparse mean zero approved trades. Figures in those columns are diagnostic only. Sparse indicates fewer than 100 fully priced calibration setups.</p>
  </section>;
}

function PolicyColumn({m,p}:{m:Model;p:Policy}){
  return <article className="mt-model">
    <div className="dc-top"><strong>{m.name}</strong>
      <span className={p.eligible&&p.total_r>0?'mt-done':'dc-warn'}>{!p.eligible?'Skip · diagnostic only':p.total_r>0?'Validation passed':'Passed validation · test loss'}</span>
    </div>
    {m.entry_model&&<p>{methods[m.entry_model]}</p>}
    <div className="mt-score">
      <div><small>{p.eligible?'Simulated net R':'Diagnostic net R'}</small><b className={tone(p.total_r)}>{signed(p.total_r)}R</b></div>
      {m.entry_model?<div><small>Max drawdown</small><b>{p.drawdown_r.toFixed(2)}R</b></div>:<div><small>After costs / trade</small><b className={tone(p.mean_bps)}>{signed(p.mean_bps)} bp</b></div>}
    </div>
    <div className="mt-pair"><small>{p.trades?pct(p.wins/p.trades)+' wins':'No fills'}</small>
      <small>{count(p.trades)} trades</small></div>
    {!!m.monthly?.length&&<Monthly months={m.monthly} risk={!!m.entry_model}/>}
    <p>{p.eligible?p.management+' exits':'0 approved trades'} · Stress {m.entry_model?<b className={tone(p.stress_total_r??null)}>{signed(p.stress_total_r??null)}R</b>:<b className={tone(p.stress)}>{signed(p.stress)} bp</b>}</p>
    <details><summary>Model details · {count(m.rows)} setups</summary>
      <p>{m.symbols.join(', ')} · {m.features} inputs · {m.iteration} boosting rounds</p>
      <dl>
        <dt>Training</dt><dd>{count(m.splits!.train)}</dd>
        <dt>Validation</dt><dd>{count(m.splits!.validation)}</dd>
        <dt>Test setups</dt><dd>{count(m.splits!.test)}</dd>
        {m.entry_model&&<><dt>After costs / trade</dt><dd>{signed(p.mean_bps)} bp</dd></>}
        <dt>Ranked decisions</dt><dd>{count(p.candidates)}</dd>
        <dt>{p.eligible?'Score cutoff':'Diagnostic cutoff'}</dt><dd>{p.cutoff.toFixed(4)}R</dd>
        {p.stress_total_r!=null&&<><dt>Stress net R</dt><dd>{signed(p.stress_total_r)}R</dd></>}
        <dt>Profit factor</dt><dd>{p.profit_factor?.toFixed(2)??'—'}</dd>
        <dt>Drawdown</dt><dd>{p.drawdown_r.toFixed(2)}R</dd>
        {p.recovery&&<>
          <dt>With pause · trades</dt><dd>{count(p.recovery.trades)}</dd>
          <dt>With pause · net R</dt><dd>{signed(p.recovery.total_r)}R</dd>
          <dt>With pause · drawdown</dt><dd>{p.recovery.drawdown_r.toFixed(2)}R</dd>
        </>}
        {p.sizing&&<>
          <dt>Scaled net R</dt><dd>{signed(p.sizing.total_r)}R</dd>
          <dt>Scaled drawdown</dt><dd>{p.sizing.drawdown_r.toFixed(2)}R</dd>
          <dt>Reduced positions</dt><dd>{count(p.sizing.reduced)}</dd>
        </>}
        <dt>Unpriced gaps</dt><dd>{p.unpriced}</dd>
        <dt>Stop / target ties</dt><dd>{p.ambiguous}</dd>
      </dl>
      <Segments name="Timeframe" rows={p.timeframes}/>
      <Segments name="Regime" rows={p.regimes}/>
      <Segments name="Strategy" rows={p.strategy}/>
      <Segments name="Exit plan" rows={p.plans}/>
      <Segments name="Exit" rows={p.exits}/>
      <Segments name="Instrument" rows={p.instruments}/>
      <Segments name="Month" rows={(m.monthly??[]).map(a=>({trades:a.trades,label:a.month,total_r:a.total_r??0}))}/>
    </details>
  </article>;
}

function ModelColumn({model:m,rounds,adaptive}:{model:Model;rounds?:number;adaptive:boolean}){
  if(m.policy)return <PolicyColumn m={m} p={m.policy}/>;
  const r=m.result;
  return <article className="mt-model">
    <div className="dc-top">
      <strong>{m.name}</strong>
      {r?<span className="mt-done"><CheckCircle2 size={14}/>Trained</span>:<small>{m.stage} · {m.percent}%</small>}
    </div>
    {r?<div>
      <div className="mt-score">
        <div><small>Direction accuracy</small><b>{pct(r.accuracy)}</b></div>
        <div><small>After spread / trade</small><b className={tone(r.mean_bps)}>{signed(r.mean_bps)} bp</b></div>
      </div>
      <div className="mt-pair"><small>Baseline {pct(r.baseline)}</small><small>{count(r.trades)} simulated trades</small></div>
      {!!m.monthly?.length&&<Monthly months={m.monthly} risk={!!m.entry_model}/>}
    </div>:<div className="mt-progress">
      <progress aria-label={m.name+' training'} value={m.percent} max={100}/>
      <p>{count(m.rows)} examples {m.iteration?' · Round '+m.iteration+' of '+rounds:''}</p>
      {m.validation_loss!==undefined&&<p>Validation {adaptive?'MSE':'log loss'} · {m.validation_loss.toFixed(5)}</p>}
      {m.error&&<p role="alert" className="dc-warn">{m.error}</p>}
    </div>}
    {r&&m.splits&&<details>
      <summary>Model details · {count(m.rows)} examples</summary>
      <p>{m.symbols.join(', ')} · {m.features} features · {m.iteration} boosting rounds</p>
      <dl>
        <dt>Training</dt><dd>{count(m.splits.train)}</dd>
        <dt>Validation</dt><dd>{count(m.splits.validation)}</dd>
        <dt>Holdout</dt><dd>{count(m.splits.test)}</dd>
        <dt>Skipped outcome gaps</dt><dd>{count(m.excluded)}</dd>
        <dt>Validation log loss</dt><dd>{m.validation_loss?.toFixed(5)}</dd>
        <dt>Holdout log loss</dt><dd>{r.logloss.toFixed(5)}</dd>
        <dt>Confidence cutoff</dt><dd>{m.threshold!==undefined?pct(m.threshold):'—'}</dd>
        <dt>Before spread / trade</dt><dd>{signed(r.gross_bps)} bp</dd>
        <dt>Winning trades</dt><dd>{r.trades?pct(r.wins/r.trades):'—'}</dd>
      </dl>
      <p>Top features by gain</p><p>{m.top?.map(k=>k.replaceAll('_',' ')).join(' · ')}</p>
      <table><thead><tr><th>Month</th><th>Trades</th><th>Avg bp</th></tr></thead><tbody>
        {m.monthly?.map(a=><tr key={a.month}><td>{a.month}</td><td>{count(a.trades)}</td>
          <td className={tone(a.mean_bps)}>{signed(a.mean_bps)}</td></tr>)}
      </tbody></table>
    </details>}
  </article>;
}

export function ModelTraining({job,disabled,start}:{job:Training;disabled:boolean;start:(r:number)=>void}){
  const models=job.models??[];
  const done=models.filter(m=>m.result||m.policy).length;
  const specialized=job.engine==='strategy-v6';
  const balanced=specialized||job.engine==='strategy-v5';
  const stable=balanced||job.engine==='strategy-v4';
  const guarded=stable||job.engine==='strategy-v3';
  const studies=job.studies??(job.replication?[job.replication]:[]);
  const adaptive=guarded||job.engine==='strategy-v2';
  const [choice,choose]=useState<number>();
  const target=choice??job.target_r??2;
  return <section className="dc-panel mt" aria-label="Model training">
    <div className="dc-top dc-pad">
      <div><h2><BrainCircuit size={19}/>Model training</h2>
        <p>{job.model_format==='xgboost-ubj-v1'?'XGBoost':job.run?'LightGBM':'Model'} · {adaptive?'Strategy selection · 1:'+job.target_r+' planned':'Direction forecast'} · <span style={{display:'inline-block'}}>{job.test?'Test '+job.test+' to '+job.end:'Five years of local history'}</span></p>
      </div>
      <div className="dc-actions">
        <small role="status">{job.running?done+' of 3 trained':job.updated?'Updated '+job.updated.slice(0,16).replace('T',' ')+' UTC':''}</small>
        <label>Next target <select value={target} disabled={job.running} onChange={e=>choose(Number(e.target.value))}>
          {[...new Set([1,1.5,2,2.5,3,4,5,target])].map(r=><option key={r} value={r}>1:{r}</option>)}
        </select></label>
        <button disabled={disabled||job.running} onClick={()=>start(target)}><Play size={14}/>{job.running?'Training…':job.run?'Retrain models':'Train models'}</button>
      </div>
    </div>
    {job.error&&<p className="dc-warn dc-pad" role="alert">{job.error}</p>}
    {models.length?<div className="mt-list">
      {models.map(m=><ModelColumn key={m.name} model={m} rounds={job.rounds} adaptive={adaptive}/>)}
    </div>:<p className="dc-pad">{job.running?'Checking archive…':'Sync all monthly files to train separate Forex, gold and silver models.'}</p>}
    {!!studies.length&&<ReplicationResults studies={studies}/>}
    {adaptive?<footer className="dc-pad">
      <p>Exness Standard · Observed spreads, zero commission and one estimated slippage increment per fill. Bars show {specialized?'monthly net R':'monthly average bp per trade'}. R is planned risk per trade.</p>
      {models.some(m=>m.policy&&!m.policy.eligible)&&<p className="dc-warn">Skip means validation found insufficient evidence to trade. {specialized?'Diagnostic scores must clear the early 99.9th percentile, a zero floor and the rolling threshold.':balanced?'Diagnostic trades can include negative forecasts. The cutoff uses the top 0.5% of early validation scores and a rolling floor from prior days.':'Diagnostic simulations use the 99.5th percentile of validation scores as the entry cutoff.'}</p>}
      <details><summary>Strategy selection, exits and charges</summary>
        {guarded&&<p>The separate sizing test halves exposure at a 3R drawdown and uses quarter size at 5R. It uses closed trades and assumes fractional sizing. Fixed-risk results remain the main comparison.</p>}
        <p>Five timeframe pairs compete at each completed trigger candle. Models rank twelve setup families by expected net R. Validation compares fixed exits with a learned choice between fixed and protected exits.</p>
        {stable?<><p>One position per model. {specialized?'Gold allows one entry per UTC day and stops entering after 2R of weekly losses. Silver and Forex allow':'Each model allows'} two entries per UTC day and stop{specialized?'':'s'} after losses of 2R in a day or 3R in a week. Wait 90 minutes after a loss and 30 after other exits. {balanced?'After 90 days of early validation, a year of calibration must include at least 60 trades over 36 days, eight trades per block and gains in three of four blocks. Returns must remain positive without the best block and under doubled slippage.':'Validation needs gains in at least two of three blocks and a positive result with doubled slippage.'}</p>
        {specialized&&<p>Gold gives more weight to losses and penalizes calibration drawdown. Silver forecasts five outcome probabilities using gold as a reference. Forex ranks simultaneous setups across seven pairs, then converts ranks to estimated net R.</p>}
        {balanced&&<p>Stop distance reflects volatility and time remaining. Scores adjust for prediction errors over the preceding 90 days. The entry floor uses the median daily 99.5th percentile over the preceding 42 days.</p>}
        <p>The separate pause test stops at a 5R drawdown and resumes after the full paper series recovers to within 2R of its peak. Net R assumes equal risk, while average basis points assume equal notional exposure.</p></>:guarded?<p>One position per model. Up to three entries per UTC day. Pause 60 minutes after a loss or 15 after other exits. Stop new entries after losing 2R in a day or 4R in a week. Scores reflect errors over the prior 42 days.</p>:<p>One position per symbol, with a five-minute cooldown.</p>}
        <p>The target covers the configured reward after costs. The protected exit moves the stop to breakeven after a 1R close and locks 0.5R after 1.5R. Time limits and gaps can change the realized result.</p>
        <p>Slippage per side is 0.00001 on most Forex pairs, 0.001 on USDJPY and silver, and 0.01 on gold. Trades close by 20:45 UTC to avoid swap. Stress doubles slippage and adds $3.50 per lot per side on the same trades, using the original risk per trade.</p>
        <p>Validation from {job.validation}. Test dates were used in earlier research. Archived MT5 Midnight definitions remain separate. Returns are simulations, excluding unpriced gaps.</p>
      </details>
    </footer>:<footer className="dc-pad">
      {done>0&&<p>Bars show monthly average returns per simulated trade, scaled separately. One basis point (bp) equals 0.01%. Spreads included. Fees and slippage excluded.</p>}
      <details><summary>Timeframes and evaluation</summary>
        <p>Completed UTC bars · 15m / 1m, 1h / 5m, 4h / 15m, 1d / 1h and 1w / 4h. Forecasts are made every 15 minutes. Each pair contributes to a single decision.</p>
        {job.validation&&<p>Archive from {job.start}. Validation starts {job.validation}. The last 365 days are reserved for testing.</p>}
        <p>Accuracy measures up versus flat or down on all eligible windows. The baseline always predicts the most frequent training class. Windows with missing minutes are excluded, which can bias results.</p>
        <p>Only predictions above the 90th percentile of validation confidence enter the simulation. Longs buy at the opening ask and sell at the closing bid. Shorts reverse those sides. Results are research estimates.</p>
      </details>
    </footer>}
  </section>;
}
