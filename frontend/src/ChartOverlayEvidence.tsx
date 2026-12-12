import {Input, SelectControl} from './FormControls';
import {useId,useState} from 'react';

export type ChartAnnotation = {
  id:string;
  owner:string;
  state:string;
  origin:number;
  marker:number;
  available:number;
  confirmed?:number|null;
  bounds?:[number,number];
  rangeStart?:number;
  rangeEnd?:number;
  source:Array<[string,number|string]>;
  reason?:string;
};

export function ChartOverlayEvidence({annotations,precision,at,candle}:{annotations:ChartAnnotation[];precision:number;at:(timestamp:number)=>string;candle?:number}) {
  const panelId=useId();
  const [expanded,setExpanded]=useState(false);
  const [owner,setOwner]=useState('');
  const [picked,setPicked]=useState('');
  const [onCandle,setOnCandle]=useState(false);
  const owners=[...new Set(annotations.map(item=>item.owner))];
  const activeOwner=owners.includes(owner)?owner:"";
  const results=annotations.filter(item=>(!activeOwner||activeOwner===item.owner)&&
    (!onCandle||candle===undefined||item.marker===candle||item.origin===candle||
      (item.rangeEnd!==undefined&&(item.rangeStart??item.origin)<=candle&&candle<=item.rangeEnd))).sort((a,b)=>b.marker-a.marker);
  const selected=results.find(item=>item.id===picked)??results[0];
  if(!annotations.length&&!expanded)return null;
  return <div className="chart-overlay-control" onKeyDown={event=>{
    if(event.key==='Escape'&&expanded){
      setExpanded(false);
      event.currentTarget.querySelector('button')?.focus();
      event.stopPropagation();
    }
  }}>
    <button type="button" className="snapshot-btn" aria-expanded={expanded} aria-controls={expanded?panelId:undefined}
      onClick={()=>setExpanded(value=>!value)}>Overlay evidence</button>
    {expanded&&<section id={panelId} className="chart-overlay-popover" aria-label="Overlay evidence">
      <div className="chart-overlay-filters">
        <label>Layer <SelectControl value={activeOwner} onChange={event=>{setOwner(event.target.value);setPicked('');}}>
          <option value="">All layers</option>{owners.map(name=><option key={name}>{name}</option>)}
        </SelectControl></label>
        {candle!==undefined&&<label><Input type="checkbox" checked={onCandle} onChange={event=>setOnCandle(event.target.checked)}/> Selected candle</label>}
      </div>
      {selected?<><label>Annotation <SelectControl value={selected.id} onChange={event=>setPicked(event.target.value)}>
        {results.map(item=><option key={item.id} value={item.id}>{item.owner} · {words(item.state)} · {at(item.marker)}</option>)}
      </SelectControl></label>
      <dl>
        <dt>Layer</dt><dd>{selected.owner}</dd>
        <dt>State</dt><dd>{words(selected.state)}{selected.reason&&' · '+words(selected.reason)}</dd>
        {selected.bounds&&<><dt>Price</dt><dd>{[...new Set(selected.bounds)].map(price=>price.toFixed(precision)).join(' – ')}</dd></>}
        <dt>Origin</dt><dd>{at(selected.origin)}</dd>
        {selected.marker!==selected.origin&&<><dt>Plotted at</dt><dd>{at(selected.marker)}</dd></>}
        {selected.confirmed!==undefined&&<><dt>Confirmed</dt><dd>{selected.confirmed===null?'Pending':at(selected.confirmed)}</dd></>}
        <dt>Available</dt><dd>{at(selected.available)}</dd>
        {selected.source.map(([label,value],index)=><div className="chart-overlay-field" key={label+index}>
          <dt>{label}</dt><dd>{typeof value==='number'?at(value):value}</dd>
        </div>)}
      </dl></>:<p>No plotted annotations match this selection.</p>}
    </section>}
  </div>;
}

function words(value:string){return value.toLowerCase().replaceAll('_',' ');}
