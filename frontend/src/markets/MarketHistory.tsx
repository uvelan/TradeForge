import {PriceView} from '../PriceView';
import { useState } from 'react';
import { useData } from '../useResearchData';
import { root } from './model';

const endpoint = root + '/catalog';
type Asset = {
  key: string; hash: string; url: string; loaded: string; rows: number; rejected: number;
  category: string; note?: string; first?: string; last?: string; unit: string; frequency: string;
};
type Catalog = {
  assets: Asset[]; names: Record<string,string>; terms: string; events: number;
  unavailable: string[]; equities: number; observations: number;
};
type Point = [string,number,number?,number?,number?,number?];
type History = {hash: string; rows: Point[]; intervals: [string,string|null,string][] | null};
type Notice = {day: string; category: string; symbol: string; title: string; published: string|null; link: string};
type Dates = {start: string; end: string};
const categories = ['NIFTY 500 stocks', 'Indian indices', 'Gold', 'International indices', 'Macro'];
const empty = {start:'',end:''};
const number = (value?: number|null) => value == null ? '—' : value.toLocaleString('en-IN',{maximumFractionDigits:4});
const label = (key: string) => key.replace(/^NSE\//,'').replaceAll('_',' ');

function Range({dates,change}: {dates: Dates; change: (dates: Dates)=>void}) {
  return <>
    <label>From<input type="date" value={dates.start} onChange={e=>change({...dates,start:e.target.value})}/></label>
    <label>Through<input type="date" value={dates.end} onChange={e=>change({...dates,end:e.target.value})}/></label>
    <button onClick={()=>change(empty)}>All dates</button>
  </>;
}

function Pages({page,more,move}: {page:number;more:boolean;move:(page:number)=>void}) {
  return <div className="md-inline">
    <button disabled={!page} onClick={()=>move(page-1)}>Previous</button>
    <span>Page {page+1}</span>
    <button disabled={!more} onClick={()=>move(page+1)}>Next</button>
  </div>;
}

function Curve({rows,unit}: {rows: Point[]; unit: string}) {
  const [cursor, inspect] = useState<number>();
  const prices = rows.map(r=>r[1]);
  const low = Math.min(...prices), high = Math.max(...prices);
  const x = (i:number) => rows.length===1 ? 450 : i*900/(rows.length-1);
  const y = (v:number) => low===high ? 105 : 200 - (v-low)*190/(high-low);
  const i = Math.min(cursor??rows.length-1,rows.length-1);
  return <>
    <div className="md-title"><strong>{rows[i][0]} · {number(rows[i][1])} {unit}</strong>
      <span>Close range {number(low)} – {number(high)}</span></div>
    <svg viewBox="0 0 900 210" role="img" aria-label="Historical closes, ordered by observation"
      style={{width:'100%',background:'#09151d',borderRadius:8}} onPointerMove={e=>{
        const rect=e.currentTarget.getBoundingClientRect();
        inspect(Math.max(0,Math.round((e.clientX-rect.left)/rect.width*(rows.length-1))));
      }}>
      {[10,105,200].map(v=><path key={v} d={'M0 '+v+' H900'} stroke="#243947"/>)}
      <polyline fill="none" stroke="#58d9be" strokeWidth="1.5" vectorEffect="non-scaling-stroke"
        points={prices.map((v,j)=>x(j)+','+y(v)).join(' ')}/>
      <line x1={x(i)} x2={x(i)} y1={0} y2={210} stroke="#acc1cd" strokeDasharray="4 4"/>
      <circle cx={x(i)} cy={y(rows[i][1])} r={5} fill="#fff"/>
    </svg>
    <input type="range" className="md-seek" aria-label="Inspect historical price"
      value={i} min={0} max={rows.length-1} onChange={e=>inspect(Number(e.target.value))}/>
    <div className="md-title"><span>{rows[0][0]}</span><span>{number(rows.length)} observations · gaps compressed</span>
      <span>{rows[rows.length-1][0]}</span></div>
  </>;
}

function Prices({asset,dates}: {asset:Asset; dates:Dates}) {
  const [page,move] = useState(0);
  const query = new URLSearchParams({key:asset.key});
  if (dates.start) query.set('start',dates.start);
  if (dates.end) query.set('end',dates.end);
  const result = useData<History>(endpoint+'/series?'+query,0);
  const series = result?.data;
  if (!series) return <p role="status">{result?.error || 'Loading historical observations…'}</p>;
  if (asset.hash!==series.hash) return <p role="alert">The archive changed. Reload the catalog.</p>;
  const {rows,intervals} = series;
  if (!rows.length) return <p>No observations in this date range.</p>;
  const slice = rows.slice().reverse().slice(page*50,page*50+50);
  const isPrice = ['Gold','Macro'].includes(asset.category);
  return <>
    {asset.category==='Macro'?<Curve rows={rows} unit={asset.unit}/>:<PriceView scope={asset.key} label={asset.unit} bars={rows.map(([d,close,open,high,low])=>({time:Date.parse(d),close,open,high,low}))}/>}
    {intervals && <p>Membership comes from reconstructed intervals. A dash means no matching interval. The directory uses one snapshot and omits some former members.</p>}
    <div className="md-table"><table><thead><tr>
      <th>Period</th>{!isPrice&&<><th>Open</th><th>High</th><th>Low</th></>}
      <th>{isPrice?'Price':'Close'}</th>{!isPrice&&<th>Volume</th>}{intervals&&<th>NIFTY 500 record</th>}
    </tr></thead><tbody>{slice.map(([day,close,open,high,low,volume])=><tr key={day}>
      <td>{day}</td>{!isPrice&&<><td>{number(open)}</td><td>{number(high)}</td><td>{number(low)}</td></>}
      <td>{number(close)}</td>{!isPrice&&<td>{number(volume)}</td>}
      {intervals&&<td>{intervals.find(([from,to])=>from<=day&&(!to||day<to))?.[2]??'—'}</td>}
    </tr>)}</tbody></table></div>
    <Pages page={page} more={(page+1)*50<rows.length} move={move}/>
  </>;
}

function Browse({catalog}: {catalog:Catalog}) {
  const [category,group] = useState(categories[0]);
  const [filter,search] = useState('');
  const [chosen,select] = useState('');
  const [dates,change] = useState(empty);
  const name = (a: Asset) => [label(a.key),catalog.names[a.key.slice(4)]].filter(Boolean).join(' · ');
  const assets = catalog.assets.filter(a=>a.category===category && name(a).toLowerCase().includes(filter.trim().toLowerCase()));
  const asset = assets.find(a=>a.key===chosen) ?? assets[0];

  return <>
    <div className="md-inline">
      {categories.map(c=><button aria-pressed={c===category} key={c} onClick={()=>{
        group(c);search('');select('');change(empty);
      }}>{c}</button>)}
    </div>
    <div className="md-inline">
      <label>Search<input value={filter} placeholder="Symbol or company" onChange={e=>search(e.target.value)}/></label>
      <label className="md-grow">Series · {assets.length}
        <select value={asset?.key||''} onChange={e=>select(e.target.value)}>
          {assets.map(a=><option key={a.key} value={a.key}>{name(a)}</option>)}
        </select>
      </label>
      <Range dates={dates} change={change}/>

    </div>
    {!asset ? <p>No matching series available.</p> : <>
      <h3>{name(asset)}</h3>
      <p>{asset.key==='Gold 24K'?'Source dates':asset.frequency} · {asset.unit} · {asset.first} to {asset.last}
        {' · '}{number(asset.rows)} observations · {asset.rejected} rejected rows</p>
      {asset.note&&<p>{asset.note}</p>}
      <details><summary>Source and checksum</summary>
        <p><a href={asset.url} target="_blank" rel="noreferrer">Source file</a> · Loaded {asset.loaded}</p>
        <small>SHA-256 · {asset.hash}</small>
      </details>
      <Prices key={JSON.stringify([asset.key,dates])} asset={asset} dates={dates}/>
    </>}
  </>;
}

function Calendar() {
  const [dates,setDates] = useState(empty);
  const [category,choose] = useState('Announcement');
  const [symbol,edit] = useState('');
  const [page,move] = useState(0);
  const query = new URLSearchParams({category,symbol:symbol.trim().toUpperCase(),offset:String(page*50)});
  if (dates.start) query.set('start',dates.start);
  if (dates.end) query.set('end',dates.end);
  const result = useData<{items:Notice[];more:boolean}>(endpoint+'/events?'+query,0);
  return <>
    <div className="md-inline">
      <label>Record type<select value={category} onChange={e=>{choose(e.target.value);edit('');move(0);}}>
        <option value="">All records</option>
        {['Schedule','Effective date','Announcement','Disclosure','Ex-date'].map(c=><option key={c}>{c}</option>)}
      </select></label>
      <label>Stock symbol<input placeholder="Exact NSE symbol" value={symbol} disabled={['Schedule','Effective date'].includes(category)}
        onChange={e=>{edit(e.target.value);move(0);}}/></label>
      <Range dates={dates} change={v=>{setDates(v);move(0);}}/>
    </div>
    <p>RBI and Federal Reserve meeting dates follow the issuing market’s calendar. Published times are IST.
      Ex-dates and policy effective dates give no proof of when information was public.</p>
    {category==='Disclosure'&&<p>Selected NSE shareholding filings with recorded broadcast times.</p>}
    {!result?.data ? <p role="status">{result?.error||'Reading events…'}</p> : <>
      {result.data.items.length===0 ? <p>No matching records in the local archive.</p> :
        <div className="md-table"><table><thead><tr><th>Date</th><th>Published IST</th><th>Record</th><th>Stock</th><th>Source</th></tr></thead>
          <tbody>{result.data.items.map((item,i)=><tr key={i}>
            <td>{item.day}</td><td>{item.published?.slice(11,19)||'—'}</td>
            <td>{item.category}</td><td>{item.symbol||'—'}</td>
            <td style={{textAlign:'left',whiteSpace:'normal',minWidth:220,overflowWrap:'anywhere'}}>
              <a href={item.link} target="_blank" rel="noreferrer">{item.title}</a>
            </td>
          </tr>)}</tbody>
        </table></div>}
      <Pages page={page} more={result.data.more} move={move}/>
    </>}
  </>;
}

export function MarketHistory({calendar}: {calendar:boolean}) {
  const receipt = useData<Catalog>(endpoint,0);
  const catalog = receipt?.data;
  if (!catalog) return <p role="status">{receipt?.error||'Opening catalog…'}</p>;
  return <section>
    <div className="md-title"><h3>{calendar?'Economic calendar and company notices':'Market history'}</h3>
      <span>All markets · personal research only</span></div>
    <div className="mx-kpis">
      <div><small>Stock series / snapshot</small><strong>{catalog.equities} / {Object.keys(catalog.names).length}</strong></div>
      <div><small>Price observations</small><strong>{number(catalog.observations)}</strong></div>
      <div><small>Calendar records</small><strong>{number(catalog.events)}</strong></div>
    </div>
    {!!catalog.unavailable.length && <details className="md-warn"><summary>Unavailable or stale sources · {catalog.unavailable.length}</summary>
      <p>{catalog.unavailable.join(', ')}. Earlier successful downloads remain available.</p></details>}
    {calendar ? <Calendar/> : <Browse catalog={catalog}/>}
    <details><summary>Research terms and data limitations</summary>
      <p>Daily and monthly observations are separate from minute replay and cannot trigger trades. Source revisions and corporate adjustments may affect historical prices.</p>
      <p style={{whiteSpace:'pre-wrap'}}>{catalog.terms}</p>
    </details>
  </section>;
}
