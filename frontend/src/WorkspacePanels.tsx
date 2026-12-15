import {Input, SelectControl} from './FormControls';
import {createContext,useCallback,useContext,useEffect,useId,useLayoutEffect,useMemo,useRef,useState,type CSSProperties,type PointerEvent as ReactPointerEvent,type ReactNode} from 'react';
import {PanelResizeHandle} from './PanelResizeHandle';
import {createPortal} from 'react-dom';
import {ChevronDown,ChevronUp,Minus,PanelsTopLeft,PanelLeft,PanelRight,RotateCcw,X} from 'lucide-react';
import {useWorkspacePreference} from './useWorkspacePreference';
import {clampDockWidth,getDockBounds,defaultPosition,dockablePanels,validPanelPixels,type DockablePanelId,type PanelPosition,stepDockWidthForKey,workspacePanels,type DockSide} from './workspaceLayout';

type Panel = keyof typeof workspacePanels;

const DOCK_WIDTH_KEY = 'tradeforge.workspace.dock-width';

function readStoredDockWidth(): string {
  try {
    return localStorage.getItem(DOCK_WIDTH_KEY) ?? 'auto';
  } catch {
    return 'auto';
  }
}

function writeStoredDockWidth(value: string) {
  try {
    if (value === 'auto') localStorage.removeItem(DOCK_WIDTH_KEY);
    else localStorage.setItem(DOCK_WIDTH_KEY, value);
  } catch {}
}

type WorkspaceDockContextValue = {
  dockSide: DockSide;
  collapsed: boolean;
  inspectorAlone: boolean;
  clampedWidth: number;
  bounds: { min: number; max: number; defaultWidth: number };
  dragging: boolean;
  setDragging: (active: boolean) => void;
  setDockWidthPx: (width: number) => void;
  stepWidthByKey: (key: string, shiftKey: boolean) => boolean;
  containerWidth: number;
};

const WorkspaceDockContext = createContext<WorkspaceDockContextValue | null>(null);

function usePanel(id:Panel) {
  const {label,sizes} = workspacePanels[id];
  const [size,setSize] = useWorkspacePreference('panel-'+id+'-size','auto',dockablePanels.some(panel=>panel===id)?validPanelPixels:['auto', ...sizes]);
  const [height,setHeight]=useWorkspacePreference<string>('panel-'+id+'-height','auto',validPanelPixels);
  const [state,setState] = useWorkspacePreference('panel-'+id,'shown',['shown','collapsed','minimized']);
  const [position,setPosition]=useWorkspacePreference<PanelPosition>('panel-'+id+'-position',defaultPosition(id),['bottom','side']);
  return {id,label,sizes,height,setHeight,size,setSize,state,setState,position,setPosition};
}

const PanelContext=createContext<Record<Panel,ReturnType<typeof usePanel>>|null>(null);

export function PanelActions({id,title}:{id:Panel;title?:string}) {
  const panel=useContext(PanelContext)![id];
  function hide(state:'minimized'|'collapsed') {
    panel.setState(state);
    requestAnimationFrame(()=>{
      const restore=document.getElementById('restore-panel-'+id);
      (restore??document.querySelector<HTMLElement>('#terminal-layout-slot .layout-trigger'))?.focus({preventScroll:true});
    });
  }
  return <div className="panel-actions">{title&&<h2>{title}</h2>}
    <button type="button" aria-label={'Minimize '+panel.label} title={'Minimize '+panel.label} onClick={()=>hide('minimized')}><Minus size={14}/></button>
    <button type="button" aria-label={'Close '+panel.label} title={'Close '+panel.label} onClick={()=>hide('collapsed')}><X size={14}/></button>
  </div>;
}

type DockHosts={stacked:boolean;side:HTMLDivElement|null;bottom:HTMLDivElement|null};
const DockHostsContext=createContext<DockHosts>({side:null,bottom:null,stacked:false});

