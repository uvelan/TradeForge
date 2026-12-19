import {useEffect,useState} from 'react';
import {Bell,Save,Plus,Trash2} from 'lucide-react';
import {api} from '../api';
import {useData} from '../useResearchData';
import {root,useAction,type Venue} from './model';
import {IndiaCharts} from './IndiaCharts';

type Metrics=Record<string,number>;
type Rule={metric:string;weight:number;low:number;high:number};
type Test={metric:string;op:string;value:number};
type Row={symbol:string;sector:string;period?:string;metrics:Metrics;medians:Metrics;peers:number;
  score:number|null;coverage:number;matches:boolean|null;price_day?:string;parts:{points:number|null;weight:number;metric:string;value:number|null}[]};
type Report={period:string;frequency:string;values:Metrics;metrics:Metrics;origin:string;id:string;source:string;received:number;published?:string};
type Company={period?:string;isin?:string;sector:string;metrics:Metrics;history:Report[];ttm:Metrics;quote:{day?:string;basis?:string};
  competitors?:{instrument_key:string;sector?:string;company_profile?:string}[];
  ownership:{category:string;history:{period:string;value:number}[]}[];profile:Record<string,string>;warnings:string[];filings:Report[];
  events:{title:string;id:string;published:string;source:string;kind:string;occurs?:string}[]};
