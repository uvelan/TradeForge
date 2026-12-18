import {Input,SelectControl} from './FormControls';
import {useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {
  ArrowDownRight, ArrowUpRight, Circle, Clock3, Eye, EyeOff, GitBranch,
  Check, Copy, Crosshair, Layers, ListX, Lock, LockOpen, Magnet, Minus, Move, MoveHorizontal, MoveVertical, PencilLine, Redo2, Ruler,
  ScanLine, Square, SquareDashed, Target, Trash2, TrendingUp, Undo2,
} from 'lucide-react';
import type {Logical,IChartApi,IPrimitivePaneRenderer,PrimitiveHoveredItem,ISeriesApi,ISeriesPrimitive,Time,UTCTimestamp} from 'lightweight-charts';
import {useWorkspacePreference} from './useWorkspacePreference';
import {InspectorSettingsRow} from './IndicatorPanel';
import {api,ApiError} from './api';
import {fibLevels,bodyDistance,distanceToStroke,fibonacciPercentLabel,fibonacciPrice,handlesFor,sameAnchors,type DrawingHandle,type FibPreset} from './drawingGeometry';
import type {Candle,Timeframe} from './types';

export const tools={
  horizontal:['Horizontal line',1],vertical:['Vertical line',1],trend:['Trendline',2],ray:['Ray',2],
  fib:['Fibonacci retracement',2],rectangle:['Rectangle',2],'price-range':['Price range',2],'time-range':['Time range',2],
  'risk-reward':['Risk/reward',3],entry:['Entry line',1],stop:['Stop line',1],target:['Target line',1],text:['Text',1],
  session:['Session high/low',2],liquidity:['Liquidity zone',2],fvg:['Manual FVG zone',2],smt:['Manual SMT connector',2],measure:['Measurement',2],
} as const;
export type DrawingTool=keyof typeof tools;
export const drawingToolGroups = [
  {label:'Annotate', tools:['text','measure']},
  {label:'Trade levels', tools:['entry','stop','target','risk-reward']},
  {label:'Zones', tools:['liquidity','smt','rectangle','fvg','session']},
  {label:'Lines and ranges', tools:['horizontal','vertical','trend','ray','fib','price-range','time-range']},
] as const satisfies readonly {label:string;tools:readonly DrawingTool[]}[];

const drawingToolIcons = {
  text:PencilLine,measure:Ruler,entry:ScanLine,stop:Circle,target:Target,'risk-reward':ArrowUpRight,
  liquidity:SquareDashed,smt:GitBranch,rectangle:Square,fvg:Layers,session:Clock3,
  horizontal:Minus,vertical:MoveVertical,trend:TrendingUp,ray:ArrowDownRight,fib:Layers,
  'price-range':MoveVertical,'time-range':MoveHorizontal,
} satisfies Record<DrawingTool,typeof Square>;

export function DrawingToolIcon({tool,size=16}:{tool:DrawingTool;size?:number}) {
  const Icon=drawingToolIcons[tool];
  return <Icon aria-hidden="true" className={`drawing-tool-icon drawing-tool-icon-${tool}`} size={size}/>;
}

export type Anchor={time:number;price:string};
export type Drawing={
  id:string;origin_frame?:Timeframe;kind:DrawingTool;anchors:Anchor[];label:string;color:string;visible:boolean;locked:boolean;created_at:number;updated_at:number;
  executionMarker?:'fill'|'exit';
  fib_preset?:FibPreset;
};
type Version={schema_version:1;revision:number;items:Drawing[]};
type Edit={kind:DrawingTool;anchors:Anchor[];item?:Drawing;mode?:'move'|number};
type ChartInteraction=
  | {mode:'navigate';notice?:string}
  | {mode:'level'}
  | {mode:'plan';prices:string[]}
  | {mode:'place'|'edit';draft:Edit};
const now=()=>Math.floor(Date.now()/1000);

function bracketsEntry(anchors:Anchor[]){
  const [entry,stop,target]=anchors.map(point=>Number(point.price));
  return (stop<entry&&entry<target)||(target<entry&&entry<stop);
}

// IDs used to be unique only inside one timeframe's book. Namespace foreign
// layers in the UI and send their original IDs back to their owning books.
function localVersion(version:Version):Version {
  return {...version,items:version.items.map(item=>item.origin_frame?{...item,id:item.origin_frame+'/'+item.id}:item)};
}

function useDrawingDocument(scope:string,shared:boolean) {
  const endpoint='/drawings?'+new URLSearchParams(shared?{scope,shared:'true'}:{scope});
  const [loaded,setLoaded]=useState<{scope:string;version:Version}>();
  const [error,setError]=useState('');
  const [refresh,setRefresh]=useState(0);
  const [saving,setSaving]=useState(false);
  const [conflict,setConflict]=useState(false);
  const current=loaded?.scope===endpoint?loaded.version:undefined;
  const active=useRef<symbol|undefined>(undefined);
  const instrument=scope.slice(0,scope.lastIndexOf(':'));
  const activeInstrument=useRef('');
  const writing=useRef(false);
  useEffect(()=>{
    if(!scope)return;
    const key=Symbol(scope);
    active.current=key;
    activeInstrument.current=instrument;
    setLoaded(undefined);setError('');setSaving(false);setConflict(false);writing.current=false;
    api.get<Version>(endpoint).then(version=>{if(active.current===key)setLoaded({scope:endpoint,version:localVersion(version)});})
      .catch(reason=>{if(active.current===key)setError(reason.message);});
    return ()=>{if(active.current===key)active.current=undefined;};
  },[scope,endpoint,instrument,refresh]);
  async function write(items:Drawing[]){
    if(!current||writing.current||conflict)return;
    const key=active.current;
    writing.current=true;
    setSaving(true);setError('');
    try{
      const payload=items.map(item=>item.origin_frame?{...item,id:item.id.slice(item.origin_frame.length+1)}:item);
      const version=localVersion(await api.post<Version>(endpoint,{...current,items:payload}));
      if(active.current!==key){
        // A different timeframe may have loaded this instrument before its save completed.
        if(active.current&&activeInstrument.current===instrument)setRefresh(n=>n+1);
        return;
      }
      setLoaded({scope:endpoint,version});
      return version;
    }catch(reason){
      if(active.current===key){
        setError((reason as Error).message);
        if(reason instanceof ApiError&&reason.status===409)setConflict(true);
      }
    }
    finally{if(active.current===key){writing.current=false;setSaving(false);}}
  }
  return {scope:endpoint,current,error,setError,saving,conflict,write,writing,refresh,reload:()=>setRefresh(value=>value+1)};
}

type History={undo:Drawing[][];redo:Drawing[][]};
const emptyHistory:History={undo:[],redo:[]};

type DrawingPane={scope:string;step:number;candles?:Candle[]};
const noDrawings:Drawing[]=[];

function useDrawingBook(document:ReturnType<typeof useDrawingDocument>,snap:boolean,setSnap:(value:boolean)=>void,
  pane:DrawingPane,slot:string,cutoff?:number) {
  const [preferredColor,setColor]=useWorkspacePreference<string>('drawing-color-'+slot,'#55d9b5');
  const color=/^#[0-9a-f]{6}$/i.test(preferredColor)?preferredColor:'#55d9b5';
  const {scope,current,setError,writing,conflict,refresh}=document;
  const releases=useMemo(()=>pane.candles&&new Map(pane.candles.map(bar=>
    [bar.time,bar.available_at??bar.time+pane.step])),[pane.candles,pane.step]);
  const eligible=useCallback((anchors:Anchor[])=>cutoff===undefined||anchors.every(({time})=>
    (releases?(releases.get(time)??Infinity):time+pane.step)<=cutoff),[cutoff,releases,pane.step]);
  const items=useMemo(()=>cutoff===undefined?(current?.items??noDrawings):
    current?.items.filter(item=>eligible(item.anchors))??noDrawings,[current,cutoff,eligible]);
  const atCapacity=Boolean(current&&current.items.filter(item=>!item.origin_frame).length>=100);
  const [selectedId,setSelected]=useState('');
  const selected=items.some(item=>item.id===selectedId)?selectedId:'';
  useLayoutEffect(()=>{if(selectedId&&!selected)setSelected('');},[selectedId,selected]);
  const [storedInteraction,setInteraction]=useState<ChartInteraction>({mode:'navigate'});
  const draft='draft' in storedInteraction?storedInteraction.draft:undefined;
  const original=draft?.item;
  const latest=original&&current?.items.find(item=>item.id===original.id);
  // A book write decodes fresh objects even when it only changes a different drawing.
  const superseded=Boolean(original&&(!latest||latest.locked||
    (latest!==original&&JSON.stringify(latest)!==JSON.stringify(original))));
  const canceled=draft&&(superseded||!eligible(draft.anchors)||(original&&!eligible(original.anchors)));
  const interaction:ChartInteraction=canceled?{mode:'navigate'}:storedInteraction;
  const edit=canceled?undefined:draft;
  useLayoutEffect(()=>{
    if(canceled)setInteraction({mode:'navigate',notice:superseded?'Drawing edit canceled because the saved drawing changed.':undefined});
  },[canceled,superseded]);
  const setEdit=useCallback((draft?:Edit)=>setInteraction(
    draft?{mode:draft.item?'edit':'place',draft}:{mode:'navigate'},
  ),[]);
  const [historyAt,setHistory]=useState<{revision:number;entries:History}>();
  const history=current&&historyAt?.revision===current.revision?historyAt.entries:emptyHistory;
  const owner=useRef<symbol|undefined>(undefined);
  useLayoutEffect(()=>{
    owner.current=Symbol(scope);
    setEdit(undefined);setSelected('');setHistory(undefined);
    return ()=>{owner.current=undefined;};
  },[scope,refresh,setEdit]);
  // History contains whole revision snapshots. Replaying one is safe only if its
  // unavailable items are identical to the current persisted document.
  function preservesHidden(next:Drawing[]){
    if(cutoff===undefined)return true;
    const hidden=(list:Drawing[])=>list.filter(item=>!eligible(item.anchors));
    return JSON.stringify(hidden(next))===JSON.stringify(hidden(current?.items??[]));
  }
  const undo=history.undo.at(-1),redo=history.redo.at(-1);
  async function save(items:Drawing[],mode:'edit'|'undo'|'redo'='edit',selectAfter?:string){
    if(!current||!preservesHidden(items))return;
    const key=owner.current;
    const version=await document.write(items);
    if(!version||key!==owner.current)return;
    if(selectAfter&&version.items.some(item=>item.id===selectAfter))setSelected(selectAfter);
    const next=mode==='undo'?{undo:history.undo.slice(0,-1),redo:[...history.redo,current.items]}:
      mode==='redo'?{undo:[...history.undo,current.items],redo:history.redo.slice(0,-1)}:
      {undo:[...history.undo,current.items].slice(-25),redo:[]};
    setHistory({revision:version.revision,entries:next});
  }
  function begin(kind:DrawingTool){
    if(current&&!atCapacity&&!writing.current&&!conflict)setEdit({kind,anchors:[]});
  }
  function point(bar:Candle,price:number,digits:number):Anchor {
    const nearest=snap?(Math.abs(price-bar.high)<Math.abs(price-bar.low)?bar.high:bar.low):price;
    return {time:bar.time,price:nearest.toFixed(Math.min(digits,10))};
  }
  const currentEdit=edit;
  function anchor(additions:Anchor[],digits:number,editOverride?:Edit) {
    const edit=editOverride??currentEdit;
    if(!edit||!current||writing.current||!additions.length||additions.some(point=>Number(point.price)<0))return;
    const next=additions[additions.length-1];
    const nearest=Number(next.price);
    if(edit.item&&edit.mode!==undefined){
      if(!latest||latest.locked||superseded)return;
      const item=latest;
      const anchors=item.anchors.map((point,index)=>{
        if(edit.mode===index)return next;
        if(edit.mode==='move'){
          return {time:point.time+next.time-item.anchors[0].time,
            price:(Number(point.price)+nearest-Number(item.anchors[0].price)).toFixed(Math.min(digits,10))};
        }
        return point;
      });
      if(anchors.some(point=>point.time<0||Number(point.price)<0)){setError('Move would leave the supported time or price range');return;}
      if(edit.mode==='move'&&!eligible(anchors)){
        setError('A moved anchor falls outside the available replay candles. Choose another origin.');
        return;
      }
      if(item.kind==='risk-reward'&&!bracketsEntry(anchors)){
        setError('Stop and target must bracket entry. Select the anchor again.');
        return;
      }
      if(item.kind==='fib'&&Number(anchors[0].price)===Number(anchors[1].price)){
        setError('Fibonacci swing anchors must have different prices.');
        return;
      }
      if(item.kind==='ray'&&anchors[0].time===anchors[1].time&&Number(anchors[0].price)===Number(anchors[1].price)){
        setError('Ray anchors must differ in time or price.');
        return;
      }
      setEdit(undefined);void save(current.items.map(drawing=>drawing.id===item.id?{...item,anchors,updated_at:now()}:drawing));
      return;
    }
    const anchors=[...edit.anchors,...additions];
    if(anchors.length>tools[edit.kind][1]||
      (additions.length>1&&additions[0].time===next.time&&additions[0].price===next.price))return;
    if(anchors.length<tools[edit.kind][1]){setEdit({...edit,anchors});return;}
    if(edit.kind==='risk-reward'&&!bracketsEntry(anchors)){
      setError('Target and stop must be on opposite sides of entry. Select the target again.');
      return;
    }
    if(edit.kind==='fib'&&Number(anchors[0].price)===Number(anchors[1].price)){
      setError('Fibonacci swing anchors must have different prices. Select anchor 2 again.');
      return;
    }
    if(edit.kind==='ray'&&anchors[0].time===anchors[1].time&&Number(anchors[0].price)===Number(anchors[1].price)){
      setError('Ray anchors must differ in time or price. Select anchor 2 again.');
      return;
    }
    const item:Drawing={id:crypto.randomUUID(),kind:edit.kind,anchors,label:edit.kind==='text'?'Annotation':'',
      visible:true,locked:false,color,created_at:now(),updated_at:now()};
    setEdit(undefined);
    void save([...current.items,item],'edit',item.id);
  }
  function saveDirect(original:Drawing,anchors:Anchor[]){
    if(!current||conflict||writing.current||interaction.mode!=='navigate'||selected!==original.id||
      original.locked||!original.visible||!current.items.includes(original)||sameAnchors(anchors,original.anchors))return;
    void save(current.items.map(item=>item===original?{...item,anchors,updated_at:now()}:item));
  }
  return {color,setColor,current,items,eligible,atCapacity,canUndo:Boolean(undo&&preservesHidden(undo)),canRedo:Boolean(redo&&preservesHidden(redo)),error:document.error,saving:document.saving,conflict,saveDirect,selected,setSelected,interaction,setInteraction,edit,setEdit,snap,setSnap,history,save,begin,anchor,point,reload:document.reload};
}

export type DrawingBook=ReturnType<typeof useDrawingBook>;

export function usePaneDrawingBooks(cutoff:number|undefined,primary:DrawingPane,second:DrawingPane,third:DrawingPane,fourth:DrawingPane) {
  const scopes=[primary.scope,second.scope,third.scope,fourth.scope];
  // Identical chart markets share one document and write lock. Gestures, selection and
  // undo belong to an individual chart and cannot follow a delayed response into another.
  const shared=cutoff===undefined;
  const first=useDrawingDocument(primary.scope,shared);
  const two=useDrawingDocument(scopes.indexOf(second.scope)===1?second.scope:'',shared);
  const three=useDrawingDocument(scopes.indexOf(third.scope)===2?third.scope:'',shared);
  const four=useDrawingDocument(scopes.indexOf(fourth.scope)===3?fourth.scope:'',shared);
  const documents=[first,two,three,four];
  const [snapValue,saveSnap]=useWorkspacePreference('drawing-snap','off',['on','off']);
  const snap=snapValue==='on';
  const setSnap=(value:boolean)=>saveSnap(value?'on':'off');
  const primaryBook=useDrawingBook(first,snap,setSnap,primary,'primary',cutoff);
  const secondBook=useDrawingBook(documents[scopes.indexOf(second.scope)],snap,setSnap,second,'2',cutoff);
  const thirdBook=useDrawingBook(documents[scopes.indexOf(third.scope)],snap,setSnap,third,'3',cutoff);
  const fourthBook=useDrawingBook(documents[scopes.indexOf(fourth.scope)],snap,setSnap,fourth,'4',cutoff);
  return {primary:primaryBook,'2':secondBook,'3':thirdBook,'4':fourthBook};
}

export type ArmedDrawing={kind:DrawingTool;claim:(time:number)=>void};
export function drawingChartProps(book:DrawingBook,digits:number,active:boolean,armed?:ArmedDrawing) {
  const draft:Edit|undefined=armed?{kind:armed.kind,anchors:[]}:active?book.edit:undefined;
  const interaction:ChartInteraction=armed&&draft?{mode:'place',draft}:book.interaction;
  const drag=interaction.mode==='level'||(interaction.mode==='place'&&tools[interaction.draft.kind][1]===1)?'release-point':
    interaction.mode==='place'&&!interaction.draft.anchors.length&&['trend','ray','fib','rectangle','risk-reward'].includes(interaction.draft.kind)?'two-points':'none';
  return {
    drawMode:Boolean(armed)||active&&interaction.mode!=='navigate',placementInteraction:interaction,
    placementDrag:drag as 'release-point'|'two-points'|'none',requirePlacementCandle:interaction.mode==='level',
    placementDraft:draft&&{kind:draft.kind,anchors:draft.anchors},
    onDrawingSelect:(id:string)=>{if(!id||book.items.some(item=>item.visible&&item.id===id))book.setSelected(id);},
    directEdit:{selected:active?book.selected:'',enabled:active&&Boolean(book.current&&!book.saving&&!book.conflict),
      revision:book.current?.revision,snap:book.snap,save:book.saveDirect},
    resolvePlacementAnchor:draft?(bar:Candle,price:number)=>book.point(bar,price,digits):undefined,
    onAnchor:draft?(anchors:Anchor[])=>{
      if(!anchors.length||!book.current||book.saving||book.conflict)return;
      armed?.claim(anchors[0].time);
      book.anchor(anchors,digits,draft);
    }:undefined,
    onPlacementPreview:draft?(anchors:Anchor[])=>({kind:draft.kind,
      anchors:[...draft.anchors,...anchors]}):undefined,
    drawingPrompt:draft?(draft.kind==='fib'&&!draft.mode?
      `Fibonacci retracement · select ${draft.anchors.length===0?'100% swing origin (anchor 1)':'0% swing end (anchor 2)'}`:
      `${tools[draft.kind][0]} · select ${draft.mode==='move'?'new origin':typeof draft.mode==='number'?draft.mode+1:draft.anchors.length+1}`):undefined,
  };
}

export function DrawingToolbox({book,destination,onPlacement,onFocus}: {
  book:DrawingBook;destination?:string;onPlacement:(keyboard:boolean)=>void;onFocus:(drawing:Drawing)=>boolean
}) {
  const [missingFocus,setMissingFocus]=useState('');
  const item=book.items.find(drawing=>drawing.id===book.selected);
  const [draft,setDraft]=useState<{id:string;label:string;color:string}>();
  const options=draft?.id===item?.id?draft:undefined;
  const blocked=book.saving||book.conflict||!book.current;
  const update=(drawing:Drawing,changes:Partial<Drawing>)=>{
    if(book.current)void book.save(book.current.items.map(current=>current.id===drawing.id?
      {...current,...changes,updated_at:now()}:current));
  };
  const remove=(drawing:Drawing)=>{
    if(!book.current||drawing.locked)return;
    void book.save(book.current.items.filter(current=>current.id!==drawing.id));
    if(drawing.id===book.selected)book.setSelected('');
  };
  const select=(id:string)=>{book.setSelected(id);setDraft(undefined);};
  return <InspectorSettingsRow label="Drawing layers" icon={<Layers size={15}/>} value={book.current?String(book.items.length):undefined}>
    <div className="drawing-toolbox">
    {destination&&<small className="muted">{destination}</small>}
    {book.error&&<p role="alert">{book.error} <button className="small-tool" disabled={book.saving} onClick={book.reload}>Reload drawings</button></p>}
    {book.interaction.mode==='navigate'&&book.interaction.notice&&<p role="status">{book.interaction.notice}</p>}
    {!book.current&&!book.error&&<p role="status">Loading drawings</p>}
    <div className="drawing-layers">
      {book.items.length>0?<ul className="drawing-layer-list">
        {book.items.map(drawing=>{
          const name=drawing.label||tools[drawing.kind][0];
          const selected=drawing.id===book.selected;
          const Visibility=drawing.visible?Eye:EyeOff;
          const Padlock=drawing.locked?Lock:LockOpen;
          return <li key={drawing.id} className={selected?'selected':undefined}>
            <button type="button" className="drawing-layer-name" data-drawing-id={drawing.id} title={`${name} · ${drawing.anchors[0].price}`}
              aria-pressed={selected} onClick={()=>select(selected?'':drawing.id)}>
              <DrawingToolIcon tool={drawing.kind} size={15}/>
              <span>{name}</span>{drawing.origin_frame&&<small title={'Drawn on '+drawing.origin_frame}>{drawing.origin_frame}</small>}
            </button>
            <button type="button" className="drawing-layer-action" aria-label={'Focus on '+name} title={drawing.visible?'Focus on '+name:'Show the layer to focus it'}
              disabled={!drawing.visible} onClick={()=>{
                if(onFocus(drawing)){select(drawing.id);setMissingFocus('');}
                else setMissingFocus(drawing.id);
              }}><Crosshair size={16}/></button>
            <button type="button" className="drawing-layer-action" disabled={blocked}
              aria-label={`${drawing.locked?'Unlock':'Lock'} layer ${name}`} title={drawing.locked?'Unlock drawing':'Lock drawing'}
              onClick={()=>update(drawing,{locked:!drawing.locked})}><Padlock size={15}/></button>
            <button type="button" className="drawing-layer-action" title={drawing.visible?'Hide drawing':'Show drawing'} disabled={blocked} aria-label={`${drawing.visible?'Hide':'Show'} layer ${name}`}
              onClick={()=>update(drawing,{visible:!drawing.visible})}><Visibility size={16} aria-hidden="true"/></button>
            <button type="button" className="drawing-layer-action" title={drawing.locked?'Unlock to delete':'Delete drawing'} disabled={blocked||drawing.locked} aria-label={`Delete layer ${name}`}
              onClick={()=>remove(drawing)}><Trash2 size={16} aria-hidden="true"/></button>
          </li>;
        })}
      </ul>:book.current&&<p className="drawing-layers-empty">No drawings on this pane</p>}
      {book.items.some(d=>d.id===missingFocus)&&<p role="status">The drawing’s candles are outside this chart’s loaded window.</p>}
    </div>
    <div className="drawing-utilities" role="group" aria-label="Drawing settings">
      <Input className="drawing-color" aria-label="New drawing color" title="New drawing color" type="color" value={book.color} onChange={e=>book.setColor(e.target.value)}/>
      <label className="drawing-snap" title="Snap to wick"><Input aria-label="Snap to wick" type="checkbox" checked={book.snap} onChange={event=>book.setSnap(event.target.checked)}/><Magnet size={16}/><span>Snap</span></label>
      <button type="button" aria-label="Undo drawing edit" title="Undo drawing edit" disabled={blocked||!book.canUndo}
        onClick={()=>void book.save(book.history.undo.at(-1)!,'undo')}><Undo2 size={16}/></button>
      <button type="button" aria-label="Redo drawing edit" title="Redo drawing edit" disabled={blocked||!book.canRedo}
        onClick={()=>void book.save(book.history.redo.at(-1)!,'redo')}><Redo2 size={16}/></button>
      <button type="button" aria-label="Clear drawings" title="Clear unlocked drawings" disabled={blocked||!book.items.some(drawing=>!drawing.locked)} onClick={()=>{
        if(book.current&&window.confirm('Remove all available unlocked drawings?'))void book.save(book.current.items.filter(drawing=>drawing.locked||!book.eligible(drawing.anchors)));
      }}><ListX size={16}/></button>
    </div>
    {book.edit&&<button className="small-tool" onClick={()=>book.setEdit(undefined)}>Cancel drawing</button>}
    {item&&<div className="drawing-editor" role="group" aria-label="Selected drawing settings">
      {item.kind==='fib'&&<SelectControl aria-label="Fibonacci levels" disabled={blocked||item.locked}
        value={item.fib_preset??''} onChange={e=>update(item,{fib_preset:(e.target.value||undefined) as FibPreset|undefined})}>
        <option value="">Standard</option><option value="range">Range · 50%</option>
        <option value="retrace">MyTreade · 62 / 70.5 / 79%</option><option value="extensions">Extensions · to −400%</option>
      </SelectControl>}
      <Input aria-label="Label" title="Drawing label" placeholder="Label" value={options?.label??item.label} maxLength={120} disabled={item.locked}
        onChange={event=>setDraft({id:item.id,color:options?.color??item.color,label:event.target.value})}/>
      <Input className="drawing-color" aria-label="Color" title="Drawing color" type="color" value={options?.color??item.color} disabled={item.locked}
        onChange={event=>setDraft({id:item.id,color:event.target.value,label:options?.label??item.label})}/>
      <button aria-label="Save style" title="Save style" disabled={blocked||item.locked||!options} onClick={()=>{update(item,{label:options?.label,color:options?.color});setDraft(undefined);}}><Check size={16}/></button>
      <button aria-label="Move drawing" title="Move drawing" disabled={blocked||item.locked} onClick={event=>{book.setEdit({kind:item.kind,anchors:[],item,mode:'move'});onPlacement(event.detail===0);}}><Move size={16}/></button>
      {item.anchors.map((_,index)=><button key={index} aria-label={'Set anchor '+(index+1)} title={'Set anchor '+(index+1)} disabled={blocked||item.locked}
        onClick={event=>{book.setEdit({kind:item.kind,anchors:[],item,mode:index});onPlacement(event.detail===0);}}>{index+1}</button>)}
      <button aria-label="Duplicate drawing" title="Duplicate drawing" disabled={blocked||book.atCapacity} onClick={()=>{
        if(!book.current)return;
        const copy={...item,id:crypto.randomUUID(),origin_frame:undefined,locked:false,created_at:now(),updated_at:now()};
        void book.save([...book.current.items,copy],'edit',copy.id);
      }}><Copy size={16}/></button>
    </div>}
    </div>
  </InspectorSettingsRow>;
}

export class DrawingLayer implements ISeriesPrimitive<Time> {
  items:Drawing[]=[];
  repaint?:()=>void;
  selected='';
  editPreview?:Drawing;
  private focusedId='';
  select(id:string){this.selected=id;if(id!==this.focusedId)this.focusedId='';this.repaint?.();}
  focus(item:Drawing){
    const indices=item.anchors.map(anchor=>this.indexAt(anchor.time)).filter(index=>index!==null);
    if(!indices.length||indices.length!==item.anchors.length)return false;
    const first=Math.min(...indices),last=Math.max(...indices);
    const padding=Math.max(8,(last-first)*.15);
    this.focusedId=item.id;
    this.chart.timeScale().setVisibleLogicalRange({from:first-padding,to:last+padding});
    this.series.priceScale().setAutoScale(true);
    this.repaint?.();
    return true;
  }
  autoscaleInfo(start:number,end:number){
    if(!this.focusedId)return null;
    const item=this.items.find(d=>d.id===this.focusedId&&d.visible);
    if(!item)return null;
    const indices=item.anchors.map(anchor=>this.indexAt(anchor.time)).filter(index=>index!==null);
    if(Math.max(...indices)<start||Math.min(...indices)>end)return null;
    const prices=item.anchors.map(anchor=>Number(anchor.price));
    return {priceRange:{minValue:Math.min(...prices),maxValue:Math.max(...prices)}};
  }
  showEdit(item?:Drawing){this.editPreview=item;this.repaint?.();}

  preview?:{kind:Drawing['kind'];anchors:Anchor[]};
  showPreview(preview?:DrawingLayer['preview']){this.preview=preview;this.repaint?.();}
  constructor(private chart:IChartApi,private series:ISeriesApi<'Candlestick'>,
    private candles:()=>readonly Candle[],private step:number){}
  // Project UTC anchors inside their displayed candle, including two anchors in
  // the same higher-timeframe bar. Never map a market closure to a nearby bar.
  indexAt(time:number):number|null{
    const bars=this.candles();
    let lo=0,hi=bars.length;
    while(lo<hi){
      const mid=(lo+hi)>>>1;
      if(bars[mid].time<=time)lo=mid+1;
      else hi=mid;
    }
    const open=bars[lo-1]?.time;
    if(open===undefined||time!==open&&time-open>=this.step)return null;
    const index=this.chart.timeScale().timeToIndex(open as UTCTimestamp);
    return index===null?null:index+(time===open?0:(time-open)/this.step);
  }
  private xAt(time:number){
    const index=this.indexAt(time);
    if(index===null)return null;
    const scale=this.chart.timeScale();
    const whole=Math.floor(index);
    const left=scale.logicalToCoordinate(whole as Logical);
    if(left===null||whole===index)return left;
    const right=scale.logicalToCoordinate((whole+1) as Logical);
    return right===null?null:left+(right-left)*(index-whole);
  }
  attached({requestUpdate}:{requestUpdate:()=>void}){this.repaint=requestUpdate;}
  detached(){this.repaint=undefined;}
  update(items:Drawing[]){this.items=items;this.repaint?.();}
  private geometry(item:Drawing){
    if(!item.visible||!['horizontal','trend','ray','fib','rectangle','risk-reward'].includes(item.kind))return;
    const scale=this.chart.timeScale();
    const points=item.anchors.flatMap(anchor=>{
      const y=this.series.priceToCoordinate(Number(anchor.price));
      const projected=this.xAt(anchor.time);
      const x=item.kind==='horizontal'?scale.width()*.5:projected;
      return x===null||y===null?[]:[{x,y}];
    });
    if(points.length===item.anchors.length)return points;
  }
  target(x:number,y:number):{item:Drawing;distance:number;handle?:DrawingHandle}|undefined{
    const selected=this.items.find(item=>item.id===this.selected);
    const projection=selected&&this.geometry(selected);
    if(selected&&projection){
      for(const handle of handlesFor(selected.kind,projection)){
        const distance=Math.hypot(handle.x-x,handle.y-y);
        if(distance<=7)return {item:selected,distance,handle:handle.anchor};
      }
    }
    let hit:{item:Drawing;distance:number}|undefined;
    for(const item of this.items){
      const points=this.geometry(item);
      if(!points)continue;
      const distance=bodyDistance(item.kind,{x,y},points,item.fib_preset);
      if(distance<=6&&distance<=(hit?.distance??Infinity))hit={item,distance};
    }
    return hit;
  }
  hitTest(x:number,y:number):PrimitiveHoveredItem|null{
    const hit=this.target(x,y);
    if(!hit)return null;
    return {distance:hit.distance,externalId:'drawing:'+hit.item.id,zOrder:'normal',
      hitTestPriority:hit.handle?2:1,cursorStyle:hit.item.locked?'default':hit.handle?'crosshair':
        hit.item.id===this.selected?'move':'pointer'};
  }
  // Use painted geometry for hover. Editing keeps its narrower stroke and handle targets.
  private hoverAreas: {id:string;stroke:boolean;x1:number;y1:number;x2:number;y2:number}[]=[];
  hoveredDrawing(x:number,y:number){
    for(let i=this.hoverAreas.length-1;i>=0;i--){
      const {id,stroke,x1,y1,x2,y2}=this.hoverAreas[i];
      if(stroke){
        if(distanceToStroke({x,y},{x:x1,y:y1},{x:x2,y:y2})<=5)return id;
      }else if(x>=Math.min(x1,x2)&&x<=Math.max(x1,x2)&&y>=Math.min(y1,y2)&&y<=Math.max(y1,y2))return id;
    }
  }
  private renderer(previewOnly:boolean):IPrimitivePaneRenderer{return {draw:target=>target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
    const {width,height}=mediaSize;
    if(!previewOnly)this.hoverAreas=[];
    const preview=this.preview;
    const items=previewOnly?(this.editPreview?[{...this.editPreview,color:'#ffdc86'}]:
      preview?.anchors.length?[{...preview,visible:true,label:'',color:'#ffdc86'}]:[]):this.items;
    for(const item of items){
      if(!item.visible)continue;
      const [a,b,c]=item.anchors;
      const x=this.xAt(a.time),y=this.series.priceToCoordinate(Number(a.price));
      const xx=b?this.xAt(b.time):null,yy=b?this.series.priceToCoordinate(Number(b.price)):null;
      if(y===null)continue;
      ctx.save();
      ctx.strokeStyle=item.color;ctx.fillStyle=item.color;ctx.lineWidth=1.5;ctx.font='11px system-ui';
      if(previewOnly){ctx.setLineDash([5,4]);if(x!==null){ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();}}
      const record=(stroke:boolean,x1:number,y1:number,x2:number,y2:number)=>{
        if(!previewOnly&&'id' in item)this.hoverAreas.push({id:item.id,stroke,x1,y1,x2,y2});
      };
      function caption(text:string,left:number,baseline:number){
        ctx.fillText(text,left,baseline);
        if(!previewOnly)record(false,left,baseline-11,left+ctx.measureText(text).width,baseline+2);
      }
      function line(x1:number,y1:number,x2:number,y2:number){record(true,x1,y1,x2,y2);ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();}
      function box(x1:number,y1:number,x2:number,y2:number,fill:string){
        record(false,x1,y1,x2,y2);
        ctx.fillStyle=fill;ctx.fillRect(Math.min(x1,x2),Math.min(y1,y2),Math.abs(x2-x1),Math.abs(y2-y1));
        ctx.strokeRect(Math.min(x1,x2),Math.min(y1,y2),Math.abs(x2-x1),Math.abs(y2-y1));ctx.fillStyle=item.color;
      }
      let label=item.label;
      if(['horizontal','entry','stop','target'].includes(item.kind)){
        // Center the stroke on a physical pixel, independent of pane size and display density.
        // Preserve the original price coordinate for anchors and editor calculations.
        const {d,f}=ctx.getTransform();
        const center=d?(Math.floor(y*d+f)+0.5-f)/d:y;
        line(0,center,width,center);label||=tools[item.kind][0];
      }
      else if(item.kind==='vertical'&&x!==null)line(x,0,x,height);
      else if(item.kind==='text'&&x!==null){
        if('executionMarker' in item && item.executionMarker){
          // Keep the event price anchored and its label inside the plot, clear of right-axis titles.
          ctx.beginPath();ctx.arc(x,y,3,0,Math.PI*2);ctx.fill();
          const w=Math.ceil(ctx.measureText(label).width)+8;
          const titleWidth=this.series.priceLines().reduce((n,l)=>Math.max(n,ctx.measureText(l.options().title).width),0)+12;
          const left=Math.max(2,Math.min(x-w-5,width-titleWidth-w-4));
          const top=Math.max(2,Math.min(item.executionMarker==='fill'?y-22:y+6,height-17));
          line(x,y,left+w,top+8);
          ctx.fillStyle='#101c29';ctx.fillRect(left,top,w,16);ctx.fillStyle=item.color;
          ctx.fillText(label,left+4,top+12);
        }else caption(label,x+4,y-4);
        label='';
      }
      else if(x!==null&&xx!==null&&yy!==null){
        if(item.kind==='trend'||item.kind==='smt'||item.kind==='measure')line(x,y,xx,yy);
        else if(item.kind==='ray'){
          if(xx===x)line(x,y,x,yy<y?0:height);
          else{const end=xx>x?width:0;line(x,y,end,y+(yy-y)*(end-x)/(xx-x));}
        }else if(item.kind==='fib'){
          const left=Math.min(x,xx),right=Math.max(Math.max(x,xx),left+96);
          const p100=Number(a.price),p0=Number(b.price);
          const decimals=Math.max(a.price.split('.')[1]?.length??0,b.price.split('.')[1]?.length??0);
          ctx.save();
          ctx.setLineDash([4,4]);
          ctx.globalAlpha=0.55;
          line(x,y,xx,yy);
          ctx.restore();
          const preset='fib_preset' in item?item.fib_preset:undefined;
          if(!preset){
            const y382=yy+0.382*(y-yy),y618=yy+0.618*(y-yy);
            ctx.fillStyle=item.color+'1a';
            record(false,left,y382,right,y618);
            ctx.fillRect(left,Math.min(y382,y618),right-left,Math.abs(y618-y382));
          }
          ctx.fillStyle=item.color;
          for(const ratio of fibLevels(preset)){
            const yr=yy+ratio*(y-yy);
            if(preset&&(yr<0||yr>height))continue;
            line(left,yr,right,yr);
            const levelPrice=fibonacciPrice(p100,p0,ratio).toFixed(decimals);
            const textY=Math.min(height-3,Math.max(12,yr-3));
            caption(`${fibonacciPercentLabel(ratio)} (${levelPrice})`,Math.max(4,left+4),textY);
          }
        }else if(item.kind==='time-range')box(x,0,xx,height,item.color+'1f');
        else if(item.kind==='risk-reward'&&c){
          const xc=this.xAt(c.time),yc=this.series.priceToCoordinate(Number(c.price));
          if(xc!==null&&yc!==null){
            const edge=Math.max(x,xx,xc),left=Math.min(x,xx,xc);
            box(left,y,edge,yy,'#e86a752f');box(left,y,edge,yc,'#42d5ad2f');
            const risk=Math.abs(Number(a.price)-Number(b.price));
            label||=risk?`${(Math.abs(Number(c.price)-Number(a.price))/risk).toFixed(2)} R`:'';
          }
        }else if(item.kind==='risk-reward'){box(x,y,xx,yy,'#e86a752f');}
        else box(x,y,xx,yy,item.color+'26');
        if(item.kind==='measure'||item.kind==='price-range'){
          const decimals=Math.max(a.price.split('.')[1]?.length??0,b.price.split('.')[1]?.length??0);
          label||=`${(Number(b.price)-Number(a.price)).toFixed(decimals)} · ${Math.abs(b.time-a.time)}s`;
        }
        if(item.kind==='time-range')label||=`${Math.abs(b.time-a.time)}s`;
      }
      if(label)caption(label,Math.max(4,x??4)+4,Math.min(height-2,Math.max(14,y-5)));
      ctx.restore();
    }
    if(previewOnly){
      const selected=this.editPreview??this.items.find(item=>item.id===this.selected);
      const points=selected&&this.geometry(selected);
      if(selected&&points){
        ctx.save();
        ctx.lineWidth=1.5;ctx.strokeStyle=selected.locked?'#9caab9':'#fff0b8';ctx.fillStyle='#183545';
        for(const handle of handlesFor(selected.kind,points)){
          ctx.beginPath();ctx.arc(handle.x,handle.y,5,0,Math.PI*2);ctx.fill();ctx.stroke();
        }
        ctx.restore();
      }
    }
  })};}
  private savedRenderer=this.renderer(false);
  private previewRenderer=this.renderer(true);
  private view={renderer:()=>this.savedRenderer};
  // Chart snapshots omit the top layer unless explicitly requested.
  private previewView={renderer:()=>this.previewRenderer,zOrder:()=>'top' as const};
  paneViews(){return this.preview?.anchors.length||this.selected||this.editPreview?[this.view,this.previewView]:[this.view];}
}
