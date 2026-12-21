import {useEffect,useState,useRef} from 'react';
import {Camera,Maximize,RotateCcw,TrendingUp} from 'lucide-react';
import {useData} from '../useResearchData';
import {ChartPanes,paneCounts} from '../ChartPanes';
import {PaneGrid,MaximizePane} from '../PaneGrid';
import {useStudies} from '../StudiesPicker';
import {PricePlot,ModePicker,usePriceMode,type Overlay} from '../PriceView';
import type {PriceBar} from '../priceProjection';
import {root,stamp,readDeskSetting,saveDeskSetting,type Venue,type Day} from './model';
import {loadDaily} from './YahooDaily';
import {yahooTicker} from './daily';

type Series={bars:PriceBar[];basis:string;id:string;source:string;segments:number[][];missing:number};
type Mark={a:number;b:number;start:number;end:number;tool:string};
const frames=['1m','3m','5m','10m','15m','30m','1h','1D','1W','1M'];
const stampDay=(t:number)=>new Date(t).toISOString().slice(0,10);
export function aggregate(s:Series,frame:string){
  const output:PriceBar[]=[];
  const minutes=frame==='1h'?60:parseInt(frame);
  const daily=['1D','1W','1M'].includes(frame);
  let previous='',last=0;
  for(const b of s.bars){
    const segment=s.segments.find(([a,z])=>a<=b.time&&b.time<z);
    const origin=segment?.[0]??s.bars[0].time;
    const slot=daily?0:Math.floor((b.time-origin)/(60000*minutes));
    const group=frame==='1M'?stampDay(b.time).slice(0,7):frame==='1W'?String(Math.floor((b.time+3*86400000)/604800000)):daily?String(b.time):origin+'/'+slot;
    const old=output.at(-1);
    const gap=!daily&&!!last&&b.time-last>60000;
    if(gap&&old&&last>=origin&&(last+60000-origin)%(minutes*60000)!==0)old.partial=true;
    if(old&&group===previous&&!gap){
      old.close=b.close;old.high=Math.max(old.high!,b.high!);old.low=Math.min(old.low!,b.low!);
      old.volume=old.volume!=null&&b.volume!=null?old.volume+b.volume:undefined;
      old.partial=old.partial||b.partial;
    }else output.push({...b,gap,partial:b.partial||(!daily&&b.time!==origin+slot*minutes*60000)});
    if(!daily&&(b.time+60000===segment?.[1]||b===s.bars.at(-1))&&b.time+60000<origin+(slot+1)*minutes*60000)output.at(-1)!.partial=true;
    previous=group;last=b.time;
  }
  if(output.length&&(frame==='1W'||frame==='1M')){
    const final=output.at(-1)!;
    const t=new Date(final.time);
    const end=frame==='1M'?Date.UTC(t.getUTCFullYear(),t.getUTCMonth()+1,1)
      :final.time+(7-(t.getUTCDay()+6)%7)*86400000;
    if(end>Date.now())final.partial=true;
  }
  return output;
}

function saveImage(host:HTMLElement){
  const svg=host.querySelector('.pv-plot>svg');
  if(!svg)return;
  const copy=svg.cloneNode(true) as SVGElement;
  copy.setAttribute('width','1365');copy.setAttribute('height','399');
  copy.querySelectorAll('text').forEach(t=>{t.setAttribute('fill','#b8cce0');t.setAttribute('font-size','13')});
  const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)],{type:'image/svg+xml'}));
  const a=document.createElement('a');a.href=url;a.download='TradeForge-price.svg';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
}

