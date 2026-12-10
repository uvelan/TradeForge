import {smtTime} from './smtClock';
import {useCallback,useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {api} from './api';
import type {SnapshotLane} from './snapshotLanes';

import type {DecisionReplay,SymbolName,Timeframe,ChartSource} from './types';
export type DecisionLocation={symbol:SymbolName;timeframe:Timeframe;source:ChartSource;decision:DecisionReplay};
type Navigate=(location:DecisionLocation)=>void;
type Metadata={symbol:SymbolName;source:ChartSource;timeframe:Timeframe;decision_replay?:DecisionReplay;cutoff:number|null;
  chart_context?:"FROZEN"|"RETROSPECTIVE"; signal_reference?:unknown; signal_transition_at?:number;signal_knowledge_available_at_utc?:number|null;cutoff_domain?:'UTC'|'LEGACY_UNVERIFIED'; signal_transition_at_utc?:number|null; signal_transition_clock?:'MT5_BROKER_LABEL'; chart_evidence_through?:number;
  comparison_gap?:{symbol:string;timeframe:string;status:"NO_VISIBLE_OBSERVATIONS"|"SOURCE_ERROR";error?:string};
  lanes?:Array<Omit<SnapshotLane,'bars'>&{last_bar:{time:number;close:number};bar_times:number[]}>};

export function useCaptureSelection(onReturn?:Navigate,verifyReplay=false){
  const active=useRef<{control:string}|null>(null);
  const [state,setState]=useState({control:'',busy:false,error:''});
  useLayoutEffect(()=>()=>{active.current=null;},[]);
  const cancel=useCallback((control:string)=>{
    if(active.current?.control===control)active.current=null;
  },[]);
  async function reopen(control:string,id:string){
    const request={control};
    active.current=request;
    setState({control,busy:true,error:''});
    try{
      const capture=await api.get<Metadata>('/chart-snapshots/'+encodeURIComponent(id)+(verifyReplay?'?verify_replay=true':''));
      if(active.current!==request)return;
      if(!capture.decision_replay)throw Error('This capture has no recorded replay bookmark');
      setState({control,busy:false,error:''});
      onReturn?.({symbol:capture.symbol,timeframe:capture.timeframe,source:capture.source,decision:capture.decision_replay});
    }catch(reason){
      if(active.current===request)setState({control,busy:false,error:(reason as Error).message});
    }
  }
  return {state,reopen,cancel};
}
type Selection=ReturnType<typeof useCaptureSelection>;

export function ReopenCapture({id,selection,label="Reopen decision replay"}:{id:string;selection:Selection;label?:string}){
  const control=useId();
  const {cancel}=selection;
  useLayoutEffect(()=>()=>cancel(control),[id,control,cancel]);
  const {busy,error}=selection.state;
  const selected=selection.state.control===control;
  return <><button type="button" className="small-tool" disabled={selected&&busy} onClick={()=>void selection.reopen(control,id)}>{selected&&busy?'Opening replay…':label}</button>
    {selected&&error&&<p role="alert">{error}. Check the saved capture or restore a verified workspace, then retry.</p>}</>;
}

function MetadataView({id,selection}:{id:string;selection?:Selection}){
  const [data,setData]=useState<Metadata>();
  const [error,setError]=useState('');
  useEffect(()=>{
    let active=true;
    api.get<Metadata>('/chart-snapshots/'+id).then(value=>{if(active)setData(value);})
      .catch(e=>{if(active)setError(e.message);});
    return ()=>{active=false;};
  },[id]);
  if(error)return <p role="alert">{error}</p>;
  if(!data)return <p role="status">Loading capture details…</p>;
  return <div><p>{data.source} · {data.symbol} · {data.timeframe}
    </p>
    {data.decision_replay&&selection&&<ReopenCapture id={id} selection={selection} label="Return to decision candle"/>}
    {data.chart_context==='RETROSPECTIVE'&&<p>Retrospective signal chart</p>}
    {data.cutoff_domain==='LEGACY_UNVERIFIED'&&<p>Saved cutoff {data.cutoff} (original clock unverified)</p>}
    {data.cutoff_domain!=='LEGACY_UNVERIFIED'&&data.cutoff!=null&&<p>{data.signal_reference&&!data.chart_context?'Legacy linked timestamp (cutoff semantics unverified)':'Frozen chart cutoff'}: {new Date(data.cutoff*1000).toISOString()}</p>}
    {data.signal_transition_at!=null&&<p>Signal transition: {smtTime({clock_domain:data.signal_transition_clock,confirmed_at:data.signal_transition_at,confirmed_at_utc:data.signal_transition_at_utc}, data.signal_transition_at)}</p>}
    {data.signal_knowledge_available_at_utc!=null&&<p>Revision known at {new Date(data.signal_knowledge_available_at_utc*1000).toISOString()}</p>}
    {data.cutoff_domain!=='LEGACY_UNVERIFIED'&&data.cutoff!=null&&(data.source==='MT5'
      ? data.signal_reference!=null&&(data.signal_knowledge_available_at_utc==null||data.signal_knowledge_available_at_utc>data.cutoff)
      : data.signal_transition_at!=null&&data.signal_transition_at>data.cutoff)&&
      <p role="alert">This signal revision occurred after the saved chart cutoff. It was unavailable in the frozen view.</p>}
    {data.chart_evidence_through!=null&&<p>Latest plotted candle availability: {new Date(data.chart_evidence_through*1000).toISOString()}</p>}
    {data.comparison_gap&&<p>{data.comparison_gap.symbol} · {data.comparison_gap.status==='SOURCE_ERROR'?
      'Comparison source unavailable · '+data.comparison_gap.error:'No comparison candles available at this cutoff'}</p>}
    {data.lanes?data.lanes.map(lane=><section key={lane.role}>
      <strong>{lane.role} · {lane.symbol} · {lane.timeframe}</strong>
      <p>{lane.feed_id} · {lane.price_basis} · {lane.bar_times.length} bars · Last close {lane.last_bar.close}</p>
      {lane.partitions.map(pin=><p className="evidence-id" key={pin.id}>Dataset {pin.id}<br/>SHA-256 {pin.sha256}</p>)}
    </section>):<p>This capture has no recorded comparison-lane references. Its historical peer cannot be verified from the image metadata.</p>}</div>;
}
export function SnapshotDetails({id,selection}:{id:string;selection?:Selection}){
  const [open,setOpen]=useState(false);
  return <details onToggle={e=>setOpen(e.currentTarget.open)}><summary>Chart capture details</summary>
    {open&&<MetadataView key={id} id={id} selection={selection}/>}</details>;
}
