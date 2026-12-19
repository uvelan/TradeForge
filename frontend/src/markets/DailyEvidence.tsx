import {PriceView} from '../PriceView';
import {useCandleColors} from '../candleColors';
import {useState} from 'react';
import {api} from '../api';
import {useData} from '../useResearchData';
import {useAction,type Venue,readDeskSetting,saveDeskSetting} from './model';
import {base,itemPath,useArchive,type RecordOf,type Saved,type Scope} from './dailyArchive';

type Chart={provider:string;through:string;revision:number;layout:{interval:string;average:number;levels:number[];alert:number|null;basis:string};
  bars:{date:string;high:number;low:number;open:number;close:number;average:number|null}[];crossings:string[]};
function Plot({chart}:{chart:Chart}){
  const colors=useCandleColors();
  const bars=chart.bars.slice(-100);
  const lines=chart.layout.levels.concat(chart.layout.alert??[]);
  const points=bars.flatMap(b=>[b.low,b.high,b.average??b.close]).concat(lines);
  const min=Math.min(...points),max=Math.max(...points);
  const y=(p:number)=>185-170*(p-min)/(max-min||1);
  const step=800/bars.length;
  return <figure className="tf-trace">
    <svg viewBox="0 0 800 200" role="img" aria-label={'Saved '+chart.layout.interval+' candlestick chart'} preserveAspectRatio="none">
      {lines.map((p,i)=><path key={i} stroke={i===chart.layout.levels.length?'#ffbf67':'#94b9d3'} strokeDasharray="7 4" d={'M0 '+y(p)+'h800'}/>)}
      {bars.map((b,i)=>{
        const x=step*(i+.5),color=b.close>=b.open?colors.up:colors.down;
        return <g key={b.date}><title>{b.date+' · O '+b.open+' H '+b.high+' L '+b.low+' C '+b.close}</title>
          <line x1={x} x2={x} y1={y(b.high)} y2={y(b.low)} stroke={color}/>
          <rect x={x-step*.32} y={y(Math.max(b.open,b.close))} width={step*.64} height={Math.max(1,Math.abs(y(b.close)-y(b.open)))} fill={color}/></g>;
      })}
      <polyline fill="none" stroke="#fbc56e" strokeWidth="1.4" points={bars.flatMap((b,i)=>b.average==null?[]:[step*(i+.5)+','+y(b.average)]).join(' ')}/>
    </svg>
    <figcaption>{chart.provider} · through {chart.through} · {bars[0].date} – {bars.at(-1)!.date} · {chart.layout.interval} · SMA {chart.layout.average} · scale {min.toFixed(5)} – {max.toFixed(5)}</figcaption>
  </figure>;
}

export function DailyChart({scope,source}:{scope:Scope;source:string}){
  const [revision,refresh]=useState(0);
  const data=useData<Chart>(base+'/chart?'+new URLSearchParams({...scope,source}),revision);
  const {busy,run,error}=useAction();
  const chart=data?.data;
  return <>{chart&&<>
    <PriceView scope={scope.venue+scope.symbol+".daily"} label={scope.symbol+" · "+chart.layout.interval} digits={scope.venue==="FX"?5:2} bars={chart.bars.map(b=>({...b,time:Date.parse(b.date)}))}><Plot chart={chart}/></PriceView>
    <details><summary>Chart settings and close alerts</summary>
      <form key={chart.revision} className="yf-line" onSubmit={e=>{
        e.preventDefault();
        const form=new FormData(e.currentTarget);
        void run(async()=>{
          const levels=String(form.get('levels')).split(',').map(x=>x.trim()).filter(Boolean).map(Number);
          await api.post(base+'/layout',{...scope,expected:chart.revision,basis:chart.layout.basis,
            average:Number(form.get('average')),interval:form.get('interval'),levels,alert:Number(form.get('alert'))||null});
          refresh(n=>n+1);
        });
      }}>
        <label>Chart interval<select name="interval" defaultValue={chart.layout.interval}><option>1D</option><option>1W</option><option>1M</option></select></label>
        <label>Average bars<input name="average" type="number" min="1" max="500" defaultValue={chart.layout.average}/></label>
        <label>Horizontal levels, separated by commas<input name="levels" defaultValue={chart.layout.levels.join(', ')}/></label>
        <label>Daily close alert<input name="alert" type="number" min="0" step="any" defaultValue={chart.layout.alert??''}/></label>
        <button disabled={busy}>Save chart settings</button>
      </form>
      <p>Crossings use saved daily closes and update when history is refreshed. Weekly and monthly bars include the final partial period.</p>
    </details>
    {chart.layout.alert!=null&&<p>Alert at {chart.layout.alert} · recent crossings {chart.crossings.slice(-5).join(', ')||'none'}</p>}
  </>}
  {(data?.error||error)&&<p role="alert">{data?.error||error}</p>}</>;
}