export function PanelDeck({children}:{children:ReactNode}) {
  const [side,setSide]=useState<HTMLDivElement|null>(null);
  const [bottom,setBottom]=useState<HTMLDivElement|null>(null);
  const panels=useContext(PanelContext)!;
  const {dockSide,collapsed}=useContext(WorkspaceDockContext)!;
  const [stacked,setStacked]=useState(()=>window.matchMedia('(max-width:800px)').matches);
  useEffect(()=>{
    const query=window.matchMedia('(max-width:800px)');
    const update=()=>setStacked(query.matches);
    update();
    query.addEventListener('change',update);
    return ()=>query.removeEventListener('change',update);
  },[]);
  const bottomIds=dockablePanels.filter(id=>panels[id].position==='bottom'&&panels[id].state==='shown').join(',');
  useLayoutEffect(()=>{
    const layout=bottom?.parentElement;
    const chart=layout?.querySelector<HTMLElement>('.terminal-chart-zone');
    if(stacked||!layout||!chart||!bottom||!side||!bottomIds)return;
    const tiles=Array.from(bottom.children);
    const reserveSpace=()=>{
      const row=bottom.getBoundingClientRect();
      if(!row.width)return;
      if(collapsed){
        // The chart now spans every tile. Leave room for its tools, axis and candles.
        const gap=parseFloat(getComputedStyle(layout).rowGap);
        const available=row.bottom-chart.getBoundingClientRect().top-gap;
        const limit=Math.max(row.height,Math.floor(available-380));
        bottom.style.setProperty('--full-width-bottom-limit',limit+'px');
      }
      const boxes=tiles.map(tile=>tile.getBoundingClientRect()).filter(box=>box.width>0);
      // Each upper pane needs clearance for the tallest tile directly beneath it.
      function inset(pane:Element){
        const bounds=pane.getBoundingClientRect();
        const heights=boxes.filter(box=>box.left<bounds.right&&box.right>bounds.left).map(box=>box.height);
        return Math.max(0,...heights)-row.height;
      }
      layout.style.setProperty('--chart-bottom-inset',inset(chart)+'px');
      layout.style.setProperty('--side-bottom-inset',inset(side)+'px');
    };
    // Adjust the panes on the next frame, after the browser delivers size notifications.
    let frame=0;
    const observer=new ResizeObserver(()=>{
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(reserveSpace);
    });
    for(const element of [bottom,chart,side,...tiles])observer.observe(element);
    reserveSpace();
    return ()=>{
      observer.disconnect();
      cancelAnimationFrame(frame);
      bottom.style.removeProperty('--full-width-bottom-limit');
      layout.style.removeProperty('--chart-bottom-inset');
      layout.style.removeProperty('--side-bottom-inset');
    };
  },[stacked,side,bottom,bottomIds,dockSide,collapsed]);
  const minimized=Object.values(panels).filter(panel=>panel.state==='minimized');
  return <DockHostsContext.Provider value={{side,bottom,stacked}}>
    <div className="workspace-side-panels" ref={setSide}/>
    <div className="workspace-bottom-panels" ref={setBottom}/>
    {children}
    {minimized.length>0&&<div className="workspace-minimized" role="group" aria-label="Minimized panels">
      {minimized.map(panel=><button type="button" key={panel.id} id={'restore-panel-'+panel.id} aria-label={'Restore '+panel.label} onClick={()=>{
        panel.setState('shown');
        requestAnimationFrame(()=>document.querySelector<HTMLElement>('[aria-label="Minimize '+panel.label+'"]')?.focus({preventScroll:true}));
      }}><ChevronUp size={14}/>{panel.label}</button>)}
    </div>}
  </DockHostsContext.Provider>;
}

