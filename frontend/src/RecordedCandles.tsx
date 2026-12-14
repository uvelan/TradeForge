import {useEffect, useRef, useState} from 'react';
import {LineSeries,CandlestickSeries, ColorType, createChart, type IChartApi, type ISeriesApi, type UTCTimestamp} from 'lightweight-charts';
import {api} from './api';
import {Badge, Notice} from './components';
import {SelectControl} from './FormControls';

export type Side = 'bid'|'ask';
type Prices = Record<'open'|'high'|'low'|'close',number>;
export type Slot = {
  closed?:boolean; sma5?:number|null; sma10?:number|null;
  open_ms:number; status:'EMPTY'|'PARTIAL'|'OBSERVED'; clipped:boolean;
  minutes_with_ticks:number; tick_count:number; late_count:number;
  bid:Prices|null; ask:Prices|null;
};
type Preview = {
  recording_id:string; symbol:string; timeframe:string; tick_count:number; slots:Slot[];
};
type Selection = {id:string; symbol:string; frame:string};
const utc = (ms:number)=>new Date(ms).toISOString().slice(0,16).replace('T',' ');

function PriceCell({value}:{value?:number}){
  return <td title={value?.toString()}>{value===undefined?'—':Number(value.toPrecision(10))}</td>;
}

export function PriceChart({slots,side,averages=false}:{slots:Slot[];side:Side;averages?:boolean}){
  const host=useRef<HTMLDivElement>(null);
  const plot=useRef<{chart:IChartApi;series:ISeriesApi<'Candlestick'>;lines:ISeriesApi<'Line'>[];previous:Slot[];side?:Side;fitted:boolean}|null>(null);
  useEffect(()=>{
    if(!host.current)return;
    const chart=createChart(host.current,{
      autoSize:true,layout:{background:{type:ColorType.Solid,color:'#080f18'},textColor:'#9bafc2'},
      grid:{vertLines:{color:'#162231'},horzLines:{color:'#162231'}},
      timeScale:{timeVisible:true,secondsVisible:false,borderVisible:false,maxBarSpacing:36},
      rightPriceScale:{borderVisible:false,scaleMargins:{top:.14,bottom:.14}},
    });
    const series=chart.addSeries(CandlestickSeries,{
      upColor:'#2cd8ae',downColor:'#ea6a80',wickUpColor:'#43dab5',wickDownColor:'#e87d90',
      borderVisible:false,priceLineVisible:false,lastValueVisible:false,
      priceFormat:{type:'custom',minMove:0.00000001,formatter:(value:number)=>String(Number(value.toFixed(8)))},
    });
    const lines=averages?['#6bbaff','#bc99ff'].map(color=>chart.addSeries(LineSeries,{
      color,lineWidth:1,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false,
    })):[];
    plot.current={chart,series,lines,previous:[],fitted:false};
    return ()=>{plot.current=null;chart.remove();};
  },[averages]);
  useEffect(()=>{
    const current=plot.current;
    if(!current)return;
    const candle=(slot:Slot)=>{
      const time=slot.open_ms/1000 as UTCTimestamp;
      const prices=slot[side];
      if(!prices)return {time};
      const style=slot.status==='PARTIAL'?{color:'#f3b449',wickColor:'#f3b449'}:{};
      return {time,...prices,...style};
    };
    const previous=current.previous;
    const shared=Math.min(previous.length,slots.length);
    let changed=0;
    if(current.side===side){
      while(changed<shared){
        const a=previous[changed],b=slots[changed],x=a[side],y=b[side];
        if(a.open_ms!==b.open_ms||a.status!==b.status||x?.open!==y?.open||x?.high!==y?.high||
           x?.low!==y?.low||x?.close!==y?.close||a.sma5!==b.sma5||a.sma10!==b.sma10)break;
        changed++;
      }
    }
    const line=(slot:Slot,i:number)=>{
      const time=slot.open_ms/1000 as UTCTimestamp;
      const value=i===0?slot.sma5:slot.sma10;
      return value==null?{time}:{time,value};
    };
    // pop() counts priced points, excluding whitespace. Rebuild sparse tails so
    // a missing candle or an SMA warm-up never removes a preceding observation.
    const denseTail=previous.length-changed<=32 && previous.slice(changed).every(
      bar=>bar[side]!=null && (!averages || (bar.sma5!=null && bar.sma10!=null))
    );
    if(changed>0 && denseTail){
      const removed=previous.length-changed;
      if(removed){
        current.series.pop(removed);
        current.lines.forEach(series=>series.pop(removed));
      }
      for(const slot of slots.slice(changed)){
        current.series.update(candle(slot));
        current.lines.forEach((series,i)=>series.update(line(slot,i)));
      }
    }else{
      current.series.setData(slots.map(candle));
      current.lines.forEach((series,i)=>series.setData(slots.map(slot=>line(slot,i))));
    }
    current.previous=slots;
    current.side=side;
    if(!current.fitted){
      current.chart.timeScale().fitContent();
      current.fitted=true;
    }
  },[slots,side,averages]);
  return <div ref={host} className="tick-preview-chart" role="img" aria-label={'Recorded '+side+' candles in UTC'}/>;
}

