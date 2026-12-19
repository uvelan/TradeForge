import {BookOpen, ChevronRight, Search, X} from 'lucide-react';
import {createPortal} from 'react-dom';
import {publicLessonHref} from './ContextHelp';
import {useEffect, useRef, useState} from 'react';
import {api} from './api';
import {StrategyCompatibility} from './StrategyCompatibility';
import {ReplayComparison} from './ReplayComparison';
import {Practice,supportsPractice} from './Practice';
import {CandidateTrials} from './CandidateTrials';
import {ShadowReview} from './ShadowReview';
import {AgentRanking} from './AgentRanking';
import {WalkReview} from './WalkReview';
import {ActivationHistory} from './ActivationHistory';
import {Coverage,KnowledgeCheck,Walkthrough} from './Curriculum';
import {IndicatorDemo} from './IndicatorDemo';
import './methodLibrary.css';

const root='/markets/methods';
type Summary={id:string;title:string;market:string;family:string;revision:string;status:'LESSON'|'REFERENCE';
  aliases:string[];version?:number|string;source:string;summary?:string};
type Lesson=Summary&{rule?:string;example?:string;near_miss?:string;limits?:string;live?:string;
  walkthrough?:Parameters<typeof Walkthrough>[0]['script'];binding?:string;
  prerequisites:string[];timeframe?:string;difficulty?:string;horizon?:string;source_digest?:string;
  settings:Record<string,unknown>;legacy_reference?:boolean};
type SearchPage={items:Summary[];total:number;offset:number;coverage:{indexed:number;lessons:number;references:number}};
type Note={id:string;version:number;title:string;method_id:string;method_revision:string;event_key?:string;
  text:string;tags:string[];next_review:string|null;created_ms:number};
type Saved=Note&{lesson:Lesson;event?:{seq:number;mode:string;stage:string;reason?:string;symbol?:string;at_ms:number}};
type History={items:Note[];next:string|null};
type Context={id:string;revision?:string;event?:string;note?:string;quiz?:Summary};
const when=(ms:number)=>new Date(ms).toLocaleString('en-GB',{timeZone:'Asia/Kolkata'})+' IST';
const readable=(s:string)=>s.replaceAll('_',' ');
const size=12;

function useLocal<T>(path:string):{data?:T;failed?:boolean}{
  const [response,save]=useState<{path:string;data?:T;failed?:boolean}>();
  useEffect(()=>{
    const controller=new AbortController();
    api.get<T>(root+path,{signal:controller.signal}).then(data=>{
      if(!controller.signal.aborted)save({path,data});
    }).catch(()=>{if(!controller.signal.aborted)save({path,failed:true});});
    return ()=>controller.abort();
  },[path]);
  return response?.path===path?response:{};
}

function Notes({lesson,event,open}:{lesson:Lesson;event?:string;open:(next:Context)=>void}){
  const url='/notes?'+new URLSearchParams({method_id:lesson.id,context:event??'GENERAL',limit:'1'});
  const {data,failed}=useLocal<History>(url);
  if(failed)return <p role="alert">Personal notes could not be loaded. Reopen the method to retry.</p>;
  if(!data)return <p>Reading your notes…</p>;
  return <NoteEditor lesson={lesson} previous={data.items[0]} event={event} open={open}/>;
}

function NoteEditor({lesson,previous,event,open}:{lesson:Lesson;previous?:Note;event?:string;open:(next:Context)=>void}){
  const [text,write]=useState(previous?.text??'');
  const [tags,tag]=useState(previous?.tags.join(', ')??'');
  const [due,date]=useState(previous?.next_review??'');
  const [busy,lock]=useState(false);
  const [error,fail]=useState(false);
  async function save(){
    lock(true);fail(false);
    try{
      const result=await api.post<Saved>(root+'/notes',{method_id:lesson.id,method_revision:lesson.revision,
        expected_id:previous?.id??null,event_key:event??null,text:text.trim(),
        tags:tags.split(',').map(t=>t.trim()).filter(Boolean),next_review:due||null});
      if(result.method_id!==lesson.id||result.method_revision!==lesson.revision||
        (result.event_key??undefined)!==event)throw Error();
      open({id:lesson.id,event,note:result.id});
    }catch{fail(true);}
    finally{lock(false);}
  }
  return <fieldset disabled={busy} className="ml-notes">
    <legend>{previous?'Add a revision':'Save to my Journal'}</legend>
    {previous&&<p>Version {previous.version} stays in your history.
      {previous.method_revision!==lesson.revision?' This revision uses the current lesson.':''}</p>}
    <label>My reasoning<textarea rows={3} maxLength={4000} value={text} onChange={e=>write(e.target.value)}/></label>
    <div className="ml-fields">
      <label>Mistake tags<input value={tags} placeholder="Late entry, missed confirmation" onChange={e=>tag(e.target.value)}/></label>
      <label>Review on<input type="date" value={due} onChange={e=>date(e.target.value)}/></label>
    </div>
    {error&&<p role="alert">Save not confirmed. Check the tags and date. If another tab saved first, copy your draft and reopen this method.</p>}
    <button type="button" disabled={!text.trim()} className="ml-accent" onClick={()=>void save()}>
      {previous?'Save note revision':'Save method note'}</button>
  </fieldset>;
}