export function DockPanel({id,title,expanded=false,children}:{id:DockablePanelId;title?:string;expanded?:boolean;children:ReactNode}) {
  const panels=useContext(PanelContext)!;
  const panel=panels[id];
  const docks=useContext(DockHostsContext);
  const dock=useContext(WorkspaceDockContext)!;
  const target=docks[panel.position];
  const siblings=dockablePanels.filter(key=>panels[key].position===panel.position&&panels[key].state==='shown');
  const index=siblings.indexOf(id);
  const horizontal=!docks.stacked&&panel.position==='bottom';
  const alignWithSide=horizontal&&!dock.collapsed&&siblings.length>1&&index===(dock.dockSide==='left'?0:siblings.length-1);
  const neighbor=siblings[index+1]??siblings[index-1];
  const widthEdge=neighbor&&neighbor===siblings[index-1]?'left':'right';
  const {state,setState}=panel;
  useLayoutEffect(()=>{
    if(expanded&&state!=='shown')setState('shown');
  },[expanded,state,setState]);
  // Move the same host so docking preserves forms, subscriptions and replay controls.
  const [host]=useState(()=>document.createElement('section'));
  useLayoutEffect(()=>{
    if(!target)return;
    // Match keyboard traversal to the visual order, including after a panel moves.
    const index=dockablePanels.indexOf(id);
    host.dataset.panel=id;
    const next=Array.from(target.children).find(el=>dockablePanels.indexOf((el as HTMLElement).dataset.panel as DockablePanelId)>index);
    target.insertBefore(host,next??null);
    return ()=>host.remove();
  },[host,target,id]);
  useLayoutEffect(()=>{
    host.className='workspace-tile tile-'+id;
    host.setAttribute('aria-label',panel.label+' panel');
    host.hidden=panel.state!=='shown'&&!expanded;
    host.dataset.size=panel.size;
    host.toggleAttribute('data-align-with-side',alignWithSide);
    host.dataset.height=panel.height;
    if(panel.height==='auto')host.style.removeProperty('--tile-height');
    else host.style.setProperty('--tile-height',panel.height+'px');
    host.style.setProperty('--tile-size',panel.size==='auto'?'0px':panel.size+'px');
  },[host,id,panel.label,panel.size,panel.height,panel.state,expanded,alignWithSide]);
  return createPortal(<><PanelActions id={id} title={title??panel.label}/>{children}
    {target&&state==='shown'&&<>
      {horizontal&&<PanelResizeHandle host={host} container={target} edge={widthEdge} neighbor={neighbor}
        label={'Resize '+panel.label+' width'} onCommit={(size,peerSize,compressed)=>{
          for(const tile of compressed)panels[tile.id].setSize(String(tile.size));
          panel.setSize(String(size));
          if(neighbor&&peerSize!==undefined)panels[neighbor].setSize(String(peerSize));
        }}/>}
      <PanelResizeHandle host={host} container={target} edge={horizontal?'top':'bottom'} stacked={docks.stacked}
        label={'Resize '+panel.label+' height'} onCommit={size=>panel.setHeight(String(size))}/>
    </>}
  </>,host);
}

function PanelControls({items,dockControls}:{
  items:ReturnType<typeof usePanel>[];
  dockControls?:{
    dockSide:DockSide;
    inspectorAlone:boolean;
    setDockSide:(side:DockSide)=>void;
    resetLayout:()=>void;
    onPresetSize:(value:string)=>void;
  };
}) {
  const [host,setHost]=useState<HTMLElement|null>(null);
  const menu=useRef<HTMLDetailsElement>(null);
  useEffect(()=>{if(dockControls)setHost(document.getElementById('terminal-layout-slot'));},[Boolean(dockControls)]);
  const popoverId=useId();
  const [open,setOpen]=useState(false);
  const trigger=useRef<HTMLButtonElement>(null);
  const popover=useRef<HTMLDivElement>(null);
  const sizeSelect=(item:ReturnType<typeof usePanel>)=><SelectControl aria-label={item.label+' size'} value={item.size}
    onChange={event=>{
      const value=event.target.value;
      item.setSize(value);
      if(dockControls&&item.position==='side'&&dockablePanels.some(id=>id===item.id))dockControls.onPresetSize(value);
    }}>
    <option value="auto">Automatic</option>{item.size!=='auto'&&!item.sizes.includes(item.size)&&<option value={item.size}>{item.size} px</option>}{item.sizes.map(size=><option key={size} value={size}>{size} px</option>)}
  </SelectControl>;
  if(!dockControls)return <div className="workspace-panel-bar" onKeyDown={event=>{
    if(event.key==='Escape'&&menu.current?.open){menu.current.open=false;menu.current.querySelector('summary')?.focus();event.stopPropagation();}
  }}>
    <details ref={menu} className="workspace-panel-options"><summary>Panel settings</summary>
      <div>{items.map(item=><fieldset key={item.id}>
        <legend>{item.label}</legend><label><Input type="checkbox" aria-label={'Show '+item.label}
          checked={item.state==='shown'} onChange={e=>item.setState(e.target.checked?'shown':'collapsed')}/> Show</label>
        <label>Size {sizeSelect(item)}</label>
      </fieldset>)}</div>
    </details>
  </div>;
  if(!host)return null;
  return createPortal(<>
    <button type="button" className="layout-trigger" title="Layout" ref={trigger} popoverTarget={popoverId} aria-haspopup="dialog" aria-expanded={open}>
      <PanelsTopLeft size={15} aria-hidden="true"/>Layout<ChevronDown size={13} aria-hidden="true"/>
    </button>
    <div id={popoverId} ref={popover} className="layout-popover" popover="auto" role={open?'dialog':undefined}
      aria-label="Workspace layout" onToggle={e=>setOpen(e.currentTarget.matches(':popover-open'))}>
      <header className="layout-heading"><h2>Workspace layout</h2>
        <button type="button" className="layout-close" aria-label="Close layout" onClick={()=>{
          popover.current?.hidePopover();
          trigger.current?.focus();
        }}><X size={17} aria-hidden="true"/></button>
      </header>
      <div className="layout-body">
        <div className="layout-columns" aria-hidden="true"><span>Panels</span><span>Position</span><span>Size</span></div>
        {items.map(item=><fieldset key={item.id} className="layout-row" aria-label={item.label}>
          <label><Input className="tf-switch" type="checkbox" aria-label={'Show '+item.label} checked={item.state!=='collapsed'}
            onChange={e=>item.setState(e.target.checked?'shown':'collapsed')}/>{item.label}</label>
          {dockablePanels.some(id=>id===item.id)?<div className="layout-size"><SelectControl aria-label={item.label+' position'} value={item.position} onChange={e=>item.setPosition(e.target.value as PanelPosition)}><option value="side">Side</option><option value="bottom">Bottom</option></SelectControl></div>:<span className="fixed-position">Chart</span>}
          <div className="layout-size">{sizeSelect(item)}</div>
        </fieldset>)}
        <div className="layout-dock"><span>Side dock</span>
          <div role="group" aria-label="Side dock placement">
            <button type="button" aria-label={dockControls.inspectorAlone?'Dock inspector left':'Dock panels left'} aria-pressed={dockControls.dockSide==='left'}
              onClick={()=>dockControls.setDockSide('left')}><PanelLeft size={14}/>Left</button>
            <button type="button" aria-label={dockControls.inspectorAlone?'Dock inspector right':'Dock panels right'} aria-pressed={dockControls.dockSide==='right'}
              onClick={()=>dockControls.setDockSide('right')}><PanelRight size={14}/>Right</button>
          </div>
        </div>
      </div>
      <footer><button type="button" className="layout-reset" onClick={dockControls.resetLayout}><RotateCcw size={13}/>Reset layout</button></footer>
    </div>
  </>,host);
}

