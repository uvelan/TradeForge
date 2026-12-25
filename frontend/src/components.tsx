import {ModePicker,PricePlot,usePriceMode} from './PriceView';
import {chartTheme} from './chartTheme';
import {smtTime} from './smtClock';
import {Input, SelectControl, Textarea} from './FormControls';
import {FvgLayer} from './FvgLayer';
import {ChartOverlayEvidence,type ChartAnnotation} from './ChartOverlayEvidence';
import {useEffect,useId,useLayoutEffect,useMemo,useRef,useState,type KeyboardEvent as ReactKeyboardEvent} from 'react';
import {CandlestickSeries,LineSeries,createChart,createSeriesMarkers,CrosshairMode,LineStyle,LineType,MismatchDirection, type MouseEventParams, type IChartApi, type ISeriesApi, type IPriceLine, type SeriesMarker, type UTCTimestamp} from 'lightweight-charts';
import type { IndicatorResult } from './indicators';
import { comparisonLabels, type SmtEvent } from './smt';
import {useCandleColors} from './candleColors';
import {chartTimeOptions,useTimezone} from './timezone';
import {ArrowDownRight,ArrowUpRight,Camera,Check,Copy,FileCheck2,LoaderCircle,Maximize,Minimize,SkipForward,TriangleAlert} from 'lucide-react';
import {normalizeCandles,syncCandleMap,syncCandlestickSeries} from './candleSeriesSync';
import {frameMinutes,type Candle,type Timeframe} from './types';
import type {ChartLink} from './ChartLink';
import {DrawingLayer,tools as drawingTools,type Anchor,type Drawing} from './Drawings';
import {installPlacement,type DrawPoint,type PlacementDrag} from './drawingPlacement';
import {distanceToStroke,sameAnchors,transformDrawing} from './drawingGeometry';

function eventCaption(value:string){
  if(value==='CHOCH')return 'CHoCH';
  if(value==='BOS')return value;
  return value.toLowerCase().replaceAll('_',' ');
}

export function Badge({children,tone='neutral'}:{children:React.ReactNode;tone?:'neutral'|'green'|'red'|'amber'|'blue'}) {return <span className={`badge badge-${tone}`}>{children}</span>}
export function SectionTitle({eyebrow,title,action}:{eyebrow?:string;title:string;action?:React.ReactNode}){return <div className="section-title"><div>{eyebrow&&<span className="eyebrow">{eyebrow}</span>}<h2>{title}</h2></div>{action}</div>}
export function Card({children,className=''}:{children:React.ReactNode;className?:string}){return <div className={'card '+className}>{children}</div>}
export function Metric({title,value,change,icon}:{title:string;value:string;change?:string;icon?:React.ReactNode}) {return <div className="metric card"><div className="metric-top"><span>{title}</span>{icon&&<div className="metric-icon">{icon}</div>}</div><div className="metric-number">{value}</div><div className="metric-bottom">{change?<span className="subtle">{change}</span>:<span className="muted">Real records only · no estimates</span>}</div></div>}
export function Empty({icon,title,body}:{icon?:React.ReactNode;title:string;body:string}){return <div className="empty-state">{icon&&<div className="empty-icon">{icon}</div>}<strong>{title}</strong><p>{body}</p></div>}
export function Spinner(){return <LoaderCircle className="spinning" size={19}/>}
export function Notice({children,tone='amber'}:{children:React.ReactNode;tone?:'amber'|'blue'|'red'}){return <div className={`notice notice-${tone}`} role={tone==='red'?'alert':undefined}><TriangleAlert size={17}/><span>{children}</span></div>}
export function Select({value,onChange,options,keywords,label,disabled}:{value:string;onChange:(s:string)=>void;options:string[];keywords?:ReadonlyMap<string,string>;label?:string;disabled?:boolean}){return <div className="select-wrap"><SelectControl aria-label={label} value={value} disabled={disabled} onChange={e=>onChange(e.target.value)}>{options.map(o=><option key={o} value={o} data-keywords={keywords?.get(o)}>{o === "DEMO" ? "DEMO (synthetic)" : o === "BINANCE_SPOT" ? "Binance Spot" : o === "YAHOO" ? "Yahoo Finance" : o}</option>)}</SelectControl></div>}
export function PriceChange({value}:{value:number}){return <span className={value>=0?'positive':'negative'}>{value>=0?<ArrowUpRight size={14}/>:<ArrowDownRight size={14}/>} {value>=0?'+':''}{value.toFixed(2)}%</span>}

export type ChartLevel = {id:string; price:number; label?:string; color?:string};
export type ComparisonPlacement = 'Overlay' | 'New pane';

