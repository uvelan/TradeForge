import { useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { root, stamp, useAction } from './model';
import type { Day, Scope } from './model';

type Stock={frequency?:string;scope?:string;period?:string;currency?:string;symbol:string;name?:string;sector:string;index?:boolean;at:number;source?:string;published?:string;news:number;
  change:number|null;gap:number|null;volume:number|null;last:number;relative?:number;delivery?:number;fcf_yield?:number;
  promoter_pct?:number;pledged_pct?:number;debt_due_12m?:number;refinancing_gap?:number;roic1?:number;roic2?:number;roic3?:number;peer_count?:number;roic?:number;ev_ebitda?:number;net_debt?:number;peer_median?:number;roic_delta?:number;interest_cover?:number;near_term_debt_over_cash?:number;margin_change_pp?:number};
type Result={at:number;missing:number;rows:Stock[]};
const fmt=(v?:number|null)=>v==null?'—':v.toLocaleString('en-IN',{maximumFractionDigits:3});
const columns = {change:'Change %',gap:'Gap %',volume:'Volume',relative:'Volume ×',last:'Last ₹',news:'News',
  promoter_pct:'Promoter %',pledged_pct:'Pledged %',debt_due_12m:'Debt due within year',refinancing_gap:'Refinancing gap',roic1:'ROIC Y1 %',roic2:'ROIC Y2 %',roic3:'ROIC Y3 %',peer_count:'Eligible peers',roic_delta:'ROIC change · pp',interest_cover:'Interest cover',near_term_debt_over_cash:'Short debt / cash',margin_change_pp:'Margin change · pp',delivery:'Delivery %',fcf_yield:'FCF yield %',ev_ebitda:'EV/EBITDA',peer_median:'Peer median',roic:'ROIC 3Y %',net_debt:'Net debt/EBITDA'};
type Key=keyof typeof columns;
const keys=Object.keys(columns) as Key[];
export function Screener({scope,symbols,open}:{scope:Scope;symbols:string[];open:(symbol:string)=>void}) {
  const [data,show]=useState<Result>();
  const [frequency,setFrequency]=useState(''),[statement,setStatement]=useState('');
  const [filter,search]=useState(''),[sector,setSector]=useState(''),[sort,rank]=useState<Key>('change');
  const [reverse,order]=useState(false),[volume,min]=useState(''),[positive,setPositive]=useState(false);
  const {busy,error,run}=useAction();
  const [page,go]=useState(0);
  const rows=(data?.rows??[]).filter(s=>!s.index);
  const sectors=new Map<string,number[]>();
  for(const s of rows) {
    if(!sectors.has(s.sector))sectors.set(s.sector,[]);
    if(s.change!=null)sectors.get(s.sector)!.push(s.change);
  }
  const matches=rows.filter(s=>(!sector||s.sector===sector)&&(!positive||((s.fcf_yield??0)>0&&s.net_debt!=null&&s.net_debt<=2))&&
    (s.volume??0)>=Number(volume)&&[s.symbol,s.name,s.sector].join(' ').toLowerCase().includes(filter.toLowerCase()))
    .sort((a,b)=>a[sort]==null?(b[sort]==null?0:1):b[sort]==null?-1:((b[sort]??0)-(a[sort]??0))*(reverse?-1:1));
  const advances=rows.filter(r=>(r.change??0)>0).length,declines=rows.filter(r=>(r.change??0)<0).length;
  function scan(kind:string) { void run(async()=>{
    show(undefined);go(0);setSector('');
    show(await api.post<Result>(root+'/screen',{venue:scope.venue,scope:kind,symbols,frequency:frequency||null,statement:statement||null}));
  }); }
  return <section><div className="md-title"><h3>Market breadth · {scope.venue}</h3>
    <div className="md-inline"><button disabled={busy} onClick={()=>scan('LOCAL')}>Saved market</button>
      <button disabled={busy||!scope.provider.configured} onClick={()=>scan('WATCH')}>Kite watchlist</button>
      <button disabled={busy||!scope.provider.configured} onClick={()=>scan('ALL')}>Scan cash universe</button></div></div>
    <div className="md-inline">
      <label>Filing frequency<select disabled={busy} value={frequency} onChange={e=>{setFrequency(e.target.value);show(undefined);}}>
        <option value="">Latest visible</option><option>ANNUAL</option><option>QUARTERLY</option><option>TTM</option>
      </select></label>
      <label>Statement scope<select disabled={busy} value={statement} onChange={e=>{setStatement(e.target.value);show(undefined);}}>
        <option value="">Latest visible</option><option>CONSOLIDATED</option><option>STANDALONE</option>
      </select></label>
    </div>
    <p>Peer medians require matching sector, period, frequency, scope and currency. Missing fields form a separate unverified group.</p>
    <p>Local change uses the previous saved close. Volume multiple uses up to five previous saved sessions.
      Live batches can span different quote times. Missing values stay blank.</p>
    {busy&&<p role="status">Collecting market snapshots…</p>}{error&&<p role="alert">{error}</p>}
    {data&&<>
      <div className="mx-kpis">{data.rows.filter(s=>s.index).map(s=><div key={s.symbol}><small>{s.symbol}</small>
        <strong>{fmt(s.last)} · {fmt(s.change)}%</strong></div>)}
        <div><small>Advancing / declining</small><strong>{advances} / {declines}</strong></div>
        <div><small>Received / missing</small><strong>{rows.length} / {data.missing}</strong></div></div>
      <div className="md-inline">{[...sectors].map(([name,values])=>{
        const avg=values.length?values.reduce((a,b)=>a+b,0)/values.length:null;
        return <button key={name} style={{background:avg==null?'#202c37':avg>=0?'#16433c':'#51282f'}}
          onClick={()=>{go(0);setSector(name===sector?'':name);}}>{name} · {fmt(avg)}% ({values.length})</button>;
      })}</div>
      <div className="md-inline">
        <label className="md-grow">Symbol, company or sector<input type="search" value={filter} onChange={e=>{go(0);search(e.target.value);}}/></label>
        <label>Min volume<input type="number" min="0" value={volume} onChange={e=>{go(0);min(e.target.value);}}/></label>
        <label className="mx-check"><input type="checkbox" checked={positive} onChange={e=>{go(0);setPositive(e.target.checked);}}/>Positive FCF and debt ratio ≤ 2</label>
        <button onClick={()=>{rank('change');order(false);go(0);}}>Gainers</button><button onClick={()=>{rank('change');order(true);go(0);}}>Losers</button>
        <button onClick={()=>{rank('relative');order(false);go(0);}}>Volume spikes</button>
        <button onClick={()=>{setSector('');search('');min('');setPositive(false);go(0);}}>Reset filters</button>
      </div>
      <div className="md-table"><table><thead><tr><th>Instrument</th><th>Sector</th>
        {keys.map(k=><th key={k}><button onClick={()=>{order(sort===k&&!reverse);rank(k);go(0);}}>{columns[k]} {sort===k?(reverse?'↑':'↓'):''}</button></th>)}
        <th>Quote IST</th><th>Financials</th></tr></thead>
        <tbody>{matches.slice(page*50,page*50+50).map(s=><tr key={s.symbol}>
          <td><button title={s.name} onClick={()=>open(s.symbol)}>{s.symbol}</button></td><td>{s.sector}</td>
          {keys.map(k=><td key={k} className={k==='change'?((s.change??0)<0?'mx-down':'mx-up'):''}>{fmt(s[k])}</td>)}
          <td>{stamp(scope.venue,s.at,true)}</td><td>{!s.source&&"No eligible filing at cutoff"}{s.source&&<a href={s.source} target="_blank" rel="noreferrer">{s.published?.slice(0,10)} · {[s.period,s.frequency,s.scope,s.currency].map(v=>v||'unknown').join(' · ')}</a>}</td></tr>)}</tbody>
      </table></div>
      <div className="md-inline"><button disabled={!page} onClick={()=>go(page-1)}>Previous</button>
        {matches.length} matches · {sector||'All sectors'}
        <button disabled={(page+1)*50>=matches.length} onClick={()=>go(page+1)}>Next</button>
      </div></>}
  </section>;
}

type Trend={kind:string;observations:{published:string;id:string;currency?:string;values:Record<string,number>}[]};
type Fact={frequency?:string;copies?:{id:string;source:string}[];window?:{benchmark:string;sector?:string;sample:number;available:number;
  sector_excess_pp:number|null;standard_error_pp:number|null;benchmark_excess_pp:number|null;matched:{id:string;symbol:string;move_pct:number}[]};surprise?:{estimate:number;delta:number;consensus_id:string}|null;currency?:string;period?:string;scope?:string;materiality?:string;reliability?:string;id:string;symbol:string;kind:string;published:string;source:string;title:string;sector:string;
  occurs?:string;values:Record<string,number>;metrics?:Record<string,number>;move_pct?:number;volume_ratio?:number};
function Facts({items}:{items:Fact[]}) {
  return <div className="mx-scroll">{items.map(f=><article key={f.id}>
    <small>{f.kind} · {f.symbol} · published {f.published} {f.occurs&&' · effective '+f.occurs}</small>
    <a href={f.source} rel="noreferrer" target="_blank">{f.title}</a>
    <small>{Object.entries({...f.values,...f.metrics}).map(([k,v])=>k+' '+fmt(v)).join(' · ')}</small>
    <small>{[f.frequency,f.period,f.currency,f.scope,f.reliability,f.materiality].filter(Boolean).join(' · ')}</small>
    {f.copies?.map(c=><a key={c.id} href={c.source} target="_blank" rel="noreferrer">Also reported · {c.id.slice(0,12)}</a>)}
    {f.window&&<details><summary>Same ten minutes · {f.window.sample} of {f.window.available} sector peers</summary>
      <p>Excess move in percentage points vs {f.window.benchmark} {fmt(f.window.benchmark_excess_pp)} · vs {f.window.sector||'unknown sector'} {fmt(f.window.sector_excess_pp)}.
        Peer mean standard error {fmt(f.window.standard_error_pp)} assuming independence. First 50 peers by symbol eligible for matching. Association only.</p>
      {f.window.matched.map(x=><small key={x.id}>{x.symbol} {fmt(x.move_pct)}% · {x.id.slice(0,12)}</small>)}
    </details>}
    {f.surprise&&<p>Pre-release EPS estimate {f.surprise.estimate} · difference {f.surprise.delta} · {f.surprise.consensus_id.slice(0,12)}</p>}
    {f.surprise===null&&<p>No comparable estimate received before release.</p>}
    {f.move_pct!=null&&<p>Following 5 minutes · {fmt(f.move_pct)}% · volume vs prior 5 minutes {fmt(f.volume_ratio)}×</p>}
  </article>)}</div>;
}
export function Research({scope}:{scope:Scope}) {
  const {symbol,venue}=scope;
  const [rev,bump]=useState(0),[file,pick]=useState<File>(),[msg,note]=useState('');
  const {busy,error,run}=useAction();
  const trends=useData<Trend[]>(root+'/trends?venue='+venue+'&symbol='+encodeURIComponent(symbol),rev);
  const [kind,selectKind]=useState('');
  const facts=useData<Fact[]>(root+'/facts?venue='+venue+'&symbol='+encodeURIComponent(symbol)+(kind?'&kind='+kind:''),rev);
  async function add(path:string,input:unknown) {
    const result=await api.post<{added:number}>(root+path,input);note(result.added===1?'1 new record':result.added+' new records');bump(v=>v+1);
  }
  return <section><h3>{venue==='FX'?'News and economic events':'News, events and financials'} · {symbol}</h3>
    <p>{venue==='FX'?'Use dated news, events and macro releases with an explicit time zone.':
      'Use dated public-source records. Market-wide flows use the wildcard symbol. Values are supplied by the importer.'}</p>
    <div className="md-inline">
      <label>Evidence bundle · JSON · {venue} only<input type="file" accept=".json" onChange={e=>pick(e.target.files?.[0])}/></label>
      <button disabled={!file||busy} onClick={()=>run(async()=>{
        if(!file||file.size>8000000)throw Error('Choose a JSON file up to 8 MB.');
        note('');
        const batch=JSON.parse(await file.text());
        if(!Array.isArray(batch?.items)||batch.items.some((item:{venue?:string}|null)=>item?.venue!==venue))
          throw Error('Choose a file with records for '+venue+' only.');
        await add('/facts',batch);
      })}>Import records</button>
      {venue!=='FX'&&!document.querySelector('meta[name="tradeforge-preview"]')&&<button disabled={busy} onClick={()=>run(()=>add('/notices',{}))}>Refresh RBI releases</button>}
    </div>
    <details><summary>Import fields</summary><p>Provide an items array. Each item needs venue, symbol, kind, published (ISO with offset),
      source (HTTPS), title and values. Add sector for peer comparisons and occurs for events and splits.</p>
      {venue==='FX'?<p>NEWS and EVENT can have empty values. EVENT requires an effective timestamp in occurs. MACRO accepts a wildcard symbol.</p>:
      <p>FINANCIAL · include frequency (ANNUAL, QUARTERLY or TTM), period, currency, scope and values for fcf, market_cap, ev, ebitda, debt, cash, roic1, roic2, roic3. DELIVERY · delivered, traded.
        FLOWS · fii_net, dii_net. SPLIT · old, new. DIVIDEND · cash_paise, prior_close_paise. RIGHTS · old, offered, price_paise, prior_close_paise.
        Include INR currency, effective timestamp and source for cash distributions and rights. EVENT and NEWS can use empty values. MACRO may use a wildcard.
        For CONSENSUS and EARNINGS provide eps in values and matching period, currency, scope (CONSOLIDATED or STANDALONE)
        and occurs. Strict surprise uses only estimates received before the release.</p>}</details>
    <p role="status">{msg}</p>{(error||facts?.error)&&<p role="alert">{error||facts?.error}</p>}
    {trends?.error&&<p role="alert">{trends.error}</p>}
    {trends?.data?.map(t=><details key={t.kind}><summary>{t.kind} · {t.observations.length} publication days</summary>
      {t.observations.map(o=><p key={o.id}>{o.published} · {Object.entries(o.values).map(([k,v])=>k+' '+fmt(v)).join(' · ')} {o.currency} · {o.id.slice(0,12)}</p>)}
    </details>)}
    <label>Evidence type<select value={kind} onChange={e=>selectKind(e.target.value)}>
      <option value="">All recent records</option>
      {(venue==='FX'?['NEWS','EVENT','MACRO']:['FINANCIAL','NEWS','EVENT','FLOWS','DELIVERY','CONSENSUS','EARNINGS','MACRO','SPLIT','RIGHTS','DIVIDEND']).map(k=><option key={k}>{k}</option>)}
    </select></label>
    <p>Showing up to 150 recent matches. Filter by type to see earlier filings and amendments.</p>
    {facts?.data?.length===0&&<p>No published and received evidence for this selection.</p>}
    <Facts items={facts?.data??[]}/>
  </section>;
}

type Review={computed?:Record<string,number>;source:string;index:number;warning?:string;process?:{missing:string[]};similar?:{id:string;day:string;side:string;net:number;scale:number;distance:number}[];image_check?:{status:string;differences?:string[]};id:string;cutoff:number;model?:string;review?:string;observations:string[];plan:string};
type Daily={review?:string;groups:Record<string,{studies:number;closed:number;net:number;fees:number;losses:number;drill:string}>};
export function Assistant({day,index,pause,expanded=false,initialPlan=''}:{expanded?:boolean;initialPlan?:string;day:Day;index:number;pause:()=>void}) {
  const [plan,write]=useState(initialPlan),[image,pick]=useState<File>(),[result,show]=useState<Review>();
  const [events,list]=useState<Fact[]>([]),[daily,totals]=useState<Daily>();
  const {busy,error,run}=useAction();
  const model=useData<{model?:string}>(root+'/preferences',0)?.data?.model;
  const recent=useData<{id:string;created:number}[]>(root+'/reports?kind=REVIEW&venue='+day.venue,result?1:0);
  const [clock,changeClock]=useState('RECEIVED');
  const [at,setAt]=useState(-1);
  const submit=(use_model:boolean)=>run(async()=>{
    pause();show(undefined);let payload:string|undefined;
    if(image&&use_model){
      if(image.size>2200000)throw Error('Maximum image size 2.2 MB.');
      const bytes=new Uint8Array(await image.arrayBuffer());let raw='';
      for(let n=0;n<bytes.length;n+=8192)raw+=String.fromCharCode(...bytes.slice(n,n+8192));
      payload=btoa(raw);
    }
    show(await api.post<Review>(root+'/review',{source:day.id,index,plan,image:payload,use_model,indicators:payload?{EMA:20,RSI:14,ATR:14,MACD:12}:{}}));
  });
  return <details open={expanded}><summary>Decision review · news and AI</summary>
    <p>Use only information visible at this candle. Supplied plans and images may contain future facts.
      Returns around a release do not establish causality. Daily totals reveal outcomes.</p>
    <label>Event display<select disabled={busy} value={clock} onChange={e=>{changeClock(e.target.value);list([]);setAt(-1);}}>
      <option value="RECEIVED">Strict · published and received</option>
      <option value="PUBLISHED">Retrospective · publication only</option></select></label>
    <p>Decision reviews always use the strict clock. Retrospective events may have arrived later.</p>
    <label>Plan, reasoning and invalidation<textarea value={plan} maxLength={3500} onChange={e=>write(e.target.value)}/></label>
    <div className="md-inline">
      <button disabled={busy} onClick={()=>run(async()=>{
        pause();setAt(index);list([]);list((await api.get<{items:Fact[]}>(root+'/events/'+day.id+'?index='+index+'&clock='+clock)).items);
      })}>Evidence at cutoff</button>
      <button disabled={busy||plan.trim().length<5} onClick={()=>submit(false)}>Check evidence</button>
      <p>For screenshot checks use M1 with the last five candle labels, cutoff, EMA 20, RSI 14, ATR 14 and MACD 12/26 readings visible.</p>
      <label>Optional screenshot<input type="file" accept="image/png,image/jpeg" onChange={e=>pick(e.target.files?.[0])}/></label>
      <button disabled={busy||!model||plan.trim().length<5} onClick={()=>submit(true)}>Review with {model||'local model · disabled'}</button>
      <button disabled={busy} onClick={()=>run(async()=>{pause();totals(await api.get<Daily>(root+'/daily?venue='+day.venue+'&day='+day.day));})}>Daily practice review</button>
      {model&&<button disabled={busy} onClick={()=>run(async()=>{
        pause();totals(await api.post<Daily>(root+'/daily-review?venue='+day.venue+'&day='+day.day,{}));
      })}>AI daily coaching</button>}
      <select value="" aria-label="Previous reviews" onChange={e=>{
        const id=e.target.value;if(id)void run(async()=>show(await api.get<Review>(root+'/reports/'+id)));
      }}><option value="">Previous reviews</option>{recent?.data?.map(r=><option key={r.id} value={r.id}>{r.id.slice(0,16)}</option>)}</select>
    </div>
    {error&&<p role="alert">{error}</p>}{at===index&&<Facts items={events}/>}
    {result&&result.source===day.id&&result.index<=index&&<article>{result.warning&&<p role="alert">{result.warning}</p>}<strong>Saved review · cutoff {new Date(result.cutoff).toISOString()}</strong>
      <p>{result.plan}</p><p>{result.observations.join(' · ')||'No rule flags. This is not approval.'}</p>
      {result.process&&<p>Topics missing from the plan · {result.process.missing.join(', ')||'None detected'} · text coverage only</p>}
      {result.computed&&<p>Recomputed M1 values · {Object.entries(result.computed).map(([k,v])=>k+" "+fmt(v)).join(" · ")}</p>}
      {result.image_check&&<p>Screenshot labels · {result.image_check.status} {result.image_check.differences?.join(', ')}. Matching labels cannot verify the whole image.</p>}
      {result.similar&&<details><summary>Earlier comparable studies · {result.similar.length}</summary>
        {result.similar.map(s=><p key={s.id}>{s.day} · {s.side} · net {s.net/s.scale} · distance {s.distance} · {s.id.slice(0,10)}</p>)}</details>}
      {result.review&&<div className="mx-text">Unverified local commentary · {result.review}</div>}</article>}
    {daily&&<article><strong>Paper studies · scenarios can overlap</strong>
      {daily.review&&<p className="mx-text">{daily.review}</p>}
      {Object.entries(daily.groups).map(([key,b])=><p key={key}>{key} · {b.closed}/{b.studies} closed · {b.losses} losses · net {fmt(b.net)}
        {' '}· costs {fmt(b.fees)} · {b.drill}</p>)}</article>}
  </details>;
}
