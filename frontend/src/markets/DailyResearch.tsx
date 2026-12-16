import {useState} from 'react';
import {policy} from './providerPolicy';
import {mt5Disabled} from '../providerMode';
import {api} from '../api';
import {useData} from '../useResearchData';
import {useAction,type Venue} from './model';
import {Trace} from './Trace';
import {DailyDecisions,DailyChart} from './DailyEvidence';

import {base,useArchive,itemPath,type Saved,type Scope,type RecordOf} from './dailyArchive';

type Routing={routing?:{selected:string;failures:string[]}};
type Source=Routing & RecordOf<{provider:string;timezone?:string;price_type?:string;ticker:string;basis:string;summary:string;currency:string;start:string;end:string;
  range_flags:number;missing:string[];bars:{date:string;close:number;split:number;dividend:number}[]}>;
const defaults={method:'SMA',account:'QUOTE',financing_bps:0,fast:10,slow:30,capital:100000,allocation:100,lot:1,fee_bps:5,slippage_bps:0,spread_bps:0,sell_bps:0,minimum:0};
type Rules=typeof defaults;
type Period={first:string;last:string;net:number;count:number;drawdown:number};
type Report=Routing & RecordOf<{quality?:{providers:string[];warnings:string[]};train?:number;walk?:(Period & {fast:number;slow:number;train_net:number;train_last:string})[];source:string;rules:Rules;holdout:string|null;window:number;currency:string;summary:string;
  periods?:{development:Period;holdout:Period};folds:Period[];
  result:Period & {benchmark:number;costs:number;curve:number[];missed:number;wins:number;trades:{
    entry:string;exit:string;units:number;buy:number;sell:number;pnl:number;costs:number;end:boolean}[]}}>;
const pct=(n:number)=>(100*n).toFixed(2)+'%';
const number=(n:number)=>n.toLocaleString('en',{maximumFractionDigits:5});
const label=(r:Saved)=>r.name+' · v'+r.revision+' · '+r.id.slice(0,8);
function ReportView({report,scope}:{report:Report;scope:Scope}){
  const {result:r,periods,folds,rules,currency}=report.data;
  return <div className="dr-results">
    <h3>{report.data.summary}</h3>
    {report.data.quality&&<p>Price source · {report.data.quality.providers.join(', ')}</p>}
    {report.data.quality?.warnings.map(text=><p key={text} role="alert">{text}</p>)}
    <p>{r.first} – {r.last} · {currency} · {rules.capital.toLocaleString()} starting balance · history {report.data.source.slice(0,10)} · report {report.id.slice(0,10)}</p>
    <div className="dr-metrics">
      {[['Return',pct(r.net)],['Buy and hold',pct(r.benchmark)],['Max drawdown',pct(r.drawdown)],['Costs',number(r.costs)]].map(([k,v])=>
        <div key={k}>{k}<strong>{v}</strong></div>)}
    </div>
    <Trace values={[rules.capital,...r.curve]} label={'Equity · '+currency}/>
    <p>{r.wins} profitable trades of {r.count} · {r.missed} entries below one lot. Drawdown uses daily closes.</p>
    {periods&&<p>Development {pct(periods.development.net)} · reserved from {periods.holdout.first} · holdout {pct(periods.holdout.net)}</p>}
    <details><summary>Fixed-rule windows · {folds.length}</summary>
      <p>Each window starts in cash, uses prior price history for warm-up and closes independently. Parameters stay fixed.</p>
      <div className="yf-ledger">{folds.map(x=><p key={x.first}>{x.first} – {x.last} · {pct(x.net)} · drawdown {pct(x.drawdown)} · trades {x.count}</p>)}</div>
    </details>
    {!!report.data.walk?.length&&<details><summary>Walk-forward tests · {report.data.walk.length}</summary>
      <p>Each training period selects the strongest net return among half, original and double fast periods, capped below the slow period. Test windows start flat.</p>
      <div className="yf-ledger">{report.data.walk.map(w=><p key={w.first}>Training through {w.train_last} · {pct(w.train_net)} · {w.fast}/{w.slow} · test {w.first} – {w.last} · {pct(w.net)}</p>)}</div>
    </details>}
    <details><summary>Daily fills and costs</summary>
      <div className="yf-ledger"><table><thead><tr>{['Entry','Exit','Units','Buy','Sell','Costs','P&L'].map(k=><th key={k}>{k}</th>)}</tr></thead>
        <tbody>{r.trades.map(t=><tr key={t.entry}><td>{t.entry}</td><td>{t.exit}{t.end?' close':''}</td><td>{t.units}</td>
          <td>{number(t.buy)}</td><td>{number(t.sell)}</td><td>{number(t.costs)}</td><td>{number(t.pnl)}</td></tr>)}</tbody>
      </table></div>
    </details>
    <a href={'/research/api'+itemPath(scope,'RUN',report.id)} download={report.id+'.json'}>Export report and rules</a>
  </div>;
}