function Reading({target,open,practice}:{target:Context;open:(next:Context)=>void;practice:(method:string)=>void}){
  const [showNotes,allowNotes]=useState(!target.revision);
  const query=new URLSearchParams({id:target.id});
  if(target.event)query.set('event_key',target.event);
  const {data,failed}=useLocal<Lesson|Saved>(target.note?'/notes/'+target.note:'/lesson?'+query);
  if(failed)return <p role="alert">This version could not be verified. Reopen it from the library or inbox.</p>;
  if(!data)return <p>Opening the saved reference…</p>;
  const saved='lesson' in data?data:undefined;
  const lesson='lesson' in data?data.lesson:data;
  if(lesson.id!==target.id||(target.note&&(saved?.method_revision!==lesson.revision||saved.id!==target.note)))
    return <p role="alert">This reference does not match the selected version.</p>;
  if(target.revision&&lesson.revision!==target.revision)return <>
    <p role="alert">This lesson link is stale. Its revision differs from the current guide.</p>
    <button type="button" onClick={()=>open({id:target.id,revision:lesson.revision})}>Read the current revision</button>
  </>;
  const event=saved?.event_key??target.event;
  const link=!saved&&!event&&publicLessonHref(lesson.id,lesson.revision);
  return <article className="ml-reading">
    <div className="ml-tags">{[lesson.market,lesson.horizon,lesson.timeframe,lesson.difficulty].filter(Boolean).map((t,i)=>
      <span key={i}>{t}</span>)}</div>
    <h3>{lesson.title}</h3>
    {link&&<a href={link} target="_blank" rel="noopener noreferrer" style={{color:'var(--tf-accent)'}}>
      Open this lesson revision in a new tab
    </a>}
    {lesson.walkthrough&&<>
      {!saved&&!event&&<button type="button" onClick={()=>open({id:lesson.id,quiz:lesson})}>Try a question</button>}
      <Walkthrough script={lesson.walkthrough}/>
      {!saved&&!event&&lesson.id.startsWith('indicator.')&&
        <IndicatorDemo key={lesson.revision} id={lesson.id} revision={lesson.revision}/>}
      <small>{lesson.binding==='OBSERVATION'?'Observation view available in chart practice.':'Guided example only. No live observation binding.'}</small>
    </>}
    {supportsPractice(lesson.id)&&<button type="button" onClick={()=>practice(lesson.id)}>Open chart practice</button>}
    {lesson.aliases.length>0&&<small>Also indexed as {lesson.aliases.join(' · ')}</small>}
    {event&&<p className="ml-context">{lesson.legacy_reference?
      'Current reference for an older event. The original explanation was not stored.':'Linked to the saved event explanation.'}
      <code>{event}</code></p>}
    {saved&&<section className="ml-saved">
      <h4>My note · version {saved.version}</h4>
      <small>{when(saved.created_ms)}</small><p>{saved.text}</p>
      {saved.tags.length>0&&<p>{saved.tags.join(' · ')}</p>}
      {saved.next_review&&<p>Review on {saved.next_review}</p>}
      {saved.event&&<p>#{saved.event.seq} · {saved.event.mode} · {readable(saved.event.stage)} {saved.event.symbol}
        {saved.event.reason?' · '+readable(saved.event.reason):''} · {when(saved.event.at_ms)}</p>}
      <button type="button" onClick={()=>open({id:lesson.id,event})}>Open latest note editor</button>
    </section>}
    {lesson.summary&&<p>{lesson.summary}</p>}
    {lesson.status==='LESSON'?<>
      <h4>How the rule works</h4><p>{lesson.rule}</p>
      <div className="ml-example"><h4>Worked example · simulated</h4><p>{lesson.example}</p>
        <h4>What would change the result?</h4><p>{lesson.near_miss}</p></div>
      <h4>Limits and availability</h4><p>{lesson.limits}</p><p>{lesson.live}</p>
    </>:<p className="ml-context">Indexed reference. A worked lesson is still pending for this item.</p>}
    {lesson.prerequisites.length>0&&<div className="ml-tags">Related lessons
      {lesson.prerequisites.map(key=><button type="button" key={key} onClick={()=>open({id:key})}>{readable(key)}</button>)}</div>}
    <details className="ml-source"><summary>Method, revision and source</summary>
      <p>Method <code>{lesson.id}</code></p>
      {lesson.version!=null&&<p>Rule version {String(lesson.version)}</p>}
      <p>Lesson revision <code>{lesson.revision}</code></p>
      <p>Source <code>{lesson.source}</code></p>
      <p>Source digest <code>{lesson.source_digest??'Unavailable'}</code></p>
      {Object.keys(lesson.settings).length>0&&<pre>{JSON.stringify(lesson.settings,null,2)}</pre>}
    </details>
    {!showNotes?<button type="button" onClick={()=>allowNotes(true)}>Open my notes for this lesson</button>:
      !saved&&<Notes lesson={lesson} event={event} open={open}/>}
  </article>;
}

