import {lazy, Suspense, useEffect, useState} from 'react';
import {createPortal} from 'react-dom';

const LibraryDialog=lazy(async()=>({default:(await import('./MethodLibrary')).LibraryDialog}));
const marker='[data-tf-method]';

// Each detached editor has its own focus, hover state and keyboard events.
// Resolve only its compiled method key. Never inspect an input value or call its handler.
export function ContextHelp({ownerDocument:doc=document}:{ownerDocument?:Document}){
  const [id,open]=useState<string>();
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
      if(!event.repeat&&!id)open(method);
    }
    win.addEventListener('focusin',focusing,true);
    win.addEventListener('pointermove',pointing,true);
    win.addEventListener('keydown',help,true);
    return ()=>{
      win.removeEventListener('focusin',focusing,true);
      win.removeEventListener('pointermove',pointing,true);
      win.removeEventListener('keydown',help,true);
    };
  },[doc,id]);
  return id?createPortal(<Suspense fallback={null}>
    <LibraryDialog initial={{id}} close={()=>open(undefined)}/>
  </Suspense>,doc.body):null;
}