type Plan={action:string;signal:string|null;thesis:string;entry?:number;stop?:number;target?:number;capital?:number;risk?:number};
type Check={summary:string;cutoff?:string;flags:string[];review?:string;status?:string;bars?:number;plan:string};
const title=(r:Saved)=>[r.name,'v'+r.revision,r.id.slice(0,8),r.summary].filter(Boolean).join(' · ');

export function DailyDecisions({scope,initialSignal='',initialPlan}:{scope:Scope;initialSignal?:string;initialPlan?:RecordOf<Plan>}){
  const archive=useArchive(scope);
  const {busy,run,error}=useAction();
  const [signal,choose]=useState(initialPlan?.data.signal??initialSignal);
  const [selected,open]=useState<RecordOf<Plan>|undefined>(initialPlan);
  const [action,decide]=useState(initialPlan?.data.action??'PASS');
  const [check,show]=useState<Check>();
  const [message,notify]=useState('');
  const [editing,edit]=useState(!initialPlan);
  const [formRevision,bump]=useState(0);
  const options=(kind:string)=>archive.items.filter(x=>x.kind===kind);
  const model=useData<{model:boolean}>(base+'/status?venue='+scope.venue,0);
  const event=useData<RecordOf<{status:string;close:number;cutoff:string;rules:{method:string;fast:number;slow:number}}>>(
    signal?itemPath(scope,'SIGNAL',signal):null,0)?.data?.data;
  function reset(plan?:RecordOf<Plan>){
    bump(n=>n+1);open(plan);choose(plan?.data.signal??'');decide(plan?.data.action??'PASS');show(undefined);notify('');edit(!plan);
  }
  function review(use_model:boolean){
    if(selected)void run(async()=>{
      const r=await api.post<RecordOf<Check>>(base+'/review',{...scope,plan:selected.id,use_model});
      show(r.data);archive.refresh();
    });
  }
  const currency=scope.venue==='FX'?scope.symbol.slice(-3):'INR';
  return <details open={!!initialSignal||!!initialPlan}>
    <summary>Saved daily signals, plans and reviews · {scope.symbol}</summary>
    <fieldset disabled={busy}>
      <div className="yf-line">
        <label>Decision revision<select value={selected?.id??''} onChange={e=>{
          const id=e.target.value;
          if(!id){reset();return;}
          void run(async()=>reset(await api.get<RecordOf<Plan>>(itemPath(scope,'PLAN',id))));
        }}><option value="">New daily decision</option>
          {selected&&!options('PLAN').some(r=>r.id===selected.id)&&<option value={selected.id}>{title(selected)}</option>}{options('PLAN').map(r=><option key={r.id} value={r.id}>{title(r)}</option>)}</select></label>
        {selected&&!editing&&<button onClick={()=>{show(undefined);edit(true);}}>Revise decision</button>}
        {archive.more&&<button onClick={()=>run(archive.more!)}>Older records</button>}
      </div>
      <form key={formRevision} onSubmit={e=>{
        e.preventDefault();
        const data=new FormData(e.currentTarget);
        const prices=action==='PASS'?{}:Object.fromEntries(['entry','stop','target','capital','risk'].map(k=>[k,Number(data.get(k))]));
        void run(async()=>{
          const saved=await api.post<RecordOf<Plan>>(base+'/plans',{...scope,signal:signal||null,action,
            name:data.get('name'),thesis:data.get('thesis'),expected:selected?.revision??0,...prices});
          reset(saved);archive.refresh();notify('Saved to the journal · revision '+saved.revision);
        });
      }}>
        <fieldset disabled={!!selected&&!editing}>
          <div className="yf-line">
            <label>Decision name<input required name="name" readOnly={!!selected} defaultValue={selected?.name??'Daily decision'} minLength={2} maxLength={64}/></label>
            <label>Frozen daily signal<select value={signal} onChange={e=>choose(e.target.value)}>
              <option value="">Without a price signal</option>
              {signal&&!options('SIGNAL').some(r=>r.id===signal)&&<option value={signal}>{signal.slice(0,12)}</option>}
              {options('SIGNAL').map(r=><option key={r.id} value={r.id}>{title(r)}</option>)}
            </select></label>
            <label>Decision<select value={action} onChange={e=>decide(e.target.value)}>
              <option value="PASS">Pass</option><option value="LONG">Long</option><option value="SHORT">Short scenario</option>
            </select></label>
          </div>
          {event&&<p>{event.status} · {event.cutoff} · {event.close.toFixed(5)} {currency} · {event.rules.method} {event.rules.fast}/{event.rules.slow}</p>}
          {action!=='PASS'&&<><p>Unleveraged sizing in {currency}. Whole units, before fees. Cash short scenarios are intraday only.</p>
            <div className="dr-fields">{(['entry','stop','target','capital','risk'] as const).map(k=>
              <label key={k}>{k==='risk'?'Risk budget (%)':k}<input name={k} type="number" required step="any" min="0" defaultValue={selected?.data[k]??(k==='risk'?1:'')}/></label>)}</div></>}
          <label>Daily reasoning<textarea required minLength={5} maxLength={3000} name="thesis" defaultValue={selected?.data.thesis}/></label>
          {(!selected||editing)&&<button>Save decision revision</button>}
        </fieldset>
      </form>
      {selected&&editing&&<button onClick={()=>reset(selected)}>Cancel revision</button>}
      {selected&&!editing&&<>
        <div className="yf-line"><button onClick={()=>review(false)}>Check saved decision</button>
          <button disabled={!model?.data?.model} onClick={()=>review(true)}>Review with local AI</button>
          <a href={decisionLink(scope,selected.id)} target="_blank" rel="noreferrer">Open exact revision</a>
          <label>Past checks<select value="" onChange={e=>{
            const id=e.target.value;
            if(id)void run(async()=>show((await api.get<RecordOf<Check>>(itemPath(scope,'REVIEW',id))).data));
          }}><option value="">Choose review</option>{options('REVIEW').filter(r=>r.name===selected.id).map(r=><option key={r.id} value={r.id}>{r.created}</option>)}</select></label>
        </div>
        {check&&<p>{check.summary} · {check.cutoff??'Plan only'} {check.status} · {check.flags.join(' ')||'No rule flags.'} {check.review}</p>}
        {selected.data.action!=='PASS'&&<form className="yf-line" onSubmit={e=>{
          e.preventDefault();const data=new FormData(e.currentTarget);
          void run(async()=>{
            await api.post(base+'/outcomes',{...scope,plan:selected.id,pnl:Number(data.get('pnl')),lesson:data.get('lesson')});
            archive.refresh();notify('Outcome recorded in the journal.');
          });
        }}><label>Paper P&L ({currency})<input type="number" required step="any" name="pnl"/></label>
          <label>Outcome lesson<input name="lesson" required minLength={5}/></label><button>Record paper outcome</button></form>}
      </>}
    </fieldset>
    {message&&<p>{message}</p>}{(error||archive.error)&&<p role="alert">{error||archive.error}</p>}
  </details>;
}