function Personal({open}:{open:(target:Context)=>void}){
  const [pages,change]=useState<string[]>([]);
  const {data,failed}=useLocal<History>('/notes?limit=15'+(pages.length?'&before='+pages.at(-1):''));
  return <>
    {failed&&<p role="alert">Your saved history could not be verified.</p>}
    {data?.items.length===0&&<p>Open a method and save your reasoning to start a personal history.</p>}
    {data?.items.map(n=><button type="button" key={n.id} className="ml-row"
      onClick={()=>open({id:n.method_id,note:n.id,event:n.event_key})}>
      <b>{n.title} · v{n.version}</b><span>{when(n.created_ms)}{n.next_review?' · Review '+n.next_review:''}</span>
      <small>{n.text.slice(0,130)}</small></button>)}
    <div className="ml-tags">
      {pages.length>0&&<button type="button" onClick={()=>change(pages.slice(0,-1))}>Newer notes</button>}
      {data?.next&&<button type="button" onClick={()=>change([...pages,data.next!])}>Older notes</button>}
    </div>
  </>;
}

function Browse({open}:{open:(target:Context)=>void}){
  const [search,edit]=useState('');
  const [q,query]=useState('');
  const [market,scope]=useState('All');
  const [kind,choose]=useState('All');
  const [offset,skip]=useState(0);
  useEffect(()=>{const timer=window.setTimeout(()=>{query(search.trim());skip(0);},180);return ()=>clearTimeout(timer);},[search]);
  const {data,failed}=useLocal<SearchPage>('?'+new URLSearchParams({q,market,kind,offset:String(offset),limit:String(size)}));
  return <>
    <div className="ml-fields ml-filters">
      <label>Search methods<input type="search" value={search} maxLength={160}
        placeholder="FVG, VWAP, capital limit…" onChange={e=>edit(e.target.value)}/></label>
      <label>Market scope<select value={market} onChange={e=>{scope(e.target.value);skip(0);}}>
        <option>All</option><option value="FX">Forex</option><option>India</option></select></label>
      <label>Material<select value={kind} onChange={e=>{choose(e.target.value);skip(0);}}>
        <option>All</option><option value="LESSON">Lessons</option><option value="REFERENCE">References</option></select></label>
    </div>
    {failed&&<p role="alert">Cannot open the local method catalog.</p>}
    {data&&<>
      <small>{data.coverage.indexed} indexed · {data.coverage.lessons} worked lessons · {data.coverage.references} references</small>
      <p role="status">{data.total?((offset+1)+'–'+Math.min(offset+size,data.total)+' of '+data.total+' matches'):'No matches. Try another term or clear the filters.'}</p>
      {data.items.map(m=><div key={m.id} className="cu-entry"><button type="button" className="ml-row" onClick={()=>open({id:m.id})}>
        <b>{m.title}</b><span>{m.market} · {m.status==='LESSON'?'Lesson':'Reference'}</span>
        <small>{m.id}{m.aliases.length?' · '+m.aliases.join(', '):''}</small>
      </button>{m.status==='LESSON'&&<button type="button" aria-label={'Practice '+m.title} onClick={()=>open({id:m.id,quiz:m})}>Try it</button>}</div>)}
      <div className="ml-tags">
        {offset>0&&<button type="button" onClick={()=>skip(Math.max(0,offset-size))}>Previous results</button>}
        {offset+size<data.total&&<button type="button" onClick={()=>skip(offset+size)}>More results</button>}
      </div>
    </>}
  </>;
}

