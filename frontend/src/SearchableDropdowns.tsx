import {SearchInput} from './FormControls';
import {useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {Check, ChevronDown, X} from 'lucide-react';
import './searchableDropdowns.css';

function dropdown(target:EventTarget|null,doc:Document) {
  return doc.defaultView && target instanceof doc.defaultView.HTMLSelectElement && !target.matches(':disabled') &&
    !target.multiple && target.size <= 1 ? target : null;
}

// Keep the select as the form control and mount one searchable popup on demand.
// Delegation also covers selectors added by a dialog or an asynchronous response.
export function SearchableDropdowns({ownerDocument:doc=document}:{ownerDocument?:Document}={}) {
  const [open,setOpen]=useState<{select:HTMLSelectElement;initial:string;key:number}|null>(null);
  const sequence=useRef(0);
  const close=useCallback(()=>setOpen(null),[]);
  useEffect(()=>{
    function preventNativeMenu(event:MouseEvent) {
      if(event.button===0 && dropdown(event.target,doc))event.preventDefault();
    }
    function click(event:MouseEvent) {
      const select=dropdown(event.target,doc);
      if(!select || event.button!==0)return;
      event.preventDefault();
      select.focus({preventScroll:true});
      setOpen({select,initial:select.dataset.initialSearch??'',key:++sequence.current});
    }
    function keydown(event:KeyboardEvent) {
      const select=dropdown(event.target,doc);
      if(!select || event.ctrlKey || event.metaKey || event.isComposing)return;
      const printable=event.key.length===1 && !event.altKey;
      if(!printable && !['Enter','ArrowDown','ArrowUp','F4'].includes(event.key))return;
      event.preventDefault();
      event.stopPropagation();
      setOpen({select,initial:printable && event.key!==' '?event.key:select.dataset.initialSearch??'',key:++sequence.current});
    }
    doc.addEventListener('mousedown',preventNativeMenu,true);
    doc.addEventListener('click',click,true);
    doc.addEventListener('keydown',keydown,true);
    return ()=>{
      doc.removeEventListener('mousedown',preventNativeMenu,true);
      doc.removeEventListener('click',click,true);
      doc.removeEventListener('keydown',keydown,true);
    };
  },[doc]);
  return open && <NativePopup key={open.key} select={open.select} initial={open.initial} close={close}/>;
}

function controlName(select:HTMLSelectElement) {
  const referenced=select.getAttribute('aria-labelledby')?.split(/\s+/).map(id=>select.ownerDocument.getElementById(id)?.textContent).join(' ').trim();
  if(referenced)return referenced;
  const label=select.labels?.item(0)?.cloneNode(true) as HTMLElement|undefined;
  label?.querySelectorAll('select,input,button').forEach(el=>el.remove());
  return select.getAttribute('aria-label') || label?.textContent?.trim() || select.title || 'options';
}

type Choice={value:string;label:string;description?:string;disabled?:boolean;searchOnly?:boolean};
type MultiSelection={values:string[];max:number;setValues:(values:string[])=>void};

function NativePopup({select,initial,close}:{select:HTMLSelectElement;initial:string;close:()=>void}) {
  const read=()=>Array.from(select.options).filter(o=>!o.hidden).map(o=>({
    value:o.value,label:o.label,description:o.dataset.keywords,disabled:o.matches(':disabled'),element:o
  }));
  const [options,setOptions]=useState(read);
  useLayoutEffect(()=>{
    const observer=new MutationObserver(()=>setOptions(read()));
    observer.observe(select,{subtree:true,childList:true,attributes:true,characterData:true});
    select.addEventListener('change',close);
    return ()=>{observer.disconnect();select.removeEventListener('change',close);};
  },[select,close]);
  return <OptionPopup anchor={select} label={controlName(select)} options={options} initial={initial}
    selected={select.value} close={close} choose={choice=>{
      const option=options.find(o=>o===choice)?.element;
      if(!option || option.matches(':disabled') || !select.contains(option))return;
      if(select.selectedIndex!==option.index){
        select.selectedIndex=option.index;
        select.dispatchEvent(new Event('input',{bubbles:true}));
        select.dispatchEvent(new Event('change',{bubbles:true}));
      }
    }}/>;
}

export function MultiChoiceField({label,options,values,max,setValues,initial=''}:MultiSelection & {
  label:string;options:Choice[];initial?:string
}) {
  const trigger=useRef<HTMLButtonElement>(null);
  const [query,setQuery]=useState<string|null>(null);
  const close=useCallback(()=>setQuery(null),[]);
  const selected=values.map(v=>options.find(o=>o.value===v)).filter(o=>o!==undefined);
  const open=query!==null && max>0;
  const wasOpen=useRef(false);
  return <div className="tf-multi-field">
    <span>{label}</span>
    <div className="tf-multi-trigger" data-open={open}>
      <button ref={trigger} type="button" role="combobox" aria-label={label} aria-expanded={open}
        aria-haspopup="listbox" disabled={!max} onPointerDown={()=>{wasOpen.current=open;}}
        onClick={e=>{if(e.detail && wasOpen.current)close();else setQuery(initial);}}
        onKeyDown={e=>{
          if(e.ctrlKey||e.altKey||e.metaKey)return;
          if(e.key==='ArrowDown'||e.key==='ArrowUp'||e.key.length===1){
            e.preventDefault();setQuery(e.key.length===1 && e.key!==' '?e.key:initial);
          }
        }}>
        {!selected.length && <span>{max?'Choose indicators':'Indicator limit reached'}</span>}
        <ChevronDown size={16} aria-hidden="true"/>
      </button>
      {selected.length>0 && <div className="tf-selection-chips">
        {selected.slice(0,2).map(o=><span className="tf-selection-chip" key={o.value}>
          <span>{o.label}</span>
          <button type="button" title={'Remove '+o.label} aria-label={'Remove '+o.label}
            onClick={()=>{setValues(values.filter(v=>v!==o.value));trigger.current?.focus();}}><X size={12}/></button>
        </span>)}
        {selected.length>2 && <span className="tf-extra-count">+{selected.length-2}</span>}
      </div>}
    </div>
    {open && trigger.current && <OptionPopup anchor={trigger.current} label={label} options={options} initial={query}
      close={close} multi={{values,max,setValues}}/>}
  </div>;
}

export function MatchText({text,query}:{text:string;query:string}) {
  const term=query.trim();
  const start=term?text.toLowerCase().indexOf(term.toLowerCase()):-1;
  return start<0?<>{text}</>:<>{text.slice(0,start)}<mark>{text.slice(start,start+term.length)}</mark>{text.slice(start+term.length)}</>;
}

function OptionPopup({anchor,label,initial,options,selected,close,choose,multi}:{
  anchor:HTMLElement;label:string;initial:string;options:Choice[];selected?:string;
  close:()=>void;choose?:(choice:Choice)=>void;multi?:MultiSelection
}) {
  const panel=useRef<HTMLDivElement>(null);
  const doc=anchor.ownerDocument;
  const viewWindow=doc.defaultView!;
  const input=useRef<HTMLInputElement>(null);
  const list=useId();
  const [query,setQuery]=useState(initial);
  const [limit,setLimit]=useState(60);
  const [highlight,setHighlight]=useState<string|undefined>(initial?undefined:selected);
  const indexed=useMemo(()=>options.map(option=>({
    option,text:[option.label,option.value,option.description].join(' ').toLowerCase().replaceAll('_',' ')
  })),[options]);
  const visible=useMemo(()=>{
    const tokens=query.toLowerCase().trim().split(/[\s_]+/);
    return indexed.filter(row=>(!row.option.searchOnly || query.trim()) && tokens.every(token=>row.text.includes(token))).map(row=>row.option);
  },[indexed,query]);
  const picked=(o:Choice)=>multi?multi.values.includes(o.value):selected===o.value;
  const disabled=(o:Choice)=>o.disabled || Boolean(multi && multi.values.length>=multi.max && !picked(o));
  const enabled=visible.filter(o=>!disabled(o));
  const active=enabled.find(o=>o.value===highlight)??enabled[0];
  const activeIndex=visible.indexOf(active);
  const additions=multi?visible.filter(o=>!o.disabled&&!picked(o)).map(o=>o.value):[];
  const multiple=Boolean(multi);
  function dismiss(){anchor.focus({preventScroll:true});close();}
  function pick(option:Choice){
    if(disabled(option))return;
    if(multi){
      multi.setValues(picked(option)?multi.values.filter(v=>v!==option.value):[...multi.values,option.value]);
      input.current?.focus({preventScroll:true});
    }else{dismiss();choose?.(option);}
  }

  useLayoutEffect(()=>{
    const popup=panel.current!;
    function position() {
      if(!anchor.isConnected || !anchor.getClientRects().length || anchor.matches(':disabled')){close();return;}
      const bounds=anchor.getBoundingClientRect();
      const view=viewWindow.visualViewport;
      const left=view?.offsetLeft??0, top=view?.offsetTop??0;
      const width=view?.width??viewWindow.innerWidth, height=view?.height??viewWindow.innerHeight;
      if(bounds.bottom<=top || bounds.top>=top+height || bounds.right<=left || bounds.left>=left+width){
        close();
        return;
      }
      const anchorTop=Math.min(top+height-8,Math.max(top+8,bounds.top));
      const anchorBottom=Math.min(top+height-8,Math.max(top+8,bounds.bottom));
      const below=top+height-anchorBottom-12, above=anchorTop-top-12;
      const flip=below<260 && above>below;
      const room=Math.max(0,flip?above:below);
      const menuWidth=Math.min(Math.max(bounds.width,multiple?340:280),width-16);
      // A virtual keyboard can leave too little room for even one option beside the field.
      const overlay=room<(multiple?164:120);

      popup.style.width=menuWidth+'px';
      popup.style.maxHeight=Math.min(overlay?height-16:room,340)+'px';
      popup.style.left=Math.max(left+8,Math.min(bounds.left,left+width-menuWidth-8))+'px';
      popup.style.top=(overlay?top+8:flip?anchorTop-4:anchorBottom+4)+'px';
      popup.style.transform=!overlay&&flip?'translateY(-100%)':'';
    }
    popup.showPopover();
    position();
    input.current?.focus({preventScroll:true});
    anchor.setAttribute('aria-expanded','true');
    anchor.setAttribute('aria-controls',list);
    const resize=new ResizeObserver(position);
    resize.observe(anchor);
    const scroll=(event:Event)=>{if(!(event.target instanceof viewWindow.Node && popup.contains(event.target)))position();};
    const focus=(event:FocusEvent)=>{if(event.target instanceof viewWindow.Node && event.target!==anchor && !popup.contains(event.target))close();};
    viewWindow.addEventListener('scroll',scroll,true);
    viewWindow.addEventListener('resize',position);
    viewWindow.visualViewport?.addEventListener('resize',position);
    viewWindow.visualViewport?.addEventListener('scroll',position);
    doc.addEventListener('focusin',focus);
    return ()=>{
      resize.disconnect();
      if(anchor instanceof viewWindow.HTMLSelectElement)anchor.removeAttribute('aria-expanded');
      anchor.removeAttribute('aria-controls');
      viewWindow.removeEventListener('scroll',scroll,true);
      viewWindow.removeEventListener('resize',position);
      viewWindow.visualViewport?.removeEventListener('resize',position);
      viewWindow.visualViewport?.removeEventListener('scroll',position);
      doc.removeEventListener('focusin',focus);
    };
  },[anchor,list,close,multiple]);
  useLayoutEffect(()=>{
    doc.getElementById(list+'-'+activeIndex)?.scrollIntoView({block:'nearest'});
  },[list,activeIndex,query]);

  const host=anchor.closest('dialog[open], [popover]:popover-open')??doc.fullscreenElement??doc.body;
  return createPortal(<div ref={panel} className="tf-options-popup" popover="auto"
    onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();dismiss();}}}
    onToggle={event=>{if(event.newState==='closed' && !event.currentTarget.matches(':popover-open'))close();}}>
    <div className="tf-options-search">
      <SearchInput ref={input} role="combobox" aria-label={'Search '+label} placeholder="Search options…"
        aria-autocomplete="list" aria-expanded="true" aria-controls={list} autoComplete="off"
        aria-activedescendant={active?list+'-'+activeIndex:undefined} value={query}
        onValueChange={value=>{setQuery(value);setHighlight(undefined);setLimit(60);}}
        onKeyDown={event=>{
          event.stopPropagation();
          if(event.nativeEvent.isComposing)return;
          if(event.key==='Escape' || (event.key==='Tab' && (!multi || event.shiftKey))){
            if(event.key==='Escape')event.preventDefault();
            anchor.focus({preventScroll:true});close();return;
          }
          if(event.key==='Enter'){event.preventDefault();if(active)pick(active);return;}
          if(!query && (event.key==='Home'||event.key==='End')){
            event.preventDefault();setHighlight((event.key==='Home'?enabled[0]:enabled.at(-1))?.value);return;
          }
          if(!query && multi && event.key==='Backspace'){event.preventDefault();multi.setValues(multi.values.slice(0,-1));return;}
          if(event.key==='ArrowDown' || event.key==='ArrowUp'){
            event.preventDefault();
            const offset=event.key==='ArrowDown'?1:-1;
            const next=enabled[Math.max(0,Math.min(enabled.length-1,enabled.indexOf(active)+offset))];
            if(next)setHighlight(next.value);
          }
        }}/>
    </div>
    <div id={list} role="listbox" aria-label={label} aria-multiselectable={multi?true:undefined} className="tf-options-list" onScroll={event=>{
      const el=event.currentTarget;
      if(el.scrollHeight-el.clientHeight-el.scrollTop<100)setLimit(n=>Math.min(visible.length,n+60));
    }}>
      {visible.slice(0,Math.max(limit,activeIndex+1)).map((option,i)=><div key={option.value+'-'+i} id={list+'-'+i} role="option" data-value={option.value}
        aria-setsize={visible.length} aria-posinset={i+1}
        aria-label={option.label} aria-description={option.description} aria-selected={picked(option)} aria-disabled={Boolean(disabled(option))} data-active={option===active}
        onMouseDown={event=>event.preventDefault()} onPointerMove={e=>{if(e.pointerType==='mouse' && !disabled(option))setHighlight(option.value);}} onClick={()=>pick(option)}>
        {multi && <span className="tf-option-box" aria-hidden="true">{picked(option)&&<Check size={13}/>}</span>}
        <span className="tf-option-copy"><span><MatchText text={option.label} query={query}/></span>
          {option.description && <small><MatchText text={option.description} query={query}/></small>}</span>
        {!multi && picked(option) && <Check size={16} aria-hidden="true"/>}
      </div>)}
    </div>
    {!visible.length && <div className="tf-options-empty" role="status">No matching options</div>}
    {multi && <div className="tf-options-footer">
      <span role="status">{multi.values.length} / {multi.max} selected</span>
      <button type="button" disabled={!additions.length || additions.length+multi.values.length>multi.max}
        title="Select all matching options within the indicator limit" onClick={()=>{multi.setValues([...multi.values,...additions]);input.current?.focus();}}>Select shown</button>
      <button type="button" disabled={!multi.values.length} onClick={()=>{multi.setValues([]);input.current?.focus();}}>Clear</button>
      <button type="button" onClick={dismiss} onKeyDown={e=>{if(e.key==='Tab'&&!e.shiftKey)dismiss();}}>Done</button>
    </div>}
  </div>,host);
}