const fields:Partial<Record<keyof Rules,string>>={
  financing_bps:'Annual carry (bps)',capital:'Starting balance',allocation:'Allocation (%)',lot:'Units per lot',fee_bps:'Fee per side (bps)',
  slippage_bps:'Slippage per side (bps)',spread_bps:'Full spread (bps)',sell_bps:'Extra sell cost (bps)',minimum:'Minimum fee per fill'
};
function dayAgo(venue:Venue,n:number){return new Date(Date.now()+(venue==='FX'?0:19800000)-86400000*n).toISOString().slice(0,10);}

export function DailyResearch({venue,symbol,lab}:Scope & {lab?:boolean}){
  const scope={venue,symbol};
  const archive=useArchive(scope);
  const filter=(kind:string)=>archive.items.filter(v=>v.kind===kind);
  const [start,from]=useState(dayAgo(venue,731)),[end,to]=useState(dayAgo(venue,venue==='BSE'?2:1));
  const [basis,adjust]=useState('CLOSE'),[holdout,reserve]=useState(''),[window,fold]=useState(63);
  const [rules,set]=useState(defaults),[ruleId,pin]=useState(''),[name,edit]=useState('Daily trend');
  const [expected,version]=useState(0);
  const [train,training]=useState('');
  const [selected,choose]=useState<string>();
  const [report,display]=useState<Report>();
  const [signal,event]=useState('');
  const [cutoff,seek]=useState('');
  const {busy,run,error}=useAction();
  const [mode,selectMode]=useState<'daily'|'extended'|'yahoo'>('daily');
  const [routing,route]=useState<Routing['routing']>();
  const order=policy(venue);
  const priority=mode==='yahoo'||basis==='ADJUSTED'?['Yahoo']:
    order[mode].filter(name=>name!=='MT5'||!mt5Disabled);
  const history={...scope,start,end,basis,priority};
  const dataset=selected??filter('HISTORY')[0]?.id;
  const loaded=useData<Source>(dataset?itemPath(scope,'HISTORY',dataset):null,0);
  const source=loaded?.data;
  const active=source?.data;
  const rule=ruleId?{rule_id:ruleId}:{rules};
  function clear(){display(undefined);event('');}
  function change(field:keyof Rules,value:string){
    pin('');clear();set({...rules,[field]:field==='method'||field==='account'?value:Number(value)});
  }
  function pick(id:string){route(undefined);choose(id);seek('');clear();}
  function simulate(auto:boolean){
    return run(async()=>{
      clear();
      const saved=await api.post<Report>(base+'/run',{...scope,...rule,holdout:holdout||null,window,train:train?Number(train):null,
        ...(auto?{history}:{source:dataset})});
      pick(saved.data.source);route(saved.routing);display(saved);archive.refresh();
    });
  }
  const download=(refresh:boolean)=>run(async()=>{
    const saved=await api.post<Source>(base+'/history',{...history,refresh});
    pick(saved.id);route(saved.routing);archive.refresh();
  });
  const path=base+'/status?venue='+venue;
  const status=useData<{yfinance:string|null}>(path,0);
  return <div className="dr-panel">
    <fieldset disabled={busy}>
      <div className="yf-line">
        <label>History priority<select disabled={basis==='ADJUSTED'} value={basis==='ADJUSTED'?'yahoo':mode}
          onChange={e=>{selectMode(e.target.value as typeof mode);clear();route(undefined);}}>
          <option value="daily">Automatic</option>
          {venue==='FX'&&<option value="extended">Extended history</option>}
          <option value="yahoo">Yahoo Finance only</option>
        </select></label>
        <label>History start<input type="date" max={end} value={start} onChange={e=>{from(e.target.value);clear();}}/></label>
        <label>History through<input type="date" min={start} max={dayAgo(venue,1)} value={end} onChange={e=>{to(e.target.value);clear();}}/></label>
        <label>Price basis<select value={basis} onChange={e=>{adjust(e.target.value);clear();}}>
          <option value="CLOSE">Close</option><option value="ADJUSTED">Adjusted OHLC</option></select></label>
        <button className="dr-primary" onClick={()=>simulate(true)}>Download and backtest</button>
        <button onClick={()=>download(false)}>Download history</button>
        <button onClick={()=>download(true)}>Refresh history</button>
      </div>
      <p>Provider order · {priority.join(' → ')}. A download uses one provider for the entire range.</p>
      {routing&&<p role="status">{routing.failures.length?'Fallback · '+routing.failures.join(' · ')+' · ':''}Using {routing.selected}</p>}
      <p>yfinance {status?.data?.yfinance??'· check installation'} · inclusive dates · completed days only. An exact saved range is reused unless refreshed. Adjusted prices apply the adjusted-close ratio to all prices and may reflect later actions.</p>
      {venue==='BSE'&&<p>Some BSE closes arrive late. The default range ends two days ago. Check each listing’s available dates before running a test.</p>}
      {report&&<ReportView report={report} scope={scope}/>}
      {filter('HISTORY').length>0&&<label>Saved daily history<select value={dataset} onChange={e=>pick(e.target.value)}>
        {filter('HISTORY').map(row=><option key={row.id} value={row.id}>{label(row)}</option>)}
      </select></label>}
      {source&&active&&<>
        <p><strong>{active.provider==='yfinance'?'Yahoo Finance':active.provider} · {active.ticker} · {active.currency} · {active.basis} · v{source.revision}</strong> · {active.summary} · {active.bars[0].date} – {active.bars.at(-1)!.date}</p>
        <p>{active.price_type??'Close'} · {active.timezone??'Provider session dates'} · Saved {new Date(source.created).toLocaleString()}</p>
        {active.missing.length>0&&<p role="alert">{active.missing.length} potential missing sessions. Check holidays and coverage before running a backtest.</p>}
        {(start!==active.start||end!==active.end||basis!==active.basis)&&<div className="yf-line">
          The selected archive differs from the download settings.
          <button onClick={()=>{from(active.start);to(active.end);adjust(active.basis);clear();}}>Use saved dates and basis</button>
        </div>}
        {active.bars.length<=rules.slow+Number(rules.method==='BREAKOUT')&&<p>
          This revision has {active.bars.length} bars. The current rule needs {rules.slow+1+Number(rules.method==='BREAKOUT')}. Select a longer history or shorten the rule periods.
        </p>}
        <details><summary>Coverage, price checks and corporate actions</summary>
          <p>Potential weekday gaps include unverified holidays. No missing prices were filled. {active.range_flags} FX ranges were expanded to include the open and close. Original ranges remain in the export.</p>
          <p>{active.missing.slice(0,30).join(' · ')}{active.missing.length>30?' …':''}</p>
          <div className="yf-ledger">{active.bars.filter(b=>b.split||b.dividend).map(b=><p key={b.date}>{b.date} · dividend {b.dividend} · split {b.split}</p>)}</div>
          <a download={source.id+'.json'} href={'/research/api'+itemPath(scope,'HISTORY',source.id)}>Export source data and metadata</a>
        </details>
        <DailyChart key={source.id} scope={scope} source={source.id}/>
      </>}
      <details open={lab}>
        <summary>Daily strategy and costs</summary>
        <div className="yf-line">
          <label>Saved rule<select value={ruleId} onChange={e=>{
            const id=e.target.value;
            if(!id){pin('');clear();return;}
            void run(async()=>{
              const row=await api.get<RecordOf<{rules:Rules}>>(itemPath(scope,'RULE',id));
              clear();set(row.data.rules);edit(row.name);version(row.revision);pin(id);
            });
          }}><option value="">Custom rules</option>{filter('RULE').map(r=><option key={r.id} value={r.id}>{label(r)}</option>)}</select></label>
          {venue==='FX'&&symbol.startsWith('USD')&&<label>Simulation currency<select value={rules.account} onChange={e=>change('account',e.target.value)}>
            <option value="QUOTE">{symbol.slice(-3)}</option><option value="USD">USD</option>
          </select></label>}
          <label>Daily rule<select value={rules.method} onChange={e=>change('method',e.target.value)}>
            <option value="SMA">Moving averages</option><option value="BREAKOUT">Channel breakout</option></select></label>
          {(['fast','slow'] as const).map(k=><label key={k}>{k==='fast'?'Fast period':'Slow period'}
            <input type="number" min="1" max="500" value={rules[k]} onChange={e=>change(k,e.target.value)}/></label>)}
        </div>
        <p>{rules.method==='SMA'?'Invest when the fast average exceeds the slow average.':'Enter above the previous slow-window high and exit below the previous fast-window low.'} Signals use daily closes and fill at the next available open. The last position closes on the final close.</p>
        <div className="dr-fields">
          {Object.entries(fields).map(([k,text])=><label key={k}>{text}<input type="number" step="any" min="0"
            value={rules[k as keyof Rules]} onChange={e=>change(k as keyof Rules,e.target.value)}/></label>)}
        </div>
        <p>Long only, no leverage. Use {venue==='FX'?(rules.account==='USD'?'USD':symbol.slice(-3))+' for the balance and set base units per lot':'INR and whole shares'}. Set fees and spread per instrument. Carry accrues by calendar day. Include taxes in estimated costs. Dividends are not paid separately.</p>
        <div className="yf-line">
          <label>Daily rule name<input maxLength={64} value={name} onChange={e=>{edit(e.target.value);version(0);pin('');clear();}}/></label>
          <button onClick={()=>run(async()=>{
            const row=await api.post<Saved>(base+'/rules',{...scope,rules,name,expected});
            pin(row.id);version(row.revision);edit(row.name);archive.refresh();clear();
          })}>Save rule version</button>
          <label>Reserve from<input type="date" value={holdout} onChange={e=>{reserve(e.target.value);clear();}}/></label>
          <label>Walk-forward training (bars)<input type="number" placeholder="Optional" min="10" max="1000" value={train} onChange={e=>{training(e.target.value);clear();}}/></label>
          <label>Window (bars)<input type="number" min="5" max="1000" value={window} onChange={e=>{fold(+e.target.value);clear();}}/></label>
        </div>
      </details>
      <div className="yf-line">
        {source&&<button onClick={()=>simulate(false)}>Test saved revision</button>}
        {!!filter('RUN').length&&<label>Saved daily reports<select value={report?.id??''} onChange={e=>{
          const id=e.target.value;
          if(!id){clear();return;}
          void run(async()=>{
            const row=await api.get<Report>(itemPath(scope,'RUN',id));
            pick(row.data.source);set(row.data.rules);pin('');edit('Copy of '+row.id.slice(0,8));version(0);
            reserve(row.data.holdout??'');fold(row.data.window);training(row.data.train?.toString()??'');display(row);
            const frozen=await api.get<Source>(itemPath(scope,'HISTORY',row.data.source));
            from(frozen.data.start);to(frozen.data.end);adjust(frozen.data.basis);
          });
        }}><option value="">Open a report</option>{filter('RUN').map(r=><option key={r.id} value={r.id}>{label(r)}</option>)}</select></label>}
        {archive.more&&<button onClick={()=>run(archive.more!)}>Load older revisions</button>}
      </div>
      {active&&<div className="yf-line">
        <label>Signal cutoff<select value={cutoff||active.bars.at(-1)!.date} onChange={e=>{seek(e.target.value);event('');}}>
          {active.bars.map(b=><option key={b.date}>{b.date}</option>)}</select></label>
        <button onClick={()=>run(async()=>{
          const saved=await api.post<Saved>(base+'/signals',{...scope,...rule,source:dataset,cutoff:cutoff||active.bars.at(-1)!.date});
          event(saved.id);archive.refresh();
        })}>Freeze signal at close</button>
      </div>}
    </fieldset>
    {busy&&<p aria-live="polite">Processing daily research…</p>}
    {(error||loaded?.error||archive.error)&&<p role="alert">{error||loaded?.error||archive.error}</p>}
    {(signal||filter('SIGNAL').length>0)&&<DailyDecisions key={signal} scope={scope} initialSignal={signal}/>}
  </div>;
}