export function DailyRecords({venue,symbol}:{venue:Venue;symbol?:string}){
  const [pair,change]=useState(()=>readDeskSetting('tf.yahoo.fx.pair')||'EURUSD');
  const status=useData<{pairs:string[]}>(base+'/status?venue='+venue,0);
  const current=symbol??pair;
  return <details className="yf-panel"><summary>Daily decision archive · {venue}</summary>
    {!symbol&&<label>Research pair<select value={pair} onChange={e=>{
      change(e.target.value);saveDeskSetting('tf.yahoo.fx.pair',e.target.value);
    }}>{status?.data?.pairs.map(p=><option key={p}>{p}</option>)}</select></label>}
    <DailyDecisions key={current} scope={{venue,symbol:current}}/>
  </details>;
}

export function ResearchStatus({venue}:{venue:Venue}){
  const status=useData<{yfinance:string|null;model:boolean;configured:boolean;provider:string;
    instruments:{symbol:string;revisions:number;updated:string;bytes:number}[]}>(base+'/status?venue='+venue,0);
  const info=status?.data;
  return <details className="yf-panel"><summary>Research providers and storage · {venue}</summary>
    {info&&<>
      <p>yfinance {info.yfinance??'not installed'} · local model {info.model?'configured':'disabled'} · {info.provider} credentials {info.configured?'configured':'unavailable'}</p>
      <p>Configuration does not verify live connectivity. Saved daily history stays on this computer.</p>
      {info.instruments.map(i=><p key={i.symbol}>{i.symbol} · {i.revisions} datasets · {Math.round(i.bytes/1024)} KB · last saved {i.updated}</p>)}
    </>}{status?.error&&<p role="alert">{status.error}</p>}
  </details>;
}