type Entry={name:string;kind:string;rules:Rule[];symbols:string[];columns:string[];groups:Test[][];scope:string;frequency:string;trigger:string;enabled:boolean;revision:number;id:string};
export type Desk={venue:Venue;symbol:string;symbols:string[];navigate:(page:string)=>void;select:(s:string)=>void;replace:(values:string[])=>void};
const sets:Record<string,string[]>={
  'Profit & loss':'revenue expenses gross_profit operating_profit ebitda depreciation interest tax net_income eps'.split(' '),
  'Balance sheet':'assets current_assets liabilities current_liabilities equity reserves debt cash inventory receivables payables working_capital'.split(' '),
  'Cash flow':'operating_cash_flow investing_cash_flow financing_cash_flow capex fcf cash_conversion'.split(' '),
  'Ratios':'roe roce roic gross_margin net_margin operating_margin debt_equity net_debt interest_cover current_ratio asset_turnover inventory_days receivable_days payable_days'.split(' '),
  'Growth':['revenue','net_income','eps','fcf'].flatMap(k=>['yoy','qoq','cagr3','cagr5','cagr10'].map(v=>k+'_'+v)),
  'Valuation':'market_cap ev pe pe_ttm pb peg ev_ebitda dividend_yield earnings_yield fcf_yield dividend_per_share'.split(' '),
  'Ownership':'promoter_pct institutional_pct fii_pct dii_pct public_pct pledged_pct shares dilution_pct auditor_flags governance_flags'.split(' '),
  'Sector metrics':'nim gnpa nnpa capital_adequacy casa credit_growth aum asset_quality borrowing_cost premiums solvency persistency embedded_value capacity_utilization volume_growth distribution_growth order_book'.split(' '),
  'Technical':'price change rsi above_ema20 above_ema50 above_ema200 delivery'.split(' ')
};
const names:Record<string,string>={net_income:'Net profit',net_debt:'Net debt / EBITDA',roic:'ROIC %',roce:'ROCE %',roe:'ROE %',pe:'P/E',pb:'P/B',pe_ttm:'P/E · TTM',eps:'EPS ₹',ev_ebitda:'EV / EBITDA',debt_equity:'Debt / equity',change:'Change %',price:'Close ₹',fcf:'Free cash flow',rsi:'RSI 14',score:'Score'};
const money=new Set([...sets['Profit & loss'].slice(0,-1),...sets['Balance sheet'],...sets['Cash flow'].slice(0,-1),'market_cap','ev','aum','premiums','embedded_value','order_book']);
const options=Object.values(sets).flat();
const title=(key:string)=>names[key]??key.replaceAll('_',' ').replace(/\b(ebitda|fcf|ema|eps|nim|npa|gnpa|nnpa|casa|fii|dii|aum|ev|yoy|qoq|cagr|peg)\b/gi,v=>v.toUpperCase()).replace(/^./,c=>c.toUpperCase())+(/_pct|_margin|_yield|_growth|_yoy|_qoq|_cagr|above_ema|cash_conversion/.test(key)?' %':'');
const units:Record<string,number>={'₹ Cr':1e7,'₹ Lakh':1e5,'₹':1};
function display(value:number|null|undefined,key:string,unit='₹ Cr'){
  if(value==null||!Number.isFinite(value))return '—';
  return (value/(money.has(key)?units[unit]:1)).toLocaleString('en-IN',{maximumFractionDigits:2});
}
const date=(t:string|number)=>new Date(t).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'});
const rule=(metric:string,weight:number,low:number,high:number)=>({metric,weight,low,high});
const presets:Record<string,Rule[]>={
  Balanced:[rule('roe',25,0,25),rule('revenue_yoy',20,0,25),rule('debt_equity',20,2,0),rule('pe',15,50,10),rule('cash_conversion',10,0,100),rule('pledged_pct',10,25,0)],
  Quality:[rule('roce',40,0,25),rule('roe',30,0,25),rule('debt_equity',30,2,0)],
  Growth:[rule('revenue_yoy',50,0,25),rule('net_income_yoy',50,0,30)],
  Value:[rule('pe',40,40,10),rule('pb',30,5,1),rule('fcf_yield',30,0,8)],
  Dividend:[rule('dividend_yield',60,0,6),rule('cash_conversion',40,0,100)],
  Banking:[rule('roe',35,0,20),rule('gnpa',30,8,0),rule('capital_adequacy',20,10,20),rule('nim',15,1,5)]
};
function MetricField({value,onChange,score=false}:{value:string;onChange:(v:string)=>void;score?:boolean}){
  return <select aria-label="Metric" value={value} onChange={e=>onChange(e.target.value)}>{score&&<option value="score">Score</option>}
    {Object.entries(sets).map(([group,keys])=><optgroup key={group} label={group}>{keys.map(k=><option value={k} key={k}>{title(k)}</option>)}</optgroup>)}</select>;
}
const sample={metric:'score',op:'>=',value:75};
const pages=['Overview','Statements','Ratios','Growth','Valuation','Ownership','Peers','Filings','Scorecard'];
const defaults=['price','change','rsi','roe','revenue_yoy','debt_equity','pe_ttm'];
function useUniverse(desk:Desk,scope:string,frequency:string,rules:Rule[],groups:Test[][],revision:number){
  const [result,receive]=useState<{key:string;rows:Row[];error?:string}>();
  const key=JSON.stringify({venue:desk.venue,symbols:desk.symbols,scope,frequency,rules,groups});
  useEffect(()=>{
    let active=true;
    const timer=setTimeout(()=>api.post<{rows:Row[]}>(root+'/fundamentals/screen',JSON.parse(key))
      .then(r=>{if(active)receive({key,rows:r.rows})})
      .catch(e=>{if(active)receive({key,rows:[],error:e.message})}),180);
    return ()=>{clearTimeout(timer);active=false};
  },[key,revision]);
  return result?.key===key?result:undefined;
}

function Statements({data,mode,unit}:{data:Company;mode:string;unit:string}){
  const [statement,select]=useState('Profit & loss');
  const current=mode==='Statements'?statement:mode;
  const cols=sets[current]??[];
  const trailing=cols.some(k=>data.ttm[k]!=null);
  return <>
    {mode==='Statements'&&<div className="ic-line">{Object.keys(sets).slice(0,3).map(k=><button key={k} aria-pressed={statement===k} onClick={()=>select(k)}>{k}</button>)}</div>}
    <div className="md-table fin-table" tabIndex={0}><table><thead><tr><th>{current} · {unit}</th>{data.history.map(h=><th key={h.period}>{h.period}</th>)}
      {trailing&&<th>TTM</th>}</tr></thead><tbody>
      {cols.map(k=><tr key={k}><th>{title(k)}</th>{data.history.map((h,i)=><td key={h.period}>{display((i?h.metrics:data.metrics)[k],k,unit)}</td>)}
        {trailing&&<td>{display(data.ttm[k],k,unit)}</td>}</tr>)}
    </tbody></table></div>
    {mode==='Ownership'&&data.ownership.map(group=><article key={group.category}><strong>{group.category}</strong>
      <p>{group.history.map(r=>r.period+' · '+r.value+'%').join('  /  ')}</p></article>)}
    {!data.history.length&&<p>No comparable filings. Choose another scope or import a statement under Filings.</p>}
    {trailing&&<small>TTM sums the last four quarters. Rounding and changes in share count can affect comparisons with annual EPS.</small>}
    <small>Amounts in {unit}. Per-share values are rupees. Multiples are unitless. A dash means evidence is missing or incomparable.</small>
  </>;
}

