import {Children,createContext,useContext,useLayoutEffect,useRef,useState,type CSSProperties,type ReactNode} from 'react';
import {Maximize2,Minimize2} from 'lucide-react';
import './paneGrid.css';

type Size={width:number;height:number};
type Props={scope:string;className:string;count:number;children:ReactNode};
const Pane=createContext<{number:number;maximized:boolean;toggle:()=>void}|null>(null);
const gap=8;
const clamp=(n:number,min:number,max:number)=>Math.min(max,Math.max(min,n));

export function MaximizePane(){
  const pane=useContext(Pane);
  if(!pane)return null;
  const label=(pane.maximized?'Restore pane ':'Maximize pane ')+pane.number;
  return <button type="button" className="pane-maximize" aria-label={label}
    title={pane.maximized?'Restore layout (Esc)':label} onClick={pane.toggle}>
    {pane.maximized?<Minimize2 size={15} aria-hidden/>:<Maximize2 size={15} aria-hidden/>}
  </button>;
}

type DividerProps={vertical?:boolean;row:number;label:string;value:number;min:number;max:number;
  initial:number;scale:number;change:(value:number,save:boolean)=>void};
function Divider({vertical=false,row,label,value,min,max,initial,scale,change}:DividerProps){
  const drag=useRef<{pointer:number;at:number;start:number}|undefined>(undefined);
  function move(id:number,at:number,commit:boolean){
    const start=drag.current;
    if(!start||start.pointer!==id)return;
    if(commit)drag.current=undefined;
    change(clamp(start.start+(at-start.at)*scale,min,max),commit);
  }
  function cancel(id:number){
    if(drag.current?.pointer!==id)return;
    change(drag.current.start,false);
    drag.current=undefined;
  }
  return <div className="pane-divider" role="separator" tabIndex={0} aria-label={label}
    title={label+' · Drag to resize, double-click to reset'} aria-orientation={vertical?'vertical':'horizontal'}
    aria-valuemin={Math.round(min)} aria-valuemax={Math.round(max)} aria-valuenow={Math.round(value)}
    style={{gridRow:row,marginLeft:vertical?'calc('+value+'% - '+gap/2+'px)':undefined}}
    onPointerDown={e=>{
      if(e.button!==0||!e.isPrimary)return;
      e.preventDefault();
      e.currentTarget.focus({preventScroll:true});
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current={pointer:e.pointerId,at:vertical?e.clientX:e.clientY,start:value};
    }}
    onPointerMove={e=>move(e.pointerId,vertical?e.clientX:e.clientY,false)}
    onPointerUp={e=>move(e.pointerId,vertical?e.clientX:e.clientY,true)}
    onLostPointerCapture={e=>cancel(e.pointerId)} onPointerCancel={e=>cancel(e.pointerId)}
    onDoubleClick={()=>change(initial,true)}
    onKeyDown={e=>{
      const step=scale*(e.shiftKey?32:10);
      let next;
      if(e.key===(vertical?'ArrowLeft':'ArrowUp'))next=value-step;
      else if(e.key===(vertical?'ArrowRight':'ArrowDown'))next=value+step;
      else if(e.key==='Home')next=min;
      else if(e.key==='End')next=max;
      else if(e.key==='Enter')next=initial;
      else return;
      e.preventDefault();e.stopPropagation();change(clamp(next,min,max),true);
    }}/>;
}

function read(key:string):Record<string,number>{
  try{
    const saved=JSON.parse(localStorage.getItem(key)??'{}');
    return Object.fromEntries(Object.entries(saved).filter(([,v])=>Number.isFinite(v))) as Record<string,number>;
  }catch{return {}}
}

export function PaneGrid(props:Props){
  return <ChartGrid key={props.scope} {...props}/>;
}

