import type {ChartLink} from "./ChartLink";
import { useEffect, useMemo, useState } from "react";
import { useStableCandles } from "./candleSeriesSync";
import { mergeMt5Candles, subscribeMt5Live } from "./mt5Stream";
import { visibleAt } from "./ReplayControls";
import {drawingChartProps,type DrawingBook} from './Drawings';
import { api } from "./api";
import {useChartIndicator} from "./indicators";
import { CandleChart, Select } from "./components";
import type { CandleRange, CandleResponse, ChartSource, ReplayPane, Timeframe } from "./types";
import {frameMinutes} from './types';
import { useWorkspacePreference } from "./useWorkspacePreference";
import {MaximizePane} from './PaneGrid';

export {frameMinutes} from './types';

export function useViewCandles(symbol: string, frame: Timeframe, source: ChartSource, refresh: number, cutoff?: number, follow=false, range?:CandleRange, frozen?:ReplayPane) {
  const key = JSON.stringify([symbol, frame, source, refresh,range]);
  // A return to the same key is a new request, not proof that its old pane is current.
  const generation = useMemo(() => ({}), [key, range, frozen]);
  const [result, setResult] = useState<{generation: object; data?: CandleResponse; error?: string}>();
  useEffect(() => {
    if (!symbol||frozen) return;
    let active = true;
    api.candles(symbol, frame, source, 600,false,range).then(data => {
      if (active) setResult({generation, data});
    }).catch(error => {
      if (active) setResult({generation, error: error.message});
    });
    return () => { active = false; };
  }, [generation, symbol, frame, source,range,frozen]);
  const replay = cutoff !== undefined;
  useEffect(() => {
    if (!follow || !symbol || source !== "MT5" || replay) return;
    let active = true;
    const stop = subscribeMt5Live({
      symbol,
      timeframe: frame,
      limit: 10,
      includeLatest: false,
      onCandles: update => {
        if (!active) return;
        setResult(current => {
          if (current?.generation !== generation || !current.data) return current;
          const next = mergeMt5Candles(current.data, update, 600);
          return next ? { generation, data: next } : current;
        });
      },
    });
    return () => { active = false; stop(); };
  }, [generation, symbol, frame, source, follow, replay]);
  const current = frozen ? ('error' in frozen ? {error:frozen.error,data:undefined} : {data:frozen,error:undefined}) :
    result?.generation === generation ? result : undefined;
  const bars = current?.data?.candles;
  const rawCandles = useMemo(()=>cutoff === undefined ? bars : bars && visibleAt(bars, cutoff, frameMinutes[frame] * 60),
    [bars,cutoff,frame]);
  const candles = useStableCandles(rawCandles);
  return {
    candles,
    error: current?.error,
    feed: current?.data,
  };
}

export function ChartView({number, active=true, mainSymbol, source, options, refresh, cutoff, precision,range,link,linkedFrame,linkedSymbol,frozen,
  drawingBook, armedDrawing, inspecting, selectedCandle, onCandleSelect, onConfigurationChange}: {
  number: number; active?:boolean; mainSymbol: string; source: ChartSource; options: string[]; refresh: number;
  cutoff?: number; precision: (symbol: string) => number;
  range?:CandleRange; link?:ChartLink; linkedFrame?:Timeframe; linkedSymbol?:string; frozen?:ReplayPane;
  armedDrawing?:import('./Drawings').ArmedDrawing; drawingBook?:DrawingBook; inspecting?:boolean; selectedCandle?:number; onCandleSelect?:(time:number)=>void; onConfigurationChange?:()=>void;
}) {
  const [savedSymbol, setSymbol] = useWorkspacePreference<string>(`view-${number}-symbol`, mainSymbol);
  const defaultFrame = number === 2 ? "H1" : number === 3 ? "M15" : "H4";
  const [savedFrame, setFrame] = useWorkspacePreference<Timeframe>(
    number === 2 ? "secondary-timeframe" : `view-${number}-frame`,
    defaultFrame, Object.keys(frameMinutes) as Timeframe[],
  );
  const frame=frozen?.timeframe??linkedFrame??savedFrame;
  const symbol = frozen?.symbol ?? linkedSymbol ?? (options.includes(savedSymbol) ? savedSymbol : mainSymbol);
  const {candles, error, feed} = useViewCandles(symbol, frame, source, refresh, cutoff,false,range,frozen);
  const [showIndicators,setShowIndicators]=useState(false);
  const closed = feed?.latest_unconfirmed && !frozen ? candles?.filter(bar=>bar.time!==feed.candles.at(-1)?.time) : candles;
  const last=closed?.at(-1);
  const indicators=useChartIndicator(Boolean(last)&&source!=="BINANCE_SPOT",closed??[],source,frame,symbol,cutoff,feed,Boolean(frozen),undefined,"view-"+number);
  return <section className="secondary-chart" aria-label={`Chart view ${number}`} data-inspecting={inspecting||undefined}>
    <div className="pane-label view-controls">
      {(frozen||linkedSymbol)?<span>{symbol}</span>:<Select label={`View ${number} instrument`} value={symbol} options={options} onChange={value=>{
        onConfigurationChange?.();
        setSymbol(value);
      }}/>}
      {(frozen||linkedFrame)?<span>{frame}</span>:<Select label={`View ${number} timeframe`} value={frame} options={Object.keys(frameMinutes)} onChange={value=>{
        onConfigurationChange?.();
        setFrame(value as Timeframe);
      }}/>}
      <MaximizePane/>
      <span className="pane-source">{source}{candles?.length?' · '+new Date(candles.at(-1)!.time*1000).toISOString().slice(0,16).replace('T',' '):''}</span>
    </div>
    <details onToggle={e=>setShowIndicators(e.currentTarget.open)}><summary>View {number} indicators</summary>
      {showIndicators&&indicators.controls}</details>
    {candles?.length ? <CandleChart key={`${symbol}-${frame}-${source}`} active={active} candles={candles} height={360}
      unconfirmed={closed?.length!==candles.length}
      symbol={symbol} timeframe={frame} indicators={indicators.chartData} precision={precision(symbol)} link={link} linkId={String(number)}
      onSetTimeframe={frozen||linkedFrame?undefined:value=>{onConfigurationChange?.();setFrame(value);}}
      {...(drawingBook?drawingChartProps(drawingBook,precision(symbol),Boolean(inspecting),armedDrawing):undefined)} drawings={drawingBook?.items}
      replayCandleTime={selectedCandle} onReplayCandleSelect={onCandleSelect} showSnapshot showDataLegend startLegendCollapsed/> :
      <div className="chart-loading" role="status">{error ?? (candles ? "No completed candles at this time" : "Loading candles…")}</div>}
  </section>;
}
