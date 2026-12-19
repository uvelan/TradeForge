import {useEffect,useRef,useState,type FormEvent} from 'react';
import {api,ApiError} from '../api';
import {Explain} from '../MethodLibrary';
import './investment.css';

const root='/markets/investment';
type Asset={symbol:string;venue:string;isin:string;currency:string;mark:number|null};
type Props={demo:boolean;portfolio:string;day:string;head:string;positions:Asset[]};
type Exposure={cash:number;available:number;nav:number;unsettled:number;invested:number;invested_bps:number|null;
  sectors:{sector:string;bps:number|null;value:number}[];breaches:string[]};
type Row={issuer:string;sector:string;quantity:number;price:number;projected_quantity:number;action:string;
  before_bps:number;after_bps:number|null;target_bps:number;fee:number;reason:string;delta:number;notional:number;
  alternatives:{action:string;reason:string}[]};
type Candidate={issuer:string;isin:string;symbol:string;venue:string;shares:number|null;thesis:string;
  counterevidence:string;governance:string|null;review:string;price:number;source:string;target_bps:number};
type Screen={issuer:string;reasons:string[];memberships:string[];mark_source:string;price_verified:false;
  sector_peers:{issuer:string;pe_x100:number}[];metrics:Record<string,number|null>&{period:string;prior_period:string;issues:string[]};
  evidence:{id:string;published:string;received_ms:number;kind:string;source:string}[]};
type Performance={name:string;start_day:string;end_day:string;gain:number;net_flow:number;fees:number;
  deposits:number;withdrawals:number;return_bps:number;benchmark_return_bps:number;excess_bps:number;
  max_drawdown_bps:number;benchmark_drawdown_bps:number;points:{day:string;nav:number;flow:number;benchmark:number}[]};
type Study={portfolio:string;head:string;day:string;rows:Candidate[];scope:string;policy:Record<string,number>;
  benchmark:{name:string;source:string;currency:'INR';basis:'TOTAL_RETURN';points:{day:string;value:number}[]}|null};
type Report={mode:'SYNTHETIC'|'PAPER_RESEARCH';order_authority:false;receipt:string;study:Study;
  screen:Screen[];performance:Performance|null;proposal:{status:string;reasons:string[];rows:Row[];
    fees:number;turnover:number;turnover_bps:number;before:Exposure;after:Exposure;order_authority:false;
    price_verified:false;executable:false;hypothetical:true}};
type Saved={id:string;report:Report};
type Entry={id:string;day:string;created_ms:number;status:string};
const word=(s:string)=>s.replaceAll('_',' ').toLowerCase();
const money=(n:number|null)=>n==null?'Unknown':(n/100).toLocaleString('en-IN',{style:'currency',currency:'INR'});
const pct=(n:number|null)=>n==null?'Unknown':(n/100).toFixed(2)+'%';
const times=(n:number|null)=>n==null?'Unknown':(n/100).toFixed(2)+'×';
const options=[
  ['issuer_bps','Issuer cap %','30'],['sector_bps','Sector cap %','40'],['invested_bps','Invested cap %','80'],
  ['turnover_bps','Turnover cap %','50'],['threshold_bps','Rebalance threshold %','2'],
  ['fee_bps','Variable fee %','0.15'],['fixed_fee','Fixed fee ₹','1']
];
const pin=(v:string)=>/^[a-f0-9]{64}$/.test(v);
function verify(r:Report,props:Props,archive=false){
  const p=r.proposal;
  if(r.mode!==(props.demo?'SYNTHETIC':'PAPER_RESEARCH')||r.order_authority!==false||p.order_authority!==false||
    p.executable!==false||p.hypothetical!==true||p.price_verified!==false||!pin(r.receipt)||
    !['BLOCKED','PROPOSED','NO_ACTION'].includes(p.status)||(!props.demo&&(r.study.portfolio!==props.portfolio||
      (!archive&&(r.study.head!==props.head||r.study.day!==props.day))))||
    p.rows.length!==r.study.rows.length||r.screen.length!==p.rows.length||
    p.rows.some(x=>!r.screen.find(s=>s.issuer===x.issuer&&s.price_verified===false)||
      !r.study.rows.find(c=>c.issuer===x.issuer&&c.price===x.price)||!Number.isSafeInteger(x.fee))||
    p.before.nav-p.fees!==p.after.nav)throw Error();
  return r;
}

