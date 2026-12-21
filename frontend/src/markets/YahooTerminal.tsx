import {PriceView} from '../PriceView';
import {useCandleColors} from '../candleColors';
import {chartTheme} from '../chartTheme';
import {useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import {CandlestickSeries,createChart,type BusinessDay} from 'lightweight-charts';
import {createPortal} from 'react-dom';
import {CloudOff,RefreshCw,PanelsTopLeft,Search} from 'lucide-react';
import {api} from '../api';
import {Select} from '../components';
import {ChartPanes,type PaneLayout} from '../ChartPanes';
import {PaneGrid,MaximizePane} from '../PaneGrid';
import {useWorkspacePreference} from '../useWorkspacePreference';
import {policy} from './providerPolicy';
import {QuoteMonitor} from './ProviderPanel';
import {loadDaily,yahooPairs} from './YahooDaily';
import type {DailyBar} from './daily';
import {base} from './dailyArchive';
import './yahooTerminal.css';

export function yahooPair(symbol:string){
  const match=/^([A-Z]{6})(?:[._-][A-Z0-9]+)?$/i.exec(symbol);
  const code=match?.[1].toUpperCase();
  return code&&yahooPairs.includes(code)?code:undefined;
}

type Snapshot={routing?:{failures:string[]};venue:string;symbol:string;kind:string;revision:number;data:{
  provider:string;ticker:string;basis:string;interval:string;bars:DailyBar[];missing?:string[];range_flags?:number;source_hash?:string;
}};
type History={bars:DailyBar[];label:string;metadata?:Snapshot['data']};
type Interval='Daily'|'Weekly'|'Monthly';
export type Reconnect={symbol:string;timeframe:string;message:string;retry:()=>void;pending:boolean;delay:number};

function checked(row:Snapshot,pair:string,automatic=false):History{
  const archive=automatic&&row.data.provider==='Dukascopy'&&row.data.ticker===pair;
  const yahoo=row.data.provider==='yfinance'&&row.data.ticker===pair+'=X';
  if(row.venue!=='FX'||row.symbol!==pair||row.kind!=='HISTORY'||(!archive&&!yahoo)||
     row.data.basis!=='CLOSE'||row.data.interval!=='1d'||!row.data.bars.length)
    throw Error('Daily history did not match the requested currency pair.');
  return {bars:row.data.bars,metadata:row.data,label:[...(row.routing?.failures??[]),archive?'Dukascopy bid':'Yahoo Finance',
    'saved revision '+row.revision].join(' · ')};
}

function useHistorySeries(pair:string,active:boolean,automatic:boolean){
  const [history,save]=useState<History|undefined>(()=>{
    const bars=loadDaily(pair+'=X','FX');
    return bars.length?{bars,label:'Local CSV · user supplied'}:undefined;
  });
  const [attempt,refresh]=useState(0);
  const handled=useRef(0);
  const [busy,wait]=useState(true);
  const [error,fail]=useState('');
  useEffect(()=>{
    if(!active)return;
    let current=true;
    const manual=attempt!==handled.current;
    async function read(){
      wait(true);fail('');
      const today=new Date();
      const day=(offset:number)=>new Date(today.getTime()-offset*86400000).toISOString().slice(0,10);
      try{
        const saved=await api.get<Snapshot|null>(base+'/forex/latest?symbol='+pair);
        if(!current)return;
        if(saved){
          const series=checked(saved,pair);
          save(series);
          const previous=today.getUTCDay()===1?3:today.getUTCDay()===0?2:1;
          if(!manual&&(!automatic||policy('FX').extended[0]==='Yahoo')&&series.bars.at(-1)!.date>=day(previous))return;
        }
        handled.current=attempt;
        const row=await api.post<Snapshot>(base+'/history',{venue:'FX',symbol:pair,start:day(731),
          end:day(1),basis:'CLOSE',refresh:manual,priority:automatic?policy('FX').extended:undefined});
        if(current)save(checked(row,pair,automatic));
      }catch(reason){
        if(current)fail((reason as Error).message);
      }finally{if(current)wait(false);}
    }
    void read();
    return ()=>{current=false;};
  },[pair,attempt,active,automatic]);
  return {history,busy,error,refresh:()=>refresh(n=>n+1)};
}

export function aggregate(bars:DailyBar[],interval:Interval){
  if(interval==='Daily')return bars;
  const result:DailyBar[]=[];
  let period='';
  for(const bar of bars){
    const day=Date.parse(bar.date);
    const key=interval==='Monthly'?bar.date.slice(0,7):String(Math.floor((day/86400000+3)/7));
    if(key!==period){
      result.push({...bar});period=key;
    }else{
      const last=result.at(-1)!;
      last.high=Math.max(last.high,bar.high);
      last.low=Math.min(last.low,bar.low);
      last.close=bar.close;
    }
  }
  return result;
}

function HistoryChart({bars,digits,label}:{bars:DailyBar[];digits:number;label:string}){
  const ref=useRef<HTMLDivElement>(null);
  const [hover,inspect]=useState<DailyBar>();
  const {up,down}=useCandleColors();
  useEffect(()=>{
    inspect(undefined);
    const host=ref.current!;
    const chart=createChart(host,{
      autoSize:true,
      ...chartTheme(host),
      timeScale:{timeVisible:false,borderColor:'#293e54',rightOffset:3},
      rightPriceScale:{borderColor:'#293e54'},
    });
    const series=chart.addSeries(CandlestickSeries,{
      upColor:up,wickUpColor:up,downColor:down,wickDownColor:down,borderVisible:false,
      priceFormat:{type:'price',precision:digits,minMove:10**-digits},
    });
    series.setData(bars.map(({date,open,high,low,close})=>({time:date,open,high,low,close})));
    chart.timeScale().fitContent();
    chart.subscribeCrosshairMove(point=>{
      if(!point.time||typeof point.time!=='object'){inspect(undefined);return;}
      const {year,month,day}=point.time as BusinessDay;
      const date=[year,String(month).padStart(2,'0'),String(day).padStart(2,'0')].join('-');
      inspect(bars.find(b=>b.date===date));
    });
    return ()=>chart.remove();
  },[bars,digits,up,down]);
  const bar=hover??bars.at(-1)!;
  return <>
    <div className="yt-ohlc"><strong>{bar.date}</strong>
      {(['open','high','low','close'] as const).map(k=><span key={k}>{k[0].toUpperCase()} {bar[k].toFixed(digits)}</span>)}
    </div>
    <div ref={ref} className="yt-chart" role="region" aria-label={label+" historical chart"}/>
  </>;
}

function Series({pair,active,automatic,number}:{pair:string;active:boolean;automatic:boolean;number:number}){
  const {history,busy,error,refresh}=useHistorySeries(pair,active,automatic);
  const ticker=history?.metadata?.ticker??pair+'=X';
  const provider=history?.metadata?.provider==='Dukascopy'?'Dukascopy':history&&!history.metadata?'Local CSV':'Yahoo';
  const [interval,change]=useWorkspacePreference<Interval>('yahoo-interval-'+number,'Daily',['Daily','Weekly','Monthly']);
  const [details,toggle]=useState(false);
  const [range,select]=useState(252);
  const bars=useMemo(()=>aggregate(history?.bars.slice(-range)??[],interval),[history,range,interval]);
  const last=history?.bars.at(-1);
  const digits=pair.endsWith('JPY')?3:5;
  return <>
    <div className="yt-line yt-context">
      <div><strong>{ticker}</strong><span>{history?.label??'Yahoo Finance'}</span></div>
      <MaximizePane/>
      {last&&<div><strong>{last.close.toFixed(digits)}</strong><span>Last daily close · {last.date}</span></div>}
    </div>
    <div className="yt-line">
      <div role="group" aria-label="Historical interval">
        {(['Daily','Weekly','Monthly'] as const).map(i=><button key={i} aria-pressed={i===interval} onClick={()=>change(i)}>{i}</button>)}
      </div>
      <div role="group" aria-label="Daily bars to display">
        {([63,126,252,0]).map(n=><button key={n} aria-pressed={range===n} onClick={()=>select(n)}>{n?n+' bars':'All'}</button>)}
      </div>
      <button className="yt-inspect" aria-expanded={details} aria-label="Inspect historical evidence" onClick={()=>toggle(v=>!v)}><Search size={16}/> Evidence</button>
      <button disabled={busy} onClick={refresh}><RefreshCw size={14}/> {busy?'Loading history…':automatic?'Refresh history':'Refresh Yahoo'}</button>
    </div>
    {details&&<section className="yt-evidence" aria-label="Historical price evidence">
      <strong>{ticker} · daily history</strong>
      {history?<><p>{history.label} · {history.bars.length} sessions · {history.bars[0].date} – {last?.date}</p>
        {history.metadata&&<p>{provider} close · {history.metadata.missing?.length??0} possible weekday gaps · {history.metadata.range_flags??0} adjusted high/low ranges</p>}
        {history.metadata?.source_hash&&<p>Snapshot hash · {history.metadata.source_hash}</p>}
      </>:<p>No completed price series loaded.</p>}
      <p>Historical prices are separate from MT5 evidence and cannot establish an intraday execution price.</p>
    </section>}
    {error&&<p role="alert">{error} {last?'Showing saved prices through '+last.date+'.':'Open Data Library for CSV import.'}</p>}
    {bars.length>0&&<PriceView scope={"history."+pair+(number===1?'':'.'+number)} label={interval+' · '+bars.length+' bars'} digits={digits} bars={bars.map(b=>({...b,time:Date.parse(b.date)}))}><HistoryChart bars={bars} digits={digits} label={provider}/></PriceView>}
    <p>Completed daily candles only. {interval!=='Daily'&&'Periods are labelled by their first included session and may be partial. '}
      The historical series is independent of live quotes. Broker actions are unavailable here.</p>
  </>;
}

function HistoryPane({number,primary,active,automatic}:{
  number:number;primary:string;active:boolean;automatic:boolean;
}){
  const [pair,select]=useWorkspacePreference<string>('yahoo-view-'+number,
    yahooPairs.filter(symbol=>symbol!==primary)[number-2],yahooPairs);
  return <div className="yt-pane" role="region" aria-label={'Historical view '+number}>
    <Select label={'View '+number+' instrument'} value={pair} options={yahooPairs} onChange={select}/>
    <Series key={pair} number={number} pair={pair} active={active} automatic={automatic}/>
  </div>;
}

export function YahooTerminal({pair,picker,recovery,onPair,active,embedded=false,viewCount,setViewCount}:PaneLayout & {
  embedded?:boolean;pair?:string;picker:ReactNode;recovery?:Reconnect;onPair?:(value:string)=>void;active:boolean;
}){
  const [tall,resize]=useState(false);
  const slot=document.getElementById('terminal-layout-slot');
  return <section className="yt-terminal" data-tall={tall} aria-label="Historical Forex terminal">
    {!embedded&&slot&&createPortal(<button type="button" className="layout-trigger" aria-pressed={tall}
      title={tall?'Restore chart height':'Expand chart height'} onClick={()=>resize(v=>!v)}>
      <PanelsTopLeft size={15} aria-hidden/>Layout<span aria-hidden>{tall?'−':'+'}</span>
    </button>,slot)}
    <div className="yt-line">
      <h2>Forex <span>Historical · Not live</span></h2>
      <div className="yt-controls">
        {viewCount==='1'&&pair&&onPair&&<Select label="Yahoo currency pair" value={pair} options={yahooPairs} onChange={onPair}/>}
        {picker}
      </div>
    </div>
    {recovery&&<div className="yt-notice" role="status">
      <CloudOff size={19}/>
      <div><strong>MT5 unavailable · {recovery.symbol} · {recovery.timeframe}</strong>
        <p>{recovery.message} · {recovery.pending?'Reconnecting…':'Automatic retry in '+recovery.delay+' seconds.'}</p>
      </div>
      <button disabled={recovery.pending} onClick={recovery.retry}>Retry MT5 now</button>
    </div>}
    {!embedded&&recovery&&pair&&active&&<QuoteMonitor key={'feed:'+recovery.symbol} venue="FX" symbol={pair} brokerSymbol={recovery.symbol}/>}
    {pair?<><ChartPanes count={Number(viewCount)} onChange={setViewCount}/>
      <PaneGrid className="yt-grid" scope="history" count={Number(viewCount)}>
        <div className="yt-pane" role="region" aria-label="Historical view 1">
          {viewCount!=='1'&&onPair&&<Select label="View 1 instrument" value={pair} options={yahooPairs} onChange={onPair}/>}
          <Series key={pair} number={1} automatic={!!recovery} pair={pair} active={active}/>
        </div>
        {Array.from({length:Number(viewCount)-1},(_,i)=><HistoryPane key={i} number={i+2}
          primary={pair} active={active} automatic={!!recovery}/>)}
      </PaneGrid>
    </>:<p>No matching Yahoo history for {recovery?.symbol}. Choose Yahoo Finance to select another currency pair.</p>}
  </section>;
}