export function FilingImport({venue,symbol,after}:{venue:Venue;symbol:string;after:()=>void}){
  const [file,pick]=useState<File>();
  const [preview,set]=useState<{values:Metrics;confirm:string;previous?:string;ignored:string[];duplicate:boolean}>();
  const [msg,note]=useState('');
  const {busy,run,error}=useAction();
  return <details className="fin-import"><summary>Import an exchange filing · CSV, JSON or XBRL</summary>
    <p>One reporting period per file. CSV uses metric,value,unit columns. JSON accepts a flat metric object. XBRL reads supported INR contexts. Verify issuer, scope, dates and amounts against the original filing.</p>
    <form onChange={()=>{set(undefined);note('')}} onSubmit={e=>{
      e.preventDefault();const input=Object.fromEntries(new FormData(e.currentTarget));
      void run(async()=>{
        if(!file||file.size>4000000)throw Error('Choose a statement up to 4 MB.');
        const format=file.name.toLowerCase().split('.').at(-1);
        const payload={...input,venue,symbol,format:format==='xml'?'xbrl':format,content:await file.text()};
        if(!preview){
          const p=await api.post<{values:Metrics;confirm:string;previous?:string;ignored:string[];duplicate:boolean}>(root+'/fundamentals/import',payload);
          set(p);return;
        }
        const result=await api.post<{added:number}>(root+'/fundamentals/import',{...payload,confirm:preview.confirm,replaces:preview.previous});
        note(result.added?'Statement saved':'Already imported');set(undefined);after();
      });
    }}>
      <fieldset disabled={busy} className="md-grid">
        <label>Filing ISIN<input name="isin" required pattern="IN[A-Z0-9]{9}[0-9]" maxLength={12}/></label>
        <label>Filing sector<input name="sector" required maxLength={70}/></label>
        <label>Reporting period end<input type="date" required name="period"/></label>
        <label>Published with offset<input required name="published" placeholder="2026-05-01T14:30+05:30"/></label>
        <label>Statement<select name="scope"><option>CONSOLIDATED</option><option>STANDALONE</option></select></label>
        <label>Frequency<select name="frequency"><option>ANNUAL</option><option>QUARTERLY</option></select></label>
        <label>Reported units<select name="unit"><option>inr</option><option>crore</option><option>lakh</option><option>million</option><option>paise</option></select></label>
        <label>Source URL<input type="url" required name="source" placeholder="https://…"/></label>
      </fieldset>
      <div className="md-inline"><input type="file" aria-label="Filing document" accept=".json,.csv,.xbrl,.xml" onChange={e=>pick(e.target.files?.[0])}/>
      <button disabled={!file||busy||preview?.duplicate} className="md-primary">{!preview?'Preview filing':preview.duplicate?'Already saved':preview.previous?'Confirm revision':'Confirm import'}</button></div>
      {preview&&<><p>{Object.entries(preview.values).map(([k,v])=>title(k)+' '+display(v,k,'₹')).join(' · ')}</p>
        {preview.previous&&<p>Earlier version retained · {preview.previous.slice(0,12)}</p>}
        {!!preview.ignored.length&&<p>Unmapped fields · {preview.ignored.join(', ')}</p>}</>}
    </form>
    <small>{options.join(' · ')}</small>{msg&&<p role="status">{msg}</p>}{error&&<p role="alert">{error}</p>}
  </details>;
}