export function CandleChart({candles,unconfirmed=false,brokerClock=false,active=true,height=340,levels=[],drawMode=false,onAddLevel,showSnapshot=false,showDataLegend=false,startLegendCollapsed=false,drawingPrompt,symbol='EURUSD',precision=5,indicators,comparison,timeframe,focus,link,linkId,drawings,onAnchor,resolvePlacementAnchor,placementDraft,placementInteraction,placementDrag,requirePlacementCandle,onPlacementPreview,onDrawingSelect,directEdit,onSmtSelect,captureButtonRef,onSaveSnapshot,snapshotDisabled,savingSnapshot,snapshotStatus,replayCandleTime,onReplayCandleSelect,onFocusPane,onSetTimeframe}:{
  candles:Candle[];unconfirmed?:boolean;brokerClock?:boolean;active?:boolean;height?:number;levels?:ChartLevel[];drawMode?:boolean;
  onAddLevel?:(price:number)=>void;showSnapshot?:boolean;showDataLegend?:boolean;startLegendCollapsed?:boolean;symbol?:string;precision?:number;indicators?:IndicatorResult[]
  timeframe?: string;
  drawingPrompt?: string;
  focus?: {epoch:number;sequence:number};
  replayCandleTime?:number;
  onReplayCandleSelect?:(time:number)=>void;
  onFocusPane?:()=>void;
  onSetTimeframe?:(timeframe:Timeframe)=>void;
  link?:ChartLink; linkId?:string;
  drawings?:Drawing[]; onAnchor?:(anchors:Anchor[])=>void;
  resolvePlacementAnchor?:(bar:Candle,price:number)=>Anchor;
  placementDraft?:DrawingLayer['preview']; placementInteraction?:object;
  placementDrag?:PlacementDrag; requirePlacementCandle?:boolean;
  onPlacementPreview?:(anchors:Anchor[])=>DrawingLayer['preview']; onDrawingSelect?:(id:string)=>void;
  directEdit?:{selected:string;enabled:boolean;revision?:number;snap:boolean;save:(item:Drawing,anchors:Anchor[])=>void}; onSmtSelect?:(event:SmtEvent)=>void; captureButtonRef?:React.Ref<HTMLButtonElement>; onSaveSnapshot?:(png:string)=>Promise<void>; snapshotDisabled?:boolean; savingSnapshot?:boolean; snapshotStatus?:string;
  comparison?: {symbol:string; candles:Candle[]; precision:number; placement:ComparisonPlacement;
    onPlacementChange:(placement:ComparisonPlacement)=>void; fixedPlacement?:boolean; smt?:SmtEvent[]; smtMode?:'Auto'|'Manual'; smtWindowOnly?:boolean}
}){
  const priceMode=usePriceMode('fx.'+(linkId??'main')+'.'+symbol);
  const alternate=(priceMode.prefs.mode==='Renko'||priceMode.prefs.mode==='Point & Figure')&&!drawMode;
  const asLine=priceMode.prefs.mode==='Line';
  const priceLine=useRef<ISeriesApi<'Line'>|null>(null);
  const element=useRef<HTMLDivElement>(null);
  const chartActive=useRef(active);
  chartActive.current=active;
  const pointerGuide=useRef<HTMLDivElement>(null);
  const drawingPromptId=useId();
  const keyboardPlacement=drawMode&&Boolean(onAnchor);
  const keyboardInput=useRef<{focus:()=>void;clear:()=>void;key:(event:ReactKeyboardEvent<HTMLDivElement>)=>void}>(undefined);
  const [keyboardTarget,setKeyboardTarget]=useState<Anchor&{x:number;y:number}>();
  const replayGuide=useRef<HTMLDivElement>(null);
  const replayGuideTime=useRef(replayCandleTime);
  replayGuideTime.current=replayCandleTime;
  const replaySelection=useRef(onReplayCandleSelect);
  replaySelection.current=onReplayCandleSelect;
  const focusPaneRef=useRef(onFocusPane);
  focusPaneRef.current=onFocusPane;
  const setTimeframeRef=useRef(onSetTimeframe);
  setTimeframeRef.current=onSetTimeframe;
  const surface=useRef<HTMLDivElement>(null);
  const [fullscreen,setFullscreen]=useState(false);
  const [legendChoices,setLegendChoices]=useState<Partial<Record<"single"|"compact",boolean>>>({});
  const [narrowPlot,setNarrowPlot]=useState(false);
  const legendMode=startLegendCollapsed||narrowPlot?'compact':'single';
  const legendOpen=legendChoices[legendMode]??(legendMode==='single'||fullscreen);
  const legendId=useId();
  const [annotations,setAnnotations]=useState<ChartAnnotation[]>([]);
  const [hoveredMark,setHoveredMark]=useState<string>();
  const lineLabels=useRef(new WeakMap<object,string>());
  const smtConnectors=useRef<{line:ISeriesApi<'Line'>;pivots:SmtEvent['primary'];label:string}[]>([]);
  const [localSnapshotStatus,setLocalSnapshotStatus]=useState("");
  const [copyStatus,setCopyStatus]=useState('');
  const [copying,setCopying]=useState(false);
  useEffect(()=>{
    if(!copyStatus)return;
    const timer=window.setTimeout(()=>setCopyStatus(''),5000);
    return ()=>window.clearTimeout(timer);
  },[copyStatus]);
  const [localSavingSnapshot,setLocalSavingSnapshot]=useState(false);
  const controlledSnapshot=savingSnapshot!==undefined;
  const captureStatus=controlledSnapshot?snapshotStatus:localSnapshotStatus;
  const [fullscreenError,setFullscreenError]=useState("");
  const [cursorTime,setCursorTime]=useState<number>();
  const [missingLinkedTime,setMissingLinkedTime]=useState<number>();
  const linkedBars=useRef(new Map<number,Candle>());
  useEffect(()=>{
    const update=()=>setFullscreen(document.fullscreenElement===surface.current);
    document.addEventListener("fullscreenchange",update);
    return ()=>document.removeEventListener("fullscreenchange",update);
  },[]);
  useLayoutEffect(()=>{
    if(!active&&surface.current&&document.fullscreenElement===surface.current)void document.exitFullscreen().catch(()=>{});
  },[active]);
  async function toggleFullscreen(){
    const target=surface.current;
    if(!target)return;
    setFullscreenError("");
    try{
      if(document.fullscreenElement===target) await document.exitFullscreen();
      else await target.requestFullscreen();
    }catch{
      setFullscreenError("Fullscreen is unavailable in this browser window.");
    }
  }
  const {zone}=useTimezone();
  const {up,down,comparisonUp,comparisonDown}=useCandleColors();
  const chartRef=useRef<IChartApi|null>(null);
  const seriesRef=useRef<ISeriesApi<'Candlestick'>|null>(null);
  const comparisonRef=useRef<ISeriesApi<'Candlestick'>|null>(null);
  const committedPrimary=useRef<Candle[]>([]);
  const committedComparison=useRef<Candle[]>([]);
  const linesRef=useRef<IPriceLine[]>([]);
  const didFit=useRef(false);
  const clickHandler=useRef(onAddLevel);
  const anchorHandler=useRef(onAnchor);
  const resolveAnchor=useRef(resolvePlacementAnchor);
  resolveAnchor.current=resolvePlacementAnchor;
  const previewHandler=useRef(onPlacementPreview);
  previewHandler.current=onPlacementPreview;
  const draft=useRef(placementDraft);
  draft.current=placementDraft;
  const drag=useRef(placementDrag);
  drag.current=placementDrag;
  const needsCandle=useRef(requirePlacementCandle);
  needsCandle.current=requirePlacementCandle;
  const placementReset=useRef<(()=>void)|undefined>(undefined);
  const editReset=useRef<(()=>void)|undefined>(undefined);
  const editing=useRef(directEdit);
  editing.current=directEdit;
  const drawingSelection=useRef(onDrawingSelect);
  drawingSelection.current=onDrawingSelect;
  const markerSelection=useRef(onSmtSelect);
  markerSelection.current=onSmtSelect;
  const markerEvents=useRef<SmtEvent[]>([]);
  const smtEvents=comparison?.smt;
  const smtCandidateCount=smtEvents?.filter(event=>event.status==="SMT_CANDIDATE").length??0;
  markerEvents.current=smtEvents??[];
  anchorHandler.current=onAnchor;
  const fvgLayer=useRef<FvgLayer|null>(null);
  const paintLayer=useRef<DrawingLayer|null>(null);
  const drawing=useRef(drawMode);
  clickHandler.current=onAddLevel;
  drawing.current=drawMode;
  function updateReplayGuide(){
    const chart=chartRef.current;
    const guide=replayGuide.current;
    const time=replayGuideTime.current;
    if(!chart||!guide||time===undefined)return;
    const scale=chart.timeScale();
    const x=scale.timeToCoordinate(time as UTCTimestamp);
    guide.hidden=x===null||x<0||x>=scale.width();
    if(x!==null){
      // The comparison's left axis is mounted asynchronously. The primary right axis
      // and time scale already define the plot's right edge during viewport updates.
      guide.style.right=`${chart.priceScale('right').width()+scale.width()-x}px`;
      guide.style.bottom=`${scale.height()}px`;
    }
  }
  function showRecentCandles(rows: Candle[]){
    const scale=chartRef.current?.timeScale();
    if(!scale||!rows.length)return;
    const count=Math.max(12,Math.min(65,Math.floor(scale.width()/11)));
    const start=scale.timeToIndex(rows[Math.max(0,rows.length-count)].time as UTCTimestamp);
    const end=scale.timeToIndex(rows[rows.length-1].time as UTCTimestamp);
    if(start!==null&&end!==null)scale.setVisibleLogicalRange({from:start-0.5,to:end+3});
  }
  useEffect(()=>{
    if(!element.current)return;
    const chart=createChart(element.current,{width:Math.max(1,element.current.clientWidth),height:Math.max(1,element.current.clientHeight),
      ...chartTheme(element.current),
      crosshair:{mode:CrosshairMode.Normal,vertLine:{visible:false,labelBackgroundColor:'#172536'},
        horzLine:{color:'#3b5774',labelBackgroundColor:'#172536'}},
      rightPriceScale:{borderColor:'#1c2c3d',scaleMargins:{top:.10,bottom:.12}},
      timeScale:{borderColor:'#1c2c3d',timeVisible:true,secondsVisible:false,rightOffset:3,lockVisibleTimeRangeOnResize:true},
      handleScale:{mouseWheel:true,pinch:true,axisPressedMouseMove:true},
      handleScroll:{mouseWheel:true,pressedMouseMove:true,horzTouchDrag:true,vertTouchDrag:true}});
    chartRef.current=chart;
    const series=chart.addSeries(CandlestickSeries,{upColor:'#2cd8ae',downColor:'#ea6a80',borderVisible:false,
      wickUpColor:'#43dab5',wickDownColor:'#e87d90',priceFormat:{type:'price',precision,minMove:10**-precision}});
    seriesRef.current=series;
    const toolLayer=new DrawingLayer(chart,series,()=>committedPrimary.current,(frameMinutes[timeframe as Timeframe]??0)*60);
    paintLayer.current=toolLayer;
    fvgLayer.current=new FvgLayer(chart,series);
    series.attachPrimitive(fvgLayer.current);
    series.attachPrimitive(toolLayer);
    if(drawing.current)toolLayer.showPreview(draft.current);
    else toolLayer.select(editing.current?.selected??'');
    const release=link&&linkId?link.register(linkId,{chart,series,bars:()=>linkedBars.current,missing:setMissingLinkedTime,
      linkedTime:setCursorTime,fit:()=>chart.timeScale().fitContent(),setTimeframe:tf=>setTimeframeRef.current?.(tf),
      focusDrawing:item=>{
        if(!toolLayer.focus(item))return false;
        requestAnimationFrame(()=>{if(chartRef.current===chart)element.current?.focus();});
        return true;
      }}):undefined;
    const scale=chart.timeScale();
    const viewport=()=>{editReset.current?.();clearKeyboard();updateReplayGuide();if(linkId)link?.viewport(linkId);};
    const activate=()=>{if(linkId)link?.activate(linkId);setMissingLinkedTime(undefined);};
    const leave=()=>{setHoveredMark(undefined);if(linkId)link?.clearCursor(linkId);};
    const container=element.current;
    function located(event:PointerEvent):DrawPoint|undefined{
      const bounds=container.getBoundingClientRect();
      return locatePlot(event.clientX-bounds.left-chart.priceScale('left').width(),event.clientY-bounds.top);
    }
    function locatePlot(x:number,y:number):DrawPoint|undefined{
      if(x<0||x>=scale.width()||y<0||y>=chart.paneSize(0).height)return;
      const time=scale.coordinateToTime(x);
      const bar=typeof time==='number'?linkedBars.current.get(time):undefined;
      const price=series.coordinateToPrice(y);
      if(price===null||!Number.isFinite(price)||price<0||((anchorHandler.current||needsCandle.current)&&!bar))return;
      return {x,y,price,time:bar?.time};
    }
    function placementAnchor(point:DrawPoint){
      const bar=point.time===undefined?undefined:linkedBars.current.get(point.time);
      return bar&&resolveAnchor.current?.(bar,point.price);
    }
    function placementAnchors(points:DrawPoint[]){
      return points.flatMap(point=>placementAnchor(point)??[]);
    }
    let target:{anchor:Anchor;y:number}|undefined;
    function clearKeyboard(){
      if(!target)return;
      target=undefined;
      setKeyboardTarget(undefined);
      toolLayer.showPreview(draft.current);
    }
    function positionKeyboard(key?:string){
      const width=scale.width(),height=chart.paneSize(0).height;
      const index=target?scale.timeToIndex(target.anchor.time as UTCTimestamp):scale.coordinateToLogical(width/2);
      if(index===null)return;
      const direction=key==='ArrowRight'?1:key==='ArrowLeft'?-1:0;
      const candle=series.dataByIndex(index+direction,direction===-1?MismatchDirection.NearestLeft:MismatchDirection.NearestRight)
        ??(!direction?series.dataByIndex(index,MismatchDirection.NearestLeft):undefined);
      const x=candle?scale.timeToCoordinate(candle.time):null;
      const step=key==='ArrowUp'?-8:key==='ArrowDown'?8:0;
      const y=Math.max(4,Math.min(height-4,(target?.y??height/2)+step));
      const point=x===null?undefined:locatePlot(x,y);
      const anchor=point&&placementAnchor(point);
      if(!point||!anchor)return;
      const row=series.priceToCoordinate(Number(anchor.price));
      if(row===null)return;
      // Keep the raw row for arrow travel so a snapped cursor can cross the wick midpoint.
      target={anchor,y};
      setKeyboardTarget({...anchor,x:point.x+chart.priceScale('left').width(),y:row});
      toolLayer.showPreview(previewHandler.current?.([anchor])??draft.current);
    }
    keyboardInput.current={
      focus:()=>positionKeyboard(),
      clear:clearKeyboard,
      key:event=>{
        if(event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
        if(event.key==='Enter'){
          event.preventDefault();
          if(event.repeat)return;
          if(!target){positionKeyboard();return;}
          if(!linkedBars.current.has(target.anchor.time)){clearKeyboard();return;}
          anchorHandler.current?.([target.anchor]);
        }else if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key)){
          event.preventDefault();
          positionKeyboard(event.key);
        }
      },
    };
    const input=installPlacement(container,{
      armed:()=>drawing.current,
      drag:()=>drag.current??'none',
      activate,
      locate:located,
      select:point=>drawingSelection.current?.(toolLayer.target(point.x,point.y)?.item.id??''),
      startEdit:start=>{
        const config=editing.current;
        if(!config?.enabled||!config.selected)return;
        const hit=toolLayer.target(start.x,start.y);
        if(!hit||hit.item.id!==config.selected||hit.item.locked)return;
        const {item,handle}=hit;
        // Use the same wick preference as placement, and require primary candle times.
        function proposal(end?:DrawPoint){
          if(!end)return;
          const bar=end.time===undefined?undefined:linkedBars.current.get(end.time);
          const price=config!.snap&&bar?
            (Math.abs(end.price-bar.high)<Math.abs(end.price-bar.low)?bar.high:bar.low):end.price;
          const anchors=transformDrawing(item,handle,start,{...end,price},precision,
            time=>toolLayer.indexAt(time)!==null);
          return anchors&&!sameAnchors(item.anchors,anchors)?anchors:undefined;
        }
        return {
          update:end=>{
            const anchors=proposal(end);
            toolLayer.showEdit(anchors?{...item,anchors}:undefined);
          },
          commit:end=>{
            const anchors=proposal(end);
            if(anchors)editing.current?.save(item,anchors);
          },
          cancel:()=>toolLayer.showEdit(),
        };
      },
      preview:points=>toolLayer.showPreview(previewHandler.current?.(placementAnchors(points))??draft.current),
      commit:points=>{
        if(anchorHandler.current)anchorHandler.current(placementAnchors(points));
        else clickHandler.current?.(points[0].price);
      },
    });
    placementReset.current=input.reset;
    editReset.current=input.cancelEdit;
    const cancelOnEscape=(event:KeyboardEvent)=>{if(chartActive.current&&event.key==='Escape'&&!(event.target as Element|null)?.closest?.('dialog:modal'))input.cancelEdit();};
    const size=()=>[container.clientWidth,container.clientHeight];
    let dimensions=size();
    const resizePlot=()=>{
      const next=size();
      if(next[0]===0||next[1]===0)return;
      setNarrowPlot(next[0]<540);
      if(next[0]!==dimensions[0]||next[1]!==dimensions[1]){input.cancelEdit();clearKeyboard();chart.resize(next[0],next[1],true);}
      dimensions=next;
      updateReplayGuide();
    };
    // Changing the legend or canvas can resize the plot while the grid is reflowing.
    let resizeFrame=0;
    const resize=new ResizeObserver(()=>{
      cancelAnimationFrame(resizeFrame);
      resizeFrame=requestAnimationFrame(resizePlot);
    });
    resize.observe(container);
    document.addEventListener('fullscreenchange',input.cancelEdit);
    window.addEventListener('keydown',cancelOnEscape);
    container.addEventListener('pointerenter',activate);
    container.addEventListener('wheel',activate,{passive:true});
    container.addEventListener('pointerleave',leave);
    scale.subscribeVisibleLogicalRangeChange(viewport);
    const onCrosshair=(param:MouseEventParams)=>{
      const time=typeof param.time==='number'?param.time:undefined;
      setCursorTime(time);
      let mark:string|undefined;
      const hit=param.hoveredInfo;
      if(param.point&&param.sourceEvent&&time!==undefined&&!drawing.current){
        if(typeof hit?.objectId==='string')mark=hit.objectId;
        // A candle can win the native hit even in the middle of a visible SMT connector.
        if(!mark){
          const pointer={x:param.sourceEvent.localX,y:param.sourceEvent.localY};
          let nearest=5;
          for(const {line,pivots,label} of smtConnectors.current){
            if(line.getPane().paneIndex()!==param.paneIndex)continue;
            const x1=scale.timeToCoordinate(pivots.previous.time as UTCTimestamp);
            const x2=scale.timeToCoordinate(pivots.current.time as UTCTimestamp);
            if(x1===null||x2===null||pointer.x<x1-nearest||pointer.x>x2+nearest)continue;
            const y1=line.priceToCoordinate(pivots.previous.price);
            const y2=line.priceToCoordinate(pivots.current.price);
            if(y1===null||y2===null)continue;
            const distance=distanceToStroke(pointer,{x:x1,y:y1},{x:x2,y:y2});
            if(distance<=nearest){nearest=distance;mark=label;}
          }
        }
        if(!mark&&hit?.series){
          const label=lineLabels.current.get(hit.series);
          const point=param.seriesData.get(hit.series);
          if(label)mark=label+(point&&!label.startsWith('annotation:')&&!label.startsWith('smt:')&&'value' in point?' · '+hit.series.priceFormatter().format(point.value):'');
        }
        // A candle wick can win the native hit test at an indicator's exact data point.
        const candleX=scale.timeToCoordinate(time as UTCTimestamp);
        if(!mark&&candleX!==null&&Math.abs(candleX-param.point.x)<=5){
          let nearest=5;
          for(const [plotted,point] of param.seriesData){
            const title=lineLabels.current.get(plotted);
            if(!title||!('value' in point)||plotted.getPane().paneIndex()!==param.paneIndex)continue;
            const y=plotted.priceToCoordinate(point.value);
            if(y===null)continue;
            const distance=Math.abs(y-param.point.y);
            if(distance<=nearest){
              nearest=distance;
              mark=title.startsWith('annotation:')||title.startsWith('smt:')?title:title+' · '+plotted.priceFormatter().format(point.value);
            }
          }
        }
        if(!mark&&param.paneIndex===0){
          const drawingId=toolLayer.hoveredDrawing(param.point.x,param.point.y);
          if(drawingId)mark='drawing:'+drawingId;
          else {
            const zoneId=fvgLayer.current?.zoneAt(param.point.x,param.point.y);
            if(zoneId)mark='annotation:'+zoneId;
          }
        }
      }
      setHoveredMark(mark);
      if(linkId)link?.cursor(linkId,time);
    };
    chart.subscribeCrosshairMove(onCrosshair);
    const onClick=(param:MouseEventParams)=>{
      if(drawing.current)return;
      if(typeof param.hoveredObjectId==='string'&&param.hoveredObjectId.startsWith('smt:')){
        const event=markerEvents.current.find(item=>item.id===param.hoveredObjectId?.toString().slice(4));
        if(event?.event_key)markerSelection.current?.(event);
        return;
      }
      if(typeof param.time==='number'&&linkedBars.current.has(param.time)){
        replaySelection.current?.(param.time);
      }
    };
    chart.subscribeClick(onClick);
    return ()=>{
      setHoveredMark(undefined);
      container.removeEventListener('pointerenter',activate);
      chart.unsubscribeClick(onClick);
      chart.unsubscribeCrosshairMove(onCrosshair);
      input.dispose();placementReset.current=undefined;editReset.current=undefined;
      keyboardInput.current=undefined;
      resize.disconnect();
      cancelAnimationFrame(resizeFrame);
      document.removeEventListener('fullscreenchange',input.cancelEdit);
      window.removeEventListener('keydown',cancelOnEscape);
      container.removeEventListener('wheel',activate);
      container.removeEventListener('pointerleave',leave);
      scale.unsubscribeVisibleLogicalRangeChange(viewport);
      release?.();
      paintLayer.current=null;
      fvgLayer.current=null;
      linesRef.current=[];committedPrimary.current=[];committedComparison.current=[];linkedBars.current.clear();seriesRef.current=null;chartRef.current=null;didFit.current=false;chart.remove();
    };
  },[symbol,precision,link,linkId,timeframe]);
  useEffect(()=>{
    const chart=chartRef.current,series=seriesRef.current;
    if(!chart||!series||!asLine)return;
    const line=chart.addSeries(LineSeries,{color:'#36d6ad',lineWidth:2,priceFormat:{type:'price',precision,minMove:10**-precision}});
    priceLine.current=line;
    series.applyOptions({visible:false});
    return ()=>{
      priceLine.current=null;
      if(chartRef.current===chart){chart.removeSeries(line);series.applyOptions({visible:true});}
    };
  },[asLine,symbol,precision,link,linkId,timeframe]);
  useEffect(()=>{
    if(asLine)priceLine.current?.setData(normalizeCandles(candles).map(b=>({time:b.time as UTCTimestamp,value:b.close})));
  },[asLine,symbol,precision,link,linkId,timeframe,candles]);
  useLayoutEffect(()=>{placementReset.current?.();},[drawMode,placementInteraction,symbol,precision]);
  useLayoutEffect(()=>{keyboardInput.current?.clear();},[keyboardPlacement,symbol,precision]);
  useLayoutEffect(()=>{paintLayer.current?.showPreview(drawMode?placementDraft:undefined);},
    [drawMode,placementInteraction,placementDraft,symbol,precision]);
  useLayoutEffect(()=>{
    editReset.current?.();
    paintLayer.current?.select(drawMode?'':directEdit?.selected??'');
  },[drawMode,directEdit?.selected,directEdit?.enabled,directEdit?.revision,directEdit?.snap,
    comparison?.symbol,comparison?.placement,height,symbol,precision]);
  useEffect(()=>{paintLayer.current?.update(drawings??[]);},[drawings,symbol,precision]);
  const comparisonSymbol=comparison?.symbol;
  const comparisonPrecision=comparison?.precision;
  const placement=comparison?.placement;
  useEffect(()=>{
    const chart=chartRef.current;
    if(!chart||!comparisonSymbol||comparisonPrecision===undefined)return;
    const overlay=placement==='Overlay';
    const pane=overlay?0:chart.addPane().paneIndex();
    if(!overlay)chart.panes()[0]?.setStretchFactor(2);
    if(overlay)chart.applyOptions({leftPriceScale:{visible:true,borderColor:'#263343'}});
    const series=chart.addSeries(CandlestickSeries,{
      priceScaleId:overlay?'left':'right',title:comparisonSymbol,priceLineVisible:false,
      upColor:'rgba(116,162,255,0.26)',downColor:'rgba(195,147,246,0.26)',
      borderUpColor:'#74a2ff',borderDownColor:'#c393f6',
      wickUpColor:'#74a2ff',wickDownColor:'#c393f6',
      priceFormat:{type:'price',precision:comparisonPrecision,minMove:10**-comparisonPrecision},
    },pane);
    comparisonRef.current=series;
    return ()=>{
      comparisonRef.current=null;
      committedComparison.current=[];
      if(chartRef.current===chart){
        chart.removeSeries(series);
        if(!overlay)chart.panes()[0]?.setStretchFactor(1);
        if(overlay)chart.applyOptions({leftPriceScale:{visible:false}});
      }
    };
  },[comparisonSymbol,comparisonPrecision,placement,symbol,precision]);
  useEffect(()=>{
    seriesRef.current?.applyOptions({upColor:up,downColor:down,wickUpColor:up,wickDownColor:down});
    comparisonRef.current?.applyOptions({
      upColor:`${comparisonUp}42`,downColor:`${comparisonDown}42`,
      borderUpColor:comparisonUp,borderDownColor:comparisonDown,
      wickUpColor:comparisonUp,wickDownColor:comparisonDown,
    });
  },[up,down,comparisonUp,comparisonDown,comparisonSymbol,comparisonPrecision,placement,symbol,precision]);
  const comparisonCandles=comparison?.candles;
  useEffect(()=>{
    const series=comparisonRef.current;
    if(!series)return;
    const result=syncCandlestickSeries(series,committedComparison.current,comparisonCandles??[]);
    committedComparison.current=result.candles;
  },[comparisonCandles,comparisonSymbol,comparisonPrecision,placement,symbol,precision]);
  useEffect(()=>{
    const series=seriesRef.current;
    if(!series)return;
    const prev=committedPrimary.current;
    const result=syncCandlestickSeries(series,prev,candles);
    committedPrimary.current=result.candles;
    syncCandleMap(linkedBars.current,prev,result.candles,result.mode);
    if(!didFit.current&&result.candles.length){showRecentCandles(result.candles);didFit.current=true;}
    updateReplayGuide();
  },[candles,symbol,precision]);
  useEffect(()=>{
    const chart=chartRef.current;
    if(!chart||replayCandleTime===undefined)return;
    const scale=chart.timeScale();
    const index=scale.timeToIndex(replayCandleTime as UTCTimestamp);
    const range=scale.getVisibleLogicalRange();
    if(index!==null&&range&&(index<range.from||index>range.to)){
      const radius=(range.to-range.from)/2;
      scale.setVisibleLogicalRange({from:index-radius,to:index+radius});
    }
    updateReplayGuide();
  },[replayCandleTime,symbol,precision]);
  useEffect(()=>{
    const series=seriesRef.current;
    if(!series)return;
    linesRef.current.forEach(line=>series.removePriceLine(line));
    linesRef.current=levels.map(level=>series.createPriceLine({id:'Level \u00b7 '+level.price.toFixed(precision),price:level.price,color:level.color??'#edbd73',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:level.label??'LEVEL'}));
  },[levels,symbol,precision]);
  // MT5 plots native broker labels. Use the verified bar clock for display, including
  // a confirmation at Friday's close when there is no next candle at that time.
  const chartUtc=useMemo(()=>{
    const step=(frameMinutes[timeframe as Timeframe]??0)*60;
    return (time:number)=>{
      const bars=linkedBars.current;
      const candle=bars.get(time);
      if(candle?.session_utc_open!=null)return candle.session_utc_open;
      if(brokerClock&&candle)return null;
      const previous=step?bars.get(time-step)?.session_utc_open:undefined;
      return previous!=null?previous+step:brokerClock?null:time;
    };
  },[timeframe,brokerClock]);
  useEffect(()=>{
    const format=chartTimeOptions(zone,chartUtc);
    chartRef.current?.applyOptions({timeScale:{tickMarkFormatter:format.tick},localization:{timeFormatter:format.crosshair}});
  },[zone,symbol,precision,chartUtc]);
  useEffect(()=>{
    if(!focus)return;
    const chart=chartRef.current;
    const series=seriesRef.current;
    const bar=candles.find(item=>item.time===focus.epoch);
    if(!chart||!series)return;
    const scale=chart.timeScale();
    const index=scale.timeToIndex(focus.epoch as UTCTimestamp);
    if(index===null)return;
    scale.setVisibleLogicalRange({from:index-12,to:index+12});
    if(bar)chart.setCrosshairPosition(bar.close,bar.time as UTCTimestamp,series);
  },[focus,candles]);
  const drawnIndicators=useRef<{chart:IChartApi; lines:Map<string,ISeriesApi<'Line'>>}|undefined>(undefined);
  useEffect(()=>{
    const chart=chartRef.current;
    const series=seriesRef.current;
    if(!chart||!series)return;
    if(drawnIndicators.current?.chart!==chart)drawnIndicators.current={chart,lines:new Map()};
    const {lines}=drawnIndicators.current;
    const displayed=new Set<string>();
    const colors=["#e8bb79","#8ab4ff","#d5a4f8"];
    const markers: SeriesMarker<UTCTimestamp>[]=[];
    const evidence:ChartAnnotation[]=[];
    const structure=indicators?.find(item=>item.id==="market_structure");
    const plotEnd=committedPrimary.current.at(-1)?.time;
    const measure=(low:number,high:number):[number,number]=>[low,high];
    const gap=indicators?.find(indicator=>indicator.id==="fair_value_gap");
    const gapVisibility=gap?.fvgVisibility;
    const gapVisible=(event: NonNullable<IndicatorResult["revisions"]>[number])=>{
      if(!gapVisibility)return true;
      if(!(event.direction==="BULLISH"?gapVisibility.bullish:gapVisibility.bearish))return false;
      const states={ACTIVE:"active",PARTIALLY_MITIGATED:"partial",FULLY_MITIGATED:"full",
        INVALIDATED:"invalidated",EXPIRED:"expired",UNCERTAIN:"invalidated"} as const;
      return gapVisibility[states[event.state]];
    };
    const blocks=indicators?.find(indicator=>indicator.id==="order_blocks");
    const blockVisible=(event:NonNullable<IndicatorResult["ob_revisions"]>[number])=>{
      const visibility=blocks?.obVisibility;
      if(!visibility)return true;
      const states={ACTIVE:"active",TOUCHED:"touched",PARTIALLY_MITIGATED:"partial",FULLY_MITIGATED:"full",
        INVALIDATED:"invalidated",EXPIRED:"expired",UNCERTAIN:"invalidated"} as const;
      return visibility[event.direction==="BULLISH"?"bullish":"bearish"]&&visibility[states[event.state]];
    };
    const visibleBlocks=(blocks?.current_obs?.items??[]).filter(blockVisible).slice(0,12);
    const finishedBlocks=(blocks?.ob_revisions??[]).filter(event=>blockVisible(event)&&
      ["FULLY_MITIGATED","INVALIDATED","EXPIRED","UNCERTAIN"].includes(event.state)).slice(-12);
    const history=blocks?.analysis?.history;
    const evaluatedThrough=blocks?.current_obs?.evaluated_through??(history?.mode==="caller"?history.caller_last:undefined);
    const blockRanges=[
      ...visibleBlocks.map(event=>({event,end:evaluatedThrough??event.observation_time,
        lower:event.remaining_lower,upper:event.remaining_upper})),
      ...finishedBlocks.map(event=>({event,end:event.observation_time,lower:event.lower,upper:event.upper})),
    ];
    const blockZones=blockRanges.map(({event,end,lower,upper})=>({
      id:event.id,kind:"ob" as const,direction:event.direction,c_time:event.candidate_time,endTime:end,
      label:event.direction==="BULLISH"?"Bullish OB":"Bearish OB",
      remaining_lower:lower,remaining_upper:upper,
    }));
    const crt=indicators?.find(indicator=>indicator.id==="candle_range_theory");
    const crtVisibility=crt?.crtVisibility;
    const visibleCrt=crtVisibility?.ranges!==false||crtVisibility?.midpoint!==false
      ?(crt?.current_crt?.items??[]).slice(0,8):[];
    const crtZones=visibleCrt.map(event=>({
      id:event.id,kind:"crt" as const,direction:"BULLISH" as const,c_time:event.reference_start,
      label:event.reference_frame+" CRT"+(crtVisibility?.ranges===false?" midpoint":""),
      remaining_lower:event.low,remaining_upper:event.high,fill:crtVisibility?.ranges!==false,
      midpoint:crtVisibility?.midpoint!==false?event.midpoint:undefined,
    }));
    const visibleGaps=(gap?.current_fvgs?.items??[]).filter(gapVisible).slice(0,12);
    const gapEvidence=(event:NonNullable<IndicatorResult['revisions']>[number],plotRange=false)=>evidence.push({
      id:event.id,owner:'Fair Value Gap',state:event.direction+' '+event.state,origin:event.c_time,marker:event.observation_time,
      available:event.available_at,confirmed:event.confirmation_time,bounds:measure(event.lower,event.upper),rangeEnd:plotRange?plotEnd:undefined,reason:event.reason,
      source:[['First candle',event.a_time],['Middle candle',event.b_time],['Third candle',event.c_time],
        ['Formation confirmed',event.formation_confirmation_time],
        ['Remaining bounds',event.remaining_lower.toFixed(precision)+' – '+event.remaining_upper.toFixed(precision)]],
    });
    const crtEvidence=(event:NonNullable<IndicatorResult['crt_sweeps']>[number],plotRange=false)=>evidence.push({
      id:event.id,owner:'Candle Range Theory',state:event.state,origin:event.reference_start,marker:event.observation_time,
      available:event.available_at,confirmed:event.confirmation_time,bounds:measure(event.low,event.high),rangeEnd:plotRange?plotEnd:undefined,reason:event.reason,
      source:[['Reference',event.reference_frame+' · '+event.reference_mode],['Reference close',event.reference_end],
        ['Reference available',event.reference_available_at],['Midpoint',event.midpoint.toFixed(precision)]],
    });
    const blockEvidence=(event:NonNullable<IndicatorResult['ob_revisions']>[number],end:number)=>evidence.push({
      id:event.id,owner:'Order Block',state:event.direction+' '+event.state,origin:event.candidate_time,marker:event.observation_time,
      available:event.available_at,confirmed:event.confirmation_time,bounds:measure(event.lower,event.upper),rangeEnd:end,reason:event.reason,
      source:[['Zone geometry',event.geometry],['Candidate available',event.candidate_available_at],
        [event.break_type+' candle',event.break_time],['Break first available',event.bos_available_at],['Zone first available',event.first_visibility_time],
        ['Remaining bounds',event.remaining_lower.toFixed(precision)+' – '+event.remaining_upper.toFixed(precision)]],
    });
    const liquidityEvidence=(event:NonNullable<IndicatorResult['pools']>[number]|NonNullable<IndicatorResult['current_pools']>['items'][number],
      marker=event.observation_time,plotRange=false)=>evidence.push({
      id:'revision_id' in event?event.revision_id:event.id,owner:'Liquidity',state:event.liquidity_side+' '+event.state,
      origin:event.activation_observation_time??event.observation_time,marker,
      available:event.available_at,confirmed:event.confirmation_time,bounds:measure(event.lower,event.upper),rangeEnd:plotRange?plotEnd:undefined,
      source:(event.constituents??[]).map(pivot=>['Pivot '+pivot.price.toFixed(precision),pivot.time]),
    });
    visibleGaps.forEach(event=>gapEvidence(event,true));
    blockRanges.forEach(({event,end})=>blockEvidence(event,end));
    visibleCrt.forEach(event=>crtEvidence(event,true));
    const gapZones=visibleGaps.map(event=>({...event,label:event.direction==="BULLISH"?"Bullish FVG":"Bearish FVG"}));
    fvgLayer.current?.update([...gapZones,...blockZones,...crtZones],[...linkedBars.current.keys()]);
    for(const [indicatorIndex,indicator] of (indicators??[]).entries()){
      if(indicator.id==="candle_range_theory"){
        for(const event of [...(indicator.crt_sweeps??[]).slice(-16),...(indicator.crt_revisions??[]).slice(-16)]){
          if(!linkedBars.current.has(event.observation_time)||event.reason==="REFERENCE_CAP_REPLACEMENT")continue;
          const display=(event.state==="AMBIGUOUS"||event.state==="UNCERTAIN")?crtVisibility?.ambiguous:
            ["EXPANSION_OBSERVED","OPPOSITE_BOUNDARY_REACHED"].includes(event.state)?crtVisibility?.expansion:
            ["INVALIDATED","EXPIRED"].includes(event.state)?crtVisibility?.terminal:
            event.sweep_side==="HIGH"?crtVisibility?.high:crtVisibility?.low;
          if(display===false)continue;
          if(!visibleCrt.some(range=>range.id===event.id))crtEvidence(event);
          markers.push({id:'annotation:'+event.id,time:event.observation_time as UTCTimestamp,shape:"circle",color:"#eabf52",
            position:event.sweep_side==="LOW"?"belowBar":"aboveBar",text:"CRT "+eventCaption(event.state)});
        }
        continue;
      }
      if(indicator.id==="order_blocks"){
        if(!structure||structure.visibility?.breaks){
          const breakKey=(event:{break_time?:number;direction?:string;type:string})=>
            [event.break_time,event.direction,event.type].join("/");
          const labelledBreaks=new Set(structure?.breaks?.filter(event=>event.status==="confirmed").map(breakKey));
          for(const event of indicator.chart_breaks??[]){
            if(!linkedBars.current.has(event.break_time)||labelledBreaks.has(breakKey(event)))continue;
            const bullish=event.direction==="BULLISH";
            markers.push({id:eventCaption(event.direction)+' '+eventCaption(event.type)+' · confirmed',time:event.break_time as UTCTimestamp,position:bullish?"belowBar":"aboveBar",
              shape:bullish?"arrowUp":"arrowDown",color:bullish?"#70ddb7":"#f29596",text:eventCaption(event.type)});
          }
        }
        for(const {event} of blockRanges){
          const bullish=event.direction==="BULLISH";
          if(!linkedBars.current.has(event.observation_time))continue;
          markers.push({id:'annotation:'+event.id,time:event.observation_time as UTCTimestamp,position:bullish?"belowBar":"aboveBar",
            shape:"circle",color:bullish?"#60a5fa":"#fb923c",text:"OB "+eventCaption(event.state)});
        }
        continue;
      }
      if(indicator.id==="fair_value_gap"){
        for(const event of (indicator.revisions??[]).filter(event=>gapVisible(event)&&
          ["FULLY_MITIGATED","INVALIDATED","EXPIRED"].includes(event.state)).slice(-12)){
          if(!linkedBars.current.has(event.observation_time))continue;
          const bullish=event.direction==="BULLISH";
          markers.push({id:'annotation:'+event.id,time:event.observation_time as UTCTimestamp,position:bullish?"belowBar":"aboveBar",
            shape:"circle",color:bullish?"#5eead4":"#f9a8d4",text:"FVG "+eventCaption(event.state)});
          gapEvidence(event);
        }
        continue;
      }
      if(indicator.id==="liquidity_sweeps"){
        const visible=indicator.liquidityVisibility;
        const primaryTimes=[...linkedBars.current.keys()];
        const latestTime=primaryTimes.at(-1);
        for(const pool of (indicator.current_pools?.items??[]).slice(0,12)){
          if(pool.state==="FORMING"||!visible?.zones||latestTime===undefined)continue;
          const high=pool.liquidity_side==="BSL";
          const candidate=pool.state==="SWEEP_CANDIDATE";
          const color=high?"#cf9aff":"#5ed8cf";
          const activation=pool.activation_observation_time;
          liquidityEvidence(pool,latestTime,activation!=null&&latestTime>activation);
          const caption=(high?"EQH · BSL":"EQL · SSL")+(candidate?" candidate":"");
          markers.push({id:'annotation:'+pool.revision_id,time:latestTime as UTCTimestamp,price:high?pool.upper:pool.lower,
            position:high?"atPriceTop":"atPriceBottom",shape:candidate?"square":"circle",color,text:caption});
          const start=activation==null?undefined:primaryTimes.find(time=>time>=activation);
          if(start===undefined||latestTime<=start)continue;
          const edges:[string,number][]=pool.upper===pool.lower?[["zone",pool.lower]]:[["low",pool.lower],["high",pool.upper]];
          for(const [edge,price] of edges){
            const key="liquidity:"+pool.pool_id+":"+edge;
            displayed.add(key);
            let line=lines.get(key);
            if(!line){
              line=chart.addSeries(LineSeries,{color,lineWidth:1,lineStyle:LineStyle.Dashed,
                priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false,autoscaleInfoProvider:()=>null});
              lines.set(key,line);
            }
            lineLabels.current.set(line,'Liquidity · '+caption);
            line.setData([{time:start as UTCTimestamp,value:price},{time:latestTime as UTCTimestamp,value:price}]);
          }
        }
        if(visible?.terminal)for(const pool of (indicator.pools??[]).filter(event=>
          ["BROKEN","INVALIDATED","EXPIRED"].includes(event.state)).slice(-12)){
          if(!linkedBars.current.has(pool.observation_time))continue;
          const high=pool.liquidity_side==="BSL";
          markers.push({id:'annotation:'+pool.id,time:pool.observation_time as UTCTimestamp,price:high?pool.upper:pool.lower,
            position:high?"atPriceTop":"atPriceBottom",shape:"circle",color:"#9ba7b9",text:pool.liquidity_side+" "+eventCaption(pool.state)});
          liquidityEvidence(pool);
        }
        for(const event of (indicator.sweeps??[]).slice(-20)){
          if(!linkedBars.current.has(event.observation_time)||event.state==="BROKEN")continue;
          const confirmed=event.state==="SWEPT";
          if(confirmed?!visible?.sweeps:!visible?.candidates)continue;
          const high=event.liquidity_side==="BSL";
          markers.push({id:'annotation:'+event.id,time:event.observation_time as UTCTimestamp,
            price:(high?event.ohlc?.high:event.ohlc?.low)??(high?event.upper:event.lower),
            position:high?"atPriceTop":"atPriceBottom",shape:confirmed?"square":"circle",
            color:confirmed?"#e8bb79":"#9ba7b9",text:event.liquidity_side+" "+eventCaption(event.state)});
          liquidityEvidence(event);
        }
        continue;
      }
      if(indicator.id==="market_structure"){
        if(indicator.visibility?.swings)for(const pivot of indicator.pivots??[]){
          if(pivot.price===undefined||pivot.confirmation_bar_time===undefined||!linkedBars.current.has(pivot.confirmation_bar_time))continue;
          const classification=!pivot.classification||pivot.classification==="UNCLASSIFIED"?(pivot.side==="HIGH"?"Swing high":"Swing low"):pivot.classification;
          markers.push({
            id:'annotation:'+pivot.id,time:pivot.confirmation_bar_time as UTCTimestamp,price:pivot.price,
            position:pivot.side==="HIGH"?"atPriceTop":"atPriceBottom",
            shape:"circle",color:"#e8bb79",text:classification,
          });
          evidence.push({id:pivot.id,owner:'Market Structure',state:pivot.classification==='UNCLASSIFIED'?'Swing '+pivot.side:(pivot.classification??'Swing '+pivot.side),
            origin:pivot.pivot_time??pivot.confirmation_bar_time,marker:pivot.confirmation_bar_time,available:pivot.available_at,
            confirmed:pivot.confirmation_time,bounds:measure(pivot.price,pivot.price),source:[['Confirmation candle',pivot.confirmation_bar_time]]});
        }
        const events=(indicator.breaks??[]).filter(event=>event.status==="confirmed" ?
          indicator.visibility?.breaks : indicator.visibility?.candidates);
        for(const event of events){
          if(event.break_price===undefined||event.break_time===undefined||event.level_price===undefined||!linkedBars.current.has(event.break_time))continue;
          const color=event.status!=="confirmed"?"#9ba7b9":event.direction==="BULLISH"?"#70ddb7":"#f29596";
          const bullish=event.direction==="BULLISH";
          markers.push({id:'annotation:'+event.id,time:event.break_time as UTCTimestamp,price:event.break_price,
            position:bullish?"atPriceBottom":"atPriceTop",
              shape:event.status==="confirmed"?(bullish?"arrowUp":"arrowDown"):"circle",color,
              text:eventCaption(event.type)});
          const hasLine=event.status==="confirmed"&&event.level_time!==undefined&&linkedBars.current.has(event.level_time);
          const source:ChartAnnotation['source']=[['Structure level',event.level_price.toFixed(precision)]];
          if(event.level_time!==undefined)source.push(['Level confirmation candle',event.level_time]);
          evidence.push({id:event.id,owner:'Market Structure',state:event.type+' '+event.status,origin:event.break_time,marker:event.break_time,
            available:event.available_at,confirmed:event.confirmation_time,bounds:measure(event.break_price,event.break_price),
            rangeStart:hasLine?event.level_time:undefined,rangeEnd:hasLine?event.break_time:undefined,source});
          if(!hasLine)continue;
          const key="structure:"+event.id;
          displayed.add(key);
          let line=lines.get(key);
          if(!line){
            line=chart.addSeries(LineSeries,{color,lineWidth:1,
              lineStyle:event.type==="CHOCH"?LineStyle.Dashed:LineStyle.Solid,
              priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false,autoscaleInfoProvider:()=>null});
            lines.set(key,line);
          }
          lineLabels.current.set(line,'annotation:'+event.id);
          line.setData([{time:event.level_time as UTCTimestamp,value:event.level_price},
                        {time:event.break_time as UTCTimestamp,value:event.level_price}]);
        }
        continue;
      }
      if(indicator.render==="markers"){
        for(const [title,points] of Object.entries(indicator.series)){
          markers.push(...points.map(point=>({
            id:title,time:(point.pivot_time??point.time) as UTCTimestamp,price:point.value,
            position:title==="Swing high"?"atPriceTop" as const:"atPriceBottom" as const,
            shape:"circle" as const,color:"#e8bb79",text:title,
          })));
        }
        continue;
      }
      if(indicator.id==="midnight_open"){
        const points=indicator.series["NY midnight open"]??[];
        const days=new Map<number, typeof points>();
        for(const point of points){
          if(point.reference_start===undefined)continue;
          const day=days.get(point.reference_start);
          if(day)day.push(point);else days.set(point.reference_start,[point]);
        }
        // Only the most recent session needs an axis label; older sessions keep their lines.
        const latestStart=points.at(-1)?.reference_start;
        for(const [start,day] of days){
          const key=JSON.stringify([indicator.id,start]);
          displayed.add(key);
          let line=lines.get(key);
          if(!line){
            line=chart.addSeries(LineSeries,{title:"NY midnight",color:"#52aebd",lineWidth:1,
              lineStyle:LineStyle.Dashed,priceLineVisible:false,crosshairMarkerVisible:false,
              priceFormat:{type:"price",precision,minMove:10**-precision}});
            lines.set(key,line);
          }
          line.applyOptions({lastValueVisible:start===latestStart && (committedPrimary.current.at(-2)?.time??0)<=day.at(-1)!.time,pointMarkersVisible:day.length===1});
          line.setData(day.map(point=>({time:point.time as UTCTimestamp,value:point.value})));
        }
        continue;
      }
      let pane:number|undefined;
      for(const [index,[title,points]] of Object.entries(indicator.series).entries()){
        const isSession=indicator.id.startsWith("session_");
        const isRange=isSession||indicator.id.startsWith("previous_");
        for(const provisional of isSession?[true,false]:[false]){
          const key=JSON.stringify([indicator.id,title,provisional]);
          const visible=points.filter(point=>(point.status==="provisional")===provisional);
          if(!visible.length)continue;
          displayed.add(key);
          let line=lines.get(key);
          if(!line){
            const prefix=indicator.id.includes("_")?indicator.id.replaceAll("_"," ")+" ":"";
            if(pane===undefined&&indicator.render==="pane"){
              pane=chart.addPane(false).paneIndex();
              chart.panes()[0]?.setStretchFactor(2.4);
            }
            pane??=0;
            const digits=indicator.unit==="price"?precision:2;
            line=chart.addSeries(LineSeries,{
              priceFormat:{type:"price",precision:digits,minMove:10**-digits},
              title:prefix+title+(provisional?" (developing)":""),
              color:colors[(index+indicatorIndex)%colors.length],lineWidth:1,priceLineVisible:false,
              lastValueVisible:!indicator.id.startsWith("previous_"),
              lineType:isRange?LineType.WithSteps:LineType.Simple,
              lineStyle:provisional?LineStyle.Dashed:LineStyle.Solid,
              pointMarkersVisible:isSession&&(!provisional||timeframe==="H4"),
            },pane);
            lines.set(key,line);
          }else pane??=line.getPane().paneIndex();
          lineLabels.current.set(line,line.options().title);
          const byTime=new Map(visible.map(point=>[point.time,point.value]));
          line.setData(linkedBars.current.size&&isRange?[...linkedBars.current.keys()].map(time=>{
            const value=byTime.get(time);
            return value===undefined?{time:time as UTCTimestamp}:{time:time as UTCTimestamp,value};
          }):visible.map(point=>({time:point.time as UTCTimestamp,value:point.value})));
        }
      }
    }
    const indicatorPanes=new Set<ReturnType<IChartApi['panes']>[number]>();
    for(const [key,line] of lines){
      if(!displayed.has(key)){
        try{
          const linePane=line.getPane();
          if(linePane.paneIndex()>0)indicatorPanes.add(linePane);
        }catch{/* Pane may already be detached. */}
        chart.removeSeries(line);
        lines.delete(key);
      }
    }
    if(indicatorPanes.size>0){
      try{
        const currentPanes=chart.panes();
        const emptyIndices=[...indicatorPanes]
          .map(candidate=>({candidate,index:currentPanes.indexOf(candidate)}))
          .filter(({candidate,index})=>index>0&&candidate.getSeries().length===0)
          .map(({index})=>index)
          .sort((a,b)=>b-a);
        for(const index of emptyIndices){
          chart.removePane(index);
        }
        if(chart.panes().length===1)chart.panes()[0]?.setStretchFactor(1);
      }catch{/* Chart panes may already be removed or detached. */}
    }
    setAnnotations([...new Map(evidence.map(item=>[item.id,item])).values()]);
    if(markers.length){
      const plugin=createSeriesMarkers(series,markers.sort((a,b)=>a.time-b.time));
      return ()=>{if(chartRef.current===chart)plugin.detach();};
    }
  },[indicators,symbol,precision,link,linkId]);

  const markerCandles=useRef(candles);
  markerCandles.current=candles;
  useEffect(()=>{
    const chart=chartRef.current;
    const series=seriesRef.current;
    if(!chart||!series||!smtEvents?.length)return;
    const other=comparisonRef.current;
    if(!other)return;
    const lines=smtEvents.flatMap(event=>{
      const color=event.status==="SMT_INVALIDATED"?"#7b8897":event.direction==="bearish"?"#f7a77d":"#93e3b8";
      return ([["primary",series],["comparison",other]] as const).map(([side,target])=>{
        const line=chart.addSeries(LineSeries,{
          color,lineWidth:2,lineStyle:event.status==="SMT_CONFIRMED"?LineStyle.Solid:LineStyle.Dashed,
          priceScaleId:target.options().priceScaleId,priceLineVisible:false,lastValueVisible:false,
          crosshairMarkerVisible:false,autoscaleInfoProvider:()=>null,
        },target.getPane().paneIndex());
        const label='smt:'+event.id;
        lineLabels.current.set(line,label);
        const match=event[side];
        line.setData([match.previous,match.current].map(point=>({time:point.time as UTCTimestamp,value:point.price})));
        return {line,pivots:match,label};
      });
    });
    smtConnectors.current=lines;
    const primaryBars=new Map(markerCandles.current.map(bar=>[bar.time,bar]));
    const markers=smtEvents.map(event=>({
      id:'smt:'+event.id,time:event.primary.current.time as UTCTimestamp,price:event.primary.current.price,
      position:event.direction==="bearish"?"atPriceTop" as const:"atPriceBottom" as const,
      shape:"circle" as const,
      color:event.status==="SMT_INVALIDATED"?"#7b8897":event.direction==="bearish"?"#f7a77d":"#93e3b8",
      size:0.75,text:`${event.direction==="bearish"?"Bearish":"Bullish"} SMT ${eventCaption(event.status.replace('SMT_', ''))}`,
    }));
    const confirmations=smtEvents.flatMap(event=>{
      const bar=event.confirmation_bar_time==null?undefined:primaryBars.get(event.confirmation_bar_time);
      if(!bar)return [];
      return [{
        id:'smt:'+event.id,time:bar.time as UTCTimestamp,price:event.direction==="bearish"?bar.high:bar.low,
        position:event.direction==="bearish"?"atPriceTop" as const:"atPriceBottom" as const,
        shape:event.direction==="bearish"?"arrowDown" as const:"arrowUp" as const,
        color:event.status==="SMT_INVALIDATED"?"#7b8897":event.direction==="bearish"?"#f7a77d":"#93e3b8",
        size:0.75,text:"SMT close",
      }];
    });
    // Both candle series and the connectors can overlap these labels. Give the markers
    // their own foreground series so native pointer hits follow the painted markers.
    const allMarkers=[...markers,...confirmations].sort((a,b)=>a.time-b.time);
    const markerHost=chart.addSeries(LineSeries,{priceScaleId:series.options().priceScaleId,
      lineVisible:false,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false,
      autoscaleInfoProvider:()=>null},series.getPane().paneIndex());
    markerHost.setData([...new Set(allMarkers.map(marker=>marker.time))].flatMap(time=>{
      const candle=primaryBars.get(time);
      return candle?[{time,value:candle.close}]:[];
    }));
    const plugin=createSeriesMarkers(markerHost,allMarkers.filter(marker=>primaryBars.has(marker.time)));
    return()=>{
      smtConnectors.current=[];
      if(chartRef.current===chart){
        plugin.detach();chart.removeSeries(markerHost);lines.forEach(({line})=>chart.removeSeries(line));
      }
    };
  },[smtEvents,symbol,precision,comparisonSymbol,comparisonPrecision,placement]);
  async function copyChartImage(){
    setCopyStatus('');
    if(!navigator.clipboard?.write || typeof ClipboardItem==='undefined'){
      setCopyStatus('This browser cannot copy images. Use Snapshot to download the PNG.');
      return;
    }
    setCopying(true);
    try{
      const canvas=chartRef.current?.takeScreenshot();
      if(!canvas)throw new Error('Chart unavailable');
      // Start the clipboard write during the click, while the PNG is still encoding.
      const png=new Promise<Blob>((resolve,reject)=>canvas.toBlob(
        blob=>blob?resolve(blob):reject(new Error('PNG encoding failed')),'image/png'));
      await navigator.clipboard.write([new ClipboardItem({'image/png':png})]);
      setCopyStatus('Chart image copied');
    }catch(error){
      setCopyStatus(error instanceof DOMException && error.name==='NotAllowedError'
        ? 'Clipboard access was blocked. Allow it in your browser or use Snapshot.'
        : 'Could not copy the chart image. Try again or use Snapshot.');
    }finally{
      setCopying(false);
    }
  }
  const snapshot=()=>{
    const canvas=chartRef.current?.takeScreenshot();
    if(!canvas)return;
    const anchor=document.createElement('a');
    anchor.href=canvas.toDataURL('image/png');
    anchor.download=`tradeforge-${symbol}-${new Date().toISOString().replace(/[:.]/g,'-')}.png`;
    anchor.click();
  };
  const comparisonBars=useMemo(()=>new Map((comparison?.candles??[]).map(bar=>[bar.time,bar])),[comparison?.candles]);
  let commonBar:Candle|undefined;
  if(comparison){
    for(let i=candles.length-1;i>=0;i--){
      if(comparisonBars.has(candles[i].time)){commonBar=candles[i];break;}
    }
  }
  const displayTime=cursorTime ?? replayCandleTime ?? commonBar?.time ?? candles.at(-1)?.time;
  const primaryBar=displayTime===undefined?undefined:(candles.at(-1)?.time===displayTime?candles.at(-1):candles.find(bar=>bar.time===displayTime));
  const comparisonBar=displayTime===undefined?undefined:comparisonBars.get(displayTime);
  const annotation=hoveredMark?.startsWith('annotation:')?annotations.find(a=>a.id===hoveredMark.slice(11)):undefined;
  const drawingHit=hoveredMark?.startsWith('drawing:')?drawings?.find(d=>d.visible&&d.id===hoveredMark.slice(8)):undefined;
  const smtId=hoveredMark?.startsWith('smt:')?hoveredMark.slice(4):undefined;
  let markLabel=hoveredMark;
  if(hoveredMark?.startsWith('annotation:'))markLabel=annotation&&[annotation.owner,annotation.state.split(' ').map(eventCaption).join(' '),
    annotation.bounds&&[...new Set(annotation.bounds)].map(p=>p.toFixed(precision)).join(' – ')].filter(Boolean).join(' · ');
  if(hoveredMark?.startsWith('drawing:'))markLabel=drawingHit&&[drawingTools[drawingHit.kind][0],drawingHit.label].filter(Boolean).join(' · ');
  if(smtId)markLabel=smtEvents?.some(event=>event.id===smtId)?'SMT':undefined;
  const hoveredSmt=smtEvents?.filter(event=>smtId?event.id===smtId:
    event.confirmation_bar_time===cursorTime||
    [event.primary.previous,event.primary.current,event.comparison.previous,event.comparison.current].some(pivot=>pivot.time===cursorTime));
  const timestamp=useMemo(()=>new Intl.DateTimeFormat("en-GB",{
    timeZone:zone,dateStyle:"medium",timeStyle:"short",
  }),[zone]);
  const at=(seconds:number)=>timestamp.format(seconds*1000);
  const chartAt=(time:number)=>{
    const utc=chartUtc(time);
    return utc==null?new Date(time*1000).toISOString().slice(0,-1)+' broker time (UTC unverified)':at(utc);
  };
  function legendRow(name:string, bar:Candle|undefined, digits:number, compared=false){
    return <div className={compared?"chart-legend-row compared":"chart-legend-row"}>
      <strong>{name}</strong>
      {bar?<>{(["open","high","low","close"] as const).map(field=><span key={field}>
        <b>{field[0].toUpperCase()}</b> {bar[field].toFixed(digits)}
      </span>)}</>:<span>No candle at this time</span>}
    </div>;
  }
  return <div ref={surface} className={'chart-container chart-surface '+(drawMode?'drawing-enabled':'')} style={{height}}
    onPointerEnter={()=>{if(linkId)link?.activate(linkId);focusPaneRef.current?.();}}
    onPointerDownCapture={()=>{if(linkId)link?.activate(linkId);focusPaneRef.current?.();}}
    onFocusCapture={()=>{if(linkId)link?.activate(linkId);focusPaneRef.current?.();}}>
    <div className="chart-plot-area" inert={alternate}><div ref={element} className="chart-input" style={{height:'100%',width:'100%'}} aria-label={asLine?"Interactive market line chart":"Interactive market candlestick chart"}
      role={keyboardPlacement?'group':undefined} tabIndex={keyboardPlacement?0:-1}
      aria-describedby={keyboardPlacement?drawingPromptId:undefined}
      onFocus={keyboardPlacement?()=>keyboardInput.current?.focus():undefined}
      onBlur={keyboardPlacement?()=>keyboardInput.current?.clear():undefined}
      onKeyDown={keyboardPlacement?event=>keyboardInput.current?.key(event):undefined}
      onPointerDownCapture={keyboardPlacement?()=>keyboardInput.current?.clear():undefined}
      onPointerMove={event=>{
        const chart=chartRef.current;
        const guide=pointerGuide.current;
        if(!chart||!guide)return;
        const bounds=event.currentTarget.getBoundingClientRect();
        const x=event.clientX-bounds.left;
        const y=event.clientY-bounds.top;
        const scale=chart.timeScale();
        const left=chart.priceScale('left').width();
        const bottom=scale.height();
        guide.hidden=x<left||x>=left+scale.width()||y<0||y>=bounds.height-bottom;
        guide.style.left=`${x}px`;
        guide.style.bottom=`${bottom}px`;
      }}
      onPointerLeave={()=>{if(pointerGuide.current)pointerGuide.current.hidden=true}}/>
    {missingLinkedTime!==undefined&&link?.options.crosshair&&<span className="linked-no-candle" role="status">No candle at {chartAt(missingLinkedTime)}</span>}
    <div ref={pointerGuide} className="chart-pointer-guide" aria-hidden="true" hidden/>
    {replayCandleTime!==undefined&&<div ref={replayGuide} className="chart-replay-guide"
      data-replay-candle={replayCandleTime} aria-hidden="true" hidden/>}
    {keyboardPlacement&&keyboardTarget&&<div className="drawing-keyboard-target" aria-hidden="true"
      style={{left:keyboardTarget.x,top:keyboardTarget.y}}/>}
    {drawMode&&<div id={drawingPromptId} className="drawing-prompt">
      {drawingPrompt??'Click the chart to place a horizontal level'}
      {keyboardPlacement&&<span>Tab to the plot. Move with arrow keys and place with Enter.</span>}
      {keyboardPlacement&&<output aria-live="polite">{keyboardTarget?.time===undefined?'':`${at(keyboardTarget.time)} · ${keyboardTarget.price}`}</output>}
    </div>}
    {(markLabel||(legendOpen&&(fullscreen||comparison||showDataLegend)))&&<div id={legendId} className={"chart-data-legend"+(markLabel?" chart-mark-legend":"")} aria-label="Chart data">
      <div className="chart-legend-meta">
        {timeframe&&<strong>{timeframe}</strong>}
        {displayTime!==undefined&&<span>{chartAt(displayTime)}{chartUtc(displayTime)!=null&&' · '+zone}</span>}
        {comparison&&!comparison.fixedPlacement&&<Select label="Comparison placement" value={comparison.placement}
          options={['Overlay','New pane']} onChange={value=>comparison.onPlacementChange(value as ComparisonPlacement)}/>}
      </div>
      {markLabel&&<strong className="chart-mark-caption">{markLabel}</strong>}
      {legendRow(symbol,primaryBar,precision)}
      {comparison&&legendRow(comparison.symbol,comparisonBar,comparison.precision,true)}
      {comparison&&smtEvents&&<span className="chart-legend-meta">
        {comparison.smtWindowOnly&&'SMT within chart range · '}
        {smtEvents.filter(event=>event.status==="SMT_CONFIRMED").length} confirmed · {smtCandidateCount} {smtCandidateCount===1?"candidate":"candidates"} · {smtEvents.filter(event=>event.status==="SMT_INVALIDATED").length} invalidated
      </span>}
      {hoveredSmt?.map(event=>{
        const eventAt=(label:number)=>event.clock_domain?smtTime(event,label,ms=>timestamp.format(ms)):chartAt(label);
        const relationship=event.relationship??'POSITIVE';
        const primaryField=event.pivot_fields?.primary??(event.direction==='bearish'?'high':'low');
        const comparisonField=event.pivot_fields?.comparison??(relationship==='POSITIVE'?primaryField:primaryField==='high'?'low':'high');
        return <div key={event.id} className="chart-legend-meta">
        <strong>{comparisonLabels[relationship]} SMT{comparison?.smtMode&&` (${comparison.smtMode})`}</strong>
        {event.status} · {event.direction} · {event.leader==="primary"?symbol:comparisonSymbol} broke its prior {event.leader==='primary'?primaryField:comparisonField}
        <span>Pivot {eventAt(event.primary.current.time)}</span>
        <span>{event.confirmed_at!==null?`Confirmed ${eventAt(event.confirmed_at)}`:
          event.status==="SMT_INVALIDATED"?"Invalidated before confirmation":"Awaiting confirmation"}</span>
        <span>{symbol} {primaryField} {event.primary.previous.price.toFixed(precision)} &rarr; {event.primary.current.price.toFixed(precision)}</span>
        <span>{comparisonSymbol} {comparisonField} {event.comparison.previous.price.toFixed(comparisonPrecision)} &rarr; {event.comparison.current.price.toFixed(comparisonPrecision)}</span>
        {event.timing&&<span>Both pairs’ pivots confirmed {eventAt(event.timing.all_pivots_confirmed_at)} · {event.clock_domain?'Match window closed':'UTC match window closed'} {eventAt(event.timing.matching_closed_at)} · {event.timing.required_shared_confirmation_bars} additional shared {event.timing.required_shared_confirmation_bars===1?"bar":"bars"} required</span>}
        {event.transitions.filter(entry=>entry.status==="SMT_INVALIDATED").map(entry=><span key={entry.status}>Invalidated {eventAt(entry.time)}</span>)}
      </div>;
      })}
    </div>}
    </div>
    {alternate&&<div className="pv-replacement">
      <PricePlot key={priceMode.prefs.mode} label={symbol} format={chartAt} digits={precision} prefs={priceMode.prefs}
        bars={unconfirmed?normalizeCandles(candles).slice(0,-1):normalizeCandles(candles)}/>
      {!!indicators?.length&&<small>Switch to Candlestick or Line to see studies on the original bars.</small>}
    </div>}
    <div className="chart-viewport-actions">
      {!drawMode&&<ModePicker control={priceMode} compact/>}
      <ChartOverlayEvidence annotations={annotations} precision={precision} at={at} candle={replayCandleTime}/>
      {(fullscreen||comparison||showDataLegend)&&<button className="snapshot-btn" type="button" aria-expanded={legendOpen}
        aria-controls={legendOpen?legendId:undefined} onClick={()=>setLegendChoices(choices=>({...choices,[legendMode]:!legendOpen}))}>Chart legend</button>}
      <button type="button" className="snapshot-btn" aria-label="Show recent candles" title="Show recent candles"
        onClick={()=>showRecentCandles(normalizeCandles(candles))}><SkipForward size={15}/></button>
      {showSnapshot&&<button type="button" className="snapshot-btn" aria-label="Snapshot" title="Download chart PNG" onClick={snapshot}><Camera size={15}/> Snapshot</button>}
      {showSnapshot&&<button type="button" className="snapshot-btn" aria-label="Copy image" title="Copy chart image to clipboard"
        disabled={copying} onClick={copyChartImage}><Copy size={15} aria-hidden="true"/> Copy image</button>}
      {copyStatus&&<span role="status">{copyStatus}</span>}
      {onSaveSnapshot&&<button ref={captureButtonRef} type="button" className="snapshot-btn save-chart-evidence" aria-label="Save chart evidence"
        title="Save chart evidence" disabled={alternate||snapshotDisabled||(savingSnapshot??localSavingSnapshot)} onClick={()=>{
        const canvas=chartRef.current?.takeScreenshot();
        if(!canvas)return;
        const png=canvas.toDataURL('image/png').split(',')[1];
        if(!png)return;
        if(controlledSnapshot) {
          void onSaveSnapshot(png);
        } else {
          setLocalSavingSnapshot(true);setLocalSnapshotStatus('');
          void onSaveSnapshot(png).then(()=>setLocalSnapshotStatus('Chart capture saved'))
            .catch(error=>setLocalSnapshotStatus(error instanceof Error?error.message:'Chart capture could not be saved'))
            .finally(()=>setLocalSavingSnapshot(false));
        }
      }}><FileCheck2 size={15} aria-hidden="true"/><span>Save chart evidence</span></button>}
      {captureStatus&&<span role="status">{captureStatus}</span>}
      <button type="button" className="snapshot-btn" aria-label={fullscreen?"Exit fullscreen":"Fullscreen chart"}
        title={fullscreen?"Exit fullscreen (Esc)":"Fullscreen chart"} onClick={()=>void toggleFullscreen()}>
        {fullscreen?<Minimize size={15}/>:<Maximize size={15}/>}
      </button>
      {fullscreenError&&<span role="status">{fullscreenError}</span>}
    </div>
  </div>;
}

