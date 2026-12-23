import {useEffect,useRef,useState} from 'react';
import {Pause,Play,RotateCcw,StepBack,StepForward} from 'lucide-react';
import {api} from './api';
import {instant,PracticePlot,type Plot} from './PracticePlot';
import {FollowPractice} from './FollowPractice';
import './practice.css';

const root='/markets/methods/practice';
type Example={id:string;title:string;method:string;variants:string[]};
type Frame=Plot&{mode:'SYNTHETIC';order_authority:false;id:string;variant:string;revision:string;
  step:number;decision_step:number;count:number;title:string;text:string;at_ms:number;
  question:string;choices:string[];facts:{label:string;value:string}[];answer?:string;explanation?:string};
type Entry={id:string;case:string;variant:string;title:string;created_ms:number;decision_step:number;next_review?:string};
type Result={id?:string;frame:Frame;next_review?:string;lesson_revision?:string;
  response?:{choice:string;reasoning:string;confidence:number;tags:string[]};lesson?:{title:string;rule:string;example:string}};
type Track={id:string;variant:string;key?:string;start?:number};
type Mode='guided'|'blind'|'follow'|'saved';
const modes:Record<Mode,string>={guided:'Show me',blind:'Try it',follow:'Follow live',saved:'Practice history'};
const validKey=(s?:string)=>s&&/^[0-9a-f]{64}$/.test(s);

function Answer({frame:f,save}:{frame:Frame;save:(id:string)=>void}){
  const [choice,pick]=useState('');
  const [text,write]=useState('');
  const [confidence,rate]=useState(50);
  const [tags,tag]=useState('');
  const [due,schedule]=useState('');
  const [busy,lock]=useState(false);
  const [failed,fail]=useState(false);
  const command=useRef<{id:string;body:string}|undefined>(undefined);
  const active=useRef(false);
  useEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  async function send(){
    lock(true);fail(false);
    try{
      const fields={case:f.id,variant:f.variant,step:f.step,revision:f.revision,choice,reasoning:text.trim(),confidence,
        tags:tags.split(',').map(t=>t.trim()).filter(Boolean),next_review:due||null};
      const body=JSON.stringify(fields);
      if(body!==command.current?.body)command.current={id:crypto.randomUUID().replaceAll('-',''),body};
      const saved=await api.post<Result>(root+'/submit',{...fields,command_id:command.current!.id});
      if(!saved.id||!validKey(saved.id)||saved.frame.revision!==f.revision||saved.response?.choice!==choice)throw Error();
      if(active.current)save(saved.id);
    }catch{fail(true);lock(false);}
  }
  return <fieldset className="ml-notes" disabled={busy}>
    <legend>{f.question}</legend>
    {f.choices.map(c=><label className="lp-choice" key={c}><input type="radio" name="answer" checked={choice===c}
      onChange={()=>pick(c)}/>{c}</label>)}
    <label>Why this answer?<textarea rows={2} value={text} maxLength={1500} onChange={e=>write(e.target.value)}/></label>
    <label>Confidence · {confidence}%<input type="range" min={0} max={100} value={confidence}
      onChange={e=>rate(Number(e.target.value))}/></label>
    <div className="ml-fields">
      <label>Practice tags<input placeholder="Timing, costs" value={tags} onChange={e=>tag(e.target.value)}/></label>
      <label>Review date<input type="date" value={due} onChange={e=>schedule(e.target.value)}/></label>
    </div>
    <small>Saved privately in practice history. Missed questions default to review tomorrow.</small>
    <button type="button" className="ml-accent" disabled={!choice||!text.trim()} onClick={()=>void send()}>
      {busy?'Saving…':'Save answer and reveal'}</button>
    {failed&&<p role="alert">Answer not confirmed. Check the fields or reopen practice history before trying again.</p>}
  </fieldset>;
}

