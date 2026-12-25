import { mt5Disabled, needsLiveMt5, offlineMessage } from './providerMode';
import type {BrokerSymbol,CandleRange,ChartSource,Plan,SourceName,SymbolName,Timeframe} from './types';

export class ApiError extends Error {constructor(public status:number,message:string,public replayError?:string){super(message);this.name='ApiError'}}

type RequestOptions = Pick<RequestInit, 'signal'>;

function isAbortError(error: unknown, signal?: AbortSignal | null): boolean {
  return Boolean(signal?.aborted || (error instanceof DOMException && error.name === 'AbortError') || (error instanceof Error && error.name === 'AbortError'));
}

function combineSignal(signal: AbortSignal | null | undefined, timeoutMs: number): AbortSignal {
  const timeout = AbortSignal.timeout(timeoutMs);
  if (!signal) return timeout;
  if (typeof AbortSignal.any === 'function') return AbortSignal.any([signal, timeout]);
  const controller = new AbortController();
  const cleanup = () => {
    signal.removeEventListener('abort', onCallerAbort);
    timeout.removeEventListener('abort', onTimeoutAbort);
  };
  const onCallerAbort = () => {
    cleanup();
    controller.abort(signal.reason);
  };
  const onTimeoutAbort = () => {
    cleanup();
    controller.abort(timeout.reason);
  };
  if (signal.aborted) {
    controller.abort(signal.reason);
    return controller.signal;
  }
  if (timeout.aborted) {
    controller.abort(timeout.reason);
    return controller.signal;
  }
  signal.addEventListener('abort', onCallerAbort, { once: true });
  timeout.addEventListener('abort', onTimeoutAbort, { once: true });
  return controller.signal;
}

export function isSafeResearchApiUrl(url: string): boolean {
  if (
    typeof url !== 'string' ||
    !url.startsWith('/research/api/') ||
    /[\x00-\x1f\x7f\\]/.test(url) ||
    /%2f|%5c/i.test(url)
  ) {
    return false;
  }
  try {
    const parsed = new URL(url, 'http://127.0.0.1');
    if (parsed.origin !== 'http://127.0.0.1' || !parsed.pathname.startsWith('/research/api/')) {
      return false;
    }
    const decoded = decodeURIComponent(parsed.pathname);
    if (/[\x00-\x1f\x7f\\]/.test(decoded) || decoded.split('/').some((seg) => seg === '..')) {
      return false;
    }
    return true;
  } catch {
    return false;
  }
}

