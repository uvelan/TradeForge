import {useState} from 'react';
import {api} from './api';
import {Notice} from './components';
import {Input,SelectControl} from './FormControls';
import {modelClocks} from './marketSessions';

type Example={label:string;instrument?:string;frames?:string;family:string;side_or_bias?:string;
  context?:string;markings?:string;review_note?:string;related_word_rules:string;readiness:string;duplicate:boolean};
type RecordRow={session:string;start:number;direction?:string;status:string;confirmed?:number;entry?:number;trigger?:string;
  fill_ms?:number;r?:number;sweep?:number;clock?:string;armed?:number;armed_ms?:number;break_level?:number;reference?:{h:number;l:number};
  ipda?:{high:number;low:number};anchors?:{origin:number;extreme:number};smt?:{sweep?:number;event?:{confirmed_at:number}};
  intermediate?:number;first?:{l:number;h:number};exit_ms?:number;stop?:number;target?:number;
  spread?:number;gross_points?:number;points?:number;exit_price?:number};
export type ResearchRow={summary:{setups:number;confirmed:number;fills:number;closed:number;net_r:number;
  win_pct:number|null;drawdown_r:number;outcomes?:Record<string,number>};cases:RecordRow[]};
export type SessionResult={studies:(ResearchRow&{clock:keyof typeof modelClocks;model:string;mode:string})[];
  feed:string;request:{symbol:string;start:string;end:string}};

const price=(n?:number)=>n==null?'—':(n/100000).toFixed(5);
const utc=(t?:number)=>t==null?'—':new Date(t*1000).toISOString().slice(0,16).replace('T',' ');
const tickUtc=(ms?:number)=>ms==null?'—':new Date(ms).toISOString().slice(0,23).replace('T',' ');