export function WorkspaceSplitter() {
  const dock = useContext(WorkspaceDockContext);
  const dragOrigin = useRef<{ pointerId: number; startX: number; startWidth: number } | null>(null);
  if (!dock || dock.collapsed) return null;

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !dock) return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragOrigin.current = { pointerId: event.pointerId, startX: event.clientX, startWidth: dock.clampedWidth };
    dock.setDragging(true);
  }

  function onPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const origin = dragOrigin.current;
    if (!origin || origin.pointerId !== event.pointerId || !dock) return;
    const dx = event.clientX - origin.startX;
    const nextWidth = origin.startWidth + (dock.dockSide === 'right' ? -dx : dx);
    dock.setDockWidthPx(nextWidth);
  }

  function endDrag(event: ReactPointerEvent<HTMLDivElement>) {
    const origin = dragOrigin.current;
    if (!origin || origin.pointerId !== event.pointerId || !dock) return;
    dragOrigin.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    dock.setDragging(false);
  }

  return <div
    className={'workspace-splitter' + (dock.dragging ? ' dragging' : '')}
    role="separator"
    aria-orientation="vertical"
    aria-label={dock.inspectorAlone?'Resize inspector panel':'Resize side dock'}
    aria-valuemin={dock.bounds.min}
    aria-valuemax={dock.bounds.max}
    aria-valuenow={dock.clampedWidth}
    tabIndex={0}
    title="Drag or use Left/Right arrow keys to resize the side dock"
    onPointerDown={onPointerDown}
    onPointerMove={onPointerMove}
    onPointerUp={endDrag}
    onPointerCancel={endDrag}
    onKeyDown={event => {
      if (!dock.stepWidthByKey(event.key, event.shiftKey)) return;
      event.preventDefault();
      event.stopPropagation();
    }}
  />;
}

