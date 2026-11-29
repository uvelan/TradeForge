import {FvgLayer} from './FvgLayer';
import {useEffect,useId,useLayoutEffect,useMemo,useRef,useState,type KeyboardEvent as ReactKeyboardEvent} from 'react';
import {CandlestickSeries,LineSeries,createChart,createSeriesMarkers,ColorType,CrosshairMode,LineStyle,LineType,MismatchDirection, type MouseEventParams, type IChartApi, type ISeriesApi, type IPriceLine, type SeriesMarker, type UTCTimestamp} from 'lightweight-charts';
import type { IndicatorResult } from './indicators';
import type { SmtEvent } from './smt';
import {useCandleColors} from './candleColors';
import {chartTimeOptions,useTimezone} from './timezone';
import {ArrowDownRight,ArrowUpRight,Camera,Check,ChevronDown,LoaderCircle,Maximize,Minimize,SkipForward,TriangleAlert} from 'lucide-react';
import {normalizeCandles,syncCandleMap,syncCandlestickSeries} from './candleSeriesSync';
import type {Candle, Timeframe} from './types';
import type {ChartLink} from './ChartLink';
import {DrawingLayer,type Anchor,type Drawing} from './Drawings';
import {installPlacement,type DrawPoint,type PlacementDrag} from './drawingPlacement';
import {sameAnchors,transformDrawing} from './drawingGeometry';

export function Badge({children,tone='neutral'}:{children:React.ReactNode;tone?:'neutral'|'green'|'red'|'amber'|'blue'}) {return <span className={`badge badge-${tone}`}>{children}</span>}
export function SectionTitle({eyebrow,title,action}:{eyebrow?:string;title:string;action?:React.ReactNode}){return <div className="section-title"><div>{eyebrow&&<span className="eyebrow">{eyebrow}</span>}<h2>{title}</h2></div>{action}</div>}
export function Card({children,className=''}:{children:React.ReactNode;className?:string}){return <div className={'card '+className}>{children}</div>}
export function Metric({title,value,change,icon}:{title:string;value:string;change?:string;icon?:React.ReactNode}) {return <div className="metric card"><div className="metric-top"><span>{title}</span>{icon&&<div className="metric-icon">{icon}</div>}</div><div className="metric-number">{value}</div><div className="metric-bottom">{change?<span className="subtle">{change}</span>:<span className="muted">Real records only · no estimates</span>}</div></div>}
export function Empty({icon,title,body}:{icon?:React.ReactNode;title:string;body:string}){return <div className="empty-state">{icon&&<div className="empty-icon">{icon}</div>}<strong>{title}</strong><p>{body}</p></div>}
export function Spinner(){return <LoaderCircle className="spinning" size={19}/>}
export function Notice({children,tone='amber'}:{children:React.ReactNode;tone?:'amber'|'blue'|'red'}){return <div className={`notice notice-${tone}`} role={tone==='red'?'alert':undefined}><TriangleAlert size={17}/><span>{children}</span></div>}
export function Select({value,onChange,options,label,disabled}:{value:string;onChange:(s:string)=>void;options:string[];label?:string;disabled?:boolean}){return <div className="select-wrap"><select aria-label={label} value={value} disabled={disabled} onChange={e=>onChange(e.target.value)}>{options.map(o=><option key={o} value={o}>{o === "DEMO" ? "DEMO (synthetic)" : o === "BINANCE_SPOT" ? "Binance Spot" : o}</option>)}</select><ChevronDown size={15}/></div>}
export function PriceChange({value}:{value:number}){return <span className={value>=0?'positive':'negative'}>{value>=0?<ArrowUpRight size={14}/>:<ArrowDownRight size={14}/>} {value>=0?'+':''}{value.toFixed(2)}%</span>}

export type ChartLevel = {id:string; price:number};
export type ComparisonPlacement = 'Overlay' | 'New pane';