export function ResearchTable({rows,title,timing=false,costs=false}:{rows:Record<string,ResearchRow>;title:string;timing?:boolean;costs?:boolean}){
  const names=Object.keys(rows);
  const [choice,setChoice]=useState('');
  const [all,setAll]=useState(false);
  const selected=rows[choice]?choice:names[0];
  if(!selected)return <p>No eligible CRT setups in these dates.</p>;
  const cases=rows[selected].cases.filter(c=>all||c.fill_ms!=null);
  return <div className="crt-research">
    <h3>{title}</h3>
    <div className="table-scroll">
      <table className="crt-models" aria-label={title}>
        <thead><tr>{['Study','Net R','Closed','Win rate','Windows','Confirmed','Filled','Max DD (R)','Unresolved'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{names.map(name=>{
          const s=rows[name].summary;
          return <tr key={name} className={name===selected?'crt-selected':''}>
            <th scope="row"><button className="small-tool" type="button" aria-pressed={name===selected} onClick={()=>setChoice(name)}>{name}</button></th>
            <td>{s.closed?s.net_r.toFixed(2):'—'}</td><td>{s.closed}</td><td>{s.win_pct==null?'—':s.win_pct.toFixed(1)+'%'}</td>
            <td>{s.setups}</td><td>{s.confirmed}</td><td>{s.fills}</td><td>{s.closed?s.drawdown_r.toFixed(2):'—'}</td><td>{s.fills-s.closed}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
    <div className="strategy-actions"><h3>{selected}</h3>
      <label><Input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/> Show all windows</label>
    </div>
    <p className="muted">{Object.entries(rows[selected].summary.outcomes??{}).map(([k,v])=>v+' '+k.replaceAll('_',' ')).join(' · ')}</p>
    {cases.length===0?<p>No fills. Show all windows to inspect exclusions.</p>:<div className="table-scroll">
      <table aria-label="Research evidence"><thead><tr>{['FX day','Side','Outcome','R',
        ...(costs?['Fill spread (pips)','Extra (pips)','Net pips','Exit price']:[]),
        'Clock','Reference points','Sweep UTC','SMT UTC','Middle UTC','Shift UTC',...(timing?['Break level']:[]),'Armed UTC','Limit','Fill UTC','Stop','Target','Exit UTC'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{cases.map(c=><tr key={c.start}>
        <td>{c.session}</td><td>{c.direction??'—'}</td><td>{c.status.replaceAll('_',' ')}</td><td>{c.r?.toFixed(2)??'—'}</td>
        {costs&&<>
          <td>{c.spread==null?'—':(c.spread/10).toFixed(1)}</td>
          <td>{c.points==null||c.gross_points==null?'—':((c.gross_points-c.points)/10).toFixed(1)}</td>
          <td>{c.points==null?'—':(c.points/10).toFixed(1)}</td><td>{price(c.exit_price)}</td>
        </>}
        <td>{c.clock??'—'}{c.trigger&&' · '+c.trigger}</td><td>{c.ipda?price(c.ipda.low)+' / '+price(c.ipda.high):c.anchors?price(c.anchors.origin)+' → '+price(c.anchors.extreme):
          c.reference?price(c.reference.l)+' / '+price(c.reference.h):c.first?price(c.first.l)+' / '+price(c.first.h):'—'}</td>
        <td>{utc(c.sweep??c.smt?.sweep)}</td><td>{utc(c.smt?.event?.confirmed_at)}</td><td>{utc(c.intermediate)}</td><td>{utc(c.confirmed)}</td>
        {timing&&<td>{price(c.break_level??c.entry)}</td>}
        <td>{c.armed_ms!=null?tickUtc(c.armed_ms):utc(c.armed)}</td>
        <td>{price(c.entry)}</td><td>{timing?tickUtc(c.fill_ms):utc(c.fill_ms&&c.fill_ms/1000)}</td>
        <td>{price(c.stop)}</td><td>{price(c.target)}</td><td>{timing?tickUtc(c.exit_ms):utc(c.exit_ms&&c.exit_ms/1000)}</td>
      </tr>)}</tbody></table>
    </div>}
  </div>;
}

export function SessionStudies({result}:{result:SessionResult}){
  const [mode,setMode]=useState('CISD');
  const rows=Object.fromEntries(result.studies.filter(s=>s.mode===mode).map(s=>[s.clock+' · '+s.model,s]));
  return <>
    <div className="strategy-actions">
      {['MSS','CISD'].map(m=><button key={m} type="button" aria-pressed={mode===m} className={mode===m?'btn btn-primary':'small-tool'} onClick={()=>setMode(m)}>{m}</button>)}
      <button type="button" className="small-tool" onClick={()=>{
        const a=document.createElement('a');
        a.href=URL.createObjectURL(new Blob([JSON.stringify(result)],{type:'application/json'}));
        a.download=['sessions',result.request.symbol,result.request.start,result.request.end].join('-')+'.json';
        a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
      }}>Download session JSON</button>
    </div>
    <ResearchTable key={mode} rows={rows} title={result.request.symbol+' · '+result.feed+' · M1 '+mode}/>
  </>;
}

export function SessionRules(){
  return <div className="crt-research">
    <p>New York time applies to all clocks. The Asia, London and NY AM timezone is an assumption. SB means Silver Bullet.</p>
    <div className="strategy-actions">{Object.entries(modelClocks).map(([name,hours])=><span key={name}>{name} {hours}</span>)}</div>
    <p>London and NY AM test a sweep of the frozen Asia range. Silver Bullet uses the preceding 15 minutes. Strict requires a sweep inside the hour. Early sweep allows the preceding 15 minutes too.</p>
    <p>A later M1 shift and gap arm a retest inside the window. The stop is one point beyond the sweep. Only the separate H1 high short uses MSS and 3R. Other entries target the opposite reference edge. Unresolved exits are excluded.</p>
  </div>;
}

export function ExampleJournal(){
  const [items,setItems]=useState<Example[]>([]);
  const [query,setQuery]=useState('');
  const [index,setIndex]=useState(0);
  const [drafts,setDrafts]=useState<Record<string,string>>({});
  const [error,setError]=useState('');
  const [saved,setSaved]=useState('');
  const [busy,setBusy]=useState(false);
  const filtered=items.filter(i=>Object.values(i).join(' ').toLowerCase().includes(query.trim().toLowerCase()));
  const item=filtered[index];
  const note=item?drafts[item.label]??'':'';
  function setNote(value:string){
    setDrafts(previous=>({...previous,[item.label]:value}));
  }
  async function load(){
    if(items.length||busy)return;
    setBusy(true);setError('');
    try{setItems((await api.get<{items:Example[]}>('/three-candle-crt/examples')).items);}
    catch(e){setError(String(e));}finally{setBusy(false);}
  }
  async function save(){
    setBusy(true);setError('');
    try{
      const tags=['mytreade',...item.related_word_rules.split(/\s+/).filter(t=>/^W\d+$/.test(t))];
      const entry=await api.addJournal('CHART',item.label+' · '+item.family,
        [item.instrument,item.frames,item.side_or_bias,item.context,item.markings,item.review_note,item.related_word_rules,
          item.duplicate?'Duplicate of HW-7':'',item.readiness,note.trim()].filter(Boolean).join('\n'),undefined,{tags});
      setSaved('Saved to journal · '+entry.id);setNote('');
    }catch(e){setError(String(e));}finally{setBusy(false);}
  }
  return <details onToggle={e=>{if(e.currentTarget.open)void load();}}>
      <summary>Review chart examples and write a journal note</summary>
    <div className="crt-research">
      <Input type="search" placeholder="Search by pair, rule or PDF" aria-label="Search chart examples" disabled={busy}
        value={query} onChange={e=>{setQuery(e.target.value);setIndex(0);setSaved('');setError('');}}/>
      {busy&&<p role="status">Working…</p>}
      {!busy&&!error&&!item&&<p>No matching examples.</p>}
      {item&&<>
        <SelectControl aria-label="Source example" value={index} disabled={busy} onChange={e=>{setIndex(Number(e.target.value));setSaved('');setError('');}}>
          {filtered.map((i,n)=><option key={i.label} value={n}>{i.label} · {i.instrument} {i.family}</option>)}
        </SelectControl>
        <p>{[item.frames,item.side_or_bias,item.context,item.markings,item.review_note,item.related_word_rules].filter(Boolean).join(' · ')}</p>
        <p className="muted">{item.duplicate&&'Duplicate of HW-7. '}{item.readiness}</p>
        <label>Review note<Input value={note} disabled={busy} maxLength={2000} onChange={e=>{setNote(e.target.value);setSaved('');}}/></label>
        <div className="strategy-actions"><button className="small-tool" type="button" disabled={busy||!note.trim()} onClick={()=>void save()}>Save chart note</button>{saved&&<span role="status">{saved}</span>}</div>
      </>}
      {error&&<Notice tone="red">{error}</Notice>}
    </div>
  </details>;
}