type Props={symbol:string;venue:Venue;compact?:boolean;choose?:(price:number)=>void;symbols?:string[];capture?:string;selectPrimary?:(symbol:string)=>void};
type Shared={time?:number;frame?:string};
function savedFrame(venue:Venue,index:number,symbol:string,defaultFrame='Auto'){
  const value=readDeskSetting('tf.pane.frame.'+venue+'.'+index)??readDeskSetting('tf.interval.'+venue+'.'+symbol+'.'+index);
  return value&&(value==='Auto'||frames.includes(value))?value:defaultFrame;
}
function InstrumentChart({symbol,venue,compact,choose,capture,shared,sync,index,multiple,symbols,onSymbol,defaultFrame}:Props&{
  shared?:Shared;sync?:(value:Shared)=>void;index:number;multiple:boolean;onSymbol?:(value:string)=>void;defaultFrame?:string;
}){
  const key=venue+'.'+symbol+'.'+index;
  const [selected,select]=useState(()=>symbols?.length?savedFrame(venue,index,symbol,defaultFrame):readDeskSetting('tf.interval.'+key)??'Auto');
  const requested=shared?.frame??selected;
  function chooseFrame(value:string){
    select(value);
    if(symbols?.length)saveDeskSetting('tf.pane.frame.'+venue+'.'+index,value);
    saveDeskSetting('tf.interval.'+key,value);
    sync?.({frame:value});
  }
  const [revision,refresh]=useState(0);
  const query=new URLSearchParams({venue,symbol});
  const m=useData<Series|null>(root+'/charts/series?'+query+'&interval=M1',revision);
  const daily=useData<Series|null>(root+'/charts/series?'+query+'&interval=1D',revision);
  const live=useData<Day>(capture?root+'/live/'+capture+'?symbol='+encodeURIComponent(symbol):null,revision,!!capture);
  const day=live?.data;
  const minute:Series|null|undefined=day?.bars.length?{id:day.id||capture!,source:day.provider,basis:'SAMPLED_LAST',missing:day.missing,segments:day.segments??[],
    bars:day.bars.map(([time,o,h,l,c],i)=>({time,open:o/day.scale,high:h/day.scale,low:l/day.scale,close:c/day.scale,partial:day.incomplete?.includes(time)||i===day.bars.length-1}))}:m?.data;
  const frame=requested==='Auto'?(minute?.bars.length?'1m':'1D'):requested;
  const intraday=frame.endsWith('m')||frame==='1h';
  const local=daily?.data?[]:loadDaily(yahooTicker(venue,symbol),venue);
  const series=intraday?minute:daily?.data??(local.length?{id:'csv',basis:'CSV',source:'Local daily',missing:0,segments:[],bars:local.map(b=>({...b,time:Date.parse(b.date)}))}:null);
  const bars=series?aggregate(series,frame):[];
  const last=bars.at(-1),prev=bars.at(-2);
  const volume=bars.some(b=>!!b.volume)&&bars.every(b=>b.volume!=null)&&
    (series?.basis==='TRADE'||(!intraday&&(series?.basis==='CLOSE'||series?.id==='csv')));
  const control=usePriceMode('in.'+key);
  const studies=useStudies(bars,key,venue,volume?'trade':'none',!intraday);
  const [tool,setTool]=useState('Inspect');
  const [first,pin]=useState<{time:number;price:number}>();
  const drawKey='tf.ink.'+key+'.'+series?.id+'.'+frame;
  const [ink,setInk]=useState<{key:string;marks:Mark[]}>();
  const drawings=ink?.key===drawKey?ink.marks:readMarks(drawKey);
  const host=useRef<HTMLDivElement>(null);
  const events=useData<{title:string;occurs?:string;published:string}[]>(root+'/facts?'+query,revision);
  function draw(marks:Mark[]){setInk({key:drawKey,marks});saveDeskSetting(drawKey,JSON.stringify(marks))}
  useEffect(()=>{pin(undefined)},[drawKey,tool]);
  const synthetic=['Renko','Point & Figure'].includes(control.prefs.mode);
  const layers:Overlay[]=volume?[{label:'Traded volume',values:bars.map(b=>b.volume??null),color:'#4eb9af',pane:true},...studies.lines]:studies.lines;
  let completed=bars.length-1;
  while(completed>=0&&bars[completed].partial)completed--;
  const readings=studies.lines.map(l=>l.label+' '+(l.values[completed]?.toFixed(2)??'—'));
  if(studies.profile?.length)readings.push('Volume profile · '+studies.profile.length+' bins');
  if(readings.length&&last?.partial)readings.unshift('Last completed bar');
  if(studies.error)readings.push(studies.error);
  return <div className="ic-chart" ref={host}>
    <div className="ic-line ic-identity">{onSymbol?<select className="ic-symbol" aria-label={'Pane '+(index+1)+' symbol'}
      value={symbol} onChange={event=>onSymbol(event.target.value)}>
      {symbols?.map(t=><option key={t}>{t}</option>)}</select>:<strong>{symbol} · {venue}</strong>}
      <select className="ic-interval" aria-label={'Chart interval for '+symbol+' · Pane '+(index+1)} value={requested} onChange={e=>chooseFrame(e.target.value)}>
        <option>Auto</option>{frames.map(f=><option key={f}>{f}</option>)}</select>
      {onSymbol&&<><MaximizePane/><strong>{venue}</strong></>}
      {last&&<><b>₹{last.close.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2})}</b>
      {prev&&<span className={last.close>=prev.close?'positive':'negative'}>{((last.close/prev.close-1)*100).toFixed(2)}%</span>}</>}
      {series&&<span className="ic-source">{series.id==='csv'?'Yahoo Finance':series.source} · {frame} · {series.basis}</span>}
    </div>
    <div className="ic-line ic-tools">
      <ModePicker control={control} compact={multiple}/>{studies.picker}
      {!compact&&!synthetic&&<select value={tool} aria-label={'Drawing tool for '+symbol} onChange={e=>setTool(e.target.value)}>
        {['Inspect','Level','Trend','Rectangle','Fibonacci'].map(t=><option key={t}>{t}</option>)}</select>}
      {!compact&&drawings.length>0&&<button type="button" onClick={()=>draw(drawings.slice(0,-1))}>Undo</button>}
      <button type="button" title="Refresh saved history" aria-label="Refresh saved history" onClick={()=>refresh(v=>v+1)}><RotateCcw size={14}/></button>
      {last&&<button type="button" title="Download price chart" aria-label="Download price chart" onClick={()=>saveImage(host.current!)}><Camera size={14}/></button>}
      <button type="button" aria-label="Expand chart" title="Fullscreen chart" onClick={()=>document.fullscreenElement?document.exitFullscreen():host.current?.requestFullscreen()}><Maximize size={14}/></button>
    </div>
    {last?<><PricePlot key={frame+control.prefs.mode} {...{bars,drawings}} label={symbol} digits={2} prefs={control.prefs} overlays={layers} profile={studies.profile}
      marks={events?.data?.filter(r=>r.occurs).map(r=>({label:r.title,time:Date.parse(r.occurs!)}))}
      focusTime={shared?.time} onTime={t=>sync?.({time:t})} format={t=>intraday?stamp(venue,t,true):stampDay(t)}
      onPrice={(b,p)=>{
        if(tool==='Inspect'){choose?.(p);return}
        if(!first&&tool!=='Level'){pin({time:b.time,price:p});return}
        draw([...drawings.slice(-79),{a:first?.price??p,b:p,start:first?.time??b.time,end:b.time,tool}]);pin(undefined);setTool('Inspect');
      }}/>
      <div className="ic-line ic-status"><small>{synthetic?'Source-bar studies available in Candlestick and Line':first?'Choose end point':studies.waiting?'Calculating studies…':readings.join('  ')||((day?.bars.length&&intraday?'Recording · ':'Saved · ')+bars.length+' bars')}</small>
      {!!series?.missing&&<small>· {series.missing} {intraday?'missing minutes':'potential daily gaps'}</small>}</div></>:<p role="status">{m?.error||daily?.error||(!m||!daily?'Loading history…':'No saved '+frame+' bars. Load history in Data Library or Replay.')}</p>}
  </div>
}
function readMarks(key:string):Mark[]{
  try{const a=JSON.parse(readDeskSetting(key)??'[]');return Array.isArray(a)?a.filter(m=>m&&Number.isFinite(m.a)&&Number.isFinite(m.b)):[]}catch{return []}
}
export function IndiaCharts(props:Props){
  const {venue,symbol,symbols=[]}=props;
  const [count,layout]=useState(()=>{
    const saved=symbols.length?readDeskSetting('tf.grid.'+venue):null;
    return Number(paneCounts.find(n=>n===saved)??1);
  });
  const linkKey='tf.pane.link.'+venue;
  const [linked,link]=useState(()=>readDeskSetting(linkKey)==='1');
  const [shared,sync]=useState<Shared>(()=>({frame:savedFrame(venue,0,symbol)}));
  const paneKey=(i:number)=>'tf.pane.'+venue+'.'+i;
  const list=[symbol,...symbols.filter(s=>s!==symbol)];
  const [others,update]=useState<Record<number,string>>(()=>Object.fromEntries(
    [1,2,3].map(i=>[i,readDeskSetting(paneKey(i))??list[i%list.length]])
  ));
  useEffect(()=>{
    for(let i=1;i<count;i++)if(symbols.includes(others[i]))saveDeskSetting(paneKey(i),others[i]);
  },[count,others,symbols,venue]);
  const syncing=linked&&count>1;
  return <div className="ic-work">
    {symbols.length>0&&<div className="ic-line ic-layout"><TrendingUp size={17}/><strong>Charts</strong>
      <ChartPanes count={count} onChange={value=>{layout(Number(value));saveDeskSetting('tf.grid.'+venue,value)}}/>
      {count>1&&<button aria-pressed={linked} onClick={()=>{
        sync({frame:savedFrame(venue,0,symbol)});link(!linked);saveDeskSetting(linkKey,linked?'0':'1');
      }}>Link interval & cursor</button>}</div>}
    <PaneGrid className="ic-grid" scope={venue+(props.compact?'-overview':'-terminal')} count={count}>{Array.from({length:count},(_,i)=>{
      const s=i&&symbols.includes(others[i])?others[i]:list[i%list.length];
      return <div key={i} className="ic-pane" role="group" aria-label={'Pane '+(i+1)}>
        <InstrumentChart {...props} index={i} symbol={s} key={venue+s} capture={i?undefined:props.capture} multiple={count>1}
          defaultFrame={i?savedFrame(venue,0,symbol):undefined}
          onSymbol={i?value=>update({...others,[i]:value}):props.selectPrimary}
          shared={syncing?shared:undefined} sync={symbols.length?v=>{
            if(syncing||(!i&&v.frame))sync(old=>({...old,...v}));
          }:undefined}/></div>;
    })}</PaneGrid>
  </div>;
}
