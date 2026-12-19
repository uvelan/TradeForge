import {useId,useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {ChevronRight,ExternalLink,GripVertical,Library,Settings2,Trash2,TriangleAlert,X} from 'lucide-react';
import {SearchableDropdowns} from './SearchableDropdowns';
import {ContextHelp} from './ContextHelp';
import './indicatorPanel.css';

export type IndicatorRow={id:string;label:string;value?:string;renderEditor:()=>ReactNode};

export function IndicatorPanel({rows,activeCount,library,status,warning,onRemove}:{rows:IndicatorRow[];activeCount:number;library:ReactNode;status:ReactNode;warning:boolean;onRemove:(id:string)=>void}){
  return <SettingsPanel label="Indicator library" icon={<Library size={15}/>} value={activeCount+' active'}
    rows={rows} status={status} warning={warning} onRemove={onRemove}>{library}</SettingsPanel>;
}

export function InspectorSettingsRow({label,icon,value,children,keepMounted=true}:{label:string;icon:ReactNode;value?:string;children:ReactNode;keepMounted?:boolean}){
  return <SettingsPanel label={label} icon={icon} value={value} inspector keepMounted={keepMounted}>{children}</SettingsPanel>;
}

function SettingsPanel({label,icon,value,children,rows=[],status,warning,onRemove,inspector=false,keepMounted=false}:{
  label:string;icon:ReactNode;value?:string;children:ReactNode;rows?:IndicatorRow[];status?:ReactNode;
  warning?:boolean;onRemove?:(id:string)=>void;inspector?:boolean;keepMounted?:boolean;
}){
  const [selection,setSelection]=useState<string|null>(null);
  const details=useRef<HTMLDetailsElement>(null);
  const popup=useRef<HTMLDivElement>(null);
  const opener=useRef<HTMLElement|null>(null);
  const titleId=useId();
  const row=rows.find(item=>item.id===selection);
  const opened=selection!==null;
  const title=(row?.label??label)+' settings';
  const [child,setChild]=useState<Window|null>(null);
  const [blocked,setBlocked]=useState(false);
  const drag=useRef<{id:number;x:number;y:number}|null>(null);
  const position=useRef<{x:number;y:number}|null>(null);
  function move(x:number,y:number){
    const box=popup.current;
    if(!box?.matches(':popover-open'))return;
    const bounds=box.getBoundingClientRect();
    x=Math.max(0,Math.min(x,document.documentElement.clientWidth-bounds.width));
    y=Math.max(0,Math.min(y,window.innerHeight-bounds.height));
    position.current={x,y};
    box.style.inset=y+'px auto auto '+x+'px';
  }
  function detach(){
    const win=window.open('','_blank','popup,width=460,height=580,resizable=yes');
    if(!win){setBlocked(true);return;}
    const doc=win.document;
    doc.title=title;
    doc.documentElement.lang=document.documentElement.lang;
    for(const style of document.querySelectorAll('link[rel="stylesheet"],style'))doc.head.append(style.cloneNode(true));
    doc.body.className='terminal-shell indicator-controls indicator-panel indicator-window';
    setBlocked(false);
    setChild(win);
    details.current?.closest<HTMLDialogElement>('dialog:modal')?.requestClose();
  }
  function close(){
    if(details.current)details.current.open=false;
    setChild(null);
    setBlocked(false);
    setSelection(null);
    const target=opener.current?.isConnected?opener.current:details.current?.querySelector('summary');
    target?.focus({preventScroll:true});
  }
  useLayoutEffect(()=>{
    if(!opened||child)return;
    const box=popup.current!;
    const host=details.current!;
    // The expanded terminal surface already supplies a dialog and its own close button.
    if(!inspector&&host.closest('dialog:modal'))return;
    box.showPopover();
    function fit(){if(position.current)move(position.current.x,position.current.y);}
    fit();
    (box.querySelector<HTMLElement>('[data-inspector-autofocus]') ?? box.querySelector('button'))?.focus({preventScroll:true});
    const observer=new ResizeObserver(()=>{
      if(!host.getClientRects().length){host.open=false;setSelection(null);}
      else fit();
    });
    observer.observe(host);
    observer.observe(box);
    window.addEventListener('resize',fit);
    return ()=>{window.removeEventListener('resize',fit);observer.disconnect();drag.current=null;if(box.matches(':popover-open'))box.hidePopover();};
  },[opened,child,inspector]);
  useLayoutEffect(()=>{
    if(!child)return;
    function dismiss(){close();}
    function closeChild(){child?.close();}
    child.addEventListener('pagehide',dismiss);
    window.addEventListener('pagehide',closeChild);
    return ()=>{
      child.removeEventListener('pagehide',dismiss);
      window.removeEventListener('pagehide',closeChild);
      closeChild();
    };
  },[child]);
  useLayoutEffect(()=>{if(child&&!child.closed)child.document.title=title;},[child,title]);
  useLayoutEffect(()=>{
    if(opened&&selection!=='library'&&!row)close();
  },[opened,selection,row]);
  const editor=(opened||keepMounted)&&<div ref={popup} popover={child?undefined:'manual'} role={opened?'dialog':undefined} aria-modal={opened?false:undefined} aria-labelledby={titleId} className="indicator-editor"
        onKeyDown={e=>{
          if(e.key==='Escape'&&!e.defaultPrevented&&!e.currentTarget.querySelector('.tf-options-popup:popover-open')){
            e.preventDefault();e.stopPropagation();close();
          }
        }}>
        <header>
          <div className="indicator-titlebar" tabIndex={child?undefined:0}
            role={child?undefined:'group'} aria-label={child?undefined:title}
            aria-description={child?undefined:'Drag to move, or use the arrow keys'}
            onPointerDown={e=>{
              if(e.button!==0||!e.isPrimary||!popup.current?.matches(':popover-open'))return;
              const bounds=popup.current.getBoundingClientRect();
              drag.current={id:e.pointerId,x:e.clientX-bounds.x,y:e.clientY-bounds.y};
              e.currentTarget.setPointerCapture(e.pointerId);
            }}
            onPointerMove={e=>{if(drag.current?.id===e.pointerId)move(e.clientX-drag.current.x,e.clientY-drag.current.y);}}
            onLostPointerCapture={()=>{drag.current=null;}}
            onKeyDown={e=>{
              if(!popup.current?.matches(':popover-open'))return;
              const step=e.shiftKey?48:16;
              const delta:Record<string,number[]>={ArrowLeft:[-step,0],ArrowRight:[step,0],ArrowUp:[0,-step],ArrowDown:[0,step]};
              if(!delta[e.key])return;
              e.preventDefault();e.stopPropagation();
              const bounds=popup.current.getBoundingClientRect();
              move(bounds.x+delta[e.key][0],bounds.y+delta[e.key][1]);
            }}><GripVertical size={15} aria-hidden="true"/><h3 id={titleId}>{title}</h3></div>
          {!child&&<button type="button" title="Open in separate window" aria-label="Open in separate window" onClick={detach}><ExternalLink size={16}/></button>}
          <button type="button" aria-label={inspector?'Close '+title:'Close indicator settings'} onClick={close}><X size={17}/></button></header>
        {blocked&&<p role="status">Allow pop-ups for TradeForge to open a separate window.</p>}
        <div className="indicator-editor-body" data-single-study={row?'':undefined}>
          {row?row.renderEditor():<>{children}{rows.map(item=>item.renderEditor())}</>}
          {status&&<div className="indicator-status">{status}</div>}
        </div>
      </div>;
  return <div className="indicator-controls indicator-panel">
    <details className={inspector?'inspector-settings':'indicator-library'} name={inspector?'inspector-settings':undefined} ref={details} onToggle={event=>{
      if(event.currentTarget.open)setSelection(current=>current??'library');
      else {setSelection(null);setChild(null);setBlocked(false);}
    }}>
      <summary aria-haspopup="dialog" onClick={event=>{
        opener.current=event.currentTarget;
        if(selection&&selection!=='library'){event.preventDefault();setSelection('library');child?.focus();}
      }}>{icon}<span>{label}</span>
        {warning&&<TriangleAlert className="indicator-warning" size={14} role="img" aria-label="Indicator warnings available"/>}
        {value&&<small>{value}</small>}{inspector&&<ChevronRight size={14} aria-hidden="true"/>}</summary>
      {child?createPortal(<>{editor}<SearchableDropdowns ownerDocument={child.document}/><ContextHelp ownerDocument={child.document}/></>,child.document.body):editor}
    </details>
    {rows.map(item=><div className="indicator-row-actions" key={item.id}>
      <button className="indicator-setting-row" type="button"
      aria-label={item.label+' settings'} title={item.label+' settings'} aria-haspopup="dialog" onClick={event=>{
        opener.current=event.currentTarget;
        details.current!.open=true;
        setSelection(item.id);
        child?.focus();
      }}>
      <Settings2 size={14}/><span>{item.label}</span><small>{item.value}</small><ChevronRight size={14}/>
      </button>
      {onRemove&&<button className="indicator-delete" type="button" title={'Delete '+item.label} aria-label={'Delete '+item.label}
        onClick={()=>{
          details.current?.querySelector('summary')?.focus({preventScroll:true});
          onRemove(item.id);
        }}><Trash2 size={15} aria-hidden="true"/></button>}
    </div>)}
  </div>;
}