function Player({track:t,save}:{track:Track;save:(id:string,step:number)=>void}){
  const [step,to]=useState(t.start??0);
  const [running,play]=useState(false);
  const [speed,pace]=useState(1);
  const [view,show]=useState<Result>();
  const [failed,fail]=useState(false);
  const blind=t.variant!=='A'||t.id==='agent';
  const revision=useRef<string|undefined>(undefined);
  useEffect(()=>{
    const controller=new AbortController();
    fail(false);
    const load=t.key?api.get<Result>(root+'/history/'+t.key+'?step='+step,{signal:controller.signal}):
      api.get<Frame>(root+'/frame?'+new URLSearchParams({case:t.id,variant:t.variant,step:String(step),
        blind:String(blind)}),{signal:controller.signal}).then(frame=>({frame} as Result));
    load.then(result=>{
      if(controller.signal.aborted)return;
      const f=result.frame;
      if(f.mode!=='SYNTHETIC'||f.order_authority!==false||f.id!==t.id||f.variant!==t.variant||f.step!==step||
        !validKey(f.revision)||(revision.current&&revision.current!==f.revision)||result.id!==t.key||
        ((blind&&!t.key||step<f.decision_step)&&(f.answer||f.explanation||result.response||result.lesson))||
        [...f.bars,...f.peer??[]].some(b=>b.at_ms>f.at_ms))throw Error();
      revision.current=f.revision;show(result);
    }).catch(()=>{if(!controller.signal.aborted){fail(true);play(false);}});
    return ()=>controller.abort();
  },[t.id,t.variant,t.key,step,blind]);
  const f=view?.frame;
  const ready=f&&f.step===step;
  const end=f?(blind&&!t.key?f.decision_step:f.count-1):0;
  useEffect(()=>{
    if(!running||!ready)return;
    if(step>=end){play(false);return;}
    const timer=window.setTimeout(()=>to(step+1),3500/speed);
    return ()=>window.clearTimeout(timer);
  },[running,ready,speed,end,step]);
  function jump(n:number){play(false);to(n);}
  if(failed)return <p role="alert">This step could not be verified. Reopen the case to retry.</p>;
  if(!f||!view)return <p role="status">Opening example…</p>;
  const answer=ready&&view.response;
  return <section aria-label="Practice player">
    <div className="lp-meta"><b>{t.key?'Saved practice':blind?'Blind practice':'Guided demo'} · Synthetic</b>
      <span>Step {step+1} of {end+1}</span></div>
    <progress max={end+1} value={step+1} aria-label="Lesson progress"/>
    <div className="ml-tags lp-tools">
      <button type="button" aria-label="Restart lesson" onClick={()=>jump(0)}><RotateCcw size={16}/></button>
      <button type="button" aria-label="Previous step" disabled={!step} onClick={()=>jump(step-1)}><StepBack size={16}/></button>
      <button type="button" className="ml-accent" disabled={step>=end} onClick={()=>play(!running)}>
        {running?<Pause size={15}/>:<Play size={15}/>}{running?'Pause':'Play'}</button>
      <button type="button" aria-label="Next step" disabled={step>=end} onClick={()=>jump(step+1)}><StepForward size={16}/></button>
      <select aria-label="Playback speed" value={speed} onChange={e=>pace(Number(e.target.value))}>
        {[.5,1,2].map(n=><option key={n} value={n}>{n}×</option>)}</select>
    </div>
    {ready?<><small>Known at {instant(f.at_ms)}</small><h3>{f.title}</h3>
      <p aria-live="polite">{f.text}</p>
      <PracticePlot data={f}/>
      <dl className="lp-facts">{f.facts.map((x,i)=><div key={i}><dt>{x.label}</dt><dd>{x.value}</dd></div>)}</dl>
      {blind&&!t.key&&(step===end?<Answer frame={f} save={id=>save(id,step)}/>:
        <p className="ml-context">The question unlocks after you see the available evidence.</p>)}
      {f.answer&&<section className="ml-example">
        <h4>{f.question}</h4>
        {answer&&<><p>Your choice · {answer.choice} · {answer.confidence}% confidence</p>
          <p>{answer.reasoning}</p><b>{answer.choice===f.answer?'Correct':'Review this decision'}</b>
          {view.next_review&&<p>Review on {view.next_review}</p>}
          {answer.tags.length>0&&<p>{answer.tags.join(' · ')}</p>}</>}
        <p>Rule answer · {f.answer}</p><p>{f.explanation}</p>
        {step<end&&<button type="button" onClick={()=>jump(step+1)}>See what happened next</button>}
      </section>}
      {view.lesson&&<details><summary>Saved lesson · {view.lesson.title}</summary><p>{view.lesson.rule}</p>
        <p>{view.lesson.example}</p><small>Revision {view.lesson_revision}</small></details>}
      <small>Case {t.variant} · Revision {f.revision.slice(0,12)} · No trading controls</small>
    </>:<p role="status">Loading the selected step…</p>}
  </section>;
}