export function CandleChart({candles,height=340,levels=[],drawMode=false,onAddLevel,showSnapshot=false,showDataLegend=false,drawingPrompt,symbol='EURUSD',precision=5,indicators,comparison,timeframe,focus,link,linkId,drawings,onAnchor,resolvePlacementAnchor,placementDraft,placementInteraction,placementDrag,requirePlacementCandle,onPlacementPreview,onDrawingSelect,directEdit,onSmtSelect,captureButtonRef,onSaveSnapshot,savingSnapshot,snapshotStatus,replayCandleTime,onReplayCandleSelect,onFocusPane,onSetTimeframe}:{
  candles:Candle[];height?:number;levels?:ChartLevel[];drawMode?:boolean;
  onAddLevel?:(price:number)=>void;showSnapshot?:boolean;showDataLegend?:boolean;symbol?:string;precision?:number;indicators?:IndicatorResult[]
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
  directEdit?:{selected:string;enabled:boolean;revision?:number;snap:boolean;save:(item:Drawing,anchors:Anchor[])=>void}; onSmtSelect?:(event:SmtEvent)=>void; captureButtonRef?:React.Ref<HTMLButtonElement>; onSaveSnapshot?:(png:string)=>Promise<void>; savingSnapshot?:boolean; snapshotStatus?:string;
  comparison?: {symbol:string; candles:Candle[]; precision:number; placement:ComparisonPlacement;
    onPlacementChange:(placement:ComparisonPlacement)=>void; fixedPlacement?:boolean; smt?:SmtEvent[]; smtWindowOnly?:boolean}
}){
  const element=useRef<HTMLDivElement>(null);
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
  const [localSnapshotStatus,setLocalSnapshotStatus]=useState("");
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
  markerEvents.current=comparison?.smt??[];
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
    const chart=createChart(element.current,{autoSize:true,
      layout:{background:{type:ColorType.Solid,color:'#080f18'},textColor:'#849bb2',fontFamily:'DM Sans, system-ui, sans-serif',fontSize:11,attributionLogo:true},
      grid:{vertLines:{color:'#162231'},horzLines:{color:'#162231'}},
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
    const toolLayer=new DrawingLayer(chart,series);
    paintLayer.current=toolLayer;
    fvgLayer.current=new FvgLayer(chart,series);
    series.attachPrimitive(fvgLayer.current);
    series.attachPrimitive(toolLayer);
    if(drawing.current)toolLayer.showPreview(draft.current);
    else toolLayer.select(editing.current?.selected??'');
    const release=link&&linkId?link.register(linkId,{chart,series,bars:()=>linkedBars.current,missing:setMissingLinkedTime,
      linkedTime:setCursorTime,fit:()=>chart.timeScale().fitContent(),setTimeframe:tf=>setTimeframeRef.current?.(tf)}):undefined;
    const scale=chart.timeScale();
    const viewport=()=>{editReset.current?.();clearKeyboard();updateReplayGuide();if(linkId)link?.viewport(linkId);};
    const activate=()=>{if(linkId)link?.activate(linkId);setMissingLinkedTime(undefined);};
    const leave=()=>{if(linkId)link?.clearCursor(linkId);};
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
            time=>linkedBars.current.has(time));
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
    const cancelOnEscape=(event:KeyboardEvent)=>{if(event.key==='Escape'&&!(event.target as Element|null)?.closest?.('dialog:modal'))input.cancelEdit();};
    const size=()=>[container.clientWidth,container.clientHeight];
    let dimensions=size();
    const resize=new ResizeObserver(()=>{
      const next=size();
      if(next[0]!==dimensions[0]||next[1]!==dimensions[1]){input.cancelEdit();clearKeyboard();}
      dimensions=next;
      updateReplayGuide();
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
      container.removeEventListener('pointerenter',activate);
      chart.unsubscribeClick(onClick);
      chart.unsubscribeCrosshairMove(onCrosshair);
      input.dispose();placementReset.current=undefined;editReset.current=undefined;
      keyboardInput.current=undefined;
      resize.disconnect();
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
  },[symbol,precision,link,linkId]);
  useLayoutEffect(()=>{placementReset.current?.();},[drawMode,placementInteraction,symbol,precision]);
  useLayoutEffect(()=>{keyboardInput.current?.clear();},[keyboardPlacement,symbol,precision]);
  useLayoutEffect(()=>{paintLayer.current?.showPreview(drawMode?placementDraft:undefined);},
    [drawMode,placementInteraction,placementDraft,symbol,precision]);
  useLayoutEffect(()=>{
    editReset.current?.();
    paintLayer.current?.select(drawMode?'':directEdit?.selected??'');
  },[drawMode,directEdit?.selected,directEdit?.enabled,directEdit?.revision,directEdit?.snap,
    comparison?.symbol,comparison?.placement,height,candles,symbol,precision]);
  useEffect(()=>{paintLayer.current?.update(drawings??[]);},[drawings,symbol,precision]);
  const comparisonSymbol=comparison?.symbol;
  const comparisonPrecision=comparison?.precision;
  const placement=comparison?.placement;
  useEffect(()=>{
    const chart=chartRef.current;
    if(!chart||!comparisonSymbol||comparisonPrecision===undefined)return;
    const overlay=placement==='Overlay';
    const pane=overlay?0:chart.addPane().paneIndex();
    if(!overlay)chart.panes()[0].setStretchFactor(2);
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
        if(!overlay)chart.panes()[0].setStretchFactor(1);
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
    linesRef.current=levels.map(level=>series.createPriceLine({price:level.price,color:'#edbd73',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:'LEVEL'}));
  },[levels,symbol,precision]);
  useEffect(()=>{
    const format=chartTimeOptions(zone);
    chartRef.current?.applyOptions({timeScale:{tickMarkFormatter:format.tick},localization:{timeFormatter:format.crosshair}});
  },[zone,symbol,precision]);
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
    const blockZones=(blocks?.current_obs?.items??[]).filter(blockVisible).slice(0,12).map(
      event=>({...event,c_time:event.candidate_time,kind:"ob" as const}));
    const crt=indicators?.find(indicator=>indicator.id==="candle_range_theory");
    const crtVisibility=crt?.crtVisibility;
    const crtZones=crtVisibility?.ranges!==false||crtVisibility?.midpoint!==false
      ?(crt?.current_crt?.items??[]).slice(0,8).map(event=>({
        kind:"crt" as const,direction:"BULLISH" as const,c_time:event.reference_start,
        remaining_lower:event.low,remaining_upper:event.high,fill:crtVisibility?.ranges!==false,
        midpoint:crtVisibility?.midpoint!==false?event.midpoint:undefined,
      })):[];
    fvgLayer.current?.update([...(gap?.current_fvgs?.items??[]).filter(gapVisible).slice(0,12),...blockZones,...crtZones],
      [...linkedBars.current.keys()]);
    for(const [indicatorIndex,indicator] of (indicators??[]).entries()){
      if(indicator.id==="candle_range_theory"){
        for(const event of [...(indicator.crt_sweeps??[]).slice(-16),...(indicator.crt_revisions??[]).slice(-16)]){
          if(!linkedBars.current.has(event.observation_time)||event.reason==="REFERENCE_CAP_REPLACEMENT")continue;
          const display=(event.state==="AMBIGUOUS"||event.state==="UNCERTAIN")?crtVisibility?.ambiguous:
            ["EXPANSION_OBSERVED","OPPOSITE_BOUNDARY_REACHED"].includes(event.state)?crtVisibility?.expansion:
            ["INVALIDATED","EXPIRED"].includes(event.state)?crtVisibility?.terminal:
            event.sweep_side==="HIGH"?crtVisibility?.high:crtVisibility?.low;
          if(display===false)continue;
          markers.push({time:event.observation_time as UTCTimestamp,shape:"circle",color:"#eabf52",
            position:event.sweep_side==="LOW"?"belowBar":"aboveBar",text:"CRT "+event.state.toLowerCase().replaceAll("_"," ")});
        }
        continue;
      }
      if(indicator.id==="order_blocks"){
        const live=(indicator.current_obs?.items??[]).filter(blockVisible).slice(0,12);
        const terminal=(indicator.ob_revisions??[]).filter(event=>blockVisible(event)&&
          ["FULLY_MITIGATED","INVALIDATED","EXPIRED"].includes(event.state)).slice(-12);
        for(const event of [...live,...terminal]){
          if(!linkedBars.current.has(event.observation_time))continue;
          const bullish=event.direction==="BULLISH";
          const state=event.state.toLowerCase().replaceAll("_"," ");
          markers.push({time:event.observation_time as UTCTimestamp,position:bullish?"belowBar":"aboveBar",
            shape:"circle",color:bullish?"#60a5fa":"#fb923c",text:"OB "+state});
        }
        continue;
      }
      if(indicator.id==="fair_value_gap"){
        for(const event of (indicator.revisions??[]).filter(event=>gapVisible(event)&&
          ["FULLY_MITIGATED","INVALIDATED","EXPIRED"].includes(event.state)).slice(-12)){
          if(!linkedBars.current.has(event.observation_time))continue;
          const bullish=event.direction==="BULLISH";
          markers.push({time:event.observation_time as UTCTimestamp,position:bullish?"belowBar":"aboveBar",
            shape:"circle",color:bullish?"#5eead4":"#f9a8d4",text:"FVG "+event.state.toLowerCase().replaceAll("_"," ")});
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
          markers.push({time:latestTime as UTCTimestamp,price:high?pool.upper:pool.lower,
            position:high?"atPriceTop":"atPriceBottom",shape:candidate?"square":"circle",color,
            text:(high?"EQH · BSL":"EQL · SSL")+(candidate?" candidate":"")});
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
            line.setData([{time:start as UTCTimestamp,value:price},{time:latestTime as UTCTimestamp,value:price}]);
          }
        }
        if(visible?.terminal)for(const pool of (indicator.pools??[]).filter(event=>
          ["BROKEN","INVALIDATED","EXPIRED"].includes(event.state)).slice(-12)){
          if(!linkedBars.current.has(pool.observation_time))continue;
          const high=pool.liquidity_side==="BSL";
          markers.push({time:pool.observation_time as UTCTimestamp,price:high?pool.upper:pool.lower,
            position:high?"atPriceTop":"atPriceBottom",shape:"circle",color:"#9ba7b9",text:pool.state});
        }
        for(const event of (indicator.sweeps??[]).slice(-20)){
          if(!linkedBars.current.has(event.observation_time)||event.state==="BROKEN")continue;
          const confirmed=event.state==="SWEPT";
          if(confirmed?!visible?.sweeps:!visible?.candidates)continue;
          const high=event.liquidity_side==="BSL";
          markers.push({time:event.observation_time as UTCTimestamp,
            price:(high?event.ohlc?.high:event.ohlc?.low)??(high?event.upper:event.lower),
            position:high?"atPriceTop":"atPriceBottom",shape:confirmed?"square":"circle",
            color:confirmed?"#e8bb79":"#9ba7b9",text:event.liquidity_side+(confirmed?" sweep":" candidate")});
        }
        continue;
      }
      if(indicator.id==="market_structure"){
        if(indicator.visibility?.swings)for(const pivot of (indicator.pivots??[]).slice(-40)){
          if(pivot.price===undefined||pivot.confirmation_bar_time===undefined||!linkedBars.current.has(pivot.confirmation_bar_time))continue;
          markers.push({
            time:pivot.confirmation_bar_time as UTCTimestamp,price:pivot.price,
            position:pivot.side==="HIGH"?"atPriceTop":"atPriceBottom",
            shape:"circle",color:"#e8bb79",
            text:pivot.classification==="UNCLASSIFIED"?(pivot.side==="HIGH"?"Swing high":"Swing low"):pivot.classification,
          });
        }
        const events=(indicator.breaks??[]).filter(event=>event.status==="confirmed" ?
          indicator.visibility?.breaks : indicator.visibility?.candidates).slice(-20);
        for(const event of events){
          if(event.break_price===undefined||event.break_time===undefined||event.level_price===undefined||!linkedBars.current.has(event.break_time))continue;
          const color=event.status!=="confirmed"?"#9ba7b9":event.direction==="BULLISH"?"#70ddb7":"#f29596";
          const bullish=event.direction==="BULLISH";
          markers.push({time:event.break_time as UTCTimestamp,price:event.break_price,
            position:bullish?"atPriceBottom":"atPriceTop",
            shape:event.status==="confirmed"?(bullish?"arrowUp":"arrowDown"):"circle",color,
            text:event.type.replaceAll("_"," ")});
          if(event.status!=="confirmed"||event.level_time===undefined||!linkedBars.current.has(event.level_time))continue;
          const key="structure:"+event.id;
          displayed.add(key);
          let line=lines.get(key);
          if(!line){
            line=chart.addSeries(LineSeries,{color,lineWidth:1,
              lineStyle:event.type==="CHOCH"?LineStyle.Dashed:LineStyle.Solid,
              priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false,autoscaleInfoProvider:()=>null});
            lines.set(key,line);
          }
          line.setData([{time:event.level_time as UTCTimestamp,value:event.level_price},
                        {time:event.break_time as UTCTimestamp,value:event.level_price}]);
        }
        continue;
      }
      if(indicator.render==="markers"){
        for(const [title,points] of Object.entries(indicator.series)){
          markers.push(...points.map(point=>({
            time:(point.pivot_time??point.time) as UTCTimestamp,price:point.value,
            position:title==="Swing high"?"atPriceTop" as const:"atPriceBottom" as const,
            shape:"circle" as const,color:"#e8bb79",text:title,
          })));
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
            pane??=indicator.render==="pane"?chart.addPane(false).paneIndex():0;
            const digits=indicator.unit==="price"?precision:2;
            line=chart.addSeries(LineSeries,{
              priceFormat:{type:"price",precision:digits,minMove:10**-digits},
              title:prefix+title+(provisional?" (developing)":""),
              color:colors[(index+indicatorIndex)%colors.length],lineWidth:1,priceLineVisible:false,
              lastValueVisible:!indicator.id.startsWith("previous_"),
              lineType:isRange?LineType.WithSteps:LineType.Simple,
              lineStyle:provisional?LineStyle.Dashed:LineStyle.Solid,
              pointMarkersVisible:isSession&&!provisional,
            },pane);
            lines.set(key,line);
          }else pane??=line.getPane().paneIndex();
          const byTime=new Map(visible.map(point=>[point.time,point.value]));
          line.setData(linkedBars.current.size&&isRange?[...linkedBars.current.keys()].map(time=>{
            const value=byTime.get(time);
            return value===undefined?{time:time as UTCTimestamp}:{time:time as UTCTimestamp,value};
          }):visible.map(point=>({time:point.time as UTCTimestamp,value:point.value})));
        }
      }
    }
    for(const [key,line] of lines){
      if(!displayed.has(key)){
        chart.removeSeries(line);
        lines.delete(key);
      }
    }
    if(markers.length){
      const plugin=createSeriesMarkers(series,markers.sort((a,b)=>a.time-b.time));
      return ()=>{if(chartRef.current===chart)plugin.detach();};
    }
  },[indicators,symbol,precision,link,linkId]);
  const smtEvents=comparison?.smt;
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
          color,lineWidth:2,lineStyle:event.status==="SMT_CONFIRMED"?0:2,
          priceScaleId:target.options().priceScaleId,priceLineVisible:false,lastValueVisible:false,
          crosshairMarkerVisible:false,autoscaleInfoProvider:()=>null,
        },target.getPane().paneIndex());
        const match=event[side];
        line.setData([match.previous,match.current].map(point=>({time:point.time as UTCTimestamp,value:point.price})));
        return line;
      });
    });
    const primaryBars=new Map(markerCandles.current.map(bar=>[bar.time,bar]));
    const markers=smtEvents.map(event=>({
      id:'smt:'+event.id,time:event.primary.current.time as UTCTimestamp,price:event.primary.current.price,
      position:event.direction==="bearish"?"atPriceTop" as const:"atPriceBottom" as const,
      shape:"circle" as const,
      color:event.status==="SMT_INVALIDATED"?"#7b8897":event.direction==="bearish"?"#f7a77d":"#93e3b8",
      size:0.75,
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
    const plugin=createSeriesMarkers(series,[...markers,...confirmations].sort((a,b)=>a.time-b.time));
    return()=>{if(chartRef.current===chart){plugin.detach();lines.forEach(line=>chart.removeSeries(line));}};
  },[smtEvents,symbol,precision,comparisonSymbol,comparisonPrecision,placement]);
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
  const hoveredSmt=smtEvents?.filter(event=>
    event.confirmation_bar_time===cursorTime||
    [event.primary.previous,event.primary.current,event.comparison.previous,event.comparison.current].some(pivot=>pivot.time===cursorTime));
  const timestamp=useMemo(()=>new Intl.DateTimeFormat("en-GB",{
    timeZone:zone,dateStyle:"medium",timeStyle:"short",
  }),[zone]);
  const at=(seconds:number)=>timestamp.format(seconds*1000);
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
    <div className="chart-plot-area"><div ref={element} className="chart-input" style={{height:'100%',width:'100%'}} aria-label="Interactive market candlestick chart"
      role={keyboardPlacement?'group':undefined} tabIndex={keyboardPlacement?0:undefined}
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
    {missingLinkedTime!==undefined&&link?.options.crosshair&&<span className="linked-no-candle" role="status">No candle at {timestamp.format(missingLinkedTime*1000)}</span>}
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
    {(fullscreen||comparison||showDataLegend)&&<div className="chart-data-legend" aria-label="Chart data">
      <div className="chart-legend-meta">
        {timeframe&&<strong>{timeframe}</strong>}
        {displayTime!==undefined&&<span>{timestamp.format(displayTime*1000)} · {zone}</span>}
        {comparison&&!comparison.fixedPlacement&&<Select label="Comparison placement" value={comparison.placement}
          options={['Overlay','New pane']} onChange={value=>comparison.onPlacementChange(value as ComparisonPlacement)}/>}
      </div>
      {legendRow(symbol,primaryBar,precision)}
      {comparison&&legendRow(comparison.symbol,comparisonBar,comparison.precision,true)}
      {comparison&&smtEvents&&<span className="chart-legend-meta">
        {comparison.smtWindowOnly&&'SMT within chart range · '}
        {smtEvents.filter(event=>event.status==="SMT_CONFIRMED").length} confirmed · {smtEvents.filter(event=>event.status==="SMT_CANDIDATE").length} candidates · {smtEvents.filter(event=>event.status==="SMT_INVALIDATED").length} invalidated
      </span>}
      {hoveredSmt?.map(event=><div key={event.id} className="chart-legend-meta">
        {event.status} · {event.direction} · {event.leader==="primary"?symbol:comparisonSymbol} broke its prior {event.direction==="bearish"?"high":"low"}
        <span>Pivot {at(event.primary.current.time)}</span>
        <span>{event.confirmed_at===null?"Awaiting confirmation":`Confirmed ${at(event.confirmed_at)}`}</span>
        <span>{symbol} {event.primary.previous.price.toFixed(precision)} â†’ {event.primary.current.price.toFixed(precision)}</span>
        <span>{comparisonSymbol} {event.comparison.previous.price.toFixed(comparisonPrecision)} â†’ {event.comparison.current.price.toFixed(comparisonPrecision)}</span>
        {event.timing&&<span>Both pairs’ pivots confirmed {at(event.timing.all_pivots_confirmed_at)} · UTC match window closed {at(event.timing.matching_closed_at)} · {event.timing.required_shared_confirmation_bars} additional shared bars required</span>}
        {event.transitions.filter(entry=>entry.status==="SMT_INVALIDATED").map(entry=><span key={entry.status}>Invalidated {at(entry.time)}</span>)}
      </div>)}
    </div>}
    </div>
    <div className="chart-viewport-actions">
      <button type="button" className="snapshot-btn" aria-label="Show recent candles" title="Show recent candles"
        onClick={()=>showRecentCandles(normalizeCandles(candles))}><SkipForward size={15}/></button>
      {showSnapshot&&<button type="button" className="snapshot-btn" title="Download chart PNG" onClick={snapshot}><Camera size={15}/> Snapshot</button>}
      {onSaveSnapshot&&<button ref={captureButtonRef} type="button" className="snapshot-btn" disabled={savingSnapshot??localSavingSnapshot} onClick={()=>{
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
      }}>Save chart evidence</button>}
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
 return <label className="field"><span>{label}</span><input type={type} value={value} placeholder={placeholder} onChange={e=>onChange(e.target.value)}/></label>
}
export function TextArea({label,value,onChange,placeholder='',rows=3}:{label:string;value:string;onChange:(v:string)=>void;placeholder?:string;rows?:number}){
 return <label className="field"><span>{label}</span><textarea value={value} placeholder={placeholder} rows={rows} onChange={e=>onChange(e.target.value)}/></label>
}
export function Success({children}:{children:React.ReactNode}){return <p className="success-row"><Check size={16}/>{children}</p>}
export function useAsync<T>(fetcher:()=>Promise<T>, deps:unknown[]){const [data,setData]=useState<T|null>(null);const [error,setError]=useState('');const [loading,setLoading]=useState(true);
  useEffect(()=>{let active=true;setLoading(true);fetcher().then(d=>{if(active){setData(d);setError('')}}).catch(e=>{if(active)setError(e.message)}).finally(()=>{if(active)setLoading(false)});return()=>{active=false};},deps);return {data,error,loading,reload:(next:T)=>setData(next)};
}
