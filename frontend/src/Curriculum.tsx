import {useEffect,useState} from 'react';
import {api} from './api';
import './curriculum.css';

const root='/markets/methods';
const valid=(s:string)=>/^[a-f0-9]{64}$/.test(s);
type Item={id:string;revision:string;title:string};
type Script={unit:string;inputs:{label:string;value:string}[];steps:string[];pass_text:string;fail_text:string};
type Prompt={order_authority:false;mode:'SYNTHETIC';revision:string;id:string;question:string;options:string[];
  unit:string;inputs:Script['inputs']};
type Review=Omit<Prompt,'question'|'options'>&{correct:boolean;expected:string;feedback:string;tag:string;review_on:string};
type Report={order_authority:false;digest:string;total:number;missing:number;screen_review:number;observation:number;
  counts:Record<string,number>;offset:number;matches:number;
  rows:{id:string;revision:string;missing:string[];screen_review:boolean;binding:string}[]};
const sections={gaps:'Missing material',screen:'Screen review',observation:'Observation links',all:'All entries'};
const stages=['Inputs','Rule','Check','Result'];

export function Walkthrough({script}:{script:Script}){
  const [step,move]=useState(0);
  const [speed,pace]=useState(1);
  const [playing,play]=useState(false);
  const [miss,contrast]=useState(false);
  useEffect(()=>{
    if(!playing)return;
    if(step===3){play(false);return;}
    const timer=window.setTimeout(()=>move(s=>s+1),4000/speed);
    return ()=>window.clearTimeout(timer);
  },[step,speed,playing]);
  return <details className="cu" onToggle={e=>{if(!e.currentTarget.open)play(false);}}>
    <summary>Play guided demo</summary>
    <small>Synthetic practice · {script.unit} · Step {step+1} of 4</small>
    <div className="cu-stages">{stages.map((name,i)=><button type="button" key={name} aria-current={i===step?'step':undefined}
      onClick={()=>{play(false);move(i);}}>{name}</button>)}</div>
    <dl>{script.inputs.map(({label,value},i)=><div key={i}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    <div aria-live="polite" className="ml-example">
      {step===3&&<div className="ml-tags">{['Worked case','Near miss'].map((name,i)=>
        <button key={name} type="button" aria-pressed={miss===!!i} onClick={()=>contrast(!!i)}>{name}</button>)}</div>}
      <p>{step===3?miss?script.fail_text:script.pass_text:script.steps[step]}</p>
    </div>
    <div className="ml-tags">
      <button type="button" disabled={step===0} onClick={()=>{move(step-1);play(false);}}>Previous step</button>
      <button type="button" onClick={()=>{if(step===3)move(0);play(!playing);}}>{playing?'Pause demo':step===3?'Replay demo':'Play demo'}</button>
      <button type="button" disabled={step===3} onClick={()=>{move(step+1);play(false);}}>Next step</button>
      <label>Speed <select aria-label="Demo speed" value={speed} onChange={e=>pace(Number(e.target.value))}>
        {[0.5,1,2].map(n=><option key={n} value={n}>{n}×</option>)}</select></label>
    </div>
  </details>;
}

export function KnowledgeCheck({item,open}:{item:Item;open:(id:string)=>void}){
  const [prompt,ask]=useState<Prompt>();
  const [choice,pick]=useState(-1);
  const [confidence,rate]=useState(3);
  const [reason,explain]=useState('');
  const [result,review]=useState<Review>();
  const [error,fail]=useState('');
  const [pending,lock]=useState(false);
  const [saved,mark]=useState(false);
  const [expected,expectId]=useState<string|null>();
  useEffect(()=>{
    const controller=new AbortController();
    const options={signal:controller.signal};
    api.get<Prompt>(root+'/quiz?'+new URLSearchParams({id:item.id,revision:item.revision}),options).then(q=>{
      if(controller.signal.aborted)return;
      if(q.id!==item.id||q.order_authority!==false||q.revision!==item.revision||q.mode!=='SYNTHETIC'||
        q.options.length!==2||!q.question||!Array.isArray(q.inputs)||!q.inputs.length)throw Error();
      ask(q);
    }).catch(()=>{if(!controller.signal.aborted)fail('The question changed. Reopen the method.');});
    api.get<{items:{id:string}[]}>(root+'/notes?'+new URLSearchParams({method_id:item.id,context:'GENERAL',limit:'1'}),options)
      .then(n=>{if(!controller.signal.aborted)expectId(n.items[0]?.id??null);}).catch(()=>{});
    return ()=>controller.abort();
  },[item.id,item.revision]);
  async function submit(){
    lock(true);fail('');
    try{
      const res=await api.post<Review>(root+'/quiz',{id:item.id,revision:item.revision,confidence,choice,reasoning:reason});
      if(res.mode!=='SYNTHETIC'||res.order_authority!==false||res.revision!==item.revision||res.id!==item.id||
         typeof res.correct!=='boolean'||!prompt?.options.includes(res.expected))throw Error();
      review(res);
    }catch{fail('Check the current lesson and try again.');}finally{lock(false);}
  }
  async function save(){
    if(!result||!prompt||pending||expected===undefined)return;
    lock(true);fail('');
    try{
      const text=[prompt.question,prompt.options[choice],reason,'Confidence '+confidence+' / 5',
        result.correct?'Correct':'Review needed',result.feedback].join('\n');
      const saved=await api.post<{method_revision:string}>(root+'/notes',{method_id:item.id,method_revision:item.revision,
        expected_id:expected,text,tags:['practice',result.tag],next_review:result.review_on});
      if(saved.method_revision!==item.revision)throw Error();
      mark(true);
    }catch{fail('Save unconfirmed. Check My notes before trying again.');}finally{lock(false);}
  }
  return <section className="cu" aria-label="Practice question">
    <small>Synthetic practice · {item.title}</small>
    {prompt&&<>
      <dl aria-label={prompt.unit}>{prompt.inputs.map((point,i)=>
        <div key={i}><dt>{point.label}</dt><dd>{point.value}</dd></div>)}</dl>
      <h3>{prompt.question}</h3>
      <fieldset disabled={pending||!!result}>
        <legend>Choose one answer</legend>
        {prompt.options.map((o,i)=><label key={o} className="cu-option">
          <input type="radio" name="answer" checked={choice===i} onChange={()=>pick(i)}/>{o}</label>)}
        <label>Your reasoning<textarea maxLength={500} value={reason} onChange={e=>explain(e.target.value)}/></label>
        <label>Confidence <select value={confidence} onChange={e=>rate(Number(e.target.value))}>
          {[1,2,3,4,5].map(n=><option key={n} value={n}>{n} / 5</option>)}</select></label>
      </fieldset>
      {!result?<button type="button" disabled={pending||choice<0||!reason.trim()} onClick={()=>void submit()}>Check answer</button>:
        <div className="ml-example" role="status">
          <h4>{result.correct?'Correct':'Review the difference'}</h4>
          <p>{result.expected}</p><p>{result.feedback}</p>
          <p>Suggested review on {result.review_on}.</p>
          {expected===undefined?<p>Notes are unavailable.</p>:saved?<p>Saved as a new note version.</p>:
            <button type="button" disabled={pending} onClick={()=>void save()}>Save practice and review date</button>}
          <button type="button" onClick={()=>open(item.id)}>Read the explanation</button>
        </div>}
    </>}
    {error&&<p role="alert">{error}</p>}
  </section>;
}

export function Coverage({open}:{open:(id:string)=>void}){
  const [section,filter]=useState('all');
  const [offset,skip]=useState(0);
  const [answer,show]=useState<{url:string;result?:Report}>();
  const url=root+'/coverage?section='+section+'&offset='+offset;
  useEffect(()=>{
    const controller=new AbortController();
    api.get<Report>(url,{signal:controller.signal}).then(result=>{
      if(result.order_authority!==false||!valid(result.digest)||result.offset!==offset||
        result.rows.some(r=>!valid(r.revision)))throw Error();
      if(!controller.signal.aborted)show({url,result});
    }).catch(()=>{if(!controller.signal.aborted)show({url});});
    return ()=>controller.abort();
  },[url,offset]);
  if(answer?.url!==url)return <p>Checking the lesson inventory…</p>;
  const data=answer.result;
  if(!data)return <p role="alert">Coverage is unavailable.</p>;
  return <section className="cu" aria-label="Lesson coverage">
    <h3>Public lesson coverage</h3>
    <p>{data.total} entries · {data.missing} with missing material · {data.screen_review} requiring a screen review</p>
    <dl>{Object.entries(data.counts).map(([name,count])=><div key={name}><dt>{name==='context_link'?'Declared links':name.replaceAll('_',' ')}</dt><dd>{count} / {data.total}</dd></div>)}</dl>
    <p>Counts check published content and links. Dynamic controls still need a screen review. {data.observation} methods
      have observation views. Real-feed verification is pending. Private saved strategies stay outside this public report.</p>
    <small>Inventory {data.digest.slice(0,16)}</small>
    <div className="ml-tags">{Object.entries(sections).map(([id,title])=>
      <button type="button" key={id} aria-pressed={section===id} onClick={()=>{skip(0);filter(id);}}>{title}</button>)}</div>
    {data.rows.map(r=><button type="button" className="ml-row" key={r.id} onClick={()=>open(r.id)}>
      <b>{r.id}</b><span>{r.binding==='OBSERVATION'?'Observation view':'Guided demo'}</span>
      <small>{r.missing.length?r.missing.join(', '):r.screen_review?'Check rendered control':'Material present'}</small></button>)}
    {!data.matches&&<p>No matching entries.</p>}
    <div className="ml-tags">
      {offset>0&&<button type="button" onClick={()=>skip(offset-20)}>Previous entries</button>}
      {offset+20<data.matches&&<button type="button" onClick={()=>skip(offset+20)}>More entries</button>}
    </div>
  </section>;
}