function CandleResults({id,symbol,frame,side,setSide}:Selection & {side:Side;setSide:(side:Side)=>void}){
  const [data,setData]=useState<Preview>();
  const [error,setError]=useState('');
  useEffect(()=>{
    let active=true;
    const query=new URLSearchParams({symbol,timeframe:frame});
    api.get<Preview>('/market/recordings/'+id+'/candles?'+query).then(result=>{
      if(!active)return;
      if(result.recording_id!==id||result.symbol!==symbol||result.timeframe!==frame){
        setError('Recording selection changed. Reopen the candle preview.');
      }else setData(result);
    }).catch(e=>{if(active)setError((e as Error).message);});
    return ()=>{active=false;};
  },[id,symbol,frame]);
  if(error)return <Notice tone="red">{error}</Notice>;
  if(!data)return <p role="status">Reading saved ticks…</p>;
  if(!data.slots.length)return <Notice>No committed interval for this recording.</Notice>;
  const partial=data.slots.filter(s=>s.status==='PARTIAL').length;
  const empty=data.slots.filter(s=>s.status==='EMPTY').length;
  const late=data.slots.reduce((total,s)=>total+s.late_count,0);
  return <>
    <div className="tick-preview-summary">
      <div role="group" aria-label="Candle prices">
        {(['bid','ask'] as const).map(key=><button key={key} aria-pressed={key===side}
          className={'btn '+(key===side?'btn-primary':'btn-secondary')} onClick={()=>setSide(key)}>
          {key==='bid'?'Bid':'Ask'}</button>)}
      </div>
      <span>{data.tick_count.toLocaleString('en-US')} ticks · {late} late · {partial} partial · {empty} empty</span>
    </div>
    {data.tick_count>0?<PriceChart slots={data.slots} side={side}/>:<Notice>No ticks returned for this symbol.</Notice>}
    <p>UTC market time · Amber marks clipped intervals or missing minutes. Empty intervals have no prices. Broker coverage is unverified.</p>
    <div className="table-scroll tick-preview-table"><table aria-label="Recorded candle values">
      <thead><tr><th>Start UTC</th><th>Interval</th><th>Open</th><th>High</th><th>Low</th><th>Close</th>
        <th>Ticks</th><th>Late</th><th title="Minutes with ticks">Minutes</th></tr></thead>
      <tbody>{[...data.slots].reverse().map(slot=>{
        const price=slot[side];
        return <tr key={slot.open_ms}>
          <td>{utc(slot.open_ms)}</td><td><Badge tone={slot.status==='OBSERVED'?'blue':'amber'}>
            {slot.status==='EMPTY'?'Empty':slot.clipped?'Partial edge':slot.status==='PARTIAL'?'Partial':'Observed'}
          </Badge></td>
          <PriceCell value={price?.open}/><PriceCell value={price?.high}/><PriceCell value={price?.low}/><PriceCell value={price?.close}/>
          <td>{slot.tick_count}</td><td>{slot.late_count}</td><td>{slot.minutes_with_ticks}/{frame==='M5'?5:1}</td>
        </tr>;
      })}</tbody>
    </table></div>
  </>;
}

export function RecordedCandles({id,symbols}:{id:string;symbols:string[]}){
  const [open,setOpen]=useState(false);
  const [side,setSide]=useState<Side>('bid');
  const [symbol,setSymbol]=useState(symbols[0]);
  const [frame,setFrame]=useState('M1');
  return <section className="tick-preview" aria-label="Recorded candles">
    <div className="quote-actions">
      <button className="btn btn-secondary" aria-expanded={open} onClick={()=>setOpen(!open)}>
        {open?'Hide candles':'Preview candles'}</button>
      {open&&<>
        <label className="field">Recorded symbol<SelectControl value={symbol} onChange={e=>setSymbol(e.target.value)}>
          {symbols.map(s=><option key={s}>{s}</option>)}</SelectControl></label>
        <label className="field">Candle interval<SelectControl value={frame} onChange={e=>setFrame(e.target.value)}>
          <option>M1</option><option>M5</option></SelectControl></label>
      </>}
    </div>
    {open&&<CandleResults key={symbol+'/'+frame} id={id} symbol={symbol} frame={frame} side={side} setSide={setSide}/>}
  </section>;
}
