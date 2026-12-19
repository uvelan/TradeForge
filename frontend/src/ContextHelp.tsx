import {lazy, Suspense, useEffect, useState} from 'react';
import {createPortal} from 'react-dom';

const LibraryDialog=lazy(async()=>({default:(await import('./MethodLibrary')).LibraryDialog}));
const marker='[data-tf-method]';
type Target={id:string;revision?:string};

// IDs may themselves contain slashes, for example crt.study.frames.h4/m15.
// Read the literal fragment only. It can never specify a destination or query.
export function pinned(hash:string):Target|undefined{
  const match=/^#journal\/([a-zA-Z0-9._:/-]{1,180})\/([a-f0-9]{64})$/.exec(hash);
  if(!match||match[1].startsWith('saved.'))return;
  return {id:match[1],revision:match[2]};
}

export function publicLessonHref(id:string,revision:string){
  const hash='#journal/'+id+'/'+revision;
  const ref=pinned(hash);
  return ref&&ref.id===id&&ref.revision===revision?'/'+hash:undefined;
}

// Each detached editor has its own focus, hover state and keyboard events.
// Resolve only its compiled method key. Never inspect an input value or call its handler.
export function ContextHelp({ownerDocument:doc=document,initial,onDismiss}:{
  ownerDocument?:Document;initial?:Target;onDismiss?:()=>void
}){
  const [target,open]=useState<Target|undefined>(initial);
  useEffect(()=>{
    const win=doc.defaultView;
    if(!win)return;
    let pointer=false;
    const pointing=()=>{pointer=true;};
    const focusing=()=>{pointer=false;};
    function help(event:KeyboardEvent){
      if(event.key!=='F1'){pointer=false;return;}
      if(event.ctrlKey||event.altKey||event.metaKey||event.shiftKey||event.defaultPrevented)return;
      const focus=doc.activeElement?.closest(marker);
      // A disabled control can be hovered while the previous action still has focus.
      const hover=pointer||!focus?Array.from(doc.querySelectorAll(marker+':hover')).at(-1):null;
      const method=(hover??focus)?.getAttribute('data-tf-method');
      if(!method||!/^control\.[a-zA-Z0-9_.-]+\.[a-f0-9]{16}$/.test(method))return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if(!event.repeat&&!target)open({id:method});
    }
    win.addEventListener('focusin',focusing,true);
    win.addEventListener('pointermove',pointing,true);
    win.addEventListener('keydown',help,true);
    return ()=>{
      win.removeEventListener('focusin',focusing,true);
      win.removeEventListener('pointermove',pointing,true);
      win.removeEventListener('keydown',help,true);
    };
  },[doc,target]);
  return target?createPortal(<Suspense fallback={null}>
    <LibraryDialog initial={target} close={()=>{open(undefined);onDismiss?.();}}/>
  </Suspense>,doc.body):null;
}
