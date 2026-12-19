import {PriceView} from '../PriceView';
import {Trace} from './Trace';
import {DailyResearch} from './DailyResearch';
import {useMemo,useState} from 'react';
import {ExternalLink,ChartNoAxesCombined} from 'lucide-react';
import {dailyTest,parseDaily,yahooTicker,type DailyBar} from './daily';
import {readDeskSetting,saveDeskSetting,type Venue} from './model';
import './daily.css';

export const yahooPairs=['EURUSD','GBPUSD','USDJPY','AUDUSD','USDCHF','USDCAD','NZDUSD'];
const percent=(x:number)=>(x*100).toFixed(2)+'%';
const cacheKey=(ticker:string)=>'tf.yahoo.daily.v1.'+ticker;
function today(venue:Venue) {
  return new Date(Date.now()+(venue==='FX'?0:19800000)).toISOString().slice(0,10);
}
export function loadDaily(ticker:string,venue:Venue) {
  const csv=readDeskSetting(cacheKey(ticker));
  try{return csv?parseDaily(csv,ticker,'',today(venue)):[];}catch{return [];}
}

type Props={venue:Venue;symbol?:string;lab?:boolean;navigate?:(page:string)=>void};
export function YahooDaily(props:Props) {
  const [pair,choose]=useState(()=>readDeskSetting('tf.yahoo.fx.pair')||yahooPairs[0]);
  const symbol=props.symbol??(yahooPairs.includes(pair)?pair:yahooPairs[0]);
  const ticker=yahooTicker(props.venue,symbol);
  return <details className="yf-panel" open>
    <summary><ChartNoAxesCombined size={18}/> Market data · {props.lab?'Daily backtest':'Daily history'}</summary>
    {props.venue==='FX'&&<label>Currency pair<select value={symbol} onChange={e=>{
      choose(e.target.value);saveDeskSetting('tf.yahoo.fx.pair',e.target.value);
    }}>{yahooPairs.map(p=><option key={p}>{p}</option>)}</select></label>}
    <DailyResearch key={'server:'+ticker} venue={props.venue} symbol={symbol} lab={props.lab}/>
    <Dataset {...props} key={ticker} ticker={ticker}/>
  </details>;
}

function Dataset({ticker,venue,lab,navigate}:Props & {ticker:string}) {
  const [bars,set]=useState<DailyBar[]>(()=>loadDaily(ticker,venue));
  const [file,pick]=useState<File>();
  const [busy,wait]=useState(false);
  const [error,fail]=useState('');
  const [notice,notify]=useState('');
  const [revision,bump]=useState(0);
  async function upload(){
    if(!file)return;
    wait(true);fail('');notify('');
    try{
      if(file.size>3000000)throw Error('Choose a CSV under 3 MB.');
      const csv=await file.text();
      const next=parseDaily(csv,ticker,file.name,today(venue));
      if(!saveDeskSetting(cacheKey(ticker),csv))throw Error('Browser storage full or unavailable. Existing data was kept.');
      set(next);pick(undefined);bump(n=>n+1);notify('Saved '+next.length+' daily bars in this browser.');
    }catch(e){fail((e as Error).message);}
    finally{wait(false);}
  }
  return <>
    <div className="yf-line"><strong>{ticker} · 1D</strong> · Local CSV fallback
      <a href={'https://finance.yahoo.com/quote/'+encodeURIComponent(ticker)+'/history/'} target="_blank" rel="noreferrer">
        Open Yahoo history <ExternalLink size={13}/></a></div>
    <p>If automatic history is unavailable, choose Daily on Yahoo Finance and import a CSV for this listing. Only days before today ({venue==='FX'?'UTC':'IST'}) are accepted.</p>
    <div className="yf-line">
      <label>Daily CSV for {ticker}<input key={revision} type="file" accept=".csv" disabled={busy} onChange={e=>{
        pick(e.target.files?.[0]);fail('');notify('');
      }}/></label>
      <button disabled={!file||busy} onClick={upload}>{bars.length?'Replace':'Import'} {ticker} history</button>
    </div>
    {error&&<p role="alert">{error} {bars.length?'Previous history retained.':''}</p>}
    {notice&&<p role="status">{notice}</p>}
    {!!bars.length&&<>
      <div className="yf-line"><strong>{bars.length} bars · {bars[0].date} – {bars.at(-1)!.date}</strong>
        {navigate&&!lab&&<button onClick={()=>navigate('Portfolio')}>Open daily backtest</button>}
        <button disabled={busy} onClick={()=>{
          if(window.confirm('Remove daily history for '+ticker+' from this browser?')){
            try{localStorage.removeItem(cacheKey(ticker));set([]);notify('History removed.');fail('');}
            catch{fail('Unable to clear local history.');}
          }
        }}>Remove history</button>
      </div>
      <PriceView scope={ticker+".csv"} bars={bars.map(b=>({...b,time:Date.parse(b.date)}))} digits={ticker.endsWith("=X")?5:2} label={ticker+' · Local CSV · through '+bars.at(-1)!.date}/>
      {lab?<DailyRun key={revision} bars={bars}/>:<p>In Strategy Lab, select {ticker} for a daily test. This file stays in this browser, separate from minute replay.</p>}
    </>}
  </>;
}