export function LibraryDialog({initial,close}:{initial?:Context;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [page,select]=useState<'search'|'history'|'strategies'|'replay'|'practice'|'trials'|'shadow'|'rank'|'walk'|'changes'|'coverage'>('search');
  const [source,link]=useState<Context[]>([]);
  function practice(method?:string){
    link(method?trail:[]);select('practice');move([]);
  }
  const [trail,move]=useState<Context[]>(initial?[initial]:[]);
  const target=trail.at(-1);
  const open=(item:Context)=>move(prior=>[...prior,item]);
  useEffect(()=>{dialog.current?.showModal();},[]);
  useEffect(()=>{dialog.current?.scrollTo(0,0);},[trail,page]);
  return <dialog className="ml-dialog" ref={dialog} aria-label="Methods and Strategies" onClose={close}
    onKeyDown={e=>{
      if(e.key==='Escape'){
        e.stopPropagation();
        if(!e.defaultPrevented&&!e.currentTarget.querySelector('.tf-options-popup:popover-open')){
          e.preventDefault();e.currentTarget.close();
        }
      }
    }}>
    <header><div><small>Learning Journal</small><h2>Methods and Strategies</h2></div>
      <button type="button" aria-label="Close methods" onClick={()=>dialog.current?.close()}><X size={19}/></button></header>
    <div className="ml-tags">
      {target&&<button type="button" onClick={()=>move(trail.slice(0,-1))}>Back</button>}
      <button type="button" aria-pressed={!target&&page==='search'} onClick={()=>{select('search');move([]);}}>Library</button>
      <button type="button" aria-pressed={!target&&page==='strategies'} onClick={()=>{select('strategies');move([]);}}>Strategy compatibility</button>
      <button type="button" aria-pressed={!target&&page==='replay'} onClick={()=>{select('replay');move([]);}}>Replay comparisons</button>
      <button type="button" aria-pressed={!target&&page==='practice'} onClick={()=>practice()}>Chart practice</button>
      <button type="button" aria-pressed={!target&&page==='trials'} onClick={()=>{select('trials');move([]);}}>Agent trials</button>
      <button type="button" aria-pressed={!target&&page==='shadow'} onClick={()=>{select('shadow');move([]);}}>Shadow outcomes</button>
      <button type="button" aria-pressed={!target&&page==='rank'} onClick={()=>{select('rank');move([]);}}>Evidence ranking</button>
      <button type="button" aria-pressed={!target&&page==='walk'} onClick={()=>{select('walk');move([]);}}>Walk-forward review</button>
      <button type="button" aria-pressed={!target&&page==='changes'} onClick={()=>{select('changes');move([]);}}>Rule changes</button>
      <button type="button" aria-pressed={!target&&page==='coverage'} onClick={()=>{select('coverage');move([]);}}>Coverage</button>
      <button type="button" aria-pressed={!target&&page==='history'} onClick={()=>{select('history');move([]);}}>My notes</button>
    </div>
    {target?.quiz?<KnowledgeCheck key={target.quiz.revision} item={target.quiz} open={id=>open({id})}/>:
      target&&<Reading key={JSON.stringify(target)} target={target} open={open} practice={practice}/>}
    {!target&&page==='coverage'&&<Coverage open={id=>open({id})}/>}
    {!target&&page==='practice'&&<>
      {!!source.length&&<button type="button" onClick={()=>{select('search');move(source);}}>Return to lesson</button>}
      <Practice key={source.at(-1)?.id??'all'} method={source.at(-1)?.id}/>
    </>}
    {!(target?.revision&&initial?.revision)&&<div hidden={!!target||page!=='search'}><Browse open={open}/></div>}
    {page==='strategies'&&<div hidden={!!target}><StrategyCompatibility open={id=>open({id})}/></div>}
    {!target&&page==='history'&&<Personal open={open}/>}
    {!target&&page==='replay'&&<ReplayComparison/>}
    {!target&&page==='trials'&&<CandidateTrials/>}
    {!target&&page==='shadow'&&<ShadowReview/>}
    {!target&&page==='rank'&&<AgentRanking/>}
    {!target&&page==='walk'&&<WalkReview/>}
    {!target&&page==='changes'&&<ActivationHistory/>}
  </dialog>;
}

export function Explain({id,event,label='Explain'}:{id:string;event?:string;label?:string}){
  const [host,toggle]=useState<HTMLElement>();
  return <>
    <button type="button" className="ml-explain" onClick={e=>toggle(e.currentTarget.ownerDocument.body)}><BookOpen size={14}/>{label}</button>
    {host&&createPortal(<LibraryDialog initial={{id,event}} close={()=>toggle(undefined)}/>,host)}
  </>;
}

export function MethodLibrary(){
  const [opened,toggle]=useState(false);
  return <section className="ml-entry">
    <BookOpen size={22}/><div><h3>Methods and Strategies</h3><p>Look up rules, abbreviations and rejection codes. Focus or hover over a control and press F1 for its guide.</p></div>
    <button type="button" onClick={()=>toggle(true)}><Search size={15}/>Browse methods<ChevronRight size={15}/></button>
    {opened&&createPortal(<LibraryDialog close={()=>toggle(false)}/>,document.body)}
  </section>;
}