export function escapeCsvCell(value: unknown): string {
  const raw = value == null ? '' : String(value);
  const safe = /^([=+@\-\t\r]|\s+[=+@\-])/.test(raw) ? "'" + raw : raw;
  return /[",\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

async function request<T>(url:string,options?:RequestInit):Promise<T> {
  if(mt5Disabled && needsLiveMt5(url)) throw new ApiError(0,offlineMessage);
  let response:Response;
  try {response=await fetch('/research/api'+url,{...options,headers:{...(options?.body instanceof FormData?{}:{'Content-Type':'application/json'}),...options?.headers}})}
  catch (error) {if(isAbortError(error, options?.signal)) throw error; throw new ApiError(0,'Backend unreachable. Start FastAPI on 127.0.0.1:8000.');}
  if(!response.ok){let message=`Request failed (${response.status})`;try{const body=await response.json();message=typeof body.detail==='string'?body.detail:JSON.stringify(body.detail||body)}catch{}throw new ApiError(response.status,message,response.headers?.get("X-Replay-Error")??undefined)}
  return response.json() as Promise<T>;
}
const post=<T>(url:string,payload:unknown,options?:RequestOptions)=>
  request<T>(url,{...options,method:'POST',body:JSON.stringify(payload)});
export const api={
  statementFile:<T>(file:File)=>request<T>('/statements',{method:'POST',body:file}),
  get:<T>(path:string,options?:RequestOptions)=>request<T>(path,options),post,
  overview:(options?:RequestOptions)=>request<import('./types').Overview>('/overview',options),
  brokerSymbols:(options?:RequestOptions)=>request<BrokerSymbol[]>('/market/mt5/symbols',options),
  candles:(symbol:string,timeframe:Timeframe,source:ChartSource,limit=240,includeLatest=false,range?:CandleRange,options?:RequestOptions)=>
    range?.coverage_selection && source==='DUKASCOPY_SAVED' && timeframe==='M5' && (symbol==='EURUSD'||symbol==='GBPUSD') ?
    request<import('./types').CandleResponse>('/forex/chart?'+new URLSearchParams({
      symbol,start:String(range.start),end:String(range.end),feed_id:range.coverage_selection.feed_id,pin:range.coverage_selection[symbol],
    }),options) :
    request<import('./types').CandleResponse>('/market/candles?'+new URLSearchParams({
      symbol,timeframe,source,limit:String(limit),include_latest:String(includeLatest),
      ...(range?{start:String(range.start),end:String(range.end),...(range.range_domain?{range_domain:range.range_domain}:{})}:{}),
    }),source==='MT5'&&includeLatest?{signal:combineSignal(options?.signal,12000)}:options),
  quote:(symbol:string,source:'MT5'|'DEMO',options?:RequestOptions)=>request<import('./types').MarketQuote>(`/market/quote?symbol=${encodeURIComponent(symbol)}&source=${encodeURIComponent(source)}`,options),
  marketDepth:(symbol:string,options?:RequestOptions)=>request<import('./types').MarketDepth>(`/market/mt5/depth?symbol=${encodeURIComponent(symbol)}`,options),
  trades:(options?:RequestOptions)=>request<import('./types').Trade[]>('/trades',options),
  preTradePlans:(options?:RequestOptions)=>request<import('./types').Trade[]>('/trades?pre_trade_eligible=true',options),
  createPlan:(plan:Plan)=>post<import('./types').Trade>('/trades',plan),
  trade:(id:string,options?:RequestOptions)=>request<import('./types').Trade>('/trades/'+encodeURIComponent(id),options),
  revisePlan:(id:string,version:number,plan:Plan)=>post<import('./types').Trade>(
    '/trades/'+encodeURIComponent(id)+'/revisions?expected_version='+encodeURIComponent(String(version)),plan),
  declinePlan:(id:string,reason:string)=>post<import('./types').Trade>('/trades/'+encodeURIComponent(id)+'/decline',{reason}),
  risk:(plan:Plan)=>post<import('./types').Risk>('/risk/evaluate',{plan}),
  createExport:(id:string,version?:number)=>post<{package_id:string;download_url:string}>(`/ai/exports/${encodeURIComponent(id)}${version?`?plan_version=${encodeURIComponent(String(version))}`:""}`,{}),
  closeTrade:(id:string,pnl:string,r:string,notes:string)=>post(`/trades/${encodeURIComponent(id)}/close`,{pnl_usd:pnl,result_r:r,notes}),
  packages:(options?:RequestOptions)=>request<import('./types').Package[]>('/ai/packages',options),
  reviews:(options?:RequestOptions)=>request<import('./types').Review[]>('/ai/reviews',options),
  importReview:(input:string|File)=>request<{id:string;assessment:string;verification:string}>('/ai/reviews',{method:'POST',body:input}),
  tradeJournalPage:(before?:string,options?:RequestOptions)=>request<{items:import('./types').Trade[];next_cursor:string|null}>(
    '/journal/trade-decisions'+(before?'?before='+encodeURIComponent(before):''),options),
  journal:(options?:RequestOptions)=>request<import('./types').JournalEntry[]>('/journal',options),
  addJournal:(kind:string,title:string,content:string,signal_reference?:import('./types').SignalReference,context?:import('./types').JournalContext)=>post<{id:string}>('/journal',{kind,title,content,signal_reference,...context}),
  datasets:(options?:RequestOptions)=>request<import('./types').Dataset[]>('/datasets',options),
  backtest:(symbol:SymbolName,timeframe:Timeframe,source:SourceName,range?:CandleRange,
    tick?:{id:string;slippage:string;commission:string;maxGap:string},options?:RequestOptions)=>
    request<import('./types').BacktestResult>('/backtest?'+new URLSearchParams({
      symbol,timeframe,source,...(range?{start:String(range.start),end:String(range.end)}:{}),
      ...(tick?{...(tick.id==="archive-range"?{tick_archive_range:"true"}:{tick_dataset_id:tick.id}),slippage_bps:tick.slippage,commission_bps:tick.commission,max_quote_gap_seconds:tick.maxGap}:{}),
    }),options),
  saveBacktest:(symbol:SymbolName,timeframe:Timeframe,source:SourceName,range?:CandleRange,
    tick?:{id:string;slippage:string;commission:string;maxGap:string})=>
    post<import('./types').BacktestRun>('/backtest/runs',{
      symbol,timeframe,source,...range,...(tick?{...(tick.id==="archive-range"?{tick_archive_range:true}:{tick_dataset_id:tick.id}),slippage_bps:tick.slippage,
        commission_bps:tick.commission,max_quote_gap_seconds:Number(tick.maxGap)}:{}),
    }),
  backtestRuns:(options?:RequestOptions)=>request<import('./types').BacktestRunSummary[]>('/backtest/runs',options),
  backtestRun:(id:string,options?:RequestOptions)=>request<import('./types').BacktestRun>('/backtest/runs/'+encodeURIComponent(id),options),
  startReplay:(symbol:string,timeframe:Timeframe,source:ChartSource,views:import('./types').ReplayViewRequest[],range?:CandleRange,windowBars?:number,smt_rules?:import('./smt').SmtRules)=>
    post<import('./types').ReplaySession>('/replay/sessions',{symbol,timeframe,source,views,smt_rules,...range,
      ...(windowBars===undefined && !range?.coverage_selection ? {} : {window_bars:windowBars??12})}),
  replays:(symbol:string,timeframe:Timeframe,source:ChartSource,options?:RequestOptions)=>
    request<{id:string;position:number;updated_at:string}[]>('/replay/sessions?'+new URLSearchParams({symbol,timeframe,source}),options),
  replay:(id:string,options?:RequestOptions)=>request<import('./types').ReplaySession>('/replay/sessions/'+encodeURIComponent(id),options),
  saveCheckpoint:(id:string,position:number,bookmarks:number[],selected?:import('./types').ReplaySelection|null)=>
    post('/replay/sessions/'+encodeURIComponent(id)+'/checkpoint',{position,bookmarks,...(selected === undefined ? {} : {selected})}),
  saveSnapshot:(png:string,symbol:string,timeframe:Timeframe,source:string,cutoff?:number,
    signal_reference?:import('./types').SignalReference,lanes?:import('./snapshotLanes').SnapshotLane[],decision_replay?:import('./types').DecisionReplay,replay_lanes?:('primary'|'comparison')[],chart_cutoff_native?:number,clock_replay_session_id?:string)=>post<{id:string}>('/chart-snapshots',{png,symbol,timeframe,source,cutoff,signal_reference,lanes,decision_replay,replay_lanes,chart_cutoff_native,clock_replay_session_id}),
  importMt5:(symbol:SymbolName,timeframe:Timeframe,limit:number)=>post('/market/import/mt5',{symbol,timeframe,limit}),
  importCoverageHour:(symbol:string,hour:number,file:File)=>{
    const body=new FormData();body.append('file',file);
    return request<{tick_dataset:{rows:number}}>('/forex/bi5?'+new URLSearchParams({symbol,hour:String(hour)}),{method:'POST',body});
  },
  importCoverageCsv:(symbol:string,day:string,file:File)=>{
    const body=new FormData();body.append('file',file);
    return request('/forex/candles?'+new URLSearchParams({symbol,day}),{method:'POST',body});
  },
  importReviewed:(file:File)=>{
    const body=new FormData();body.append('file',file);
    return request<{source_sha256:string;partitions:{id:string}[]}>('/market/import/reviewed',{method:'POST',body});
  },
  importBi5:async(symbol:SymbolName,day:string,file:File,hour:string)=>{
    const f=new FormData();f.append('file',file);
    const q=new URLSearchParams({symbol,day});if(hour)q.set('hour',hour);
    return request<{tick_dataset:{id:string;rows:number};candle_rows:number}>(`/market/import/bi5?${q}`,{method:'POST',body:f});
  },
  importDeals:()=>post('/market/import/mt5-deals?days=30',{}),
};