function DailyRun({bars}:{bars:DailyBar[]}) {
  const [fast,F]=useState('10'),[slow,S]=useState('30'),[cost,C]=useState('5');
  const [start,from]=useState(bars[0].date),[end,to]=useState(bars.at(-1)!.date);
  const [result,show]=useState<ReturnType<typeof dailyTest>>();
  const [error,fail]=useState('');
  const missing=useMemo(()=>bars.slice(1).reduce((sum,bar,i)=>{
    let gap=0;
    for(let t=Date.parse(bars[i].date)+86400000;t<Date.parse(bar.date);t+=86400000){
      const weekday=new Date(t).getUTCDay();
      if(weekday!==0&&weekday!==6)gap++;
    }
    return sum+gap;
  },0),[bars]);
  return <form onChange={()=>{show(undefined);fail('');}} onSubmit={event=>{
    event.preventDefault();
    try{
      if(start>end)throw Error('Choose a start date before the end date.');
      show(dailyTest(bars.filter(b=>start<=b.date&&b.date<=end),+fast,+slow,+cost));
    }catch(e){fail((e as Error).message);}
  }}>
    <h3>Daily moving averages · long only</h3>
    {missing>0&&<p role="alert">Local CSV · {missing} missing weekdays in this file, including possible holidays. No prices are filled.</p>}
    <p>Invest the full balance while fast SMA exceeds slow SMA. Signals use completed closes and fill at the next available open.
      Exit any remaining position at the final close. Uses exported Close, fractional units and estimated costs per side.
      No leverage, dividends, financing, exchange-specific fees or missing-day fills.</p>
    <div className="yf-line">
      <label>From<input type="date" required value={start} onChange={e=>from(e.target.value)}/></label>
      <label>Through<input type="date" required value={end} onChange={e=>to(e.target.value)}/></label>
      <label>Fast SMA<input type="number" min="1" max="499" required value={fast} onChange={e=>F(e.target.value)}/></label>
      <label>Slow SMA<input type="number" min="2" max="500" required value={slow} onChange={e=>S(e.target.value)}/></label>
      <label>Cost per side (bps)<input type="number" step="any" required min="0" max="500" value={cost} onChange={e=>C(e.target.value)}/></label>
      <button type="submit">Run daily backtest</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {result&&<div aria-live="polite">
      <div className="yf-line"><strong>Net return {percent(result.net)}</strong><span>Close-to-close drawdown {percent(result.drawdown)}</span>
        <span>Buy and hold after warm-up {percent(result.benchmark)}</span><span>{result.trades.length} {result.trades.length===1?'trade':'trades'}</span></div>
      <Trace values={result.curve} label="Equity · starting value 1"/>
      <details><summary>Trade ledger · after warm-up</summary>
        <div className="yf-ledger"><table><thead><tr>{['Entry','Price in','Exit','Price out','Net'].map(x=><th key={x}>{x}</th>)}</tr></thead>
          <tbody>{result.trades.map(t=><tr key={t.entry}><td>{t.entry}</td><td>{t.buy}</td><td>{t.exit}{t.end?' close':''}</td><td>{t.sell}</td><td>{percent(t.net)}</td></tr>)}</tbody>
        </table></div>
      </details>
    </div>}
  </form>;
}
