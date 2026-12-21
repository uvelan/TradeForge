import {useState} from 'react';
import {ArrowUpRight,Landmark} from 'lucide-react';
import {CandleColorSettings} from '../candleColors';
import {useData} from '../useResearchData';
import {IndiaCharts} from './IndiaCharts';
import {loadDaily} from './YahooDaily';
import {yahooTicker} from './daily';
import {HoldingsButton} from './PaperHoldings';
import {root,type Venue,readDeskSetting,saveDeskSetting} from './model';

type Daily={symbol:string;provider:string;date:string;change:number|null;close:number;status:string|null};
type Stats={day:string;advances:number;declines:number;items:Daily[]};
const num=(v:number)=>v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
export function MarketSummary({venue,symbol,symbols,stats,navigate,select}:{
  venue:Venue;symbol:string;symbols:string[];stats:readonly (readonly [string,number|undefined,string])[];
  navigate:(view:string)=>void;select:(symbol:string)=>void;
}){
  const snapshot=useData<Stats>(root+'/daily/overview?venue='+venue,0)?.data;
  const company=useData<{sector:string;metrics:Record<string,number>;period?:string;events:{id:string;title:string;published:string}[]}>(
    root+'/fundamentals/company?'+new URLSearchParams({venue,symbol}),0);
  const quote=company?.data;
  const rows=[...(snapshot?.items??[])];
  for(const s of symbols){
    if(rows.some(r=>r.symbol===s))continue;
    const local=loadDaily(yahooTicker(venue,s),venue),last=local.at(-1),prev=local.at(-2);
    if(last)rows.push({symbol:s,provider:'CSV',date:last.date,close:last.close,change:prev?last.close/prev.close-1:null,status:null});
  }
  const latest=rows.filter(r=>symbols.includes(r.symbol)).map(r=>r.date).sort().at(-1);
  const list=rows.filter(r=>r.date===latest&&r.change!=null&&symbols.includes(r.symbol)).sort((a,b)=>b.change!-a.change!);
  const up=list.filter(r=>r.change!>0).length,down=list.filter(r=>r.change!<0).length;
  const benchmarks=rows.filter(r=>['NIFTY','NIFTY50','SENSEX','BANKNIFTY','INDIAVIX'].includes(r.symbol));
  return <>
    <div className="in-stats">{stats.map(([label,count,page])=>
      <button key={label} onClick={()=>navigate(page)}><span>{label}<ArrowUpRight size={14}/></span><strong>{count??'—'}</strong></button>)}</div>
    {!!benchmarks.length&&<div className="ic-line">{benchmarks.map(b=><span key={b.symbol}>{b.symbol} · {num(b.close)} · {b.date}</span>)}</div>}
    <div className="in-columns">
      <section className="in-history">
        <h3>Market overview</h3>
        <IndiaCharts symbol={symbol} venue={venue} symbols={symbols} selectPrimary={select} compact/>
        <div className="ic-line"><button className="md-primary" onClick={()=>navigate('Feed')}>Open terminal</button>
          <button onClick={()=>navigate('Portfolio')}>Open daily backtest</button><button onClick={()=>navigate('Data and practice')}>Yahoo daily history</button></div>
      </section>
      <section className="ic-side">
        <h3>Saved watchlist</h3>
        <small>{latest||'No daily history'} · {up} up / {down} down</small>
        {!!(up+down)&&<div className="ic-breadth"><div style={{width:100*up/(up+down)+'%'}}/></div>}
        {symbols.map(s=>{
          const q=list.find(r=>r.symbol===s)??rows.find(r=>r.symbol===s);
          return <button className="ic-ticker" key={s} onClick={()=>select(s)} aria-pressed={s===symbol}>
            <strong>{s}</strong><span>{q?num(q.close):'—'}</span>
            <span className={(q?.change??0)<0?'negative':'positive'}>{q?.change==null?'—':num(q.change*100)+'%'}</span>
            {q&&(q.date!==latest||q.provider==='CSV')&&<small>{q.provider} · {q.date}</small>}
          </button>;
        })}
        <div className="ic-line"><button onClick={()=>navigate('Watchlists')}>Manage lists</button><button onClick={()=>navigate('Screener')}>Scan stocks</button></div>
        <div className="ic-line"><Landmark size={16}/><strong>{quote?.sector||'Fundamentals'}</strong><small>{quote?.period}</small></div>
        {!company?<p role="status">Loading financials…</p>:company.error?<p role="alert">{company.error}</p>:
          quote?.period?<p>{[['roe','ROE %'],['debt_equity','Debt / equity'],['net_margin','Net margin %']].map(([k,t])=>t+' '+(quote.metrics[k]==null?'—':num(quote.metrics[k]))).join(' · ')}</p>:<p>No annual filing saved for {symbol}.</p>}
        <button onClick={()=>navigate('Fundamentals')}>Research {symbol}</button>
      </section>
    </div>
    {!!quote?.events.length&&<details><summary>{symbol} · disclosures and events</summary>{quote.events.slice(0,8).map(r=><p key={r.id}>{r.published.slice(0,10)} · {r.title}</p>)}</details>}
  </>;
}
type Book={as_of:string;cash:{currency:string;available:number;realized:number;unrealized:number|null}[];
  positions:{venue:string;symbol:string;quantity:number;mark:number|null;price_scale:number;unrealized:number|null}[]};
export function OverviewRisk({venue}:{venue:Venue;symbols:string[]}){
  const [book,set]=useState('practice');
  const [query,load]=useState(book);
  const result=useData<Book>(root+'/holdings?portfolio='+encodeURIComponent(query),0);
  const cash=result?.data?.cash.find(c=>c.currency==='INR');
  const stocks=result?.data?.positions.filter(s=>s.venue===venue)??[];
  const amount=(v?:number|null)=>v==null?'—':'₹'+num(v/100);
  return <section><div className="ic-line"><h3>Paper holdings · {venue}</h3>
    <input aria-label="Portfolio name" value={book} onChange={e=>set(e.target.value)}/><button onClick={()=>load(book)}>View holdings</button><HoldingsButton/></div>
    <p>Portfolio INR totals · {result?.data?.as_of??'No saved activity'}</p>
    <div className="fin-metrics">{[['Available',cash?.available],['Realized',cash?.realized],['Unrealized',cash?.unrealized]].map(([n,v])=><div key={n}><small>{n}</small><strong>{amount(v as number)}</strong></div>)}</div>
    {stocks.map(s=><p key={s.symbol}>{s.symbol} · {s.quantity} shares · {s.mark!=null?'₹'+num(s.mark/s.price_scale):'Unpriced'} · P&L {amount(s.unrealized)}</p>)}
    {result?.error&&<p role="alert">{result.error}</p>}
  </section>;
}
export function IndiaPreferences({venue}:{venue:Venue}){
  const [layout,choose]=useState(readDeskSetting('tf.grid.'+venue)??'1');
  return <details><summary>Chart appearance & layout · {venue}</summary>
    <label>Default terminal layout<select value={layout} onChange={e=>{choose(e.target.value);saveDeskSetting('tf.grid.'+venue,e.target.value)}}>
      <option value="1">Single</option><option value="2">Dual</option><option value="3">Three charts</option><option value="4">Four charts</option>
    </select></label><CandleColorSettings/><p>Colors are shared across markets. Study and box settings are saved in each chart. Manage notifications in the event inbox.</p>
  </details>;
}