function Attempts({open}:{open:(t:Track)=>void}){
  const [cursors,set]=useState<string[]>([]);
  const [data,update]=useState<{items:Entry[];next?:string}>();
  const [failed,fail]=useState(false);
  useEffect(()=>{
    const c=new AbortController();
    update(undefined);fail(false);
    api.get<{items:Entry[];next?:string}>(root+'/history'+(cursors.length?'?before='+cursors.at(-1):''),{signal:c.signal})
      .then(r=>{if(!c.signal.aborted)update(r);}).catch(()=>{if(!c.signal.aborted)fail(true);});
    return ()=>c.abort();
  },[cursors]);
  if(failed)return <p role="alert">Unable to verify practice history.</p>;
  return <>
    {data?.items.length===0&&<p>Answer a question in Try it to save a replay.</p>}
    {data?.items.map(r=><button key={r.id} type="button" className="ml-row"
      onClick={()=>open({id:r.case,variant:r.variant,start:r.decision_step,key:r.id})}>
      <b>{r.title} · {r.variant}</b><span>{r.next_review?'Review '+r.next_review:'Saved'}</span>
      <small>{instant(r.created_ms)}</small></button>)}
    {!!cursors.length&&<button type="button" onClick={()=>set(cursors.slice(0,-1))}>Newer attempts</button>}
    {data?.next&&<button type="button" onClick={()=>set([...cursors,data.next!])}>Older attempts</button>}
  </>;
}

const ids:Record<string,string>={'indicator.fair_value_gap':'fx','trade.rr':'fx','cash.signal.vwap':'india',
  'cash.signal.trend':'india','invest.split':'investment','invest.pe':'investment','invest.revisions.v1':'investment',
  'agent.abstain':'agent'};
export const supportsPractice=(method:string)=>Object.hasOwn(ids,method);

export function Practice({method}:{method?:string}){
  const initial=method?ids[method]:'fx';
  const [id,select]=useState(initial);
  const [mode,switchTo]=useState<Mode>(initial==='agent'?'blind':'guided');
  const [variant,change]=useState('B');
  const [stored,open]=useState<Track>();
  const [items,load]=useState<Example[]>();
  const [failed,fail]=useState(false);
  useEffect(()=>{
    const c=new AbortController();
    api.get<{items:Example[];order_authority:false}>(root,{signal:c.signal}).then(s=>{
      if(s.order_authority!==false||!s.items.length)throw Error();
      if(!c.signal.aborted)load(s.items);
    }).catch(()=>{if(!c.signal.aborted)fail(true);});
    return ()=>c.abort();
  },[]);
  if(failed)return <p role="alert">Practice cases are unavailable. Reopen the library to retry.</p>;
  if(!items)return <p>Checking practice cases…</p>;
  const current=items.find(item=>item.id===id)!;
  const track=stored??{id,variant:mode==='guided'?'A':variant};
  return <div className="lp">
    <a href="?cashVenue=NSE&cashPractice=1">Practice cash breakouts and abstention</a>
    <div className="ml-tags">{(Object.keys(modes) as Mode[]).map(m=>
      <button type="button" key={m} aria-pressed={m===mode} onClick={()=>{
        open(undefined);switchTo(m);change('B');if(m==='guided'&&id==='agent')select('fx');
      }}>{modes[m]}</button>)}</div>
    {mode==='saved'&&!stored?<Attempts open={open}/>:<>
      {stored?<button type="button" onClick={()=>{switchTo('saved');open(undefined);}}>All attempts</button>:
        mode!=='follow'&&<div className="ml-fields">
          <label>Practice case<select value={id} onChange={e=>{select(e.target.value);change('B');}}>
            {items.filter(item=>mode!=='guided'||item.id!=='agent').map(item=>
              <option value={item.id} key={item.id}>{item.title}</option>)}</select></label>
          {mode==='blind'&&<label>Scenario<select value={variant} onChange={e=>change(e.target.value)}>
            {current.variants.filter(v=>v!=='A'||id==='agent').map(v=><option key={v} value={v}>Case {v}</option>)}</select></label>}
        </div>}
      {mode==='follow'?<FollowPractice method={method??current.method} demo={rule=>{
        switchTo(ids[rule]==='agent'?'blind':'guided');change('B');select(ids[rule]);
      }}/>:
        <Player key={JSON.stringify(track)} track={track} save={(key,start)=>{switchTo('saved');open({...track,key,start});}}/>}
    </>}
  </div>;
}
