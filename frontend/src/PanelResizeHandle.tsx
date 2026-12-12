import {useLayoutEffect,useRef,type KeyboardEvent,type PointerEvent} from 'react';
import type {DockablePanelId} from './workspaceLayout';

type Edge='top'|'right'|'bottom'|'left';
type CompressedTile={element:HTMLElement;id:DockablePanelId;size:number};
type Props={
  host:HTMLElement;
  container:HTMLElement;
  edge:Edge;
  neighbor?:DockablePanelId;
  stacked?:boolean;
  label:string;
  onCommit:(size:number,peerSize:number|undefined,compressed:CompressedTile[])=>void;
};

type GeometryProps=Pick<Props,'host'|'container'|'edge'|'neighbor'|'stacked'>;

function geometry({host,container,edge,neighbor,stacked}:GeometryProps) {
  const width=edge==='left'||edge==='right';
  const axis=width?'width':'height';
  const peer=neighbor?container.querySelector<HTMLElement>('[data-panel="'+neighbor+'"]'):null;
  const layout=container.closest<HTMLElement>('.terminal-layout')!;
  const start=Math.round(host.getBoundingClientRect()[axis]);
  const peerStart=peer?Math.round(peer.getBoundingClientRect()[axis]):0;
  const extent=container.getBoundingClientRect()[axis];
  const min=width?Math.min(140,Math.floor(extent*0.18)):84;
  let max=extent;
  if(peer)max=start+peerStart-min;
  else if(edge==='top'){
    const fullWidthLimit=parseFloat(container.style.getPropertyValue('--full-width-bottom-limit'));
    max=Math.min(layout.clientHeight*0.5,Number.isFinite(fullWidthLimit)?fullWidthLimit:Infinity);
  }
  else if(stacked)max=window.innerHeight*0.65;
  return {start,peerStart,peer,min,max:Math.max(min,Math.min(9999,Math.floor(max)))};
}

function beginResize(props:Props) {
  const bounds=geometry(props);
  const compressed:CompressedTile[]=[];
  if(props.edge==='left'||props.edge==='right'){
    // Flexbox may have shrunk earlier pixel preferences to fit a smaller window.
    // Start this edit from the displayed layout so the divider tracks the pointer.
    for(const element of props.container.querySelectorAll<HTMLElement>('.workspace-tile:not([hidden])')){
      if(element===props.host||element===bounds.peer)continue;
      const requested=Number(element.dataset.size);
      const size=Math.round(element.getBoundingClientRect().width);
      if(requested>size)compressed.push({element,id:element.dataset.panel as DockablePanelId,size});
    }
  }
  return {...bounds,compressed};
}

export function PanelResizeHandle(props:Props) {
  const {edge,host,container,label,stacked,neighbor,onCommit}=props;
  const vertical=edge==='left'||edge==='right';
  const sign=edge==='left'||edge==='top'?-1:1;
  const handle=useRef<HTMLDivElement>(null);
  const drag=useRef<{pointer:number;at:number;bounds:ReturnType<typeof beginResize>;value:number}|null>(null);

  function clearPreview(bounds:ReturnType<typeof beginResize>) {
    if(!vertical)host.style.removeProperty('--preview-height');
    else for(const tile of [host,bounds.peer,...bounds.compressed.map(item=>item.element)]){
      if(!tile)continue;
      delete tile.dataset.resizing;
      tile.style.removeProperty('--resize-preview');
    }
  }

  useLayoutEffect(()=>{
    const synchronize=()=>{
      if(!handle.current||!host.isConnected)return;
      const {start,min,max}=geometry({host,container,edge,neighbor,stacked});
      handle.current.setAttribute('aria-valuenow',String(start));
      handle.current.setAttribute('aria-valuemin',String(min));
      handle.current.setAttribute('aria-valuemax',String(max));
      handle.current.setAttribute('aria-valuetext',start+' pixels');
    };
    const observer=new ResizeObserver(synchronize);
    observer.observe(host);
    observer.observe(container);
    const peer=neighbor&&container.querySelector<HTMLElement>('[data-panel="'+neighbor+'"]');
    if(peer)observer.observe(peer);
    synchronize();
    return ()=>{
      observer.disconnect();
      if(drag.current){clearPreview(drag.current.bounds);drag.current=null;}
    };
  },[host,container,edge,neighbor,stacked]);

  function commit(bounds:ReturnType<typeof beginResize>,size:number) {
    onCommit(size,bounds.peer?bounds.start+bounds.peerStart-size:undefined,bounds.compressed);
  }
  function pointerDown(event:PointerEvent<HTMLDivElement>) {
    if(event.button!==0||!event.isPrimary||drag.current)return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.focus({preventScroll:true});
    event.currentTarget.setPointerCapture(event.pointerId);
    const bounds=beginResize(props);
    drag.current={pointer:event.pointerId,at:vertical?event.clientX:event.clientY,bounds,value:bounds.start};
  }
  function pointerMove(event:PointerEvent<HTMLDivElement>) {
    const active=drag.current;
    if(!active||event.pointerId!==active.pointer)return;
    const {start,min,max,peer,peerStart}=active.bounds;
    const delta=(vertical?event.clientX:event.clientY)-active.at;
    const size=Math.round(Math.max(min,Math.min(max,start+sign*delta)));
    active.value=size;
    if(!vertical)host.style.setProperty('--preview-height',size+'px');
    else {
      for(const item of active.bounds.compressed){
        item.element.dataset.resizing='';
        item.element.style.setProperty('--resize-preview',item.size+'px');
      }
      host.dataset.resizing='';
      if(peer)peer.dataset.resizing='';
      host.style.setProperty('--resize-preview',size+'px');
      peer?.style.setProperty('--resize-preview',(peerStart+start-size)+'px');
    }
  }
  function finish(event:PointerEvent<HTMLDivElement>,save:boolean) {
    const active=drag.current;
    if(!active||active.pointer!==event.pointerId)return;
    drag.current=null;
    clearPreview(active.bounds);
    if(save&&active.value!==active.bounds.start)commit(active.bounds,active.value);
    if(event.currentTarget.hasPointerCapture(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
  }
  function keyDown(event:KeyboardEvent<HTMLDivElement>) {
    const bounds=beginResize(props);
    const step=(event.shiftKey?48:16)*sign;
    let size=bounds.start;
    if(event.key==='Home')size=bounds.min;
    else if(event.key==='End')size=bounds.max;
    else if(event.key===(vertical?'ArrowRight':'ArrowDown'))size+=step;
    else if(event.key===(vertical?'ArrowLeft':'ArrowUp'))size-=step;
    else return;
    event.preventDefault();
    event.stopPropagation();
    size=Math.max(bounds.min,Math.min(bounds.max,size));
    if(size!==bounds.start)commit(bounds,size);
  }
  return <div ref={handle} className={'panel-resizer edge-'+edge} role="separator" tabIndex={0}
    aria-label={label} title={label} aria-orientation={vertical?'vertical':'horizontal'}
    onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={event=>finish(event,true)}
    onPointerCancel={event=>finish(event,false)} onLostPointerCapture={event=>finish(event,false)} onKeyDown={keyDown}/>;
}