function ChartGrid({scope,className,count,children}:Props){
  const ref=useRef<HTMLDivElement>(null);
  const [size,setSize]=useState<Size>({width:0,height:0});
  const [max,setMax]=useState<number|null>(null);
  const previousMax=useRef<number|null>(null);
  const bounded=size.height>0;
  const key='tradeforge.pane-sizes.'+scope;
  const [sizes,setSizes]=useState(()=>read(key));
  useLayoutEffect(()=>{
    const grid=ref.current!;
    function measure(){
      const width=grid.clientWidth;
      const height=scope==='forex-terminal'&&window.matchMedia('(min-width:801px)').matches?grid.clientHeight:0;
      setSize(old=>width===old.width&&height===old.height?old:{width,height});
    }
    measure();
    // A breakpoint changes the grid's own height. Apply that change outside observer delivery.
    let frame=0;
    const observer=new ResizeObserver(()=>{
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(measure);
    });
    observer.observe(grid);
    return ()=>{observer.disconnect();cancelAnimationFrame(frame)};
  },[scope]);
  useLayoutEffect(()=>{setMax(null)},[count]);
  useLayoutEffect(()=>{
    const target=max??previousMax.current;
    previousMax.current=max;
    if(target)ref.current?.children[target-1]?.querySelector('.pane-maximize')?.scrollIntoView({block:'nearest'});
    if(max===null)return;
    function escape(e:KeyboardEvent){
      if(e.key==='Escape'&&!e.defaultPrevented&&!document.fullscreenElement&&!document.querySelector('dialog:modal'))setMax(null);
    }
    document.addEventListener('keydown',escape);
    return ()=>document.removeEventListener('keydown',escape);
  },[max]);

  const paired=count>1&&size.width>=(scope==='history'?720:660);
  const rows=paired?Math.ceil(count/2):count;
  const layout=count+(paired?'.wide.':'.stack.');
  const handles:ReactNode[]=[];
  const vars:Record<string,string>={};
  const tracks:string[]=[];
  function adjust(axis:string){
    return (value:number,save:boolean)=>{
      const next={...sizes,[layout+axis]:value};
      setSizes(next);
      if(save)try{localStorage.setItem(key,JSON.stringify(next))}catch{/* session only */}
    };
  }
  if(paired){
    const min=31000/size.width;
    for(let r=count===3?1:0;r<rows;r++){
      const name='col'+r;
      const split=clamp(sizes[layout+name]??50,min,100-min);
      vars['--split-'+r]=split+'%';
      handles.push(<Divider key={layout+name} vertical row={2*r+1} label={rows===1?'Resize chart columns':r?'Resize bottom charts':'Resize top charts'}
        min={min} max={100-min} initial={50} value={split} scale={100/size.width} change={adjust(name)}/>);
    }
  }
  if(bounded&&paired&&rows===2){
    const available=Math.max(392,size.height-gap);
    // A short terminal can scroll when the second row reaches its usable minimum.
    const min=18000/available;
    const limit=Math.max(65,100-min);
    const split=clamp(sizes[layout+'rows']??50,min,limit);
    const top=Math.round(available*split/100);
    tracks.push(top+'px',gap+'px',Math.max(180,available-top)+'px');
    handles.push(<Divider key={layout+'rows'} row={2} label="Resize chart rows" min={min} max={limit}
      value={split} initial={50} scale={100/available} change={adjust('rows')}/>);
  }else{
    // In a stack each border sizes the plot above. The last plot uses the remaining space.
    const min=scope.startsWith('forex')?-110:-60;
    let previous=0;
    for(let r=0;r<rows;r++){
      const name='height'+r;
      const value=clamp(sizes[layout+name]??0,min,420);
      const extra=r<rows-1?value:Math.max(min,-previous);
      previous=value;
      vars['--height-'+r]=extra+'px';
      tracks.push(bounded&&!paired&&count>1?360+extra+'px':bounded?'minmax(0,1fr)':'auto');
      if(r<rows-1){
        tracks.push(gap+'px');
        handles.push(<Divider key={layout+name} row={2*r+2} label={rows===2?'Resize chart rows':'Resize pane '+(r+1)}
          min={min} max={420} initial={0} scale={1} value={value} change={adjust(name)}/>);
      }
    }
  }
  const panels=Children.toArray(children);
  return <div ref={ref} className={className+' pane-grid'} data-count={count} data-paired={paired}
    data-max={max??undefined} data-scope={scope}
    style={{...vars,gridTemplateColumns:'minmax(0,1fr)',gridTemplateRows:max===null?tracks.join(' '):'minmax(0,1fr)',gap:0} as CSSProperties}>
    {panels.map((child,i)=><Pane.Provider key={i} value={bounded&&count===1?null:{number:i+1,maximized:max===i+1,
      toggle:()=>setMax(current=>current===i+1?null:i+1)}}>{child}</Pane.Provider>)}
    {max===null&&handles}
  </div>;
}