export function EquityResearch({desk,view}:{desk:Desk;view:'Fundamentals'|'Watchlists'|'Screener'}){
  const {venue,symbol,symbols,navigate,select,replace}=desk;
  const [tab,choose]=useState(view==='Fundamentals'?'Overview':view);
  const [scope,changeScope]=useState('CONSOLIDATED'),[frequency,changeFreq]=useState('ANNUAL'),[unit,unitsIn]=useState('₹ Cr');
  const [rules,changeRules]=useState<Rule[]>(presets.Balanced),[groups,changeGroups]=useState<Test[][]>([]);
  const [columns,setColumns]=useState(defaults),[revision,bump]=useState(0);
  const [name,setName]=useState(''),[trigger,setTrigger]=useState('cross');
  const [msg,tell]=useState(''),[sort,rank]=useState('score'),[ascending,reverse]=useState(false);
  const [filter,search]=useState('');
  const [draft,edit]=useState<{text:string;original:string[]}>();
  // A symbol added by the desk search must survive the next save, including during edits.
  const list=draft?[...symbols.filter(s=>!draft.original.includes(s)),draft.text].join(', '):symbols.join(', ');
  const {busy,error,run}=useAction();
  const refresh=()=>bump(v=>v+1);
  const company=useData<Company>(view==='Fundamentals'?root+'/fundamentals/company?'+new URLSearchParams({venue,symbol,frequency,scope}):null,revision);
  const saved=useData<Entry[]>(root+'/watchlists?venue='+venue,revision);
  const entries=saved?.data??[];
  const data=company?.data;
  const result=useUniverse(desk,scope,frequency,rules,view==='Screener'?groups:[],revision);
  const rows=result?.rows??[];
  const row=rows.find(r=>r.symbol===symbol);
  const sum=rules.reduce((n,r)=>n+r.weight,0);
  const updateRule=(i:number,patch:Partial<Rule>)=>changeRules(rules.map((r,j)=>j===i?{...r,...patch}:r));
  const changeTest=(a:number,b:number,patch?:Partial<Test>)=>changeGroups(groups.map((g,i)=>i!==a?g:patch?g.map((r,j)=>j===b?{...r,...patch}:r):g.filter((_,j)=>j!==b)).filter(g=>g.length));
  const kind=view==='Watchlists'?'watchlist':view==='Screener'?'screen':'score';
  function open(entry:Entry){
    setName(entry.name);
    if(entry.kind!=='score'){replace(entry.symbols);edit(undefined)}
    changeRules(entry.rules);changeGroups(entry.groups);changeScope(entry.scope);changeFreq(entry.frequency);setColumns(entry.columns);setTrigger(entry.trigger);
    tell(entry.name+' · revision '+entry.revision);
  }
  function save(type:string,prior?:Entry){
    void run(async()=>{
      const existing=prior??entries.find(e=>e.kind===type&&e.name===name.trim());
      const values=view==='Watchlists'?Array.from(new Set(list.toUpperCase().split(/[,\s]+/).filter(Boolean))):symbols;
      const record=prior?{...prior,id:undefined,enabled:!prior.enabled}:{venue,symbols:values,kind:type,name:name.trim(),revision:existing?.revision??0,scope,frequency,rules,groups,columns,trigger};
      const out=await api.post<Entry>(root+'/watchlists',record);
      if(type==='watchlist'){replace(out.symbols);edit(undefined)}
      tell(out.name+' · revision '+out.revision+(type==='alert'?(out.enabled?' · monitoring':' · paused'):' · saved'));refresh();
    });
  }
  const compare=(r:Row)=>sort==='score'?r.score:r.metrics[sort];
  const shown=rows.filter(r=>r.matches&&[r.symbol,r.sector].join(' ').toLowerCase().includes(filter.toLowerCase()))
    .sort((a,b)=>{const x=compare(a),y=compare(b);return x==null?y==null?0:1:y==null?-1:(x-y)*(ascending?1:-1)});
  function sortBy(k:string){reverse(sort===k&&!ascending);rank(k)}
  const savedControls=<div className="ic-line">
    <select aria-label={'Open saved '+kind} value="" onChange={e=>{const entry=entries.find(r=>r.id===e.target.value);if(entry)open(entry)}}>
      <option value="">Saved {kind}s</option>{entries.filter(e=>e.kind===kind).map(e=><option key={e.id} value={e.id}>{e.name} · v{e.revision}</option>)}
    </select>
    <input aria-label={kind+' name'} placeholder="Name" value={name} onChange={e=>setName(e.target.value)} maxLength={64}/>
    <button disabled={!name.trim()||busy||sum!==100} onClick={()=>save(kind)}><Save size={14}/> Save {kind}</button>
  </div>;
  const model=<div className="fin-score">
    <div className="ic-line"><strong>Scoring model</strong>
      {row&&<output>{symbol} · {row.score==null?'Insufficient coverage':display(row.score,'score')+' / 100'} · {row.coverage}% covered</output>}
      <select aria-label="Scoring preset" value="" onChange={e=>{const p=presets[e.target.value];if(p)changeRules(p)}}>
        <option value="">Choose preset</option>{Object.keys(presets).map(n=><option key={n}>{n}</option>)}</select>
      {view!=='Fundamentals'&&<select aria-label="Load scoring model" value="" onChange={e=>{const v=entries.find(r=>r.id===e.target.value);if(v)changeRules(v.rules)}}>
        <option value="">Saved models</option>{entries.filter(e=>e.kind==='score').map(e=><option key={e.id} value={e.id}>{e.name}</option>)}</select>}
      <strong className={sum===100?'positive':'negative'}>Weight · {sum}%</strong>
    </div>
    <p>Set the values worth zero and full points. Values between them scale linearly. Reverse the endpoints for lower-is-better metrics. Use INR for amounts. At least 80% coverage is required.</p>
    {rules.map((r,i)=><div className="fin-rule" key={i}>
      <MetricField value={r.metric} onChange={metric=>updateRule(i,{metric})}/>
      {(['low','high','weight'] as const).map((k,j)=><label key={k}>{['Zero points','Full points','Weight %'][j]}<input type="number" value={r[k]} onChange={e=>updateRule(i,{[k]:Number(e.target.value)})}/></label>)}
      <span>{display(row?.parts[i]?.points,'points')} / {r.weight}</span>
      <button aria-label={'Remove metric '+(i+1)} onClick={()=>changeRules(rules.filter((_,j)=>i!==j))}><Trash2 size={14}/></button>
    </div>)}
    <button disabled={rules.length>=24} onClick={()=>changeRules([...rules,rule('roe',10,0,25)])}><Plus size={14}/> Add metric</button>
  </div>;
  const table=<>
    <div className="ic-line">
      <input type="search" placeholder="Symbol or sector" aria-label="Filter companies" value={filter} onChange={e=>search(e.target.value)}/>
      <span>{shown.length} of {symbols.length} tracked · {unit}</span>
      <button disabled={!shown.length} onClick={()=>{
        const csv=[['Symbol','Score','Coverage',...columns].join(','),...shown.map(r=>[r.symbol,r.score,r.coverage,...columns.map(k=>r.metrics[k])].join(','))].join('\n');
        const a=document.createElement('a');a.download=venue+'-research-INR.csv';a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
      }}>Export INR CSV</button>
    </div>
    <details><summary>Columns · {columns.length}</summary><div className="fin-columns">{options.map(k=><label key={k} className="mx-check"><input type="checkbox" checked={columns.includes(k)} onChange={()=>setColumns(columns.includes(k)?columns.filter(c=>c!==k):[...columns,k])}/>{title(k)}</label>)}</div></details>
    <div className="md-table fin-table" tabIndex={0}><table><thead><tr><th>Company</th><th>Sector</th>
      {['score',...columns].map(k=><th key={k}><button onClick={()=>sortBy(k)}>{title(k)}{sort===k?ascending?' ↑':' ↓':''}</button></th>)}<th>Period</th><th>Price date</th>
    </tr></thead><tbody>{shown.map(r=><tr key={r.symbol} data-selected={r.symbol===symbol}>
      <td><button onClick={()=>{select(r.symbol);navigate('Fundamentals');choose('Overview')}}>{r.symbol}</button></td><td>{r.sector||'—'}</td>
      <td>{display(r.score,'score')} <small>{r.coverage}% covered</small></td>
      {columns.map(k=><td key={k}>{display(r.metrics[k],k,unit)}</td>)}<td>{r.period??'—'}</td><td>{r.price_day??'—'}</td>
    </tr>)}</tbody></table></div>
    {!shown.length&&<p>{!result?'Reading local evidence…':'No matching companies. Check missing metrics and adjust filters.'}</p>}
    {tab==='Peers'&&row&&<p>{symbol} · {row.peers} comparable sector peers at the same reporting period. Median {columns.map(k=>title(k)+' '+display(row.medians[k],k,unit)).join(' · ')}</p>}
  </>;
  return <section className="fin-page">
    <div className="ic-line fin-heading">
      <h3>{view==='Fundamentals'?symbol+' · '+(data?.sector||venue):view==='Screener'?'Research screen':'Tracked equities'}</h3>
      <select aria-label="Financial statement scope" value={scope} onChange={e=>changeScope(e.target.value)}><option value="CONSOLIDATED">Consolidated</option><option value="STANDALONE">Standalone</option></select>
      <select aria-label="Reporting frequency" value={frequency} onChange={e=>changeFreq(e.target.value)}><option value="ANNUAL">Annual</option><option value="QUARTERLY">Quarterly</option></select>
      <select aria-label="Financial units" value={unit} onChange={e=>unitsIn(e.target.value)}>{Object.keys(units).map(u=><option key={u}>{u}</option>)}</select>
      <button onClick={refresh}>Reload saved</button>
    </div>
    {view==='Fundamentals'&&<div className="ic-tabs">{pages.map(n=><button key={n} aria-pressed={tab===n} onClick={()=>choose(n)}>{n}</button>)}</div>}
    {view==='Fundamentals'&&!company&&<p role="status">Loading saved financials for {symbol}…</p>}
    {view==='Watchlists'&&<label>Symbols · up to 12<input value={list} onChange={e=>edit({text:e.target.value,original:symbols})} placeholder="RELIANCE, INFY"/></label>}
    {(view!=='Fundamentals'||tab==='Scorecard')&&savedControls}
    {view!=='Fundamentals'&&<details open={view==='Screener'}>
      <summary>{view==='Watchlists'?'Alert conditions':'Screen conditions'} · {groups.flat().length}</summary>
      {groups.map((g,i)=><div key={i} className="fin-group">{g.map((c,j)=><div className="ic-line" key={j}>
        <strong>{j?'AND':i?'OR':'If'}</strong><MetricField score value={c.metric} onChange={metric=>changeTest(i,j,{metric})}/>
        <select aria-label="Comparison" value={c.op} onChange={e=>changeTest(i,j,{op:e.target.value})}>{['>=','>','=','<','<='].map(op=><option key={op}>{op}</option>)}</select>
        <input type="number" step="any" aria-label="Threshold" value={c.value} onChange={e=>changeTest(i,j,{value:+e.target.value})}/>
        <button onClick={()=>changeTest(i,j)}>Remove</button>
      </div>)}<button disabled={g.length>=12} onClick={()=>changeGroups(groups.map((r,j)=>j===i?[...r,sample]:r))}>+ AND</button></div>)}
      <div className="ic-line"><button disabled={groups.length>=8} onClick={()=>changeGroups([...groups,[sample]])}>{groups.length?'+ OR group':'+ Add condition'}</button>
        <button onClick={()=>changeGroups([])}>Clear conditions</button><small>Raw INR and percentages · excludes missing inputs</small></div>
      <details><summary>Scoring rules</summary>{model}</details>
    </details>}
    {tab==='Scorecard'&&model}
    {(tab==='Peers'||view!=='Fundamentals')&&table}
    {tab==='Peers'&&!!data?.competitors?.length&&<details><summary>Provider competitors · {data.competitors.length}</summary>
      {data.competitors.map(p=><p key={p.instrument_key}><strong>{p.instrument_key} · {p.sector}</strong> {p.company_profile}</p>)}
      <small>Peer medians use tracked companies with matching sectors and periods.</small>
    </details>}
    {view!=='Fundamentals'&&<details open={view==='Watchlists'}><summary>Watchlist alerts · {entries.filter(e=>e.kind==='alert'&&e.enabled).length} enabled</summary>
      <div className="ic-line"><select aria-label="Alert condition" value={trigger} onChange={e=>setTrigger(e.target.value)}>
        <option value="cross">Enter or leave screen</option><option value="filing">New statement revision</option><option value="action">Corporate event</option></select>
        <button disabled={!name.trim()||busy||sum!==100||(trigger==='cross'&&!groups.length)} onClick={()=>save('alert')}><Bell size={14}/> Save alert</button></div>
      <p>Name the alert above. Screening alerts use saved conditions. Tracks the active symbols with the local server running. The first valid reading sets the baseline.</p>
      {entries.filter(e=>e.kind==='alert').map(e=><div className="ic-line" key={e.id}><strong>{e.name}</strong><small>{e.symbols.join(' · ')}</small><button disabled={busy} onClick={()=>save('alert',e)}>{e.enabled?'Pause':'Resume'}</button></div>)}
    </details>}
    {view==='Fundamentals'&&data&&<>
      {tab==='Overview'&&<>
        <div className="fin-overview">
          <IndiaCharts key={symbol} venue={venue} symbol={symbol} compact/>
          <div className="fin-card"><small>Research score · {data.period||'No statement'}</small>
            {row?<><strong className="fin-grade">{row.score??'—'} <small>/ 100</small></strong>
              <meter min={0} max={100} value={row.coverage} aria-label="Evidence coverage"/>
              <small>{row.coverage}% coverage{row.score==null?' · 80% required':''} · {data.isin||'ISIN unavailable'}</small></>:
              <small role="status">{result?'Score unavailable':'Calculating score…'}</small>}
            <p>{(data.profile.company_profile??data.profile.business_description)?.slice(0,280)||'Choose Scorecard to inspect the underlying evidence and edit weights.'}</p>
            <button onClick={()=>choose('Scorecard')}>Inspect score</button></div>
        </div>
        <div className="fin-metrics">{['revenue','net_income','eps','roe','roce','debt_equity',data.metrics.pe_ttm==null?'pe':'pe_ttm','fcf'].map(k=><div key={k}><small>{title(k)} {money.has(k)?unit:''}</small><strong>{display(data.metrics[k],k,unit)}</strong></div>)}</div>
        {!data.period&&<div className="ic-line"><span>No eligible saved filing for this selection.</span><button onClick={()=>choose('Filings')}>Import financials</button><button onClick={()=>navigate('Data and practice')}>Company data</button></div>}
        <small>Saved close · {data.quote.day??'unavailable'} · {data.quote.basis} · Scores summarize configured rules and available evidence.</small>
      </>}
      {['Statements','Ratios','Growth','Valuation','Ownership'].includes(tab)&&<Statements data={data} mode={tab} unit={unit}/>}
      {tab==='Ratios'&&<Statements data={data} mode="Sector metrics" unit={unit}/>}
      {tab==='Filings'&&<>
        <FilingImport key={symbol} venue={venue} symbol={symbol} after={refresh}/>
        <div className="ic-line"><button onClick={()=>navigate('Data and practice')}>Provider imports</button><button onClick={()=>navigate('Research')}>News and disclosures</button></div>
        {data.filings.map((f,i)=><details key={f.id+i}><summary>{f.period} · {f.frequency} · {f.origin}</summary><a href={f.source} target="_blank" rel="noreferrer">Source</a><p>Published {f.published?date(f.published):'unknown'} · received {date(f.received)} IST · {f.id}</p>{Object.entries(f.values).map(([k,v])=><p key={k}>{title(k)} · {display(v,k,unit)}</p>)}</details>)}
        {data.events.map(e=><p key={e.id}>{date(e.occurs??e.published)} · {e.kind} · <a href={e.source} target="_blank" rel="noreferrer">{e.title}</a></p>)}
      </>}
      {data.warnings.map(w=><p role="status" key={w}>{w}</p>)}
    </>}
    {msg&&<p role="status">{msg}</p>}{(error||result?.error||company?.error||saved?.error)&&<p role="alert">{error||result?.error||company?.error||saved?.error}</p>}
  </section>
}
