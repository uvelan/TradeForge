import {useEffect,useRef,useState} from 'react';
import {Activity,X} from 'lucide-react';
import {api} from './api';
import {useData} from './useResearchData';
import type {PriceBar} from './priceProjection';
import {readDeskSetting,saveDeskSetting,root,type Venue} from './markets/model';
import type {Overlay} from './PriceView';

type Item={id:string;label:string;render:string;period:number;warmup:number;fields:string[]};
type Indicator={id:string;period:number;anchor?:number};
type Evaluation={results:{id:string;render:string;series:Record<string,{time:number;value:number}[]>;profile?:{price:number;volume:number}[]}[]};
const palette=['#f4bd58','#65b5ff','#c69bff','#31cfa6','#f3899c','#dd9b69'];
function restore(key:string){
  try{
    const value=JSON.parse(readDeskSetting(key)??'[]');
    return Array.isArray(value)?value.filter(v=>v&&typeof v.id==='string'&&Number.isInteger(v.period)).slice(0,8) as Indicator[]:[];
  }catch{return []}
}

export function useStudies(bars:PriceBar[],key:string,venue:Venue,volume:'trade'|'proxy'|'none',daily=false){
  const prefix='tf.studies.v1.'+key;
  const [items,select]=useState<Indicator[]>(()=>restore(prefix));
  const [error,fail]=useState('');
  const [output,show]=useState<{request:string;data:Evaluation}>();
  const [open,toggle]=useState(false);
  const [filter,search]=useState('');
  const [preset,rename]=useState('Default');
  const [saved,message]=useState('');
  const dialog=useRef<HTMLDialogElement>(null);
  const catalog=useData<Item[]>(open||items.length?root+'/indicators/capabilities':null,0);
  const defs=catalog?.data??[];
  const disabled=(d:Item)=>d.fields.includes('volume')&&volume==='none'?'Needs verified volume':
    daily&&d.id==='vwap'?'Use anchored VWAP on daily bars':'';
  const ready=bars.filter(b=>!b.partial).slice(-5000);
  const missingAnchor=(i:Indicator)=>i.id==='anchored'&&!ready.some(b=>b.time===i.anchor);
  const enabled=items.filter(i=>!missingAnchor(i)&&defs.some(d=>d.id===i.id&&!disabled(d)));
  const request=enabled.length&&ready.length?JSON.stringify({venue,bars:ready,volume,studies:enabled}):'';
  useEffect(()=>{
    let live=true;
    fail('');
    if(!request)return;
    const timer=setTimeout(()=>api.post<Evaluation>(root+'/indicators/evaluate',JSON.parse(request))
      .then(data=>{if(live)show({request,data})}).catch(e=>{if(live)fail(e.message)}),120);
    return ()=>{live=false;clearTimeout(timer)};
  },[request]);
  function update(next:Indicator[]){
    if(next.length>8)return;
    select(next);message(saveDeskSetting(prefix,JSON.stringify(next))?'':'Preferences unavailable');
  }
  const lines:Overlay[]=[];
  const results=output?.request===request?output.data.results:[];
  for(const result of results)for(const [name,values] of Object.entries(result.series)){
    const map=new Map(values.map(p=>[p.time,p.value]));
    lines.push({label:result.id+' · '+name,color:palette[lines.length%palette.length],values:bars.map(b=>map.get(b.time)??null),pane:result.render==='pane',markers:result.render==='markers'});
  }
  const profile=results.find(r=>r.id==='profile')?.profile;
  const picker=<>
    <button type="button" className="small-tool study-open" onClick={()=>{toggle(true);dialog.current?.showModal()}}><Activity size={14}/>Studies{items.length?' · '+items.length:''}</button>
    <dialog ref={dialog} aria-label="Technical studies" className="pv-box study-picker" onClose={()=>toggle(false)}>
      <div className="pv-head"><strong>Technical studies · {venue}</strong><button type="button" aria-label="Close studies" onClick={()=>dialog.current?.close()}><X size={16}/></button></div>
      <input type="search" aria-label="Find a study" placeholder="Search studies" value={filter} onChange={e=>search(e.target.value)}/>
      <div className="md-inline"><input aria-label="Preset name" value={preset} maxLength={48} onChange={e=>rename(e.target.value)}/>
        <button type="button" disabled={!preset.trim()} onClick={()=>message(saveDeskSetting('tf.preset.'+venue+preset,JSON.stringify(items))?'Preset saved':'Storage unavailable')}>Save preset</button>
        <button type="button" onClick={()=>{const k='tf.preset.'+venue+preset;if(readDeskSetting(k))update(restore(k));else message('Preset not found')}}>Load preset</button>
      </div>
      <small role="status">{saved||catalog?.error||('Choose up to 8 · '+ready.length+' completed bars · '+volume+' volume')}</small>
      <div className="study-list">{defs.filter(d=>(d.label+' '+d.id).toLowerCase().includes(filter.trim().toLowerCase())).map(d=>{
        const item=items.find(i=>i.id===d.id);
        return <div key={d.id}>
          <button type="button" disabled={!item&&(!!disabled(d)||items.length===8||(d.id==='anchored'&&!ready.length))} aria-pressed={!!item}
            onClick={()=>update(item?items.filter(i=>i!==item):[...items,{id:d.id,period:d.period,anchor:d.id==='anchored'?ready[0].time:undefined}])}>
            {d.label}<small>{disabled(d)||d.render+' · '+d.fields.join(', ')+' · '+d.warmup+' bars at default'}</small>
          </button>
          {item&&(!['obv','vwap','anchored'].includes(d.id))&&<input type="number" aria-label={d.label+' period'} min={2} max={200} defaultValue={item.period} key={item.period}
            onBlur={e=>{const n=Number(e.target.value);if(Number.isInteger(n)&&n>=2&&n<=200)update(items.map(i=>i===item?{...i,period:n}:i));else e.target.value=String(item.period)}}/>}
          {item&&d.id==='anchored'&&<select aria-label="Anchor bar" value={missingAnchor(item)?'':item.anchor} onChange={e=>update(items.map(i=>i===item?{...i,anchor:+e.target.value}:i))}>
            {missingAnchor(item)&&<option value="" disabled>Choose an anchor</option>}
            {ready.map(b=><option key={b.time} value={b.time}>{new Date(b.time).toISOString().slice(0,16)} UTC</option>)}</select>}
        </div>
      })}</div>
      <button type="button" onClick={()=>update([])}>Clear studies</button>
    </dialog>
  </>;
  const unavailable=items.filter(i=>!enabled.includes(i)).map(i=>missingAnchor(i)?'Choose an anchor in this interval':i.id+' unavailable');
  return {picker,lines,profile,error:error||catalog?.error||(catalog?unavailable.join(' · '):''),waiting:!!request&&!results.length&&!error};
}