type Snapshot={day:string;advances:number;declines:number;next:string|null;
  items:{symbol:string;provider:string;close:number;date:string;currency:string;change:number|null;status:string|null}[];
  performance:{currency:string;count:number;pnl:number;average_r:number}[]};
export function DailyOverview({venue}:{venue:Venue}){
  const [cutoff,seek]=useState(''),[before,turn]=useState('');
  const params=new URLSearchParams({venue,before});
  if(cutoff)params.set('cutoff',cutoff);
  const result=useData<Snapshot>(base+'/overview?'+params,0);
  const snapshot=result?.data;
  if(!cutoff&&!before&&!snapshot?.items.length&&!snapshot?.performance.length)return null;
  return <details className="yf-panel">
    <summary>Saved daily breadth · {venue} · {snapshot?.day??'no sessions'} · {snapshot?.advances??0} up / {snapshot?.declines??0} down</summary>
    <div className="yf-line">
      <label>Compare through<input type="date" value={cutoff} onChange={e=>{seek(e.target.value);turn('');}}/></label>
      {before&&<button onClick={()=>turn('')}>First symbols</button>}
      {snapshot?.next&&<button onClick={()=>turn(snapshot.next!)}>More symbols</button>}
    </div>
    <p>Latest unadjusted daily archive per symbol. Breadth counts this page on the displayed date only. SMA 10/30 uses saved closes. Earlier dates use current data revisions.</p>
    <div className="yf-ledger"><table><thead><tr>{['Symbol','Provider','Last date','Close','Change','SMA 10/30'].map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{snapshot?.items.map(row=><tr key={row.symbol}><td>{row.symbol}</td><td>{row.provider==='yfinance'?'Yahoo Finance':row.provider}</td><td>{row.date}</td>
        <td>{row.close.toFixed(venue==='FX'?5:2)} {row.currency}</td><td>{row.change==null?'—':(100*row.change).toFixed(2)+'%'}</td>
        <td>{row.status??'Warming up'}</td></tr>)}</tbody>
    </table></div>
    {snapshot?.performance.map(p=><p key={p.currency}>Self-reported outcomes · {p.count} · {p.pnl.toFixed(2)} {p.currency} · mean {p.average_r.toFixed(2)}R</p>)}
    {result?.error&&<p role="alert">{result.error}</p>}
  </details>;
}

export function decisionLink(scope:Scope,plan:string){
  return '/?'+new URLSearchParams({venue:scope.venue,symbol:scope.symbol,daily_plan:plan});
}

export function readDecisionLink(){
  const params=new URLSearchParams(location.search);
  const venue=params.get('venue'),symbol=params.get('symbol'),plan=params.get('daily_plan');
  if((venue==='FX'||venue==='NSE'||venue==='BSE')&&symbol&&/^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(symbol)
      &&plan&&/^[a-f0-9]{64}$/.test(plan))return {venue:venue as Venue,symbol,plan};
}

export function DecisionPage({scope,plan}:{scope:Scope;plan:string}){
  const result=useData<RecordOf<Plan>>(itemPath(scope,'PLAN',plan),0);
  return <main className="daily-link">
    <a href="/">Back to TradeForge</a>
    <h1>{scope.venue} · {scope.symbol} · saved decision</h1>
    {result?.error?<p role="alert">{result.error}</p>:result?.data?
      <div className="yf-panel"><DailyDecisions scope={scope} initialPlan={result.data}/></div>:<p>Loading saved revision…</p>}
  </main>;
}