export function WorkspacePanels({children,inspectorOnly=false}:{children:ReactNode;inspectorOnly?:boolean}) {
  const watch=usePanel('watchlist'), toolbar=usePanel('toolbar'), inspector=usePanel('inspector'), tools=usePanel('tools');
  const sessions=usePanel('sessions'), replay=usePanel('replay'), indicators=usePanel('indicators');
  const panels={watchlist:watch,toolbar,inspector,tools,sessions,replay,indicators};
  const [dockSide, setDockSide] = useWorkspacePreference<DockSide>('dock-side', 'right', ['right', 'left']);
  const [rowHeight,setRowHeight]=useWorkspacePreference<string>('bottom-row-height','auto',validPanelPixels);
  const [rawDockWidth, setRawDockWidth] = useState<string>(readStoredDockWidth);
  const [dragging, setDragging] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState<number>(() =>
    typeof window !== 'undefined' ? window.innerWidth : 1280,
  );

  useEffect(() => {
    const measure = () => {
      const w = rootRef.current?.clientWidth ?? window.innerWidth;
      if (w > 0) setContainerWidth(w);
    };
    measure();
    window.addEventListener('resize', measure);
    const observer = typeof ResizeObserver !== 'undefined' && rootRef.current
      ? new ResizeObserver(measure) : undefined;
    if (observer && rootRef.current) observer.observe(rootRef.current);
    return () => {
      window.removeEventListener('resize', measure);
      observer?.disconnect();
    };
  }, []);

  const setDockWidthPx = useCallback((width: number) => {
    const next = String(clampDockWidth(width, containerWidth));
    setRawDockWidth(next);
    writeStoredDockWidth(next);
  }, [containerWidth]);

  const effectiveSourceWidth = rawDockWidth !== 'auto'
    ? rawDockWidth
    : inspector.position==='side'?inspector.size:'auto';
  const bounds = useMemo(() => getDockBounds(containerWidth), [containerWidth]);
  const clampedWidth = useMemo(
    () => clampDockWidth(effectiveSourceWidth, containerWidth),
    [effectiveSourceWidth, containerWidth],
  );

  const stepWidthByKey = useCallback((key: string, shiftKey: boolean) => {
    const next = stepDockWidthForKey(key, shiftKey, clampedWidth, dockSide, containerWidth);
    if (next === undefined) return false;
    setDockWidthPx(next);
    return true;
  }, [clampedWidth, dockSide, containerWidth, setDockWidthPx]);

  const items=inspectorOnly?[inspector]:[watch,sessions,replay,indicators,inspector,toolbar,tools];
  const shownDockPanels=dockablePanels.filter(id=>panels[id].state==='shown');
  const sidePanels=shownDockPanels.filter(id=>panels[id].position==='side');
  const collapsed=sidePanels.length===0;
  const inspectorAlone=sidePanels.length===1&&sidePanels[0]==='inspector';

  const resetLayout = useCallback(() => {
    for (const panel of items) {
      panel.setSize('auto');
      panel.setHeight('auto');
      panel.setState('shown');
      panel.setPosition(defaultPosition(panel.id));
    }
    setRowHeight('auto');
    setDockSide('right');
    setRawDockWidth('auto');
    writeStoredDockWidth('auto');
  }, [items, setDockSide]);

  const dockValue = useMemo<WorkspaceDockContextValue>(() => ({
    dockSide,
    collapsed,
    inspectorAlone,
    clampedWidth,
    bounds,
    dragging,
    setDragging,
    setDockWidthPx,
    stepWidthByKey,
    containerWidth,
  }), [dockSide, collapsed, inspectorAlone, clampedWidth, bounds, dragging, setDockWidthPx, stepWidthByKey, containerWidth]);

  const style={
    ...Object.fromEntries(items.filter(p=>p.size!=='auto').map(p=>['--panel-'+p.id,p.size+'px'])),
    '--side-panel-count':Math.max(1,sidePanels.length),
    // Older layouts saved one height for the bottom row. Use it until a panel is resized.
    ...(rowHeight!=='auto'?{'--legacy-bottom-height':rowHeight+'px'}:{}),
    '--panel-dock-width': `${clampedWidth}px`,
  } as CSSProperties;

  return <WorkspaceDockContext.Provider value={dockValue}><PanelContext.Provider value={panels}>
    <div
      ref={rootRef}
      className={['panel-workspace',...items.filter(p=>p.state!=='shown').map(p=>'hide-'+p.id),collapsed?'empty-side':'',shownDockPanels.length===sidePanels.length?'empty-bottom':''].join(' ')}
      data-dock-side={dockSide}
      style={style}
    >
      <PanelControls
        items={items}
        dockControls={inspectorOnly ? undefined : {
          dockSide,
          inspectorAlone,
          setDockSide,
          resetLayout,
          onPresetSize: (value: string) => {
            setRawDockWidth(value);
            writeStoredDockWidth(value);
          },
        }}
      />
      {children}
    </div>
  </PanelContext.Provider></WorkspaceDockContext.Provider>;
}