export function TextField({label,value,onChange,placeholder='',type='text'}:{label:string;value:string;onChange:(v:string)=>void;placeholder?:string;type?:string}){
 return <label className="field"><span>{label}</span><Input type={type} value={value} placeholder={placeholder} onChange={e=>onChange(e.target.value)}/></label>
}
export function TextArea({label,value,onChange,placeholder='',rows=3}:{label:string;value:string;onChange:(v:string)=>void;placeholder?:string;rows?:number}){
 return <label className="field"><span>{label}</span><Textarea value={value} placeholder={placeholder} rows={rows} onChange={e=>onChange(e.target.value)}/></label>
}
export function Success({children}:{children:React.ReactNode}){return <p className="success-row"><Check size={16}/>{children}</p>}
export function useAsync<T>(fetcher:()=>Promise<T>, deps:unknown[]){const [data,setData]=useState<T|null>(null);const [error,setError]=useState('');const [loading,setLoading]=useState(true);
  useEffect(()=>{let active=true;setLoading(true);fetcher().then(d=>{if(active){setData(d);setError('')}}).catch(e=>{if(active)setError(e.message)}).finally(()=>{if(active)setLoading(false)});return()=>{active=false};},deps);return {data,error,loading,reload:(next:T)=>setData(next)};
}