function Weight({label,n}:{label:string;n:number|null}){
  return <div className="ir-weight"><span>{label}</span><div><i style={{width:Math.max(0,Math.min(100,(n??0)/100))+'%'}}/></div>
    <strong>{pct(n)}</strong></div>;
}

function Totals({name,amount:a}:{name:string;amount:Exposure}){
  return <article><h3>{name}</h3>
    <dl>{([['Net assets',a.nav],['Available',a.available],['Unsettled',a.unsettled]] as const).map(([k,v])=>
      <div key={k}><dt>{k}</dt><dd>{money(v)}</dd></div>)}</dl>
    <Weight label="Invested" n={a.invested_bps}/>
    {a.sectors.map(sector=><Weight key={sector.sector} label={sector.sector} n={sector.bps}/>)}
    {a.breaches.length>0&&<p className="ph-review">{a.breaches.map(word).join(' · ')}</p>}
  </article>;
}

function Comparison({report:r}:{report:Report}){
  const p=r.proposal,perf=r.performance;
  return <section className="ir-result" aria-label="Investment comparison">
    <p className={p.status==='BLOCKED'?'ph-review':'ph-now'}>
      <strong>{r.mode==='SYNTHETIC'?'Synthetic':'Paper research'} · {word(p.status)}</strong> · {r.study.day}
      {!!p.reasons.length&&' · '+p.reasons.map(word).join(', ')}</p>
    <p>Hypothetical only. Prices and shares outstanding are unverified assumptions. No orders are created.</p>
    <div className="ph-balances">
      <Totals name="Current allocation" amount={p.before}/>
      <Totals name={p.status==='BLOCKED'?'Blocked scenario':'Proposed allocation'} amount={p.after}/>
    </div>
    <dl><div><dt>Gross turnover</dt><dd>{money(p.turnover)}</dd></div>
      <div><dt>Turnover rate</dt><dd>{pct(p.turnover_bps)}</dd></div>
      <div><dt>Estimated fees</dt><dd>{money(p.fees)}</dd></div></dl>
    <details><summary>Policy and rounding</summary>
      {options.map(([key,title])=><p key={key}>{title} · {(r.study.policy[key]/100).toFixed(2)}</p>)}
      <p>Whole shares round toward holding. Exposure percentages round up for display. The limits use exact amounts.
        Sale proceeds remain unsettled and cannot fund purchases.</p>
    </details>
    {p.rows.map(row=>{
      const s=r.screen.find(x=>x.issuer===row.issuer)!;
      const c=r.study.rows.find(x=>x.issuer===row.issuer)!;
      const m=s.metrics;
      return <article key={row.issuer}>
        <div className="ph-row"><h3>{c.venue} · {c.symbol}</h3><span>{row.sector}</span>
          <b>{word(row.action)} · {row.quantity} → {row.projected_quantity} shares</b></div>
        <p>{word(row.reason)} · {money(row.price)} per share · Fee {money(row.fee)}</p>
        {!!s.reasons.length&&<p className="ph-review">Missing checks · {s.reasons.map(word).join(', ')}</p>}
        <Weight label="Before" n={row.before_bps}/><Weight label="Target" n={row.target_bps}/><Weight label="After" n={row.after_bps}/>
        <details><summary>Thesis, financials and evidence · {row.issuer}</summary>
          <p>{c.thesis}</p><p>Counterevidence · {c.counterevidence}</p>
          <p>Governance · {c.governance??'Unknown'} · Review {c.review}</p>
          <p>{word(r.study.scope)} · {m.period??'No annual filing'} · Prior {m.prior_period??'unknown'}</p>
          <dl>{[['Sales growth',pct(m.revenue_growth_bps)],['Net margin',pct(m.net_margin_bps)],
            ['Free cash flow',money(m.free_cash_flow)],['Debt / equity',pct(m.debt_to_equity_bps)],
            ['Return on equity',pct(m.roe_bps)],['P/E',times(m.pe_x100)],['P/B',times(m.pb_x100)],
            ['Earnings growth',pct(m.earnings_growth_bps)],['Cash flow yield',pct(m.fcf_yield_bps)]].map(([k,v])=>
              <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
          <p>Sector P/E · {s.sector_peers.map(x=>x.issuer+' '+times(x.pe_x100)).join(', ')||'No comparable peer'}</p>
          {m.issues.length>0&&<p>{m.issues.map(word).join(' · ')}</p>}
          <p>{c.isin} · {c.shares??'Unknown'} outstanding · {word(s.mark_source)} · {c.source}</p>
          <p>Membership · {s.memberships.join(', ')||'Unknown'}</p>
          {s.evidence.map(e=><p key={e.id}>{word(e.kind)} · Published {e.published} · Received {new Date(e.received_ms).toISOString()}
            <br/>{e.source} · {e.id.slice(0,12)}</p>)}
          <p>Alternatives · {row.alternatives.map(x=>word(x.action)+' ('+word(x.reason)+')').join(' · ')}</p>
          <Explain id="invest.pe" label="Explain valuation"/>
        </details>
      </article>;
    })}
    {perf?<article><h3>INR total return · {perf.name}</h3>
      <p>{perf.start_day} to {perf.end_day} · Net transfers counted at each period end.</p>
      <dl>{[['Portfolio',pct(perf.return_bps)],['Benchmark',pct(perf.benchmark_return_bps)],
        ['Excess',pct(perf.excess_bps)],['Gain',money(perf.gain)],['Deposits',money(perf.deposits)],
        ['Withdrawals',money(perf.withdrawals)],['Drawdown',pct(perf.max_drawdown_bps)],
        ['Index drawdown',pct(perf.benchmark_drawdown_bps)],['Book fees',money(perf.fees)]].map(([k,v])=>
          <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <details><summary>Comparison dates</summary>
        <p>{r.study.benchmark?.source}</p>
        {perf.points.map(x=><p key={x.day}>{x.day} · {money(x.nav)} · Transfer {money(x.flow)} · Index {x.benchmark}</p>)}
      </details>
    </article>:<p>No dated INR benchmark supplied.</p>}
    <p>Study receipt · <code>{r.receipt.slice(0,16)}</code></p>
  </section>;
}

function numeric(s:string,digits=0){
  if(!/^\d+(\.\d+)?$/.test(s))throw Error();
  const [a,b='']=s.split('.');
  const n=Number(a+b.padEnd(digits,'0'));
  if(!Number.isSafeInteger(n)||b.length>digits)throw Error();
  return n;
}
function Inputs({index:i,asset,remove}:{index:number;asset?:Asset;remove:()=>void}){
  const field=(name:string,label:string,value='',optional=false,type='text')=>
    <label>{label}<input type={type} name={i+'-'+name} defaultValue={value} maxLength={600} required={!optional}/></label>;
  return <fieldset><legend>Company {i+1}</legend>
    <div className="ph-fields">
      {field('issuer','Issuer ID')}
      <label>Venue<select name={i+'-venue'} defaultValue={asset?.venue??'NSE'}><option>NSE</option><option>BSE</option></select></label>
      {field('symbol','Symbol',asset?.symbol)}{field('isin','ISIN',asset?.isin)}
      {field('price','Closing price ₹',asset?.mark?(asset.mark/100).toFixed(2):'')}
      {field('shares','Shares outstanding (optional)','',true)}
      {field('target','Target weight %')}{field('review','Review date','',false,'date')}
      {field('source','Public evidence URL','',false,'url')}
      {field('thesis','Thesis')}{field('counter','Counterevidence')}
      {field('governance','Governance evidence (optional)','',true)}
    </div>
    {!asset&&<button type="button" onClick={remove}>Remove company {i+1}</button>}
  </fieldset>;
}

function parse(form:FormData,props:Props,ids:number[]):Study{
  const get=(key:string)=>String(form.get(key)??'').trim();
  const rows=ids.map(i=>{
    const value=(key:string)=>get(i+'-'+key);
    return {issuer:value('issuer'),venue:value('venue'),symbol:value('symbol'),isin:value('isin'),
      price:numeric(value('price'),2),shares:value('shares')?numeric(value('shares')):null,
      target_bps:numeric(value('target'),2),review:value('review'),source:value('source'),
      thesis:value('thesis'),counterevidence:value('counter'),governance:value('governance')||null};
  });
  const study:Study={portfolio:props.portfolio,head:props.head,day:props.day,scope:get('scope'),rows,
    policy:Object.fromEntries(options.map(([key])=>[key,numeric(get(key),2)])),benchmark:null};
  if(get('series')||get('benchmark')||get('reference')){
    study.benchmark={name:get('benchmark'),source:get('reference'),currency:'INR',basis:'TOTAL_RETURN',
      points:get('series').split(/\r?\n/).map(line=>{
        const [day,value,...rest]=line.split(',').map(x=>x.trim());
        if(rest.length)throw Error();
        return {day,value:numeric(value)};
      })};
  }
  return study;
}

function Research(props:Props){
  const {demo,portfolio,positions}=props;
  const held=positions.filter(p=>p.currency==='INR');
  const [indices,list]=useState(()=>Array.from({length:held.length||1},(_,i)=>i));
  const next=useRef(indices.length);
  const [busy,lock]=useState(false);
  const [report,show]=useState<Report>();
  const [error,fail]=useState('');
  const [saved,remember]=useState('');
  const [items,history]=useState<Entry[]>([]);
  const [consent,agree]=useState(false);
  const [blocked,toggle]=useState(false);
  const [refresh,update]=useState(0);
  const generation=useRef(0);
  function reset(){
    generation.current++;show(undefined);fail('');remember('');agree(false);lock(false);
  }
  useEffect(()=>{
    const c=new AbortController();
    const url=root+(demo?'/example?concentrated='+blocked:'/journal?portfolio='+encodeURIComponent(portfolio));
    const request=demo?api.get<Report>(url,{signal:c.signal}).then(data=>{
      if(!c.signal.aborted)show(verify(data,props));
    }):api.get<{items:Entry[]}>(url,{signal:c.signal}).then(data=>{
      if(!c.signal.aborted)history(data.items);
    });
    request.catch(()=>{if(!c.signal.aborted)fail('Could not verify the research view. Reopen the portfolio to retry.');});
    return ()=>{c.abort();generation.current++;};
  },[demo,portfolio,blocked,refresh]);
  async function request(mode:'preview'|'save'|'reopen',value?:FormData|string){
    if(busy||demo)return;
    const current=report;
    reset();lock(true);
    const token=generation.current;
    try{
      if(mode==='preview'&&value instanceof FormData){
        const study=parse(value,props,indices);
        const result=await api.post<Report>(root+'/preview',study);
        if(token===generation.current)show(verify(result,props));
      }else{
        const result=mode==='save'&&current&&consent?
          await api.post<Saved>(root+'/save',{study:current.study,receipt:current.receipt,consent:true}):
          await api.get<Saved>(root+'/journal?portfolio='+portfolio+'&key='+value);
        if(token!==generation.current)return;
        if(!pin(result.id)||(mode==='reopen'?result.id!==value:result.report.receipt!==current?.receipt))throw Error();
        show(verify(result.report,props,true));remember(result.id);update(n=>n+1);
      }
    }catch(e){
      if(token===generation.current)fail(e instanceof ApiError?e.message:
        'Check whole shares, percentages and dates. Refresh the book if a save was not confirmed.');
    }finally{if(token===generation.current)lock(false);}
  }
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault();void request('preview',new FormData(e.currentTarget));
  }
  return <section aria-label="Investment research" className="ir">
    {demo?<><h3>Rebalance a synthetic INR book</h3>
      <p>Compare two companies from the same sector. The example includes a filled purchase and a dated benchmark.</p>
      <div className="ph-row">{[false,true].map(over=><button key={String(over)} type="button"
        onClick={()=>{if(over!==blocked){reset();toggle(over);}}} aria-pressed={blocked===over}>
        {over?'Test concentration limits':'Compare target weights'}</button>)}</div></>:
      <>
        <h3>Investment study · {props.day}</h3>
        <p>Use a dedicated investment book. Include every current and former INR holding. Enter unadjusted closing prices for this date.
          All entries are research assumptions. Company evidence must already be in the dated register.</p>
        <form onSubmit={submit} onChange={reset}>
          <fieldset disabled={busy}><legend>Portfolio limits and costs</legend>
            <div className="ph-fields">
              <label>Annual statements<select name="scope"><option value="CONSOLIDATED">Consolidated</option>
                <option value="STANDALONE">Standalone</option></select></label>
              {options.map(([key,title,value])=><label key={key}>{title}
                <input name={key} defaultValue={value} inputMode="decimal" required/></label>)}
            </div>
          </fieldset>
          {indices.map(i=><Inputs index={i} key={i} asset={held[i]} remove={()=>{reset();list(indices.filter(n=>n!==i));}}/>)}
          <button type="button" disabled={busy||indices.length>=24} onClick={()=>{reset();list([...indices,next.current++]);}}>Add company</button>
          <details><summary>Optional INR total-return benchmark</summary>
            <p>Include every transfer day and end on {props.day}. Every date needs a fully marked book. Use one consistent scale for the index.</p>
            <div className="ph-fields">
              <label>Benchmark name<input name="benchmark"/></label>
              <label>Benchmark source URL<input name="reference" type="url"/></label>
              <label>Date and integer level, one per line<textarea rows={3} name="series" placeholder={'2026-02-03,10000\n2026-02-04,10045'}/></label>
            </div>
          </details>
          <button type="submit" disabled={busy||!indices.length}>Preview allocation</button>
        </form>
        {items.length>0&&<details><summary>Decision journal · latest {items.length}</summary>
          {items.map(row=><p key={row.id}><button type="button" disabled={busy} onClick={()=>void request('reopen',row.id)}>
            {row.day} · {word(row.status)} · {row.id.slice(0,10)}</button></p>)}
        </details>}
      </>}
    {busy&&<p role="status">Checking the selected study…</p>}
    {error&&<p role="alert">{error}</p>}
    {saved&&<p className="ph-review">Saved snapshot · {saved.slice(0,12)} · Inputs and weights are frozen.
      Preview the form again to study the current book.</p>}
    {report&&<Comparison report={report}/>}
    {report&&!saved&&!demo&&<>
      <label className="ph-check"><input type="checkbox" checked={consent} onChange={e=>agree(e.target.checked)}/>
        Save these assumptions and this calculation to my private decision journal.</label>
      <button type="button" disabled={!consent||busy} onClick={()=>void request('save')}>Save research snapshot</button>
    </>}
  </section>;
}

export function Investment(props:Props){
  const [open,expand]=useState(false);
  return <section>
    <button type="button" aria-expanded={open} onClick={()=>expand(!open)}>Investment research</button>
    {open&&<Research {...props}/>}
  </section>;
}
