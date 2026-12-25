import {Agents} from './Agents';
import {clearAgentParams,indiaAgentExchange,pushWorkspace,readAgentTab,useAgentHistory,useWorkspaceEntry,workspaceEntry} from './agentNavigation';
import {DataCenter} from './DataCenter';
import {ErrorBoundary} from './ErrorBoundary';
import {useWorkspaceNavigation} from './useWorkspaceNavigation';
import {policy} from './markets/providerPolicy';
import {EventInbox} from './EventInbox';
import {ChartButton} from './PaperCharts';
import {MethodLibrary} from './MethodLibrary';
import {ProviderSettings,QuoteMonitor} from './markets/ProviderPanel';
import {YahooTerminal,yahooPair} from './markets/YahooTerminal';
import {readDeskSetting,saveDeskSetting} from './markets/model';
import {DailyRecords,DailyOverview,ResearchStatus,readDecisionLink,DecisionPage} from './markets/DailyEvidence';
import {menu,type Section} from './workspaceMenu';
import {YahooDaily} from './markets/YahooDaily';
import {kiteReturn} from './markets/kiteCallback';
import { mt5Disabled, offlineMessage } from './providerMode';
import {PlanAssessment} from './PlanAssessment';
import {smtTime,smtInstant} from './smtClock';
import {Input, SearchInput, SelectControl, Textarea} from './FormControls';
import { MatchText } from './SearchableDropdowns';
import {StrategyDraftSource} from './MidnightStrategy';
import {BrokerHeartbeat} from './BrokerHeartbeat';
import {MidnightReplay, MidnightJournalLink} from './MidnightReplay';
import {LondonSetup} from './LondonSetup';
import StatementReconciliation from './StatementReconciliation';
import {JournalPaper} from './PlanPaper';
import {dukascopyBid,snapshotLane} from './snapshotLanes';
import {type DecisionLocation,SnapshotDetails,ReopenCapture,useCaptureSelection} from './SnapshotDetails';
import LearningCoach from './LearningCoach';
import LearningDrill from './LearningDrill';
import {lazy,Suspense,useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import { Crosshair, Eraser,   ListFilter,  Minus,  Activity,Archive,ArrowDownToLine,ArrowRight,ArrowUpRight,BarChart3,BookOpen,BrainCircuit,CalendarClock,CheckCircle2,ChevronRight,Clock3,CloudOff,Database,Download,ExternalLink,FileCheck2,FileText,FlaskConical,FolderOpen,Layers,Menu,Plus,Radio,RefreshCw,ChevronDown,ShieldCheck,ShieldAlert,Target,TrendingUp,Upload, X, Zap} from 'lucide-react';
import {api,ApiError,isSafeResearchApiUrl} from './api';
import {type ComparisonPlacement,Badge,CandleChart,Card,Empty,Metric,Notice,PriceChange,SectionTitle,Select,Spinner,Success,TextArea,TextField} from './components';
import type {BacktestResult,BacktestRun,BacktestRunSummary,ReplaySelection,ReplaySession,ReplayViewRequest,BrokerSymbol,CandleRange,CandleResponse,ChartSource,Dataset,JournalEntry,JournalContext,Overview,Package,Plan,Review,SourceName,SymbolName,Timeframe,Trade} from './types';
import {SavedRange} from './SavedRange';
import {useBinanceCandles} from './useBinanceCandles';
import './style.css';
import './workspace.css';
import './terminalWorkspace.css';
import './terminalRail.css';
import './drawingTools.css';
import './obsidian.css';
import './workspaceDock.css';
import {MarketSwitch, MarketWorkspace, type Market} from './markets/MarketWorkspace';
import {TerminalSurface, ChartJournal, ChartPassEditor, DecisionTags} from './TerminalSurface';
import {InspectorSettingsRow} from './IndicatorPanel';
import {useStableCandles} from './candleSeriesSync';
import {TERMINAL_SHORTCUT_GUIDE,isEditableOrModalElement,resolveTerminalShortcut} from './terminalKeyboard';
import {mergeMt5Candles,subscribeMt5Live,type Mt5TransportMode} from './mt5Stream';
import {TimezonePicker,useTimestampFormat,useTimezone} from './timezone';
import {CandleColorSettings} from './candleColors';
import {useWorkspacePreference} from './useWorkspacePreference';
import {ChartView,frameMinutes,useViewCandles} from './chartViews';
import {ChartPanes,paneCounts,type PaneLayout} from './ChartPanes';
import {PaneGrid,MaximizePane} from './PaneGrid';
import {useChartIndicator} from './indicators';
import {comparisonLabels,prependSmtHistory,smtCoverageNotice,smtFeed,useComparisonMode,useSmt,type SmtRules} from './smt';
import {SmtMonitor} from './SmtMonitor';
import {FrozenSmtReceipt} from './FrozenSmtReceipt';
import {ReplayEvidencePanels} from './ReplayEvidencePanels';
import {ArchiveSmtWatch} from './ArchiveSmtWatch';
import {ArrivalPanel} from './ArrivalPanel';
import {QuoteRecorder} from './QuoteRecorder';
import {DukascopyImport} from './DukascopyImport';
import {ForexLab, DesktopAlerts} from './ForexLab';
import {PaperWorkspace} from './ForwardDesk';
import {RecordingHub} from './RecordingHub';
import { JournalNavigation } from './markets/JournalLink';
const MarketDesk = lazy(() => import('./markets/MarketDesk'));
import {replayAvailability,replayTime} from './replayClock';
import {ReplayControls, visibleAt} from './ReplayControls';
import {archiveViewIds, FrozenReplayCoverage, ReplayCandleInspector, replayPaneName, type ArchivePane, type ArchiveViewId} from './ArchiveReplay';
import {SignalExplorer,readSignalLink,signalSummary,type SignalRecord} from './SignalExplorer';
import {DataTrust} from './DataTrust';
import {CommandPalette,CommandSettings,type CommandTarget} from './CommandPalette';
import {DockPanel,PanelActions,PanelDeck,WorkspacePanels,WorkspaceSplitter} from './WorkspacePanels';
import {WorkspacePresets} from './WorkspacePresets';
import {SessionIntelligence} from './SessionIntelligence';
import {SimulationEvidence} from './SimulationEvidence';
import {ChartLink} from './ChartLink';
import {DrawingToolbox,DrawingToolIcon,drawingToolGroups,drawingChartProps,usePaneDrawingBooks,tools as drawingTools,type DrawingTool,type Drawing} from './Drawings';
import {PlanHistory} from './PlanHistory';
import {StrategyBuilder} from './StrategyBuilder';
import {ThreeCandleCrt} from './ThreeCandleCrt';
import type {EvidenceChartLocation} from './StrategyEvaluation';
import {ForexCoverage} from './ForexCoverage';
import {MonthReplay} from './MonthReplay';
import {HistoricalResearch} from './HistoricalResearch';
import {Sparkline, SubTabNav} from './ObsidianComponents';
import EvidenceSmtMatrix from './EvidenceSmtMatrix';
import WatchlistMarketDepth from './WatchlistMarketDepth';
import TradeJournalAnalytics from './TradeJournalAnalytics';
import {MarketDepth} from './MarketDepth';

type ChartLocation = Partial<EvidenceChartLocation> & {brokerSymbol?:string;indicator?:string;decision?:DecisionLocation['decision'];pairedCoverage?:boolean;sequence:number};

const initialPlan:Plan={symbol:'EURUSD',direction:'BUY',strategy:'CRT / Market Structure',session:'LONDON',timeframe:'M5',context:'',observation:'',evidence:'',hypothesis:'',setup:'',trigger:'',invalidation:'',management:'No automatic execution. Manual exit at planned levels.',entry:'',stop:'',target:'',equity_usd:'10000',risk_percent:'0.5',pip_value_per_lot_usd:'10'};
const draftKey='tradeforge.planner.draft.v1';
const revisionKey='tradeforge.planner.revision.v1';
function loadDraft():Plan|null {
  try {
    const saved=JSON.parse(localStorage.getItem(draftKey)??'null') as Plan|null;
    if(saved&&Object.entries(initialPlan).every(([key,value])=>typeof saved[key as keyof Plan]===typeof value)
      &&(['EURUSD','GBPUSD','USDJPY','XAUUSD'].includes(saved.symbol)||(saved.symbol==='AUDUSD'&&Boolean(saved.strategy_reference))))return saved;
  }catch{/* Invalid drafts require a new plan. */}
  return null;
}
const snippets={context:'H1 structure and session trend; verify higher timeframe bias.',observation:'M5 price swept a prior session extreme and re-entered the range.',evidence:'Document exact candle times and levels; no historical edge established.',hypothesis:'If reclaim holds, next impulse may reach opposite range liquidity.',setup:'Candidate range and sweep: unconfirmed until close.',trigger:'Wait for M5 close back inside the reference range.',invalidation:'Structure breaks beyond the sweep with a completed candle.'};
function ChartTabPanel({active,children}:{active:boolean;children:React.ReactNode}){
  const [visited,setVisited]=useState(active);
  useEffect(()=>{if(active)setVisited(true);},[active]);
  if(!active&&!visited)return null;
  return <div hidden={!active} inert={!active}>{children}</div>;
}

function readForexLink() {
  const query=new URLSearchParams(location.search);
  if(!kiteReturn&&query.has('dataCenter'))return {page:'collection'} as const;
  if(!kiteReturn&&readAgentTab()&&!indiaAgentExchange())return {page:'agents'} as const;
  if(query.has('midnight'))return {page:'terminal'} as const;
  const id=query.get('plan'), version=Number(query.get('plan_version'));
  if(id && /^[A-Za-z0-9_-]{1,100}$/.test(id) && Number.isSafeInteger(version) && version>0)
    return {page:'plans',id,version} as const;
  if(readSignalLink(query))return {page:'signals'} as const;
}

function clearForexLink(midnightOnly=false) {
  const url=new URL(location.href);
  const params=url.searchParams;
  if(params.has('midnight')){
    for(const key of ['midnight','learning','regimes','paperMonitor','policy','reference','at','case','tf','run','strategy','version','strategy_run'])params.delete(key);
  }
  if(!midnightOnly){
    clearAgentParams(params);
    for(const key of ['plan','plan_version','scan.event','scan.revision','dataCenter'])params.delete(key);
  }
  if(!midnightOnly&&readAgentTab())pushWorkspace(url);
  else if(url.href!==location.href)history.replaceState(history.state,'',url);
}

function App(){
  const [revision,refresh]=useState(0);
  const restore=useCallback(()=>refresh(n=>n+1),[]);
  return <Workspace key={revision} restore={restore}/>;
}

function Workspace({restore}:{restore:()=>void}){
  const entry=workspaceEntry();
  const [market,select]=useWorkspacePreference<Market>('market','forex',['forex','india'],
    kiteReturn||indiaAgentExchange()?'india':entry?(entry.venue==='FX'?'forex':'india'):undefined);
  const [link,setLink]=useState(readForexLink);
  useAgentHistory(market==='india'&&!link,restore);
  const decision=readDecisionLink();
  if(decision&&!kiteReturn&&!link)return <ErrorBoundary label="decision view"><DecisionPage scope={{venue:decision.venue,symbol:decision.symbol}} plan={decision.plan}/></ErrorBoundary>;
  if(market==='india'&&!link)return <ErrorBoundary label="India market workspace" resetKey={market}><MarketWorkspace market="india" select={switchMarket}/></ErrorBoundary>;
  function switchMarket(next:Market) {
    if(next===(link?'forex':market))return;
    clearForexLink();
    setLink(undefined);
    select(next);
  }
  return <ForexWorkspace select={switchMarket} initialLink={link} restore={restore}/>;
}

function ForexWorkspace({select,initialLink,restore}:{select:(market:Market)=>void;initialLink:ReturnType<typeof readForexLink>;restore:()=>void}){
  const {zone}=useTimezone();
  const entry=workspaceEntry();
  const restored=entry?.venue==='FX'?menu.find(item=>item.id===entry.section)?.id:undefined;
  const [section,setSection]=useWorkspacePreference<Section>('page','overview',menu.map(item=>item.id),initialLink?.page??restored);
  useWorkspaceEntry('FX',section);
  useAgentHistory(section==='agents'||!!history.state?.agentExit,restore);
  const [terminalTab,setTerminalTab]=useWorkspacePreference<'chart'|'evidence'|'watchlist'|'journal'|'recordings'|'paper'|'lab'|'markets'>('terminal-tab','chart',['chart','evidence','watchlist','journal','recordings','paper','lab','markets']);
  const {open:sidebar,setOpen:setSidebar,trigger,sidebar:side,main}=useWorkspaceNavigation(section);
  const [reload,setReload]=useState(0);
  const [recording,setRecording]=useState('');
  const [midnight,setMidnight]=useState(initialLink?.page==='terminal');
  useEffect(()=>{
    if(initialLink)setSection(initialLink.page);
    if(initialLink?.page==='terminal')setTerminalTab('chart');
  },[initialLink]);
  const [selectedSignal,selectSignal]=useState<SignalRecord>();
  const [terminalPlan,setTerminalPlan]=useState(false);
  const [incomingPlan,setIncomingPlan]=useState<Plan>();
  const [journalSignal,setJournalSignal]=useState<SignalRecord>();
  const [journalContext,setJournalContext]=useState<JournalContext>();
  function journalFrom(context:JournalContext,signal?:SignalRecord){
    setJournalLocation(undefined);setJournalContext(context);setJournalSignal(signal);go('journal');
  }
  const [reviewPlan,setReviewPlan]=useState("");
  const [planLocation,setPlanLocation]=useState<{id:string;version?:number}|undefined>(
    initialLink?.page==='plans'?initialLink:undefined
  );
  const [journalLocation,setJournalLocation]=useState<JournalEntry>();
  const [dataLocation,setDataLocation]=useState<Dataset>();
  const [chartLocation,setChartLocation]=useState<ChartLocation>();
  const [indicatorCommands,setIndicatorCommands]=useState<{id:string;label:string}[]>([]);
  useEffect(()=>{
    const controller=new AbortController();
    api.get<{id:string;label:string}[]>('/indicators',{signal:controller.signal}).then(values=>{if(!controller.signal.aborted)setIndicatorCommands(values);}).catch(()=>{});
    return()=>{controller.abort();};
  },[]);
  const openChart=(location:Omit<ChartLocation,'sequence'>)=>{
    setChartLocation(previous=>({...location,sequence:(previous?.sequence??0)+1}));setTerminalTab('chart');go('terminal');
  };

  const [overview,setOverview]=useState<Overview|null>(null);const [overviewLoading,setOverviewLoading]=useState(true);const [backendError,setBackendError]=useState('');
  const refresh=useCallback(()=>setReload(v=>v+1),[]);
  useEffect(()=>{const controller=new AbortController();setOverviewLoading(true);api.overview({signal:controller.signal}).then(x=>{if(!controller.signal.aborted){setOverview(x);setBackendError('')}}).catch(e=>{if(!controller.signal.aborted)setBackendError(e.message)}).finally(()=>{if(!controller.signal.aborted)setOverviewLoading(false)});return()=>{controller.abort()}},[reload]);
  const signalRequest=useRef(0);
  useLayoutEffect(()=>()=>{signalRequest.current++;},[]);
  const go=(s:Section)=>{
    signalRequest.current++;
    const link=readForexLink();
    if(link&&link.page!==s)clearForexLink();
    if(s!=='terminal')setMidnight(false);
    if(s!=='plans')setPlanLocation(undefined);
    setSection(s);setSidebar(false);setTerminalPlan(false);
  };
  function planFromChart(seed:Partial<Plan>) {
    if(loadDraft()&&!window.confirm('Replace the unsaved local draft with this chart context?'))return;
    try{localStorage.removeItem(revisionKey);}catch{}
    setIncomingPlan({...initialPlan,...seed});
    if(section==='terminal')setTerminalPlan(true);else go('plans');
  }
  async function openSignal(reference:import('./types').SignalReference) {
    const request=++signalRequest.current;
    const record=await api.get<SignalRecord>(`/indicators/signals/${encodeURIComponent(reference.event_key)}?status=${encodeURIComponent(reference.status)}`);
    if(request!==signalRequest.current)return;
    clearForexLink();
    const url=new URL(location.href);url.searchParams.set('scan.event',record.event_key);url.searchParams.set('scan.revision',record.status);
    history.replaceState(null,'',url);selectSignal(record);go('signals');
  }
  async function openCommand(target:CommandTarget){
    if(target.type==='signal'&&target.status){await openSignal({event_key:target.id,status:target.status});return;}
    if(target.type==='plan'){setPlanLocation({id:target.id});go('plans');return;}
    if(target.type==='journal'){
      setJournalLocation(await api.get<JournalEntry>('/journal/entries/'+encodeURIComponent(target.id)));go('journal');return;
    }
    if(target.type==='dataset'){
      setDataLocation(await api.get<Dataset>('/datasets/'+encodeURIComponent(target.id)));go('data');
    }
  }
  const planner=<Planner embedded={section==='terminal'} refresh={refresh} openSignal={openSignal} initialLocation={planLocation} onPassSaved={()=>go('journal')} onLesson={(plan_reference,snapshot_id)=>journalFrom({plan_reference,snapshot_id})} incoming={incomingPlan} onConsume={()=>setIncomingPlan(undefined)} onReview={id=>{setReviewPlan(id);go("ai");}}/>;
  const [density,setDensity]=useWorkspacePreference<'compact'|'comfortable'>('density','compact',['compact','comfortable']);
  const [railOpen,setRailOpen]=useState(false);
  return <div data-density={density} className={'app-shell '+(section==='terminal'?'terminal-shell '+(railOpen?'nav-wide':'nav-rail'):'')}>
    <a className="skip-workspace" href="#workspace-content">Skip to workspace content</a>
    <aside id="forex-navigation" ref={side} className={'sidebar '+(sidebar?'side-open':'')}>
      <div className="brand"><div className="brand-mark"><TrendingUp size={20} strokeWidth={2.5}/></div><div><strong>Trade<span>Forge</span></strong><small>RESEARCH TERMINAL</small></div></div>
      <div className="workspace-name"><div className="workspace-avatar">TF</div><div className="workspace-text"><strong>Forex workspace</strong><span>Charts and research</span></div></div>
      <div className="nav-category">WORKSPACE</div><nav>{menu.slice(0,7).map(m=><button className={'nav-item '+(section===m.id?'selected':'')} key={m.id} aria-current={section===m.id?'page':undefined} aria-label={m.name} title={m.name} onClick={()=>go(m.id)}><m.icon size={18} strokeWidth={1.8}/><span>{m.name}</span></button>)}</nav>
      <div className="nav-category nav-category-second">LIBRARY & CONFIG</div><nav>{menu.slice(7).map(m=><button className={'nav-item '+(section===m.id?'selected':'')} key={m.id} aria-current={section===m.id?'page':undefined} aria-label={m.name} title={m.name} onClick={()=>go(m.id)}><m.icon size={18} strokeWidth={1.8}/><span>{m.name}</span></button>)}</nav>
      <div className="sidebar-bottom">
        <div className="risk-safety"><ShieldCheck size={18}/><div><strong>Execution Locked</strong><p>No automated orders enabled</p></div></div>
        <div className="profile"><div className="profile-avatar">U</div><div><strong>Local Trader</strong><span>Single-user edition</span></div></div>
      </div>
    </aside>
    {sidebar&&<button className="mobile-shade" aria-label="Close navigation" onClick={()=>setSidebar(false)}/>}
    <main className="main" ref={main} tabIndex={0}>
      <header className="topbar">
        <div className="topbar-start"><button className="icon-btn mobile-menu" onClick={()=>setSidebar(true)} ref={trigger} aria-controls="forex-navigation" aria-expanded={sidebar} aria-label="Open navigation"><Menu size={21}/></button>{section==='terminal'&&<button className="terminal-nav-switch icon-btn" aria-label={railOpen?'Collapse workspace navigation':'Expand workspace navigation'} aria-expanded={railOpen} onClick={()=>setRailOpen(value=>!value)}><Menu size={18}/></button>}<MarketSwitch market="forex" select={select}/><div className="breadcrumb"><ChevronRight size={15}/> <strong>{menu.find(m=>m.id===section)?.name}</strong></div></div>
        <div className="topbar-end">{section==='terminal'&&<div id="terminal-layout-slot" hidden={terminalTab!=='chart'} inert={terminalTab!=='chart'}/>}<CommandPalette onTarget={openCommand} commands={[
          ...menu.map(item=>({id:item.id,label:item.name,run:()=>go(item.id)})),
          ...watchSymbols.map(symbol=>({id:'instrument:'+symbol,label:'Open '+symbol,run:()=>openChart({symbol})})),
          ...indicatorCommands.map(item=>({id:'indicator:'+item.id,label:'Add '+item.label,run:()=>openChart({indicator:item.id})})),
        ]}/><div className="topbar-mode"><span className="dot green"/> LOCAL MODE</div><div className="topbar-sep"/><span className="topbar-date"><CalendarClock size={16}/> {new Date().toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:zone})}</span><button className="icon-btn" aria-label="Refresh data" onClick={refresh}><RefreshCw size={17}/></button><EventInbox/></div>
      </header>
      {backendError&&<div className="error-banner" role="alert"><CloudOff size={18}/><span>API offline: {backendError}. Start the API using <code>start-api.ps1</code>.</span><button type="button" className="small-tool" onClick={refresh}>Retry</button></div>}
      <DesktopAlerts/>
      <div className="page-content" id="workspace-content" tabIndex={-1} key={section}>
      <ErrorBoundary label="workspace section" resetKey={section}>
      {section==='overview'&&<Dashboard onReplay={openChart} overview={overview} loading={overviewLoading} error={backendError} onRetry={refresh} go={go}/>}
      {section==='terminal'&&(
        <>
          <SubTabNav
            tabs={[
              {id:'chart',label:'Terminal (Chart & Orders)'},
              {id:'evidence',label:'Evidence & SMT Matrix'},
              {id:'watchlist',label:'Watchlist & Order Book'},
              {id:'journal',label:'Trade Journal & Analytics'},
              {id:'recordings',label:'Recordings'},
              {id:'paper',label:'Paper trading'},
              {id:'lab',label:'Forex Lab'},
              {id:'markets',label:'Connected markets'},
            ]}
            active={terminalTab}
            onChange={id=>setTerminalTab(id as typeof terminalTab)}
            rightSlot={<>{terminalTab==='chart'&&<ChartButton/>}<span>{terminalTab==='markets'?'EXPLICIT CONNECTIONS':mt5Disabled?'OFFLINE · MT5 DISABLED':'RESEARCH ONLY'}</span></>}
          />
          <div id="terminal-tab-content" role="tabpanel" aria-labelledby={`terminal-tab-${terminalTab}`}>
            <ErrorBoundary label="terminal tab" resetKey={terminalTab}>
            {({recordings:'Recordings',paper:'Paper trading',lab:'Forex Lab',markets:'Connected markets'} as Partial<Record<typeof terminalTab,string>>)[terminalTab]&&
              <h1 className="obsidian-visually-hidden">{({recordings:'Recordings',paper:'Paper trading',lab:'Forex Lab',markets:'Connected markets'} as Partial<Record<typeof terminalTab,string>>)[terminalTab]}</h1>}

            <ChartTabPanel active={terminalTab==='chart'}>
              {midnight?<MidnightReplay onClose={()=>{clearForexLink(true);setMidnight(false);}}/>:<><div className="chart-resources"><button className="text-button" onClick={()=>setMidnight(true)}>Midnight FVG playbook</button> <a className="text-button" href="/?midnight-study=gbp-short" target="_blank" rel="noopener">June 12 annotated charts <ArrowUpRight size={14} aria-hidden/></a></div><Terminal expanded active={terminalTab==='chart'} onJournalReturn={openChart} onLeaveDecision={()=>setChartLocation(undefined)} onPlan={planFromChart} onSignal={openSignal} onChartLesson={snapshot_id=>journalFrom({snapshot_id})} initialLocation={chartLocation}/></>}
            </ChartTabPanel>
            {terminalTab==='markets'&&<ErrorBoundary label="market desk" resetKey={terminalTab}><Suspense fallback={<p role="status">Loading market desk…</p>}><JournalNavigation.Provider value={async id=>{
              const entry=await api.get<JournalEntry>('/journal/entries/'+encodeURIComponent(id));
              setJournalSignal(undefined);setJournalContext(undefined);setJournalLocation(entry);go('journal');
            }}><MarketDesk market="forex"/></JournalNavigation.Provider></Suspense></ErrorBoundary>}
            {terminalTab==='lab'&&<ForexLab paper={()=>setTerminalTab('paper')}/>}
            {terminalTab==='paper'&&<PaperWorkspace/>}
            {terminalTab==='recordings'&&<RecordingHub selected={recording} select={setRecording} library={()=>go('data')}/>}
            {terminalTab==='evidence'&&(
              <EvidenceSmtMatrix
                onRecordDecision={seed=>planFromChart(seed??{})}
                onOpenChart={mt5Disabled?undefined:loc=>openChart(loc)}
                onOpenSignal={ref=>void openSignal(ref)}
              />
            )}
            {terminalTab==='watchlist'&&(
              mt5Disabled ? <Notice>{offlineMessage} Order book and live quotes require the connected terminal.</Notice> :
              <WatchlistMarketDepth
                onOpenChart={({symbol,timeframe,source})=>openChart({brokerSymbol:symbol,timeframe,source})}
              />
            )}
            {terminalTab==='journal'&&(
              <TradeJournalAnalytics
                dataRevision={reload}
                onPlan={()=>planFromChart({})}
                onReturnToDecision={openChart}
                onOpenChart={loc=>openChart(loc)}
              />
            )}
            </ErrorBoundary>
          </div>
        </>
      )}
      {section==='signals'&&<SignalExplorer onTerminal={openChart} selected={selectedSignal} onSelect={selectSignal} onOpenPlan={(id,version)=>{setPlanLocation({id,version});go("plans");}} onJournal={(signal,snapshot_id)=>journalFrom({snapshot_id},signal)} onPlan={(signal,snapshot_id)=>{
        const {primary,timeframe}=signal.provenance;
        const last=signal.transitions.at(-1)!;
        const cutoff=signal.clock_domain==='MT5_BROKER_LABEL'?signal.knowledge_available_at_utc:smtInstant(signal,last.time,last.status);
        planFromChart({symbol:primary.symbol as SymbolName,timeframe,strategy:'SMT research',snapshot_id,knowledge_cutoff_utc:snapshot_id||cutoff==null?undefined:new Date(cutoff*1000).toISOString(),
          context:`${primary.source} · ${primary.feed_id} · ${primary.price_basis}`,
          evidence:signalSummary(signal),signal_reference:{event_key:signal.event_key,status:signal.status}});
      }}/>}
      {(section==='plans'||section==='terminal'&&terminalPlan)&&
        (section==='terminal'?<TerminalSurface title="Trade plan" active close={()=>setTerminalPlan(false)}>
          {planner}
        </TerminalSurface>:planner)}
      {section==='agents'&&<Agents venue="FX" refresh={reload}/>}
      {section==='collection'&&<DataCenter/>}
      {section==='ai'&&<AIPage refresh={refresh} initialTrade={reviewPlan}/>}
      {section==='lab'&&<div className="strategy-builder"><PageHeading title="Strategy laboratory" action={<div className="page-links">
        <a href="#lab-daily">Daily backtest</a><a href="#lab-history">Historical replay</a><a href="#lab-simulation">Simulation</a>
      </div>}/>
        <ThreeCandleCrt/>
        <div id="lab-daily" tabIndex={-1}><YahooDaily venue="FX" lab/></div>
        <div id="lab-history" className="workspace-stack" tabIndex={-1}><MonthReplay/><HistoricalResearch openChart={openChart}/></div>
        <div id="lab-simulation" tabIndex={-1}><StrategyLab/></div></div>}
      {section==='builder'&&<StrategyBuilder openChart={openChart} onPlan={planFromChart}/>}
      {section==='journal'&&<Journal onReturn={openChart} refresh={refresh} initialEntry={journalLocation} incoming={journalSignal} initialContext={journalContext}
        clearLink={()=>{setJournalSignal(undefined);setJournalContext(undefined);}}
        openPlan={(id,version)=>{setPlanLocation({id,version});go('plans');}}
        openSignal={openSignal}/>}
      {section==='data'&&<><DataLibrary onRecording={key=>{setRecording(key);setTerminalTab('recordings');go('terminal');}} refresh={refresh} initialDataset={dataLocation} openReplay={range=>openChart({symbol:'EURUSD',timeframe:'M5',source:'DUKASCOPY_SAVED',range,pairedCoverage:true})}/><StatementReconciliation/></>}
      {section==='settings'&&<SettingsPage density={density} onDensity={setDensity}/>}
      </ErrorBoundary>
      </div>
      <footer className="footer"><span>TRADEFORGE • RESEARCH ENVIRONMENT • SINGLE USER</span><span>Charts by <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView</a> · UTC storage · {zone}</span></footer>
    </main>
  </div>
}

function PageHeading({title,action,daily}:{title:string;action?:React.ReactNode;daily?:'overview'|'archive'}){
  return <div className="page-heading">
    <div><h1>{title}</h1></div>
    {daily==='overview'&&<DailyOverview venue="FX"/>}
    {daily==='archive'&&<DailyRecords venue="FX"/>}
    {action&&<div className="page-heading-actions">{action}</div>}
  </div>;
}

const watchSymbols:SymbolName[]=['EURUSD','GBPUSD','USDJPY','XAUUSD'];
const localSources:SourceName[]=['MT5_SAVED','DUKASCOPY_SAVED','DEMO'];
type TerminalSource=ChartSource|'YAHOO';
const chartSources:TerminalSource[]=mt5Disabled?localSources:['MT5','YAHOO','MT5_SAVED','DUKASCOPY_SAVED','BINANCE_SPOT','DEMO'];
const chartTimeframes:Timeframe[]=['M1','M3','M5','M15','M30','H1','H4','D1'];
type ChartLevel=import('./components').ChartLevel;
type ReplayLoadKind='quick'|'archive'|'resume';
const archiveReplayLimit=5000;
const evidenceBookmarksKey='tradeforge.workspace.evidence-bookmarks.v1';
type EvidenceBookmark={
  id:string; session_id:string; source:ChartSource; symbol:string; timeframe:Timeframe;
  position:number; view:ArchiveViewId; instrument:string; candle_timeframe:Timeframe;
  time:number; cutoff:number; utc_time?:number|null; created_at:string;
};
function loadEvidenceBookmarks():EvidenceBookmark[]{
  try{
    const parsed:unknown=JSON.parse(localStorage.getItem(evidenceBookmarksKey)??'[]');
    if(Array.isArray(parsed))return parsed.filter((item):item is EvidenceBookmark=>
      Boolean(item&&typeof item.id==='string'&&typeof item.session_id==='string'&&typeof item.time==='number'&&typeof item.cutoff==='number')).slice(0,25).map(item=>item.source==='MT5'||item.source==='MT5_SAVED'?{...item,utc_time:null}:item);
  }catch{}
  return [];
}
type TerminalProps = {onJournalReturn?:(location:DecisionLocation)=>void;onLeaveDecision?:()=>void;expanded?:boolean;active?:boolean;onPlan?:(seed:Partial<Plan>)=>void;
  onSignal?:(reference:import('./types').SignalReference)=>Promise<void>; initialLocation?:ChartLocation;onChartLesson?:(snapshot:string)=>void};

function validLiveResponse(value:CandleResponse,symbol:string,frame:Timeframe){
  return value?.source==='MT5'&&!value.synthetic&&(!value.symbol||value.symbol===symbol)
    &&(!value.timeframe||value.timeframe===frame)&&!!value.candles?.length;
}

function initialSource(): ChartSource {
  if (mt5Disabled) {
    try {
      const saved = localStorage.getItem('tradeforge.workspace.source');
      const choice = localSources.find(item => item === saved);
      if (choice) return choice;
    } catch { /* Storage is optional. Show the source picker. */ }
  }
  return 'MT5';
}

function Terminal(props: TerminalProps) {
  const [viewCount,setViewCount]=useWorkspacePreference('chart-views','1',paneCounts);
  // Keep the ordinary terminal preference intact across offline launch and exit.
  const [source,setSource]=useWorkspacePreference<TerminalSource>(
    mt5Disabled ? 'offline-source' : 'source', initialSource(), chartSources,
  );
  const [brokerSymbol,setBrokerSymbol]=useWorkspacePreference<string>('broker-symbol','EURUSD');
  const [ignoreLocation,ignore]=useState<ChartLocation>();
  const [manualPair,setManualPair]=useState(()=>yahooPair(readDeskSetting('tf.yahoo.fx.pair')??'')??yahooPair(brokerSymbol)??'EURUSD');
  const requested=props.initialLocation?.source;
  useEffect(()=>{
    if(mt5Disabled&&requested)setSource(requested);
    else if(props.initialLocation&&source==='YAHOO')setSource(requested??'MT5');
  },[props.initialLocation, requested, setSource]);
  if (mt5Disabled && !chartSources.includes(source)) {
    return <section className="card" aria-label="Offline market data" style={{padding:'1rem'}}>
      <h3>{offlineMessage}</h3>
      <p>Choose an imported archive or explicitly start a synthetic chart. No live prices are available.</p>
      <div style={{display:'flex',flexWrap:'wrap',gap:8}}>
        <button type="button" className="btn btn-secondary" onClick={()=>setSource('MT5_SAVED')}>Saved MT5</button>
        <button type="button" className="btn btn-secondary" onClick={()=>setSource('DUKASCOPY_SAVED')}>Saved Dukascopy</button>
        <button type="button" className="btn btn-outline" onClick={()=>setSource('DEMO')}>Use synthetic demo</button>
      </div>
      <p className="muted">Use Data Library to inspect imported partitions and their coverage.</p>
    </section>;
  }
  function selectPair(value:string){
    setManualPair(value);saveDeskSetting('tf.yahoo.fx.pair',value);
  }
  function sourcePicker(symbol:string){
    return <Select label="Market data source" value={source} options={chartSources} onChange={next=>{
      if(next==='YAHOO'){
        ignore(props.initialLocation);
        selectPair(yahooPair(symbol)??manualPair);
      }
      if(source==='YAHOO'&&next==='MT5'&&yahooPair(brokerSymbol)!==manualPair)setBrokerSymbol(manualPair);
      setSource(next as TerminalSource);
    }}/>;
  }
  if(source==='YAHOO')return <YahooTerminal pair={manualPair} onPair={selectPair} active={props.active!==false}
    viewCount={viewCount} setViewCount={setViewCount} picker={sourcePicker(manualPair)}/>;
  return <TerminalChart {...props} initialLocation={ignoreLocation===props.initialLocation?undefined:props.initialLocation}
    source={source} setSource={setSource} brokerSymbol={brokerSymbol} viewCount={viewCount} setViewCount={setViewCount}
    setBrokerSymbol={setBrokerSymbol} sourcePicker={sourcePicker}/>;
}

function TerminalChart({expanded=false,active=true,onPlan,onSignal,initialLocation,onChartLesson,onLeaveDecision,onJournalReturn,source,setSource,brokerSymbol,setBrokerSymbol,sourcePicker,viewCount,setViewCount}:
  TerminalProps & PaneLayout & {source:ChartSource;setSource:(value:ChartSource)=>void;brokerSymbol:string;
    setBrokerSymbol:React.Dispatch<React.SetStateAction<string>>;sourcePicker:(symbol:string)=>React.ReactNode}){
  const [strip,setStrip]=useState<HTMLDivElement|null>(null);
  const [mobileControls,setMobileControls]=useState(false);
  const [surface,setSurface]=useState<'layers'|'sessions'|'decision'|'inspector'>();
  useLayoutEffect(()=>{if(!active)setSurface(undefined);},[active]);
  const [journalRevision,setJournalRevision]=useState(0);
  const captureButton=useRef<HTMLButtonElement>(null);
  const terminalClock=useTimestampFormat();
  const [planPrices,setPlanPrices]=useState<string[]>([]);
  const [captureState,setCaptureState]=useState<{
    generation:object; saving:boolean; id?:string; status?:string;
  }>();
  const liveCaptureGeneration=useRef<object|null>(null);
  const captureSequence=useRef(0);
  const {zone}=useTimezone();
  const [forexSymbol,setSymbol]=useWorkspacePreference<SymbolName>('forex-symbol','EURUSD',watchSymbols);
  const [timeframe,setTimeframe]=useWorkspacePreference<Timeframe>('timeframe','M5',chartTimeframes);
  const [selectedRange,setRange]=useState<CandleRange|undefined>(initialLocation?.range);
  const [draftDirty,setDraftDirty]=useState(false);
  const savedSource=source==='MT5_SAVED'||source==='DUKASCOPY_SAVED';
  const rangeDirty=savedSource&&draftDirty;
  const isBinance=source==='BINANCE_SPOT';
  const symbol=isBinance?'BTCUSDT':source==='MT5'?brokerSymbol:forexSymbol;
  const [comparisonPreference,setComparisonSymbol]=useWorkspacePreference<string>('chart-comparison','auto');
  const comparisonSymbol=comparisonPreference==='auto'?
    (symbol==='EURUSD'&&timeframe==='M5'&&(savedSource||source==='MT5')?'GBPUSD':'none'):comparisonPreference;
  const range=useMemo(()=>{
    if(!savedSource)return undefined;
    if(selectedRange?.coverage_selection && (source!=='DUKASCOPY_SAVED'||forexSymbol!=='EURUSD'||
        timeframe!=='M5'||comparisonSymbol!=='GBPUSD')){
      return {start:selectedRange.start,end:selectedRange.end,range_domain:"UTC" as const};
    }
    return selectedRange;
  },[savedSource,selectedRange,source,forexSymbol,timeframe,comparisonSymbol]);
  const exactEvidence=Boolean(initialLocation?.evidencePath&&initialLocation.symbol===forexSymbol&&
    initialLocation.timeframe===timeframe&&initialLocation.source===source&&initialLocation.range===range);
  useEffect(()=>{
    if(!initialLocation?.symbol&&!initialLocation?.brokerSymbol)return;
    if(initialLocation.source && !mt5Disabled)setSource(initialLocation.source);
    else if(!initialLocation.source&&source==='BINANCE_SPOT')setSource('MT5');
    if(initialLocation.timeframe)setTimeframe(initialLocation.timeframe);
    setRange(initialLocation.range);
    if(initialLocation.pairedCoverage)setComparisonSymbol('GBPUSD');
    const market = initialLocation.brokerSymbol ?? initialLocation.symbol;
    if(market)setBrokerSymbol(market);
    if(initialLocation.symbol)setSymbol(initialLocation.symbol);
  },[initialLocation]);
  const [instruments,setInstruments]=useState<BrokerSymbol[]>([]);
  const [symbolError,setSymbolError]=useState('');
  const [directoryRetry,reloadDirectory]=useState(0);
  const [pollError,setPollError]=useState('');
  const [sessionZones,setSessionZones]=useState<Record<string,Drawing>>({});
  const updateZone=useCallback((id:string,drawing?:Drawing)=>{
    setSessionZones(current=>{
      if(drawing)return {...current,[id]:drawing};
      if(!current[id])return current;
      const next={...current};delete next[id];return next;
    });
  },[]);
  const digits=instruments.find(item=>item.name===symbol)?.digits ?? (isBinance?2:symbol==='EURUSD'||symbol==='GBPUSD'?5:3);
  const [data,setData]=useState<CandleResponse|null>(null);
  const dataRef=useRef<CandleResponse|null>(null);
  useLayoutEffect(()=>{dataRef.current=data;},[data]);
  const [error,setError]=useState('');const [busy,setBusy]=useState(true);
  const [refreshCount,setRefreshCount]=useState(0);
  const [link]=useState(()=>new ChartLink());
  const [linkCrosshair,setLinkCrosshair]=useWorkspacePreference('link-crosshair','off',['on','off']);
  const [linkRange,setLinkRange]=useWorkspacePreference('link-range','off',['on','off']);
  const [linkZoom,setLinkZoom]=useWorkspacePreference('link-zoom','off',['on','off']);
  const [linkInstrument,setLinkInstrument]=useWorkspacePreference('link-instrument','off',['on','off']);
  const [linkTimeframe,setLinkTimeframe]=useWorkspacePreference('link-timeframe','off',['on','off']);
  const [linkReplay,setLinkReplay]=useWorkspacePreference('link-replay','on',['on','off']);
  link.options={crosshair:linkCrosshair==='on',range:linkRange==='on',zoom:linkZoom==='on'};

  const [showSmt,setShowSmt]=useWorkspacePreference('show-smt','on',['on','off']);
  const [smtWidth,setSmtWidth]=useWorkspacePreference<string>('smt-width','3');
  const [smtAlignment,setSmtAlignment]=useWorkspacePreference<string>('smt-alignment','0');
  const [smtTolerance,setSmtTolerance]=useWorkspacePreference<string>('smt-tolerance','0.5');
  const [smtConfirmation,setSmtConfirmation]=useWorkspacePreference<string>('smt-confirmation','1');
  const [placement,setPlacement]=useWorkspacePreference<ComparisonPlacement>('comparison-placement','Overlay',['Overlay','New pane']);
  const [levels,setLevels]=useState<ChartLevel[]>([]);
  const [levelHistory,setLevelHistory]=useState<{undo:ChartLevel[][];redo:ChartLevel[][]}>({undo:[],redo:[]});
  const [replayIndex,setReplayIndex]=useState<number|null>(null);
  const [loadedReplay,setLoadedReplay]=useState<{generation:object;session:ReplaySession;comparisonOverride?:'Auto'|'Positive'|'Inverse'}>();
  const [londonNote,setLondonNote]=useState<{session:string;at:number;open:number;note:string;side:string;eligible:boolean}>();
  const [replaySelection,setReplaySelection]=useState<ReplaySelection>();
  const [evidenceBookmarks,setEvidenceBookmarks]=useState<EvidenceBookmark[]>(loadEvidenceBookmarks);
  const [bookmarkStatus,setBookmarkStatus]=useState('');
  const restoreRequest=useRef<EvidenceBookmark|undefined>(undefined);
  const [restoreSequence,setRestoreSequence]=useState(0);
  const checkpointPending=useRef(false);
  const [replayBusy,setReplayBusy]=useState<ReplayLoadKind>();
  const [replayError,setReplayError]=useState<{kind:ReplayLoadKind;message:string;recovery?:ReplayViewRequest[]}>();
  const replayLoadSequence=useRef(0);
  const replayPending=useRef(false);
  const [savedReplays,setSavedReplays]=useState<{id:string;position:number;updated_at:string}[]>([]);
  const replayListSequence=useRef(0);
  const [quotes,setQuotes]=useState<Record<string,number|null>>({});
  const [mt5Transport,setMt5Transport]=useState<Mt5TransportMode>('idle');
  const replayActiveRef=useRef(false);
  const indicatorScope=JSON.stringify([source,symbol,timeframe,range]);
  const primaryLoadGeneration=useMemo(()=>({}),
    [symbol,timeframe,source,expanded,refreshCount,range,initialLocation,exactEvidence,restoreSequence]);
  const replaySession=loadedReplay?.generation===primaryLoadGeneration ? loadedReplay.session : undefined;
  const replayData=replaySession?.market;
  const replayActive=replayIndex!==null&&Boolean(replayData);
  const restoredRequest=replayActive?replaySession?.request:undefined;
  const restoredBounds=restoredRequest&&((restoredRequest.start??undefined)!==range?.start||
    (restoredRequest.end??undefined)!==range?.end||restoredRequest.range_domain!==range?.range_domain);
  const replayArchive=replayActive&&Boolean(replaySession?.request?.window_bars);
  const invalidateReplayLoad=useCallback(()=>{
    replayLoadSequence.current++;
    replayPending.current=false;
    setReplayBusy(undefined);
    setReplayError(undefined);
  },[]);
  useLayoutEffect(()=>{
    invalidateReplayLoad();
    return ()=>{
      replayLoadSequence.current++;
      replayPending.current=false;
    };
  },[primaryLoadGeneration,viewCount,comparisonSymbol,linkReplay,linkInstrument,linkTimeframe,invalidateReplayLoad]);
  const [loadedPrimaryGeneration,setLoadedPrimaryGeneration]=useState<object>();
  const [loadedIndicatorScope,setLoadedIndicatorScope]=useState("");
  const [outage,setOutage]=useState<{generation:object;message:string;attempt:number;pending:boolean;pair?:string}>();
  const issued=source==='MT5'&&!exactEvidence&&!replayActive&&outage?.generation===primaryLoadGeneration?outage:undefined;
  const retryDelay=issued?Math.min(30,5*2**Math.min(issued.attempt,3)):5;
  const disconnected=useCallback((message:string,previous?:CandleResponse|null)=>{
    const pair=previous?.is_forex===false?undefined:yahooPair(previous?.forex_currencies?.join('')??symbol);
    setData(null);setQuotes({});setPollError('');
    setOutage({generation:primaryLoadGeneration,message,pair,attempt:0,pending:false});
  },[primaryLoadGeneration,symbol]);
  const refreshCandles=useCallback(()=>setRefreshCount(n=>n+1),[]);
  const live=useBinanceCandles(isBinance,timeframe,refreshCandles);
  const historical=useMemo(()=>data?.source===source?data.candles:[],[data,source]);
  const liveRows=live?.candles ?? [];
  const candles=isBinance&&liveRows.length
    ? [...new Map([...historical,...liveRows].map(row=>[row.time,row])).values()].sort((a,b)=>a.time-b.time).slice(-600)
    : historical;
  const replayLinked=replayArchive||linkReplay==='on';
  const replayStep=frameMinutes[timeframe]*60;
  const archiveCutoff=replayArchive&&replayIndex!==null ? replayData?.replay_cutoffs?.[replayIndex] : undefined;
  const rawVisibleCandles=useMemo(()=> {
    if (!replayData||replayIndex===null)return candles;
    return archiveCutoff===undefined ? replayData.candles.slice(0,replayIndex+1)
      : visibleAt(replayData.candles,archiveCutoff,replayStep);
  },[replayData,replayIndex,candles,archiveCutoff,replayStep]);
  const visibleCandles=useStableCandles(rawVisibleCandles);
  const cutoff=archiveCutoff??(replayActive?visibleCandles.reduce((known,bar)=>
    Math.max(known,bar.time+replayStep,bar.available_at??0),0):undefined);
  const brokerReplay=(source==='MT5'||source==='MT5_SAVED') && replayActive;
  const boundaryBar=visibleCandles.at(-1);
  // Chart coordinates remain native. A missing projection cannot authorize a frozen decision.
  const decisionCutoff=brokerReplay ? archiveCutoff!==undefined&&replayIndex!==null
    ? replayData?.replay_cutoffs_utc?.[replayIndex]??null
    : replayAvailability(boundaryBar,replayStep,true) : cutoff;
  const unverifiedDecision=brokerReplay && decisionCutoff==null;
  const cutoffLabel=unverifiedDecision && cutoff!=null ? replayTime(undefined,cutoff,true)
    : decisionCutoff!=null ? terminalClock(decisionCutoff*1000)+' · '+zone : '';
  const companionScope=(view:'2'|'3'|'4')=>{
    const pane=replayArchive?replaySession?.views[view]:undefined;
    return {scope:pane&&'candles' in pane?`${source}:${pane.symbol}:${pane.timeframe}`:'',
      candles:pane&&'candles' in pane?pane.candles:undefined,step:pane?frameMinutes[pane.timeframe]*60:replayStep};
  };
  const drawingBooks=usePaneDrawingBooks(cutoff,{scope:expanded?`${source}:${symbol}:${timeframe}`:'',
    candles:replayArchive?replayData?.candles:undefined,step:replayStep},
    companionScope('2'),companionScope('3'),companionScope('4'));
  const drawingBook=drawingBooks.primary;
  const {interaction,setInteraction}=drawingBook;
  const picking=interaction.mode==='plan';
  const picked=picking?interaction.prices:planPrices;
  useEffect(()=>{
    if(source!=='MT5')return;
    let active=true;
    api.brokerSymbols().then(items=>{
      if(!active)return;
      setSymbolError('');
      setInstruments(items);
      setBrokerSymbol(current=>items.some(item=>item.name===current)?current:
        items.find(item=>yahooPair(current)&&yahooPair(item.name)===yahooPair(current))?.name??current);
    }).catch(error=>{if(active)setSymbolError(error.message)});
    return()=>{active=false};
  },[source,refreshCount,directoryRetry]);
  useEffect(()=>{
    const controller=new AbortController();
    setBusy(true);setOutage(undefined);setError('');setPollError('');setData(null);setReplayIndex(null);setLoadedReplay(undefined);setReplaySelection(undefined);setPlanPrices([]);
    setInteraction(current=>current.mode==='plan'?{mode:'navigate'}:current);
    const pendingRestore=restoreRequest.current;
    const decision=pendingRestore && pendingRestore.symbol===symbol && pendingRestore.source===source && pendingRestore.timeframe===timeframe
      ? {session_id:pendingRestore.session_id,position:pendingRestore.position,view:pendingRestore.view,time:pendingRestore.time}
      : initialLocation?.decision;
    if(decision&&(pendingRestore||(initialLocation&&symbol===initialLocation.symbol&&source===initialLocation.source&&timeframe===initialLocation.timeframe))){
      api.replay(decision.session_id,{signal:controller.signal}).then(session=>{
        if(controller.signal.aborted)return;
        setLoadedReplay({generation:primaryLoadGeneration,session});
        setReplaySelection({view:decision.view,time:decision.time});
        setReplayIndex(decision.position);
        if(restoreRequest.current===pendingRestore)restoreRequest.current=undefined;
      }).catch(e=>{if(!controller.signal.aborted)setError(e.message);}).finally(()=>{if(!controller.signal.aborted)setBusy(false);});
      return ()=>{controller.abort();};
    }
    (exactEvidence?api.get<CandleResponse>(initialLocation!.evidencePath!,{signal:controller.signal}):
      api.candles(symbol,timeframe,source,expanded?600:200,source==='MT5',range,{signal:controller.signal}))
      .then(main=>{
        if(controller.signal.aborted)return;
        if(source==='MT5'&&!exactEvidence&&!validLiveResponse(main,symbol,timeframe)){
          disconnected('No usable MT5 candles received.');return;
        }
        setData(main);setLoadedIndicatorScope(indicatorScope);setLoadedPrimaryGeneration(primaryLoadGeneration);
      })
      .catch(e=>{
        if(controller.signal.aborted)return;
        if(source==='MT5'&&!exactEvidence)disconnected(e.message);
        else{setError(e.message);setData(null);}
      })
      .finally(()=>{if(!controller.signal.aborted)setBusy(false)});
    return()=>{controller.abort()};
  },[symbol,timeframe,source,expanded,refreshCount,range,initialLocation,exactEvidence,primaryLoadGeneration]);
  // Keep the failed chart generation pinned. Retry only this feed and restore
  // a full window before resubscribing, so an outage cannot leave a price gap.
  const retryNow=useCallback(()=>{
    setOutage(current=>current&&!current.pending?{...current,pending:true}:current);
  },[]);
  useEffect(()=>{
    if(!issued||!active)return;
    if(!issued.pending){
      const timer=window.setTimeout(retryNow,retryDelay*1000);
      return ()=>window.clearTimeout(timer);
    }
    let cancelled=false;
    api.candles(symbol,timeframe,'MT5',expanded?600:200,true).then(main=>{
      if(cancelled)return;
      if(!validLiveResponse(main,symbol,timeframe))throw Error('No usable MT5 candles received.');
      setData(main);setLoadedIndicatorScope(indicatorScope);setLoadedPrimaryGeneration(primaryLoadGeneration);
      setError('');setPollError('');setOutage(undefined);reloadDirectory(n=>n+1);
    }).catch(e=>{
      if(!cancelled)setOutage({...issued,attempt:issued.attempt+1,pending:false,message:e.message});
    });
    return ()=>{cancelled=true;};
  },[issued,active,retryNow,retryDelay,primaryLoadGeneration,symbol,timeframe,expanded,indicatorScope]);
  useEffect(()=>{
    replayActiveRef.current=replayIndex!==null;
  },[replayIndex]);
  useEffect(()=>{
    if(source!=='MT5'||issued||busy||error||replayIndex!==null||exactEvidence||loadedPrimaryGeneration!==primaryLoadGeneration){
      setMt5Transport('idle');
      return;
    }
    let subscribed=true;
    const stop=subscribeMt5Live({
      symbol,
      timeframe,
      limit:10,
      includeLatest:true,
      quoteSymbols:expanded?watchSymbols:[],
      onCandles:update=>{
        if(!subscribed||replayActiveRef.current)return;
        if(!validLiveResponse(update,symbol,timeframe)){
          disconnected('No usable MT5 candles received.',dataRef.current);return;
        }
        setPollError('');
        setData(current=>{
          const next=mergeMt5Candles(current,update,expanded?600:200);
          return next===undefined?current:next;
        });
      },
      onQuotes:next=>{
        if(!subscribed||replayActiveRef.current)return;
        setQuotes(next);
      },
      onError:message=>{
        if(!subscribed||replayActiveRef.current)return;
        disconnected(message,dataRef.current);
      },
      onTransportChange:mode=>{
        if(subscribed)setMt5Transport(mode);
      },
    });
    return()=>{subscribed=false;stop();};
  },[source,symbol,timeframe,busy,error,replayIndex,expanded,issued,disconnected,exactEvidence,loadedPrimaryGeneration,primaryLoadGeneration]);
  useEffect(()=>{
    if(!expanded){setQuotes({});return;}
    if(source!=='DEMO'){if(source!=='MT5')setQuotes({});return;}
    setQuotes({});
    let active=true;
    void Promise.all(watchSymbols.map(async s=>{
      try{const q=await api.quote(s,'DEMO');return [s,q.bid] as const}
      catch{return [s,null] as const}
    })).then(entries=>{if(active)setQuotes(Object.fromEntries(entries))});
    return()=>{active=false};
  },[expanded,source]);
  useEffect(()=>{
    if(!expanded)return;
    setLevelHistory({undo:[],redo:[]});
    try{
      const raw=window.localStorage.getItem(`tf-levels:${source}:${symbol}:${timeframe}`);
      const arr=raw?JSON.parse(raw):[];
      setLevels(Array.isArray(arr)?arr.filter((v:ChartLevel)=>typeof v.price==='number'&&Number.isFinite(v.price)).slice(0,50):[]);
    }catch{setLevels([])}
  },[expanded,source,symbol,timeframe]);
  const writeLevels=(next:ChartLevel[])=>{
    setLevels(next);
    try{window.localStorage.setItem(`tf-levels:${source}:${symbol}:${timeframe}`,JSON.stringify(next));}catch{/* Browser storage unavailable */}
  };
  const changeLevels=(next:ChartLevel[])=>{
    setLevelHistory({undo:[...levelHistory.undo,levels].slice(-25),redo:[]});
    writeLevels(next);
  };
  const addLevel=(price:number)=>{
    if(!Number.isFinite(price)||levels.length>=50)return;
    changeLevels([...levels,{id:crypto.randomUUID(),price:Number(price.toFixed(digits))}]);
    setInteraction({mode:'navigate'});
  };
  const clearLevels=()=>{if(window.confirm('Remove all horizontal levels from this chart?'))changeLevels([]);};
  const undoLevels=()=>{
    const next=levelHistory.undo.at(-1);if(!next)return;
    setLevelHistory({undo:levelHistory.undo.slice(0,-1),redo:[...levelHistory.redo,levels]});writeLevels(next);
  };
  const redoLevels=()=>{
    const next=levelHistory.redo.at(-1);if(!next)return;
    setLevelHistory({undo:[...levelHistory.undo,levels],redo:levelHistory.redo.slice(0,-1)});writeLevels(next);
  };
  const indicatorCandles=!replayActive&&data?.latest_unconfirmed?visibleCandles.slice(0,-1):visibleCandles;
  const last=visibleCandles.at(-1);const first=visibleCandles[0];
  const change=last&&first?(last.close-first.open)/first.open*100:0;
  const previewReady=loadedPrimaryGeneration===primaryLoadGeneration&&!busy&&!error;
  // Freeze verifies the applied bounds independently, including ranges too large to preview.
  const canFreeze=!rangeDirty&&Boolean(range);
  const canReplay=!rangeDirty&&previewReady&&expanded&&!isBinance&&Boolean(data&&data.candles.length>(data.latest_unconfirmed?1:0));
  const replayOptions=useCallback(()=>{
    if(!expanded||isBinance)return;
    const sequence=++replayListSequence.current;
    api.replays(symbol,timeframe,source).then(value=>{
      if(replayListSequence.current===sequence)setSavedReplays(value);
    }).catch(()=>{if(replayListSequence.current===sequence)setSavedReplays([]);});
  },[symbol,timeframe,source,expanded,isBinance]);
  useLayoutEffect(()=>{
    setSavedReplays([]);
    replayOptions();
    return ()=>{replayListSequence.current++;};
  },[replayOptions]);
  async function loadReplay(kind:ReplayLoadKind,id?:string,recovery?:ReplayViewRequest[]){
    if(replayPending.current||rangeDirty||(kind==='quick'&&!canReplay)||(kind==='archive'&&!canFreeze))return;
    const sequence=++replayLoadSequence.current;
    const isCurrent=()=>replayLoadSequence.current===sequence;
    replayPending.current=true;
    setReplayBusy(kind);setReplayError(undefined);
    const views:ReplayViewRequest[]=[];
    try{
      if(compare)views.push({view:'comparison',symbol:compare,timeframe});
      if(kind==='archive'||linkReplay==='on')for(let number=2;number<=Number(viewCount);number++){
        const preference=(key:string)=>{try{return localStorage.getItem('tradeforge.workspace.'+key);}catch{return null;}};
        const saved=preference(`view-${number}-symbol`)??'';
        const selectedFrame=preference(number===2?'secondary-timeframe':`view-${number}-frame`) as Timeframe|null;
        const frame=selectedFrame&&chartTimeframes.includes(selectedFrame)?selectedFrame:number===2?'H1':number===3?'M15':'H4';
        views.push({view:String(number),symbol:linkInstrument==='on'||!options.includes(saved)?symbol:saved,
          timeframe:linkTimeframe==='on'?timeframe:frame});
      }
      const session=id?await api.replay(id):await api.startReplay(symbol,timeframe,source,recovery??views,range,
        kind==='archive'?archiveReplayLimit:undefined,compare&&validRules?baseRules:undefined);
      if(!isCurrent())return;
      if(!session.market.candles.length)throw new Error('No completed replay candles in this range.');
      if(kind==='archive'&&(session.request?.window_bars!==archiveReplayLimit||!session.market.replay_cutoffs?.length)){
        throw new Error('The API did not return the archive replay window. Restart the API and try again.');
      }
      const lastIndex=(session.market.replay_cutoffs?.length??session.market.candles.length)-1;
      setLoadedReplay({generation:primaryLoadGeneration,session});
      setReplaySelection(session.checkpoint?.selected??undefined);
      setReplayIndex(session.checkpoint?.position??(session.request?.window_bars ? lastIndex : Math.floor(lastIndex*.6)));
    }catch(failure){
      if(isCurrent())setReplayError({kind,message:(failure as Error).message,
        recovery:kind==='quick'&&range&&failure instanceof ApiError&&failure.replayError==='NON_PREFIX_RECEIPTS'?views:undefined});
    }finally{
      if(isCurrent()){
        replayPending.current=false;
        setReplayBusy(undefined);
      }
    }
  }
  const archivePanes=useMemo<ArchivePane[]>(()=>{
    if(!replayArchive||!replaySession)return [];
    return ([...archiveViewIds,'comparison'] as const).flatMap(view=>{
      const data=view==='primary'?{...replaySession.market,symbol,timeframe}:replaySession.views[view];
      return data?[{view,data}]:[];
    });
  },[replayArchive,replaySession,symbol,timeframe]);
  useEffect(()=>{
    if(replayArchive&&initialLocation?.decision&&window.matchMedia('(max-width: 800px)').matches)setSurface('inspector');
  },[replayArchive,initialLocation?.sequence]);
  const chartViewCount=replayArchive ? Math.max(1,...archivePanes.map(({view})=>view==='primary'||view==='comparison'?1:Number(view))) : Number(viewCount);
  const inspectedPane=archivePanes.find(({view})=>view===replaySelection?.view)??archivePanes[0];
  const drawingView=inspectedPane?.view??'primary';
  const activeBook=drawingView==='comparison'?undefined:drawingBooks[drawingView];
  const drawingDestination=inspectedPane&&`${replayPaneName(drawingView)} · ${inspectedPane.data.symbol} ${inspectedPane.data.timeframe}`;
  // Cancel an unfinished gesture when the operator leaves its pane. Committed writes
  // still resolve against the originating book and chart market.
  useLayoutEffect(()=>()=>activeBook?.setEdit(undefined),[drawingView,activeBook?.setEdit]);
  const inspectionFeed=inspectedPane&&'candles' in inspectedPane.data ? inspectedPane.data : undefined;
  const inspectedTime=replaySelection&&replaySelection.view===inspectedPane?.view ? replaySelection.time : undefined;
  const inspectionCandles=useMemo(()=>{
    if(!inspectedPane||!inspectionFeed||archiveCutoff===undefined)return [];
    if(inspectedPane.view==='primary')return visibleCandles;
    return visibleAt(inspectionFeed.candles,archiveCutoff,frameMinutes[inspectionFeed.timeframe]*60);
  },[inspectedPane,inspectionFeed,archiveCutoff,visibleCandles]);
  const selectedVisibleTime=inspectedTime!==undefined&&inspectionCandles.some(bar=>bar.time===inspectedTime)?inspectedTime:undefined;
  const selectInspectionPane=useCallback((view:ArchiveViewId)=>{
    const pane=archivePanes.find(item=>item.view===view)?.data;
    if(!pane||'error' in pane||archiveCutoff===undefined)return;
    const bar=visibleAt(pane.candles,archiveCutoff,frameMinutes[pane.timeframe]*60).at(-1)??pane.candles[0];
    if(bar)setReplaySelection({view,time:bar.time});
  },[archivePanes,archiveCutoff]);
  const toggleLevel=useCallback(()=>{
    if(levels.length>=50)return;
    if(drawingView!=='primary')selectInspectionPane('primary');
    setInteraction(current=>({mode:current.mode==='level'?'navigate':'level'}));
  },[levels.length,drawingView,selectInspectionPane,setInteraction]);
  const primaryDrawings=useMemo(()=>[...drawingBook.items,...Object.values(sessionZones)
    .filter(zone=>drawingBook.eligible(zone.anchors))],[drawingBook.items,drawingBook.eligible,sessionZones]);
  const [armedTool,setArmedTool]=useState<DrawingTool>();
  useLayoutEffect(()=>{if(activeBook?.interaction.mode!=='navigate')setArmedTool(undefined);},[activeBook?.interaction.mode]);
  const [lastTool,setLastTool]=useWorkspacePreference<DrawingTool>('drawing-tool','trend',Object.keys(drawingTools) as DrawingTool[]);
  const railPicker=useRef<HTMLDetailsElement>(null);
  const [toolQuery,setToolQuery]=useState('');
  const toolGroups=drawingToolGroups.map(group=>({...group,tools:group.tools.filter(kind=>
    (group.label+' '+drawingTools[kind][0]).toLowerCase().includes(toolQuery.trim().toLowerCase()))})).filter(group=>group.tools.length);
  const chartZone=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    const picker=railPicker.current;
    if(!picker)return;
    const dismiss=(event:Event)=>{
      if(picker.open && event.target instanceof Node && !picker.contains(event.target))picker.open=false;
    };
    document.addEventListener('pointerdown',dismiss);
    document.addEventListener('focusin',dismiss);
    return ()=>{
      document.removeEventListener('pointerdown',dismiss);
      document.removeEventListener('focusin',dismiss);
    };
  },[]);
  const cannotDraw=!activeBook?.current||activeBook.saving||activeBook.conflict||activeBook.atCapacity;
  function armTool(kind:DrawingTool){
    activeBook?.setEdit(undefined);setLastTool(kind);setArmedTool(kind);
    if(railPicker.current)railPicker.current.open=false;
  }
  function paneTool(view:Exclude<ArchiveViewId,'comparison'>){
    const book=drawingBooks[view];
    return armedTool&&book.current&&!book.saving&&!book.conflict&&!book.atCapacity?
      {kind:armedTool,claim:(time:number)=>{setArmedTool(undefined);if(replayArchive)setReplaySelection({view,time});}}:undefined;
  }
  function inspectPlot(view:ArchiveViewId,time:number){
    if(activeBook?.edit&&view!==drawingView)return;
    setReplaySelection({view,time});
  }
  useEffect(()=>{setArmedTool(undefined);},[source,symbol,timeframe,replaySession?.id]);
  const primaryProps=drawingChartProps(drawingBook,digits,drawingView==='primary',paneTool('primary'));
  const indicatorFeed=replayActive?replayData:data;
  const strictSmtCutoff=cutoff??Math.min(Math.floor(Date.now()/1000),Math.max(
    (indicatorCandles.at(-1)?.time??0)+frameMinutes[timeframe]*60,indicatorCandles.at(-1)?.available_at??0));
  const indicator=useChartIndicator(expanded&&!isBinance&&(replayActive||!busy&&!error&&indicatorScope===loadedIndicatorScope),indicatorCandles,source,timeframe,
    symbol,cutoff,indicatorFeed??undefined,replayActive,initialLocation);
  const sessionRows=indicator.sessionInput?.rows??indicatorCandles;
  const sessionAxis=indicator.sessionInput?.chartTimes;
  const drawSessionZone=useCallback((id:string,drawing?:Drawing)=>{
    if(!drawing || !sessionAxis)return updateZone(id,drawing);
    const anchors=drawing.anchors.flatMap(anchor=>{
      const time=sessionAxis.get(anchor.time);
      return time===undefined?[]:[{...anchor,time}];
    });
    updateZone(id,anchors.length===drawing.anchors.length?{...drawing,anchors}:undefined);
  },[sessionAxis,updateZone]);
  const options=[...new Set([symbol,...(isBinance?[]:source==='MT5'?(instruments.length?instruments.map(item=>item.name):watchSymbols):watchSymbols)])];
  const returningToDecision=initialLocation?.decision&&initialLocation.symbol===symbol&&initialLocation.source===source&&initialLocation.timeframe===timeframe;
  const compare=replaySession?replaySession.views.comparison?.symbol??'':
    !issued&&!returningToDecision&&expanded&&comparisonSymbol!==symbol&&options.includes(comparisonSymbol)?comparisonSymbol:'';
  const frozenComparison=replaySession?.views.comparison;
  const comparison=useViewCandles(compare,timeframe,source,refreshCount,cutoff,true,range,frozenComparison);
  const feedIdentity=(feed:CandleResponse|null|undefined)=>feed&&[
    feed.feed_id,feed.price_basis,feed.dataset_id,feed.partitions?.map(part=>[part.id,part.sha256]),
  ];
  const frozenPlacement=replaySession&&initialLocation?.decision?.session_id===replaySession.id?
    initialLocation.decision.comparison_placement:undefined;
  const displayedPlacement=frozenPlacement??placement;
  const decisionTime=inspectedTime===undefined?inspectionCandles.at(-1)?.time:selectedVisibleTime;
  const replayCacheRef=useRef<Map<string,ReplaySession>>(new Map());
  const bookmarkIdentity=evidenceBookmarks.map(item=>`${item.id}:${item.utc_time==null?'n':'y'}`).join('|');
  useEffect(()=>{
    const unresolved=evidenceBookmarks.filter(item=>(item.source==='MT5'||item.source==='MT5_SAVED')&&item.utc_time==null);
    if(!unresolved.length)return;
    const controller=new AbortController();
    const cache=replayCacheRef.current;
    const fetched=new Map<string,ReplaySession>();
    const cacheSession=(id:string,session:ReplaySession)=>{
      if(cache.has(id))cache.delete(id);
      cache.set(id,session);
      while(cache.size>30){
        const oldest=cache.keys().next().value;
        if(oldest===undefined)break;
        cache.delete(oldest);
      }
    };
    const readCached=(id:string)=>{
      const hit=cache.get(id);
      if(!hit)return undefined;
      cache.delete(id);
      cache.set(id,hit);
      return hit;
    };
    if(replaySession){
      cacheSession(replaySession.id,replaySession);
      fetched.set(replaySession.id,replaySession);
    }
    const uniqueIds=[...new Set(unresolved.map(item=>item.session_id))];
    const missingIds:string[]=[];
    for(const id of uniqueIds){
      const hit=fetched.get(id)??readCached(id);
      if(hit)fetched.set(id,hit);
      else missingIds.push(id);
    }
    let nextIndex=0;
    const runWorker=async()=>{
      while(!controller.signal.aborted&&nextIndex<missingIds.length){
        const id=missingIds[nextIndex++];
        try{
          const session=await api.replay(id,{signal:controller.signal});
          if(!controller.signal.aborted){
            fetched.set(id,session);
            cacheSession(id,session);
          }
        }catch{
          if(controller.signal.aborted)return;
          // Missing sessions stay unresolved. Retry on a later bookmark/replay change:
          // transient network or server failures must not become permanent cache entries.
        }
      }
    };
    const workers=Array.from({length:Math.min(4,missingIds.length)},()=>runWorker());
    void Promise.all(workers).then(()=>{
      if(controller.signal.aborted)return;
      const items=evidenceBookmarks.map(item=>{
        if((item.source!=='MT5'&&item.source!=='MT5_SAVED')||item.utc_time!=null)return item;
        const session=fetched.get(item.session_id);
        if(!session)return item;
        const pane=item.view==='primary'?session.market:session.views[item.view];
        const context=item.view==='primary'?{symbol:session.request?.symbol??session.market.symbol,
          timeframe:session.request?.timeframe??session.market.timeframe}:session.views[item.view];
        const bar=pane&&context&&'candles' in pane&&context.symbol===item.instrument&&context.timeframe===item.candle_timeframe
          ?pane.candles.find(b=>b.time===item.time):undefined;
        return {...item,utc_time:bar?.session_utc_open??null};
      });
      if(!items.some((item,i)=>item.utc_time!==evidenceBookmarks[i]?.utc_time))return;
      setEvidenceBookmarks(items);
      try{localStorage.setItem(evidenceBookmarksKey,JSON.stringify(items));}catch{}
    });
    return ()=>{controller.abort();};
  },[bookmarkIdentity,replaySession]);
  const decisionReplay=replayArchive&&replaySession&&replayIndex!==null&&inspectedPane&&decisionTime!==undefined?
    {session_id:replaySession.id,position:replayIndex,view:inspectedPane.view,time:decisionTime,...(compare?{comparison_placement:displayedPlacement}:{})}:undefined;
  const captureKey=JSON.stringify([symbol,timeframe,source,range,refreshCount,expanded,
    exactEvidence?initialLocation:undefined,feedIdentity(isBinance?undefined:indicatorFeed),
    compare,feedIdentity(comparison.feed),Boolean(comparison.candles?.length),placement,chartViewCount,
    replayActive,replaySession?.id,loadedReplay?.comparisonOverride,replayIndex,cutoff,decisionReplay]);
  const canSaveCapture=!rangeDirty&&(!replayArchive||Boolean(decisionReplay))&&(replayActive||loadedPrimaryGeneration===primaryLoadGeneration&&!busy&&!error)&&!replayBusy&&
    (Boolean(decisionReplay)||!compare||(savedSource?Boolean(comparison.feed&&comparison.candles?.length):Boolean(comparison.feed||comparison.error)));
  const captureGeneration=useMemo(()=>({}),[captureKey,primaryLoadGeneration,canSaveCapture]);
  useLayoutEffect(()=>{
    liveCaptureGeneration.current=canSaveCapture?captureGeneration:null;
    return ()=>{liveCaptureGeneration.current=null};
  },[canSaveCapture,captureGeneration]);
  const currentCapture=canSaveCapture&&captureState?.generation===captureGeneration?captureState:undefined;
  const chartCapture=currentCapture?.id;
  async function saveChartEvidence(png:string) {
    if(liveCaptureGeneration.current!==captureGeneration)return;
    if(rangeDirty||unverifiedDecision)return;
    const sequence=++captureSequence.current;
    const isCurrent=()=>liveCaptureGeneration.current===captureGeneration&&captureSequence.current===sequence;
    setCaptureState({generation:captureGeneration,saving:true,id:chartCapture});
    try {
      const quickSaved=replayActive&&savedSource&&!replayArchive;
      if(quickSaved&&source==='DUKASCOPY_SAVED'&&!compare&&!dukascopyBid(replayData)){
        throw new Error('Cannot verify the saved Dukascopy BID feed. Reload the imported range before saving.');
      }
      const lanes=!decisionReplay&&savedSource&&(compare||quickSaved)?[
        snapshotLane('primary',symbol,timeframe,quickSaved?replayData:indicatorFeed??undefined,visibleCandles),
        ...(compare?[snapshotLane('comparison',compare,timeframe,comparison.feed,comparison.candles??[])]:[]),
      ]:undefined;
      const replayLanes:('primary'|'comparison')[]=['primary'];
      if(compare&&comparison.candles?.length)replayLanes.push('comparison');
      const native=brokerReplay?cutoff:undefined;
      const saved=await api.saveSnapshot(png,symbol,timeframe,source,decisionCutoff??undefined,undefined,lanes,decisionReplay,
        decisionReplay?replayLanes:undefined,native,native!==undefined?replaySession?.id:undefined);
      if(isCurrent())setCaptureState({generation:captureGeneration,saving:false,id:saved.id,status:'Chart capture saved'});
    } catch(error) {
      if(isCurrent())setCaptureState({generation:captureGeneration,saving:false,id:chartCapture,
        status:error instanceof Error?error.message:'Chart capture could not be saved'});
    }
  }
  async function storeCheckpoint(session:ReplaySession,position:number,bookmarks:number[],selection?:ReplaySelection|null){
    if(checkpointPending.current)throw new Error('A replay checkpoint is already being saved.');
    const merged=[...new Set([...(session.checkpoint?.bookmarks??[]),...bookmarks])].sort((a,b)=>a-b);
    if(merged.length>50)throw new Error('This replay already has 50 bookmarks.');
    checkpointPending.current=true;
    try {
      await api.saveCheckpoint(session.id,position,merged,selection);
      setLoadedReplay(current=>current?.session===session?{...current,session:{...session,
        checkpoint:{position,bookmarks:merged,selected:selection}}}:current);
      replayOptions();
    } finally {checkpointPending.current=false;}
  }
  const bookmarkEvidenceRef=useRef<()=>Promise<void>>(async()=>{});
  useLayoutEffect(()=>{
    bookmarkEvidenceRef.current=async()=>{
      if(!replayActive||!replaySession||replayIndex===null)return;
      const targetView=inspectedPane?.view??'primary';
      const targetInstrument=inspectedPane?.data.symbol??symbol;
      const targetFrame=inspectedPane?.data.timeframe??timeframe;
      const targetTime=replayArchive?decisionTime:visibleCandles.at(-1)?.time;
      const targetCutoff=cutoff??(targetTime!==undefined?targetTime+frameMinutes[targetFrame]*60:undefined);
      if(targetTime===undefined||targetCutoff===undefined){
        setBookmarkStatus('Choose a candle visible at this replay cutoff.');return;
      }
      const nextSelection=replayArchive?{view:targetView,time:targetTime}:undefined;
      const entry:EvidenceBookmark={
        id:`${replaySession.id}:${replayIndex}:${targetView}:${targetTime}`,
        session_id:replaySession.id,source,symbol,timeframe,position:replayIndex,
        view:targetView,instrument:targetInstrument,candle_timeframe:targetFrame,
        time:targetTime,cutoff:targetCutoff,...(brokerReplay?{utc_time:(replayArchive?inspectionCandles:visibleCandles).find(bar=>bar.time===targetTime)?.session_utc_open??null}:{}),created_at:new Date().toISOString(),
      };
      try {await storeCheckpoint(replaySession,replayIndex,[replayIndex],nextSelection);}
      catch(reason){setBookmarkStatus(reason instanceof Error?reason.message:'Bookmark could not be saved');return;}
      setEvidenceBookmarks(prev=>{
        const updated=[entry,...prev.filter(item=>item.id!==entry.id)].slice(0,25);
        try{localStorage.setItem(evidenceBookmarksKey,JSON.stringify(updated));}catch{}
        return updated;
      });
      setBookmarkStatus(`Bookmarked ${targetInstrument} ${targetFrame} (${replayPaneName(targetView)}) · candle ${brokerReplay?replayTime((replayArchive?inspectionCandles:visibleCandles).find(bar=>bar.time===targetTime),targetTime,true):terminalClock(targetTime*1000)} · cutoff ${cutoffLabel}`);
    };
  });
  const bookmarkEvidence=useCallback(()=>{void bookmarkEvidenceRef.current();},[]);
  useEffect(()=>{
    if(!expanded||!active)return;
    const onKey=(e:KeyboardEvent)=>{
      const {insideModal,insideEditable,hasOpenModalDialog}=isEditableOrModalElement(e.target);
      const focusedView=link.focused(drawingView)??'primary';
      const focusedPaneFrozen=replayActive||(focusedView!=='primary'&&linkTimeframe==='on');
      const canDraw=Boolean(activeBook&&!activeBook.saving&&!activeBook.conflict&&activeBook.current&&!activeBook.atCapacity);
      const action=resolveTerminalShortcut({
        defaultPrevented:e.defaultPrevented,repeat:e.repeat,key:e.key,
        altKey:e.altKey,ctrlKey:e.ctrlKey,metaKey:e.metaKey,shiftKey:e.shiftKey,
        insideModal,insideEditable,hasOpenModalDialog,replayActive,focusedPaneFrozen,canDraw,
      });
      if(!action)return;
      if(action.type==='escape'){
        setArmedTool(undefined);
        activeBook?.setInteraction(current=>current.mode==='navigate'?current:{mode:'navigate'});
        return;
      }
      e.preventDefault();
      if(action.type==='level')toggleLevel();
      else if(action.type==='fit')link.fitFocused(drawingView);
      else if(action.type==='bookmark')bookmarkEvidence();
      else if(action.type==='tool')armTool(action.tool);
      else if(action.type==='timeframe'){
        if(focusedView==='primary')setTimeframe(action.timeframe);
        else link.setFocusedTimeframe(action.timeframe,focusedView);
      }
    };
    window.addEventListener('keydown',onKey);return()=>window.removeEventListener('keydown',onKey);
  },[expanded,active,activeBook,drawingView,link,linkTimeframe,replayActive,toggleLevel,bookmarkEvidence,setTimeframe]);
  const pinnedRules=replaySession?.request?.smt_rules??replaySession?.signal_rules;
  const [manualRelationship,setComparisonMode]=useComparisonMode(source,symbol,compare);
  const baseRules:SmtRules=pinnedRules??{...(manualRelationship?{relationship:manualRelationship}:{}),period:Number(smtWidth),alignment_bars:Number(smtAlignment),
    tolerance_bps:Number(smtTolerance),confirmation_bars:Number(smtConfirmation)};
  const canOverrideComparison=replayActive&&source==='MT5'&&Boolean(replaySession?.request?.smt_rules)&&
    !replaySession?.signal_rules&&!replaySession?.request?.london_origin;
  const override=canOverrideComparison?loadedReplay?.comparisonOverride:undefined;
  const savedMode=baseRules.relationship?comparisonLabels[baseRules.relationship]:'Auto';
  const rules:SmtRules=override?{...baseRules,relationship:override==='Auto'?undefined:override==='Positive'?'POSITIVE':'INVERSE'}:baseRules;
  function changeComparisonMode(mode:string){
    if(!canOverrideComparison){if(!pinnedRules)setComparisonMode(mode);return;}
    if(mode!=='Auto'&&mode!=='Positive'&&mode!=='Inverse')return;
    setLoadedReplay(current=>current&&current.session===replaySession
      ?{...current,comparisonOverride:mode===savedMode?undefined:mode}:current);
  }
  const ruleInputs=[
    ['Swing width',String(pinnedRules?.period??smtWidth),setSmtWidth,2,20,1],
    ['UTC match (bars)',String(pinnedRules?.alignment_bars??smtAlignment),setSmtAlignment,0,10,1],
    ['Tolerance (bps)',String(pinnedRules?.tolerance_bps??smtTolerance),setSmtTolerance,0,100,0.1],
    ['Confirmation bars',String(pinnedRules?.confirmation_bars??smtConfirmation),setSmtConfirmation,0,20,1],
  ] as const;
  const validRules=ruleInputs.every(([,value,,min,max,step])=>value!==''&&Number(value)>=min&&
    Number(value)<=max&&(step!==1||Number.isInteger(Number(value))));
  const firstFeed=smtFeed(symbol,replayData??(data?.source===source?data:undefined));
  const secondFeed=smtFeed(compare,comparison.feed);
  const missingSmtFeed=source!=='DEMO'&&Boolean(compare)&&Boolean(data&&comparison.feed)&&(!firstFeed||!secondFeed);
  const nativeSmtPair=replayArchive&&replayData&&frozenComparison&&'candles' in frozenComparison ?
    [replayData,frozenComparison] : [];
  const smtPartitionLimit=nativeSmtPair.some(feed=>(feed.partitions?.length??0)>50);
  const smtUnaligned=nativeSmtPair.some(({coverage})=>coverage&&
    (coverage.start%replayStep!==0||coverage.end%replayStep!==0));
  const legacySmtLimit=showSmt==='on' ? (nativeSmtPair.some(feed=>feed.candles.length>2000) ?
    'SMT overlay unavailable. Each archive must contain at most 2,000 candles.' :
    smtPartitionLimit ? 'SMT overlay unavailable. Each archive must contain at most 50 source partitions.' :
    smtUnaligned ? 'SMT overlay unavailable. Archive boundaries must align with the chart timeframe.' : undefined) : undefined;
  const strictSmtLimit=smtPartitionLimit ? 'Strict SMT unavailable. Each archive must contain at most 50 source partitions.' :
    nativeSmtPair.some(({coverage})=>coverage&&coverage.end-coverage.start>10000*replayStep) ?
      'Strict SMT unavailable. Each archive must span at most 10,000 UTC candle slots.' :
      smtUnaligned ? 'Strict SMT unavailable. Archive boundaries must align with the chart timeframe.' : undefined;
  const smt=useSmt(indicatorCandles,comparison.candles,timeframe,showSmt==='on'&&!legacySmtLimit&&Boolean(compare)&&(replayActive||!busy&&!error)&&validRules&&
    (source==='DEMO'||Boolean(firstFeed&&secondFeed)),rules,firstFeed,secondFeed,replayActive,refreshCount,frameMinutes[timeframe]*60);
  const primaryPlotCandles=useMemo(()=>prependSmtHistory(visibleCandles,smt.prefix?.primary),
    [visibleCandles,smt.prefix?.primary]);
  const comparisonPlotCandles=useMemo(()=>comparison.candles&&prependSmtHistory(comparison.candles,smt.prefix?.comparison),
    [comparison.candles,smt.prefix?.comparison]);
  const peerTimes=useMemo(()=>new Set(comparison.candles?.map(bar=>bar.time)),[comparison.candles]);
  const missingPeer=showSmt==='on'&&compare&&comparison.candles&&rules.alignment_bars===0&&indicatorCandles.find(bar=>!peerTimes.has(bar.time));
  const precisionFor=(name:string)=>instruments.find(item=>item.name===name)?.digits ?? (name==='BTCUSDT'?2:name==='USDJPY'||name==='XAUUSD'?3:5);

  const pairText=symbol==='XAUUSD'?'Gold / US Dollar':`${symbol.slice(0,3)} / ${symbol.slice(3)}`;
  const label=isBinance?`BINANCE SPOT · ${live?.status ?? 'Connecting'}`:source==='DEMO'?'SYNTHETIC · NOT LIVE':source==='MT5'?'MT5 BROKER FEED':source.replaceAll('_',' ')+' · ARCHIVED';
  const brokerDirectory=useMemo(()=>{
    const preferred=['EURUSD','GBPUSD','USDJPY','USDCHF','AUDUSD','USDCAD','NZDUSD','USTEC','USTECH100M','XAUUSD','XAGUSD'];
    const rank=(name:string)=>{
      const index=preferred.findIndex(pair=>name.toUpperCase().includes(pair));
      return index<0?preferred.length:index;
    };
    const names=instruments.map(item=>item.name).sort((a,b)=>rank(a)-rank(b));
    const keywords=new Map(instruments.map(item=>[item.name,item.description+
      (['USTEC','USTECH100M'].includes(item.name)?' Nasdaq 100':'')]));
    return {names,keywords};
  },[instruments]);
  const brokerOptions=useMemo(()=>[brokerSymbol,...brokerDirectory.names.filter(name=>name!==brokerSymbol)],[brokerSymbol,brokerDirectory]);
  const brokerPicker=source==='MT5'&&<div className="broker-picker">
    <Select label="Broker instrument" value={brokerSymbol} options={brokerOptions} keywords={brokerDirectory.keywords} onChange={setBrokerSymbol}/>
    {symbolError&&<small className="broker-search-status" role="status">{symbolError}</small>}
  </div>;
  const primaryOptions=source==='MT5'?brokerOptions:Array.from(new Set([symbol,...options]));
  const watchTrend=(instrument:string)=>{
    const candles=symbol.toUpperCase().startsWith(instrument)?visibleCandles:
      compare&&compare.toUpperCase().startsWith(instrument)?comparison.candles:undefined;
    const closes=candles?.slice(-16).map(bar=>bar.close)??[];
    return closes.length>=2&&<Sparkline values={closes} positive={closes.at(-1)!>=closes[0]} width={46} height={16}/>;
  };
  const latestNotice=!replayActive&&data?.latest_unconfirmed?(mt5Transport==='sse'?'Latest MT5 bar · close unconfirmed · live stream connected':mt5Transport==='polling'?'Latest MT5 bar · close unconfirmed · polling fallback':'Latest MT5 bar · close unconfirmed'):'';
  const resumeReplay=savedReplays.length>0&&<label>Resume saved replay <SelectControl value="" disabled={rangeDirty||Boolean(replayBusy)}
    onChange={event=>{if(event.target.value)void loadReplay('resume',event.target.value);}}>
    <option value="">Choose checkpoint</option>{savedReplays.map(item=><option key={item.id} value={item.id}>
      {new Date(item.updated_at).toLocaleString()} · replay step {item.position+1}
    </option>)}
  </SelectControl></label>;
  const resumeFeedback=<>
    {replayBusy==='resume'&&<span role="status">Loading saved replay…</span>}
    {replayError?.kind==='resume'&&<span role="alert">{replayError.message}</span>}
  </>;
  const replayControls=replayActive&&replayData&&replaySession&&<ReplayControls brokerClock={brokerReplay} key={replaySession.id}
    active={active} pauseRequested={Boolean(surface)} candles={replayData.candles} cutoffs={replayData.replay_cutoffs} utcCutoffs={replayData.replay_cutoffs_utc} index={replayIndex!} onSeek={setReplayIndex}
    onExit={()=>{if(initialLocation?.decision)onLeaveDecision?.();setReplayIndex(null);setLoadedReplay(undefined);setReplaySelection(undefined);}}
    onCheckpoint={async(position,bookmarks)=>{
      const selection = replaySelection && selectedVisibleTime === undefined ? null : replaySelection;
      await storeCheckpoint(replaySession,position,bookmarks,replayArchive?selection:undefined);
    }} initialBookmarks={replaySession.checkpoint?.bookmarks} step={replayStep}/>;
  const recovery=issued&&<YahooTerminal embedded={expanded} key={symbol} active={active} pair={issued.pair}
    onPair={value=>setBrokerSymbol(instruments.find(item=>yahooPair(item.name)===value)?.name??value)}
    viewCount={viewCount} setViewCount={setViewCount}
    picker={expanded?null:<>{brokerPicker}{sourcePicker(symbol)}</>}
    recovery={{symbol,timeframe,message:issued.message,retry:retryNow,pending:issued.pending,delay:retryDelay}}
    />;
  if(!expanded&&recovery)return recovery;
  const primaryControls=chartViewCount>1&&!replayActive&&!isBinance&&<>
    <Select label="View 1 instrument" value={symbol} options={primaryOptions} keywords={brokerDirectory.keywords}
      onChange={value=>source==='MT5'?setBrokerSymbol(value):setSymbol(value as SymbolName)}/>
    <Select label="View 1 timeframe" value={timeframe} options={chartTimeframes}
      onChange={value=>setTimeframe(value as Timeframe)}/>
  </>;
  const panePicker=<div className="chart-layout-controls">
    <ChartPanes count={chartViewCount} onChange={setViewCount} locked={replayArchive}/>
    {chartViewCount>1&&!replayActive&&(linkInstrument==='on'||linkTimeframe==='on')&&
      <button className="small-tool" onClick={()=>{setLinkInstrument('off');setLinkTimeframe('off')}}>Unlink panes</button>}
  </div>;
  const extraCharts=archiveViewIds.slice(1,chartViewCount).map(view=>{
    const inspecting=inspectedPane?.view===view;
    return <ErrorBoundary key={view} label={`chart pane ${view}`} resetKey={`${source}-${view}-${chartViewCount}`}><ChartView active={active} number={Number(view)}
      mainSymbol={symbol} source={source} options={options} refresh={refreshCount} cutoff={replayLinked?cutoff:undefined} precision={precisionFor} range={range}
      frozen={replayActive&&replayLinked?(replaySession?.views[view]??
        {symbol,timeframe,error:'This pane was not captured in the replay snapshot'}):undefined}
      link={link} linkedFrame={linkTimeframe==='on'?timeframe:undefined} linkedSymbol={linkInstrument==='on'?symbol:undefined}
      armedDrawing={replayArchive?paneTool(view):undefined} drawingBook={replayArchive?drawingBooks[view]:undefined} inspecting={inspecting} selectedCandle={inspecting?selectedVisibleTime:undefined}
      onCandleSelect={replayArchive?time=>inspectPlot(view,time):undefined} onConfigurationChange={invalidateReplayLoad}/></ErrorBoundary>;
  });
  if(!expanded)return <Card className="market-card">
    <div className="market-header"><div className="market-title"><div className="pair-icon"><Activity size={19}/></div><div><div className="market-pair-row"><h3>{pairText}</h3><Badge tone={source==='DEMO'?'amber':'blue'}>{source==='DEMO'?'SIMULATED':source}</Badge></div><p>Market context · research environment</p></div></div><div className="price-head">{last?<><strong>{last.close.toFixed(digits)}</strong><PriceChange value={change}/></>:<strong>—</strong>}</div></div>
    <div className="chart-toolbar"><div className="timeframe-buttons">{(['M1','M3','M5','M15','M30','H1','H4','D1'] as Timeframe[]).map(t=><button key={t} aria-pressed={timeframe===t} className={timeframe===t?'on':''} onClick={()=>setTimeframe(t)}>{t}</button>)}</div><div className="chart-actions">{!isBinance&&source!=='MT5'&&<Select label="Chart instrument" value={forexSymbol} options={watchSymbols} onChange={s=>setSymbol(s as SymbolName)}/>}{sourcePicker(symbol)}</div>{brokerPicker}</div>
    {panePicker}
    <PaneGrid className="overview-chart-grid" scope="forex-overview" count={chartViewCount}>
      <div className="chart-frame"><div className="pane-label view-controls">{primaryControls||<span>{symbol} · {timeframe}</span>}<MaximizePane/></div>{busy?<div className="chart-loading"><Spinner/> Loading candles</div>:error?<div className="chart-loading error-text"><CloudOff/> {error}</div>:candles.length?<ErrorBoundary label="chart pane" resetKey={`${symbol}-${timeframe}-${source}`}><CandleChart unconfirmed={Boolean(latestNotice)} candles={candles} height={300} symbol={symbol} precision={digits} link={link} linkId="primary"/></ErrorBoundary>:<Empty title="No candles" body="Connect MT5 or import a validated dataset."/>}</div>
      {extraCharts}
    </PaneGrid>
    <div className="chart-footer"><span>{label} {latestNotice} {pollError}</span><span>{candles.length} candles · {zone}</span></div>
  </Card>;
  const decisionSymbol=inspectedPane?.data.symbol??symbol;
  const primaryDecision=drawingView==='primary';
  const decisionFrame=inspectedPane?.data.timeframe??timeframe;
  const decisionFeed=inspectedPane?inspectionFeed:indicatorFeed;
  const openTime=decisionTime;
  const origin=replaySession?.request?.london_origin;
  const visibleOrigin=origin&&cutoff!=null&&cutoff>=origin.cutoff?origin:undefined;
  const playbook=londonNote&&londonNote.session===replaySession?.id&&londonNote.at===cutoff&&
    londonNote.open===openTime&&drawingView==='primary'?londonNote:undefined;
  const companionAtOpen=compare && openTime!==undefined && ['primary','comparison'].includes(inspectedPane?.view??'')
    ? (inspectedPane?.view==='comparison'?visibleCandles:comparison.candles)?.find(bar=>bar.time===openTime) : undefined;
  const counterpart=inspectedPane?.view==='comparison'?symbol:compare;
  const closeSurface=()=>setSurface(undefined);
  function inspectSection(id:string){
    if(id==='terminal-journal')setJournalRevision(value=>value+1);
    const section=document.getElementById(id);
    if(!section)return;
    if(window.matchMedia('(max-width: 800px)').matches||section.closest('.hide-inspector'))setSurface('inspector');
    else if(surface==='layers')closeSurface();
    requestAnimationFrame(()=>{
      const toolbox=section.querySelector<HTMLDetailsElement>('details.inspector-settings');
      if(toolbox){
        toolbox.open=true;
        toolbox.querySelector('summary')?.focus({preventScroll:true});
        const dock=section.closest<HTMLElement>('.terminal-dock');
        const dialog=dock?.closest('dialog');
        const scrollPane=dialog?.matches(':modal')?dock:dialog;
        const nav=dock?.querySelector('nav');
        if(scrollPane&&nav)scrollPane.scrollTop+=section.getBoundingClientRect().top-
          scrollPane.getBoundingClientRect().top-scrollPane.clientTop-nav.offsetHeight;
      }else section.focus();
    });
  }
  function placeFromToolbox(keyboard:boolean){
    if(surface==='inspector')closeSurface();
    requestAnimationFrame(()=>chartZone.current?.querySelector<HTMLElement>('.chart-input[tabindex="0"]')?.focus({preventScroll:!keyboard}));
  }
  const levelPrompt=primaryDecision&&picking&&<span className="level-prompt" role="status">Click primary price for {['entry','stop','target'][picked.length]}</span>;
  const decisionActions=(!issued&&onPlan&&watchSymbols.includes(decisionSymbol as SymbolName)&&<div className="research-controls">
          <button className="small-tool" disabled={!primaryDecision||!visibleCandles.length||!replayActive&&(busy||Boolean(error))} onClick={()=>{
            if(!primaryDecision)return;
            closeSurface();
            setPlanPrices([]);setInteraction(picking?{mode:'navigate'}:{mode:'plan',prices:[]});
          }}>{picking?'Cancel level selection':'Select plan levels'}</button>
          {!primaryDecision&&<small id="manual-plan-levels">Enter {decisionSymbol} levels in the trade plan. Chart picking is available on the primary pane.</small>}
          {surface==='decision'&&levelPrompt}
          <button className="small-tool" aria-describedby={primaryDecision?undefined:'manual-plan-levels'} disabled={rangeDirty||replayBusy!==undefined||(!replayActive&&!previewReady)||unverifiedDecision||playbook?.eligible===false||replayArchive&&!chartCapture} onClick={()=>{if(rangeDirty||replayBusy||(!replayActive&&!previewReady))return;closeSurface();onPlan({
            ...(visibleOrigin?{signal_reference:visibleOrigin.signal_reference}:{}),...(playbook?{strategy:'London CISD v1',setup:playbook.note,direction:playbook.side==='bearish'?'SELL' as const:'BUY' as const}:{}),symbol:decisionSymbol as SymbolName,timeframe:decisionFrame,snapshot_id:chartCapture,knowledge_cutoff_utc:decisionCutoff==null?undefined:new Date(decisionCutoff*1000).toISOString(),context:`${decisionFeed?.source??source} · ${decisionFeed?.feed_id??'unverified feed'} · ${decisionFeed?.price_basis??'unverified basis'}`,
            entry:inspectedPane&&inspectedPane.view!=='primary'?'':picked[0]??'',stop:inspectedPane&&inspectedPane.view!=='primary'?'':picked[1]??'',target:inspectedPane&&inspectedPane.view!=='primary'?'':picked[2]??'',
          });}}>Create trade plan</button>
          {replayArchive&&compare&&!comparison.candles?.length&&<p role="status">{compare} · {comparison.error?
            'Comparison source unavailable · '+comparison.error:'No comparison candles available at this cutoff'}</p>}
          {replayArchive&&!chartCapture&&<small>Save chart evidence to attach this candle to a decision.</small>}
          {onChartLesson&&<button disabled={!chartCapture} className="small-tool" onClick={()=>chartCapture&&onChartLesson(chartCapture)}>Record chart lesson</button>}
        </div>);
  return <div className="terminal-suite">
    <div className="terminal-suite-header"><h1>Market Terminal</h1><span className="terminal-hint"><ShieldCheck size={14}/> Local research</span></div>
    {active&&source==='MT5'&&!replayActive&&!exactEvidence&&<BrokerHeartbeat key={'heartbeat:'+symbol} symbol={symbol}/>}
    {active&&!mt5Disabled&&source==='MT5'&&!replayActive&&!exactEvidence&&yahooPair(symbol)&&
      <QuoteMonitor key={symbol} compact venue="FX" symbol={yahooPair(symbol)!} brokerSymbol={symbol}/>}
    <WorkspacePanels><div className="terminal-layout">
      <section className="terminal-core" data-mobile-controls={mobileControls}>
        <div className="terminal-identity"><div className="terminal-pair"><div className="pair-badge">{symbol.slice(0,3)}</div><div><SelectControl aria-label="Primary instrument" value={symbol} disabled={replayArchive||isBinance}
          onChange={event=>source==='MT5'?setBrokerSymbol(event.target.value):setSymbol(event.target.value as SymbolName)}>
          {primaryOptions.map(value=><option key={value} value={value} data-keywords={brokerDirectory.keywords.get(value)}>{value===symbol?pairText:value}</option>)}
        </SelectControl><span>{label}{replayArchive?' · Archive replay':source==='MT5'?' · Read-only feed':''}</span><small>{latestNotice} {pollError&&'Stale · '+pollError}</small></div></div><div className="terminal-head-price">{last?<><small>Latest visible close</small><strong>{last.close.toFixed(digits)}</strong><PriceChange value={change}/></>:<span>—</span>}</div>
        <button className="workspace-overflow" aria-expanded={mobileControls} onClick={()=>setMobileControls(!mobileControls)}>Chart settings · {timeframe}</button>
        <div className="terminal-controls"><div className="timeframe-buttons">{(['M1','M3','M5','M15','M30','H1','H4','D1'] as Timeframe[]).map(t=><button key={t} aria-pressed={timeframe===t} className={timeframe===t?'on':''} onClick={()=>setTimeframe(t)}>{t}</button>)}</div><PanelActions id="toolbar"/></div>
        </div>

        <div className="terminal-action-strip">{surface!=='decision'&&decisionActions}
          {unverifiedDecision&&<small role="status">The broker clock is unverified. Saving frozen chart evidence or a trade plan requires a verified UTC cutoff.</small>}
          <button disabled={!indicator.controls} title={!indicator.controls?'Indicator evidence requires a supported chart feed with loaded candles':undefined} onClick={()=>setSurface('layers')}>Indicators &amp; layers</button>
          <button disabled={!last} onClick={()=>setSurface('sessions')}>Sessions</button>
          <button onClick={()=>inspectSection('terminal-evidence')}>Inspect evidence</button>
          <button className="decision-trigger" disabled={!!issued} onClick={()=>setSurface('decision')}>Record decision</button>
        </div>
        <div className="terminal-chart-zone" ref={chartZone}>
          {recovery||<>
          <div className="chart-toolbar-row">
          {panePicker}
          <div className="drawing-strip" role="toolbar" aria-label="Drawing shortcuts">
          <details className="rail-picker" ref={railPicker} onToggle={event=>{
            if(event.currentTarget.open)event.currentTarget.querySelector('input')?.focus({preventScroll:true});
            else setToolQuery('');
          }} onKeyDown={event=>{
            if(event.key==='Escape'&&event.currentTarget.open){event.currentTarget.open=false;event.currentTarget.querySelector('summary')?.focus();}
          }}><summary title={'Choose drawing tool · '+drawingTools[lastTool][0]} aria-label="Choose drawing tool">
              All tools <ChevronDown size={14} aria-hidden="true"/>
            </summary>
            <div className="rail-menu" role="group" aria-label="Drawing tools">
              <SearchInput className="rail-tool-search" aria-label="Search drawing tools" placeholder="Search drawing tools…" value={toolQuery}
                onValueChange={setToolQuery}/>
              {!toolGroups.length&&<div className="tf-options-empty" role="status">No matching tools</div>}
              {toolGroups.map(group=><div className="rail-menu-group" key={group.label} role="group" aria-label={group.label}>
                <span>{group.label}</span>
                {group.tools.map(kind=><button type="button" key={kind}
                  disabled={cannotDraw}
                  data-tool={kind} aria-label={'Draw '+drawingTools[kind][0]} aria-pressed={(armedTool??lastTool)===kind} onClick={event=>{
                    armTool(kind);
                    if(event.detail===0)railPicker.current?.querySelector('summary')?.focus();
                  }}><DrawingToolIcon tool={kind}/><span><MatchText text={drawingTools[kind][0]} query={toolQuery}/></span>
                    {(armedTool??lastTool)===kind && <CheckCircle2 size={14} className="rail-tool-check" aria-hidden="true"/>}</button>)}
              </div>)}
            </div>
          </details>
            {(['trend','rectangle','horizontal'] as const).map(kind=>
              <button type="button" key={kind} disabled={cannotDraw}
                aria-pressed={(armedTool??(activeBook?.interaction.mode==='place'?activeBook.edit?.kind:undefined))===kind}
                onClick={()=>armTool(kind)}><DrawingToolIcon tool={kind}/>{drawingTools[kind][0]}</button>)}
            {surface!=='decision'&&levelPrompt}
            <PanelActions id="tools"/>
          </div>
          </div>
          <div className="terminal-plot-row"><div className="chart-tool-rail" role="toolbar" aria-label="Chart drawing tools">
          <button className="rail-tool" title="Crosshair (Esc)" aria-label="Cursor" aria-pressed={!armedTool&&!activeBook?.edit} onClick={()=>{setArmedTool(undefined);activeBook?.setEdit(undefined);}}><Crosshair size={18}/></button>
          <button type="button" className="rail-tool rail-draw" aria-label="Draw" title={'Draw '+drawingTools[lastTool][0]}
            disabled={cannotDraw} aria-pressed={Boolean(armedTool||activeBook?.interaction.mode==='place')}
            onClick={event=>{setArmedTool(undefined);activeBook?.begin(lastTool);placeFromToolbox(event.detail===0);}}>
            <DrawingToolIcon tool={lastTool} size={18}/>
          </button>

          <button className="rail-tool" title="Snap to wick" aria-label="Toggle wick snapping" disabled={!activeBook} aria-pressed={activeBook?.snap??false} onClick={()=>activeBook?.setSnap(!activeBook.snap)}><Activity size={18}/></button>
          <button className="rail-tool" title="Undo drawing edit" aria-label="Undo" disabled={!activeBook?.canUndo||activeBook.saving} onClick={()=>activeBook&&void activeBook.save(activeBook.history.undo.at(-1)!,'undo')}>↶</button>
          <button className="rail-tool" title="Redo drawing edit" aria-label="Redo" disabled={!activeBook?.canRedo||activeBook.saving} onClick={()=>activeBook&&void activeBook.save(activeBook.history.redo.at(-1)!,'redo')}>↷</button>
          <button className="rail-tool" title="Place horizontal level (Alt+H)" disabled={levels.length>=50} onClick={toggleLevel}><Minus size={18}/></button>
          <button className="rail-tool" title="Remove all saved levels" disabled={!levels.length} onClick={clearLevels}><Eraser size={17}/></button>
          {activeBook&&<button type="button" className="rail-tool drawing-sidebar-trigger" title="Drawing layers"
            aria-label="Drawing layers" aria-controls="terminal-drawings" onClick={()=>inspectSection('terminal-drawings')}>
            <Layers size={18}/>
          </button>}
        </div>
        <PaneGrid className={'terminal-chart-columns '+(chartViewCount>1?'multi-chart':'')} scope="forex-terminal" count={chartViewCount}>
          <div className="primary-chart" role="region" aria-label="Primary chart" data-inspecting={inspectedPane?.view==='primary'||undefined}><div className="pane-label view-controls">
            {primaryControls||<><span className="dot green"/>{symbol} · {timeframe}</>}
            <MaximizePane/>
            <span className="muted">{replayActive?'REPLAY':exactEvidence?'FROZEN STRATEGY EVIDENCE':'PRICE'}</span><span className="muted">{source}{visibleCandles.length?' · '+new Date(visibleCandles.at(-1)!.time*1000).toISOString().slice(0,16).replace('T',' '):''}</span></div>{!replayActive&&busy?<div className="chart-loading"><Spinner/> Loading candles</div>:!replayActive&&error?<div className="chart-loading error-text"><CloudOff/> {error}</div>:visibleCandles.length?<ErrorBoundary label="chart pane" resetKey={`${symbol}-${timeframe}-${source}`}><CandleChart key={`${symbol}-${timeframe}-${source}`} active={active} brokerClock={brokerReplay} unconfirmed={Boolean(latestNotice)} candles={primaryPlotCandles} focus={exactEvidence&&!replayArchive&&initialLocation?.timestamp!==undefined?
            {epoch:initialLocation.timestamp,sequence:initialLocation.sequence}:undefined} link={link} linkId="primary" height={chartViewCount>1?360:510} onSetTimeframe={replayActive?undefined:setTimeframe}
            replayCandleTime={inspectedPane?.view==='primary'||inspectedPane?.view==='comparison'?selectedVisibleTime:undefined}
            onReplayCandleSelect={replayArchive?time=>inspectPlot('primary',time):undefined} timeframe={timeframe} comparison={compare&&comparisonPlotCandles?.length?{symbol:compare,candles:comparisonPlotCandles,precision:precisionFor(compare),placement:displayedPlacement,fixedPlacement:Boolean(frozenPlacement),onPlacementChange:setPlacement,smt:smt.events,smtMode:rules.relationship?'Manual':'Auto',smtWindowOnly:savedSource&&replayActive}:undefined} symbol={symbol} precision={digits} indicators={indicator.chartData} levels={levels} drawings={primaryDrawings}
            {...primaryProps} drawingPrompt={picking?`Select ${['entry','stop','target'][picked.length]}`:primaryProps.drawingPrompt}
            captureButtonRef={captureButton} onSaveSnapshot={canSaveCapture||rangeDirty?saveChartEvidence:undefined} snapshotDisabled={rangeDirty||unverifiedDecision} savingSnapshot={currentCapture?.saving??false} snapshotStatus={currentCapture?.status}
            onSmtSelect={!replayActive&&onSignal?event=>{
              if(event.event_key)void onSignal({event_key:event.event_key,status:event.status}).catch(reason=>setPollError(reason.message));
            }:undefined}
            onAddLevel={interaction.mode==='plan'?price=>{
              const prices=[...interaction.prices,price.toFixed(digits)];
              if(prices.length===3){setPlanPrices(prices);setInteraction({mode:'navigate'});}
              else setInteraction({mode:'plan',prices});
            }:interaction.mode==='level'?addLevel:undefined} showSnapshot showDataLegend startLegendCollapsed={chartViewCount>1}/></ErrorBoundary>:<Empty title="Market data unavailable" body="Connect MetaTrader 5 or import saved MT5 / Dukascopy candles."/>}</div>
          {extraCharts}
        </PaneGrid></div></>}
        </div>
        </section>
      <WorkspaceSplitter/>
      <PanelDeck>
        <DockPanel id="watchlist"><section id="terminal-watchlist" tabIndex={-1}><aside className="market-watchlist"><div className="watch-head"><div><span className="eyebrow">INSTRUMENTS</span><h3>Watchlist</h3></div><ListFilter size={17}/></div><div className="watch-columns"><span>PAIR</span><span>{replayActive?'CLOSE':isBinance?'LAST':'BID'}</span></div>{isBinance&&<div className='watch-row current'><strong>BTCUSDT</strong><span>{last?.close.toFixed(2)??'—'}</span></div>}{(isBinance?[]:watchSymbols).map(w=><button key={w} className={'watch-row '+((source==='MT5'?symbol===w||symbol.toUpperCase().includes(w):symbol===w)?'current':'')} onClick={()=>source==='MT5'?setBrokerSymbol(instruments.find(item=>item.name.toUpperCase().includes(w))?.name ?? w):setSymbol(w)}><span className="watch-symbol"><strong>{w}</strong><small>{w==='XAUUSD'?'Spot gold':w.slice(0,3)+' / '+w.slice(3)}</small></span>{watchTrend(w)}<span className="watch-price">{(replayActive?(w===symbol?visibleCandles.at(-1)?.close:w===compare?comparison.candles?.at(-1)?.close:undefined):quotes[w])?.toFixed(precisionFor(w))??'—'}</span></button>)}
        <div className="watch-detail"><span className="eyebrow">ACTIVE WORKSPACE</span><div><span>Feed</span><strong>{source}</strong></div><div><span>Instrument</span><strong>{symbol}</strong></div><div><span>Session clock</span><strong>{zone}</strong></div><p>{source==='DEMO'?'All displayed demo quotes are synthetic and are not suitable for market decisions.':'Broker/data availability is not guaranteed. Confirm quote freshness before use.'}</p></div>
        <div className="watch-shortcuts"><strong>Keyboard</strong>{TERMINAL_SHORTCUT_GUIDE.map(([binding,action])=><span key={binding}>{binding} <em>{action}</em></span>)}</div>
      </aside>
          </section></DockPanel>
        <DockPanel id="replay"><section className="replay-card"><div className="terminal-control-right">{expanded&&!replayActive&&<button className="small-tool" onClick={()=>{
          setSymbol('EURUSD');setTimeframe('M5');setComparisonSymbol('GBPUSD');setSmtAlignment('0');setShowSmt('on');setSource('DUKASCOPY_SAVED');
        }}>Forex M5 workspace</button>}{sourcePicker(symbol)}<Select label="Chart layout" value={String(chartViewCount)} options={['1','2','3','4']} disabled={replayArchive} onChange={value=>setViewCount(value as typeof viewCount)}/><button className="small-tool" onClick={()=>setRefreshCount(n=>n+1)} title="Refresh candles"><RefreshCw size={16}/></button></div>{brokerPicker}{replayArchive&&<div className="archive-replay-transport">{replayControls}</div>}
        <div className="terminal-replay">
          {!replayArchive&&(replayActive?replayControls:<div className="research-controls">
            <button className="small-tool" onClick={()=>void loadReplay('quick')} disabled={!canReplay||Boolean(replayBusy)}
              title={savedSource&&range?'Quick replay uses at most 600 candles':undefined}><Clock3 size={17}/> Bar replay</button>
            {!savedSource&&resumeReplay}
            {!savedSource&&resumeFeedback}
            {replayBusy==='quick'&&<span role="status">Loading bar replay…</span>}
            {replayError?.kind==='quick'&&<span role="alert">{replayError.message}
              {replayError.recovery&&<> Candles arrived out of order. <button disabled={!canFreeze||!!replayBusy}
                onClick={()=>void loadReplay('archive',undefined,replayError.recovery)}>Freeze this range</button></>}
            </span>}
          </div>)}
          <div className="terminal-footer-info">{zone} · {visibleCandles.length} bars · {(replayData??data)?.price_basis||'unverified'}</div>
        </div>
        {levels.length>0||levelHistory.undo.length>0||levelHistory.redo.length>0?<details className="data-trust">
          <summary>Horizontal levels ({levels.length})</summary><div className="research-controls">
            <button className="small-tool" disabled={!levelHistory.undo.length} onClick={undoLevels}>Undo level edit</button>
            <button className="small-tool" disabled={!levelHistory.redo.length} onClick={redoLevels}>Redo level edit</button>
            {levels.map(level=><button className="small-tool" key={level.id}
              onClick={()=>changeLevels(levels.filter(item=>item.id!==level.id))}>Remove {level.price.toFixed(digits)}</button>)}
          </div></details>:null}

        {chartViewCount>1&&<details className="data-trust"><summary>Chart synchronization</summary>
          <div className="research-controls">{([
            ['Crosshair',linkCrosshair,setLinkCrosshair],['Time range',linkRange,setLinkRange],['Zoom',linkZoom,setLinkZoom],
            ['Instrument',linkInstrument,setLinkInstrument],['Timeframe',linkTimeframe,setLinkTimeframe],
            ['Replay',linkReplay,setLinkReplay],
          ] as const).map(([name,value,update])=><label key={name}><Input type="checkbox" checked={name==='Replay'?replayLinked:value==='on'}
            disabled={name==='Replay'&&replayActive} onChange={event=>update(event.target.checked?'on':'off')}/>{name}</label>)}</div>
        </details>}
        {!replayArchive&&range?.coverage_selection&&<p>Coverage chart feed · {range.coverage_selection.feed_id}</p>}
        {savedSource&&restoredBounds&&<span role="status">Restored replay · {restoredRequest.start!=null&&restoredRequest.end!=null
          ? [new Date(restoredRequest.start*1000).toISOString(),new Date(restoredRequest.end*1000).toISOString()].join(' – ')+(restoredRequest.range_domain?' UTC':' (native labels)')
          :'recent archive'}</span>}
        {savedSource&&!replayArchive&&!restoredBounds&&<SavedRange key={JSON.stringify([range?.start,range?.end,restoreSequence])} range={range} onDirty={setDraftDirty} onChange={next=>setRange(next && {...(next.start===range?.start && next.end===range?.end ? range : next),...next,range_domain:"UTC"})}
          onFreeze={()=>void loadReplay('archive')} freezeBusy={!canFreeze||Boolean(replayBusy)} onEdit={()=>{captureSequence.current++;invalidateReplayLoad()}}/>}
        {!replayActive&&savedSource&&(resumeReplay||replayBusy==='archive'||replayBusy==='resume'||
          replayError?.kind==='archive'||replayError?.kind==='resume')&&<div className="research-controls archive-replay-status">
          {resumeReplay}
          {resumeFeedback}
          {replayBusy==='archive'&&<span role="status">Freezing selected range…</span>}
          {replayError?.kind==='archive'&&<span role="alert">{replayError.message}</span>}
        </div>}
        {!replayArchive&&data?.coverage&&<div className="indicator-controls" role="status">
          {data.coverage.gaps.length} UTC coverage gaps · {data.coverage.duplicate_bars} duplicate bars · {data.coverage.truncated?'Showing latest 600 candles':'Requested range loaded'}
        </div>}
        </section>
        </DockPanel>
        <DockPanel id="indicators" expanded={surface==='layers'}><TerminalSurface title="Indicators & layers" active={surface==='layers'} close={closeSurface} inline>
          {surface==='layers'&&<section className="layer-search-row"><label htmlFor="layer-search">Find a layer</label>
            <div className="layer-search-actions"><SearchInput id="layer-search" placeholder="Search layers…" value={indicator.search} onValueChange={indicator.searchLayers}/>
              {'evidence provenance'.includes(indicator.search.toLowerCase())&&<button onClick={()=>setSurface('inspector')}>Inspect candle evidence</button>}
            </div>
            <div className="layer-search-results">
              {activeBook?.items.filter(d=>(d.label+' '+d.kind+' drawing').toLowerCase().includes(indicator.search.toLowerCase())).map(d=><button key={d.id}
                onClick={()=>{activeBook.setSelected(d.id);inspectSection('terminal-drawings');}}>{d.label||d.kind} · {drawingDestination}</button>)}
            </div></section>}
          {indicator.controls??<p>Load supported candles to inspect indicators.</p>}
        </TerminalSurface>
        </DockPanel>
        <DockPanel id="sessions" title="Sessions · Asia/Kolkata" expanded={surface==='sessions'}><TerminalSurface title="Session settings" active={surface==='sessions'} close={closeSurface} inline>
        {last&&<div className="session-strip" aria-label="Session hours at chart time" ref={setStrip}/>}
        {last&&<SessionIntelligence rows={sessionRows} step={frameMinutes[timeframe]*60}
          cutoff={cutoff??Math.min(Date.now()/1000,(sessionRows.at(-1)?.time??Date.now()/1000)+frameMinutes[timeframe]*60)} digits={digits} onZone={drawSessionZone} strip={strip} indicatorWindows={indicator.sessionWindows}/>}
        </TerminalSurface>
      </DockPanel>
      <DockPanel id="inspector" expanded={surface==='inspector'}><TerminalSurface title="Inspector" active={surface==='inspector'} close={closeSurface} inline>
        <aside className="terminal-dock" aria-label="Chart workspace inspector">
          <nav aria-label="Inspector views">{['Evidence',...(activeBook?['Drawings']:[]),...(!replayActive&&source==='MT5'?['Depth']:[]),'Provenance','Journal'].map(name=><button key={name} className={name==='Drawings'?'drawing-inspector-tab':undefined}
            aria-controls={'terminal-'+name.toLowerCase()} onClick={()=>inspectSection('terminal-'+name.toLowerCase())}>{name}</button>)}</nav>
          {!replayActive&&source==='MT5'&&<section id="terminal-depth" tabIndex={-1} aria-label="Depth">
            <InspectorSettingsRow label="Depth" icon={<Activity size={15}/>} value={symbol} keepMounted={false}>
              <MarketDepth symbol={symbol}/>
            </InspectorSettingsRow>
          </section>}
          {activeBook&&<section id="terminal-drawings" className="terminal-drawing-tools" aria-label="Drawings" tabIndex={-1}>
            <DrawingToolbox key={drawingView} book={activeBook} destination={drawingDestination} onPlacement={placeFromToolbox}
              onFocus={drawing=>{
                if(!link.focusDrawing(drawingView,drawing))return false;
                setArmedTool(undefined);
                activeBook.setEdit(undefined);
                if(surface==='inspector')closeSurface();
                return true;
              }}/>
          </section>}
          <section id="terminal-evidence" tabIndex={-1} aria-label="Evidence">
          <InspectorSettingsRow label="Evidence" icon={<FileText size={15}/>} value={compare||undefined}>
          {replayActive&&<div className="evidence-bookmark-bar"><button type="button" className="small-tool" onClick={bookmarkEvidence}>Bookmark candle (E)</button>{bookmarkStatus&&<small role="status">{bookmarkStatus}</small>}</div>}
          {!replayActive&&bookmarkStatus&&<small role="status">{bookmarkStatus}</small>}
          {evidenceBookmarks.length>0&&<details className="data-trust"><summary>Evidence bookmarks ({evidenceBookmarks.length})</summary>{evidenceBookmarks.map(item=><div key={item.id} className="evidence-bookmark-row"><span><strong>{item.instrument} {item.candle_timeframe}</strong> · {replayPaneName(item.view)} · {item.source!=='MT5'&&item.source!=='MT5_SAVED'?terminalClock(item.time*1000):item.utc_time!=null?terminalClock(item.utc_time*1000):replayTime({time:item.time},item.time,true)}</span><button type="button" className="small-tool" onClick={()=>{setSource(item.source as ChartSource);setSymbol(item.symbol as SymbolName);setTimeframe(item.timeframe as Timeframe);restoreRequest.current=item;setRestoreSequence(value=>value+1);}}>Open</button></div>)}</details>}
          {cutoff!=null&&<p className="cutoff-readout">Replay cutoff <time dateTime={decisionCutoff==null?undefined:new Date(decisionCutoff*1000).toISOString()}>{cutoffLabel}</time></p>}
        {inspectedPane&&<ReplayCandleInspector panes={archivePanes} pane={inspectedPane} candles={inspectionCandles}
          selectedTime={inspectedTime} precision={precisionFor(inspectedPane.data.symbol)} onView={selectInspectionPane}
          onCandle={time=>setReplaySelection({view:inspectedPane.view,time})}/>}
          {counterpart&&openTime!==undefined&&['primary','comparison'].includes(inspectedPane?.view??'')&&<p className="peer-readout">
            {counterpart} · same UTC open <strong>{companionAtOpen?companionAtOpen.close.toFixed(precisionFor(counterpart)):comparison.error??'Missing candle at this open'}</strong></p>}
          {openTime!==undefined&&inspectedPane?.view==='primary'&&indicator.data.length>0&&<details className="data-trust">
            <summary>Indicator evidence at selected open</summary>
            {indicator.data.map(result=><section key={result.id}><strong>{result.id}</strong>
              {Object.entries(result.series).map(([name,points])=>{
                const point=points.find(item=>item.time===openTime);
                return <p key={name}>{name} · {point?`${point.value} · ${point.status}`:'No published point at this open'}</p>;
              })}
              {result.warnings.length>0&&<p>{result.warnings.join(' · ')}</p>}
              {result.coverage&&<p>{result.coverage.confirmation_status} · {result.coverage.status}</p>}
            </section>)}
          </details>}
          <div className="indicator-controls comparison-controls smt-evidence-form">
          <div className="smt-pair-controls"><label>SMT comparison
          <Select label="SMT comparison" value={compare||'none'} options={['none',...options.filter(item=>item!==symbol)]} onChange={setComparisonSymbol}/>
          </label>{compare&&<label><Input className="smt-toggle" type="checkbox" checked={showSmt==='on'}
            onChange={event=>setShowSmt(event.target.checked?'on':'off')}/> Mark SMT</label>}</div>
          {compare&&showSmt==='on'&&<details><summary>SMT rules</summary><div className="smt-rules">
            <div className="smt-relationship-setting">
              <label>Comparison mode
                <Select label="SMT comparison mode" value={rules.relationship?comparisonLabels[rules.relationship]:'Auto'}
                  options={['Auto','Positive','Inverse']} onChange={changeComparisonMode} disabled={Boolean(pinnedRules)&&!canOverrideComparison}/>
              </label>
              {canOverrideComparison&&<small>Changes apply to this replay view. Saved mode is {savedMode}.</small>}
              <small role="status">{smt.relationship
                ? <><strong>{rules.relationship?'Using':'Auto selected'} {comparisonLabels[smt.relationship.effective]}.</strong>{' '}
                    {rules.relationship&&`Auto selects ${comparisonLabels[smt.relationship.automatic]}. `}{smt.relationship.reason}</>
                : smt.pending?'Checking comparison mode…':'Waiting for comparison data.'}</small>
            </div>
            <div className="smt-rule-inputs">{ruleInputs.map(([label,value,setValue,min,max,step])=><label key={label}>{label}
              <Input type="number" value={value} disabled={Boolean(pinnedRules)} min={min} max={max} step={step} onChange={event=>setValue(event.target.value)}/>
            </label>)}</div>
            {replayActive&&!pinnedRules&&<small>Legacy replay · workspace rules are shown because this session did not record SMT settings.</small>}
            {!validRules&&<small role="status">Enter values within the displayed limits.</small>}
          </div></details>}
          <SmtMonitor watch={source==='MT5'&&compare&&validRules&&!replayActive
            ? {primary_symbol:symbol,comparison_symbol:compare,timeframe,...rules} : undefined}
            strict={compare&&validRules&&(source==='MT5_SAVED'||source==='DUKASCOPY_SAVED')
              ? {primary:replayActive||!busy&&indicatorScope===loadedIndicatorScope ? firstFeed : undefined,
                comparison:replayActive&&!replaySession?.views.comparison ? undefined : secondFeed,
                timeframe,cutoff:strictSmtCutoff,rules,unavailable:strictSmtLimit} : undefined}/>
          <div className="smt-data-status">
          {compare&&showSmt==='on'&&<button type="button" className="small-tool"
            disabled={!validRules||busy||replayActive} onClick={refreshCandles}
            title={replayActive?'Exit replay to refresh market data':undefined}>
            <RefreshCw size={15}/> Refresh SMT data
          </button>}
          <small role="status">{legacySmtLimit || smt.error || comparison.error || smtCoverageNotice(smt.coverage) || (smt.authority==='VERIFIED_MT5_CAPTURE'?'SMT · verified MT5 candles':smt.authority==='VERIFIED_SAVED_DATASET'?'SMT · verified archive evidence':smt.authority==='CLIENT_SUPPLIED_UNVERIFIED'?'SMT preview · unverified candle input':undefined) || (missingSmtFeed ? 'SMT requires an identified feed and price basis for both instruments' : compare ? busy ? 'Refreshing chart data…' : smt.pending ? 'Recalculating SMT…' : comparison.candles?.length ? `${compare} · closed candles` : 'Waiting for comparison candles' : 'Compare instruments on the same chart')}</small>
          {missingPeer?<small role="status">Missing peer candle · {compare} · {new Date(missingPeer.time*1000).toISOString()}</small>:
            smt.events&&!smtCoverageNotice(smt.coverage)&&<small role="status">{smt.events.length?
              `${smt.events.length} SMT divergence${smt.events.length===1?'':'s'} in paired candles`:
              'No SMT divergence in the paired candles at this cutoff'}</small>}
          </div>
          {!replayActive&&smt.alert?.confirmed_at&&<strong role="status">{(smt.pending || smt.error || smtCoverageNotice(smt.coverage)) ? 'Saved SMT_CONFIRMED' : 'SMT_CONFIRMED'} · {smt.alert.direction} · {symbol} / {compare} · {smtTime(smt.alert,smt.alert.confirmed_at)}</strong>}
          {!replayActive&&smt.alert?.event_key&&onSignal&&<button className="small-tool" onClick={()=>void onSignal({
            event_key:smt.alert!.event_key!,status:'SMT_CONFIRMED'
          }).catch(reason=>setPollError(reason.message))}>Inspect alert evidence</button>}
        </div>
        {source === 'DUKASCOPY_SAVED' && cutoff != null && replaySession?.market.source === source &&
          (replayArchive||loadedPrimaryGeneration === primaryLoadGeneration) &&
          <ReplayEvidencePanels session={replaySession} cutoff={cutoff} symbol={symbol} timeframe={timeframe}
            linkedViews={replayLinked ? chartViewCount : 1}/>}
        {savedSource&&cutoff!=null&&firstFeed&&(!compare||secondFeed)&&
          <FrozenSmtReceipt cutoff={cutoff} timeframe={timeframe} primary={firstFeed} comparison={compare?secondFeed:undefined}/>}
          </InspectorSettingsRow>
          </section>
          <section id="terminal-provenance" tabIndex={-1} aria-label="Provenance">
          <InspectorSettingsRow label="Provenance" icon={<Database size={15}/>} value={source}>
            <p>Candle evidence · {source}. Executable bid/ask quote coverage is available in Data Library.</p>
        {replayArchive&&replaySession&&cutoff!=null&&symbol==='EURUSD'&&timeframe==='M1'&&<LondonSetup session={replaySession.id} cutoff={cutoff} cutoffs={replaySession.market.replay_cutoffs??[]}
          decide={(open,at,note,side,eligible)=>{
            const pos=replaySession.market.replay_cutoffs?.indexOf(at)??-1;
            const candle=open??visibleCandles.at(-1)?.time;
            if(pos<0||candle===undefined)return;
            setReplayIndex(pos);setReplaySelection({view:'primary',time:candle});
            setLondonNote({session:replaySession.id,at,open:candle,note,side,eligible});setSurface('decision');
          }}/>}
        {replayArchive&&<FrozenReplayCoverage panes={archivePanes} start={replaySession?.request?.start} end={replaySession?.request?.end}/>}
        <div className="terminal-inspector" role="region" aria-label="Evidence Inspector">
          <DataTrust key={inspectedPane?.view??'primary'}
            data={inspectedPane?inspectionFeed&&{...inspectionFeed,candles:inspectionCandles}:
              replayData?{...replayData,candles:visibleCandles,coverage:undefined}:data}
            symbol={inspectedPane?.data.symbol??symbol} timeframe={inspectedPane?.data.timeframe??timeframe}
            error={replayActive?undefined:error||pollError}/>
        </div>
          </InspectorSettingsRow>
          </section>
          <section id="terminal-journal" tabIndex={-1} aria-label="Journal">
            <InspectorSettingsRow label="Journal" icon={<BookOpen size={15}/>} keepMounted={false}>
              <ChartJournal revision={journalRevision} onReturn={location=>{
                const journal=document.querySelector<HTMLDetailsElement>('#terminal-journal .inspector-settings');
                if(journal)journal.open=false;
                closeSurface();onJournalReturn?.(location);
              }}/>
            </InspectorSettingsRow>
          </section>
        </aside>
      </TerminalSurface>
      </DockPanel></PanelDeck>
      <TerminalSurface title="Record decision" active={surface==='decision'} close={closeSurface}>
        <p>{decisionSymbol} · {decisionFrame}{openTime!==undefined&&' · Candle '+terminalClock(openTime*1000)+' '+zone}</p>
        {cutoff!=null&&<p>Decision cutoff · {cutoffLabel}</p>}
        {playbook&&<p>{playbook.note}</p>}{visibleOrigin&&<p>Originating scan revision · {visibleOrigin.signal_reference.event_key} · {visibleOrigin.signal_reference.status}</p>}
        {!chartCapture&&<button disabled={unverifiedDecision||!canSaveCapture||!visibleCandles.length||currentCapture?.saving} onClick={()=>captureButton.current?.click()}>Attach chart capture</button>}
        {surface==='decision'&&currentCapture?.status&&<p role="status">{currentCapture.status}</p>}
        {surface==='decision'&&decisionActions}
        {chartCapture&&<ChartPassEditor key={chartCapture} snapshot={chartCapture} symbol={decisionSymbol} initialReason={playbook?.note} reference={visibleOrigin?.signal_reference}
          active={surface==='decision'} onCommitted={()=>setJournalRevision(value=>value+1)}/>}
      </TerminalSurface>
    </div></WorkspacePanels>
  </div>;
}

function ForexOverview({onReplay}:{onReplay:(location:DecisionLocation)=>void}){
  const [session,setSession]=useState<(DecisionLocation&{cutoff:number})|null>();
  const [decisions,setDecisions]=useState<JournalEntry[]>(),[error,setError]=useState('');
  const format=useTimestampFormat();
  const selection=useCaptureSelection(onReplay);
  useEffect(()=>{
    let active=true;
    Promise.all([api.get<(DecisionLocation&{cutoff:number})|null>('/replay/last-checkpoint'),
      ...(['Plan','Pass'] as const).map(kind=>api.get<{items:JournalEntry[]}>('/journal/page?limit=3&decision='+kind))] as const)
      .then(([saved,...pages])=>{if(active){setSession(saved);setDecisions(pages.flatMap(p=>p.items).sort((a,b)=>b.created_at.localeCompare(a.created_at)||b.id.localeCompare(a.id)).slice(0,3));}})
      .catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[]);
  return <section className="session-summary"><h2>Forex session</h2>
    {session&&<p>{session.symbol} {session.timeframe} · {format(session.cutoff*1000)} <button className="text-button" onClick={()=>onReplay(session)}>Resume last session</button></p>}
    {session===null&&<p>No saved Forex replay checkpoint.</p>}
    {error&&<p role="alert">{error}</p>}
    {decisions?.length===0&&<p>No recorded decisions yet.</p>}
    {decisions?.map(e=><div key={e.id}>{e.title} · {format(e.created_at)} {e.snapshot_id&&<SnapshotDetails id={e.snapshot_id} selection={selection}/>}</div>)}</section>;
}

function Dashboard({overview,loading,error,onRetry,go,onReplay}:{onReplay:(location:DecisionLocation)=>void;overview:Overview|null;loading:boolean;error:string;onRetry:()=>void;go:(s:Section)=>void}){
  const formatDate=useTimestampFormat();
  const a=overview?.analytics;return <>
    <PageHeading title="Overview" daily="overview" action={<button className="btn btn-primary" onClick={()=>go('plans')}><Plus size={17}/> Create Trade Plan</button>}/>
    {loading&&!overview?<div className="metrics-grid" aria-busy="true" aria-label="Loading workspace overview">{[0,1,2,3].map(item=><div key={item} className="metric card"><div className="skeleton-grid"><div className="skeleton-line" style={{width:'55%'}}/><div className="skeleton-line" style={{width:'40%',height:28}}/><div className="skeleton-line" style={{width:'75%'}}/></div></div>)}</div>:
    <div className="metrics-grid"><Metric title="Total trade plans" value={String(a?.trades??'—')} change="Immutable version history" icon={<FileText size={18}/>}/><Metric title="Active plans" value={String(a?.active_plans??'—')} change="Awaiting decision or review" icon={<Target size={18}/>}/><Metric title="Journal outcomes" value={String(a?.closed??'—')} change="Manually recorded outcomes" icon={<BarChart3 size={18}/>}/><Metric title="Historical expectancy" value={a?.expectancy_r==null?'—':`${a.expectancy_r>0?'+':''}${a.expectancy_r} R`} change={a?.closed?`${a.closed} recorded outcomes`:'Requires actual closed trades'} icon={<TrendingUp size={18}/>}/></div>}
    <ForexOverview onReplay={onReplay}/>
    {error&&!overview&&<Notice tone="red">Overview metrics unavailable until the local API responds. <button type="button" className="text-button" onClick={onRetry}>Retry connection</button></Notice>}
    <div className="dashboard-main"><div className="main-chart-column"><SectionTitle title="Market overview" action={<button className="text-button" onClick={()=>go('terminal')}>Full terminal <ArrowUpRight size={15}/></button>}/><Terminal/></div><div className="right-column"><SectionTitle title="System readiness"/><Card className="readiness-card"><div className="readiness-item"><span className="status-icon"><Radio size={17}/></span><div><strong>MT5 terminal</strong><small>{overview?.mt5.connected?'Connected to broker':'Connection required'}</small></div><Badge tone={overview?.mt5.connected?'green':'amber'}>{overview?.mt5.connected?'ONLINE':'OFFLINE'}</Badge></div><div className="readiness-item"><span className="status-icon"><Database size={17}/></span><div><strong>Verified datasets</strong><small>Imported market data</small></div><strong className="mono">{overview?.datasets.length??0}</strong></div><div className="readiness-item"><span className="status-icon"><ShieldCheck size={17}/></span><div><strong>Order execution</strong><small>Read-only environment</small></div><Badge tone="green">LOCKED</Badge></div><div className="readiness-item"><span className="status-icon"><BrainCircuit size={17}/></span><div><strong>AI integration</strong><small>Offline export / import</small></div><Badge tone="blue">MANUAL</Badge></div></Card>
      <Card className="quick-card"><h3>Trade planning</h3><p>Document a setup and calculate its risk.</p><button className="btn btn-secondary full" onClick={()=>go('plans')}>Launch Trade Planner <ArrowRight size={16}/></button></Card></div></div>
    <div className="bottom-dashboard"><Card><SectionTitle eyebrow="WORKFLOW" title="Recent trade plans" action={<button className="text-button" onClick={()=>go('plans')}>View all <ArrowRight size={15}/></button>}/>{loading&&!overview?<div className="loading-zone" role="status"><Spinner/><span>Loading recent trade plans…</span></div>:overview?.recent_trades.length?<div className="table-scroll"><table><thead><tr><th>ID</th><th>PAIR</th><th>BIAS</th><th>STATUS</th><th>CREATED</th></tr></thead><tbody>{overview.recent_trades.map(t=><tr key={t.id}><td className="mono">{t.id}</td><td><strong>{t.symbol}</strong></td><td><Badge tone={t.direction==='BUY'?'green':'red'}>{t.direction}</Badge></td><td>{t.status}</td><td>{formatDate(t.created_at)}</td></tr>)}</tbody></table></div>:<Empty icon={<FileText/>} title="No plans recorded yet" body="Create your first trading hypothesis to populate this timeline."/>}</Card>
    <Card><SectionTitle eyebrow="DISCIPLINE" title="Learning checkpoint"/><div className="checkpoint"><div className="check-progress"><div className="check-progress-inner">{overview?.journal_count??0}</div></div><div><strong>Master journal entries</strong><p>Each question, review, and corrected mistake becomes part of your cumulative history.</p></div></div><button className="btn btn-outline full" onClick={()=>go('journal')}>Open Learning Journal <ArrowRight size={16}/></button></Card></div>
    <div className="demo-strip"><ShieldAlert size={17}/><span>Research-only workspace. Demo candles are synthetic; no profitability or live execution is implied.</span></div>
  </>
}

function AccessibleDialog({label,className,onClose,children}:{label:string;className:string;onClose:()=>void;children:React.ReactNode}){
  const ref=useRef<HTMLDialogElement>(null);
  const pointerDownOutside=useRef(false);
  const isOutside=(event:React.MouseEvent<HTMLDialogElement>)=>{
    const dialog=ref.current;
    if(!dialog||event.target!==dialog)return false;
    const rect=dialog.getBoundingClientRect();
    return event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom;
  };
  useEffect(()=>{
    const opener=document.activeElement instanceof HTMLElement?document.activeElement:null;
    const dialog=ref.current;
    if(dialog&&!dialog.open)dialog.showModal();
    return()=>{
      if(dialog?.open)dialog.close();
      if(opener?.isConnected)opener.focus({preventScroll:true});
    };
  },[]);
  return <dialog ref={ref} className={className} aria-label={label}
    onCancel={event=>{event.preventDefault();onClose();}}
    onMouseDown={event=>{pointerDownOutside.current=isOutside(event);}}
    onClick={event=>{if(pointerDownOutside.current&&isOutside(event))onClose();pointerDownOutside.current=false;}}>{children}</dialog>;
}

function Planner({embedded,refresh,incoming,onConsume,onReview,initialLocation,onLesson,onPassSaved,openSignal}:{embedded:boolean;onPassSaved:()=>void;openSignal:(reference:import('./types').SignalReference)=>Promise<void>;refresh:()=>void;incoming?:Plan;onConsume:()=>void;onReview:(id:string)=>void;initialLocation?:{id:string;version?:number};onLesson:(reference:import("./types").PlanReference,snapshot?:string)=>void}){
  const formatDate=useTimestampFormat();
 const [list,setList]=useState<Trade[]>([]);const [loading,setLoading]=useState(true);const [formOpen,setFormOpen]=useState(()=>Boolean(incoming||loadDraft()));const [plan,setPlan]=useState<Plan>(()=>incoming??loadDraft()??{...initialPlan});const [risk,setRisk]=useState<import('./types').Risk|null>(null);const [busy,setBusy]=useState(false);const [message,setMessage]=useState('');const [error,setError]=useState('');const [closeId,setCloseId]=useState('');const [outcome,setOutcome]=useState({pnl:'0',r:'0',notes:''});
 useEffect(()=>{
   if(incoming)onConsume();
 },[incoming,onConsume]);
 const initialPlanJson=useMemo(()=>JSON.stringify(initialPlan),[]);
 const pendingDraftRef=useRef<string|null>(null);
 const draftTimerRef=useRef<number|undefined>(undefined);
 const flushDraft=useCallback(()=>{
   if(draftTimerRef.current!==undefined){
     window.clearTimeout(draftTimerRef.current);
     draftTimerRef.current=undefined;
   }
   const serialized=pendingDraftRef.current;
   pendingDraftRef.current=null;
   if(serialized===null)return;
   try{
     if(serialized!==initialPlanJson)localStorage.setItem(draftKey,serialized);
   }catch{/* The draft remains in memory. */}
 },[initialPlanJson]);
 const clearDraft=useCallback(()=>{
   if(draftTimerRef.current!==undefined){
     window.clearTimeout(draftTimerRef.current);
     draftTimerRef.current=undefined;
   }
   pendingDraftRef.current=null;
   try{localStorage.removeItem(draftKey);}catch{/* Ignore storage errors. */}
 },[]);
 useEffect(()=>{
   const serialized=JSON.stringify(plan);
   if(serialized===initialPlanJson){
     pendingDraftRef.current=null;
     if(draftTimerRef.current!==undefined){
       window.clearTimeout(draftTimerRef.current);
       draftTimerRef.current=undefined;
     }
     return;
   }
   pendingDraftRef.current=serialized;
   if(draftTimerRef.current!==undefined)window.clearTimeout(draftTimerRef.current);
   draftTimerRef.current=window.setTimeout(flushDraft,350);
 },[plan,initialPlanJson,flushDraft]);
 useEffect(()=>{
   window.addEventListener('pagehide',flushDraft);
   return()=>{
     window.removeEventListener('pagehide',flushDraft);
     flushDraft();
   };
 },[flushDraft]);
 const [history,setHistory]=useState<Trade>();
 const [historyVersion,setHistoryVersion]=useState<number>();
 const historyRequest=useRef(0);
 function openHistory({id,version}:{id:string;version?:number}){
   const request=++historyRequest.current;
   setHistory(undefined);
   setError('');
   api.trade(id).then(trade=>{
     if(request!==historyRequest.current)return;
     if(version!==undefined&&!trade.versions?.some(item=>item.version===version)){
       setError('The requested plan version is unavailable.');
       return;
     }
     setHistoryVersion(version);
     setHistory(trade);
   }).catch(error=>{if(request===historyRequest.current)setError(error.message);});
 }
 useEffect(()=>{
   if(initialLocation)openHistory(initialLocation);
   return ()=>{historyRequest.current++;};
 },[initialLocation]);
 const [declineId,setDeclineId]=useState('');
 const [reason,setReason]=useState('');
 const [guided,setGuided]=useState(false);
 const [step,setStep]=useState(0);
 const [revision,setRevision]=useState<{id:string;version:number}>();
 useEffect(()=>{
   if(incoming)return;
   try{
     const stored=JSON.parse(localStorage.getItem(revisionKey)??'null');
     if(typeof stored?.id==='string'&&Number.isInteger(stored?.version)&&loadDraft())setRevision(stored);
   }catch{}
 },[]);
 function targetRevision(value?:{id:string;version:number}){
   setRevision(value);
   try{if(value)localStorage.setItem(revisionKey,JSON.stringify(value));else localStorage.removeItem(revisionKey);}catch{}
 }
 function editLatest(){
   const version=history?.versions?.[0];
   if(!history||!version||(loadDraft()&&!window.confirm('Replace the unsaved draft with this revision?')))return;
   setPlan(version.plan);targetRevision({id:history.id,version:version.version});
   setRisk(null);setFormOpen(true);setStep(0);setError('');
 }
 async function decline(){
   setBusy(true);setError('');
   try{await api.declinePlan(declineId,reason);setMessage('Recorded no-trade decision '+declineId);
     setDeclineId('');setReason('');await load();refresh();}
   catch(failure){setError((failure as Error).message);}finally{setBusy(false);}
 }
 const [savedContext,setSavedContext]=useState<{reference:import('./types').PlanReference;snapshot:string}>();
 const [savedId,setSavedId]=useState("");
 const load=useCallback(()=>api.trades().then(setList).catch(e=>setError(e.message)).finally(()=>setLoading(false)),[]);useEffect(()=>{void load()},[load]);
 const modify=<K extends keyof Plan>(key:K,value:Plan[K])=>{setPlan(p=>({...p,[key]:value}));setRisk(null)};
 async function calculate(){setBusy(true);setError('');try{setRisk(await api.risk(plan))}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function save(){setBusy(true);setError('');try{const result=revision?await api.revisePlan(revision.id,revision.version,plan):await api.createPlan(plan);setMessage((revision?'Saved revision for ':'Created ')+result.id);setSavedContext(plan.snapshot_id?{reference:{trade_id:result.id,version:result.version??(revision?revision.version+1:1)},snapshot:plan.snapshot_id}:undefined);targetRevision();setSavedId(result.id);setFormOpen(false);setRisk(null);setPlan({...initialPlan});clearDraft();await load();refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function finalize(){if(!closeId)return;setBusy(true);setError('');try{await api.closeTrade(closeId,outcome.pnl,outcome.r,outcome.notes);setCloseId('');await load();refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 return <><PageHeading title="Trade planner" daily={embedded?undefined:'archive'} action={<button className="btn btn-primary" onClick={()=>{setFormOpen(true);setMessage('');setError('')}}><Plus size={17}/> New Trade Plan</button>}/>
  <div className="pill-guidance"><ShieldCheck size={17}/><div><strong>Evidence-first workflow</strong><span>Context → Observation → Evidence → Hypothesis → Setup → Trigger → Invalidation → Risk → Execution → Review</span></div></div>
  {message&&<Success>{message}</Success>}{savedContext&&<button className="small-tool" onClick={()=>onLesson(savedContext.reference,savedContext.snapshot)}>Journal this plan revision</button>}{savedId&&<button className="small-tool" onClick={()=>onReview(savedId)}>Review saved plan</button>}{error&&<Notice tone="red">{error}</Notice>}
  <Card><SectionTitle eyebrow="PLANNED DECISIONS" title="Your trade log" action={<Badge tone="neutral">{list.length} records</Badge>}/>{loading?<div className="loading-zone"><Spinner/></div>:list.length?<div className="table-scroll"><table><thead><tr><th>DECISION</th><th>SYMBOL</th><th>STRATEGY</th><th>RISK</th><th>STATUS</th><th>CREATED</th><th>ACTION</th></tr></thead><tbody>{list.map(t=><tr key={t.id}><td className="mono">{t.id}</td><td><strong>{t.symbol}</strong> <span className={t.direction==='BUY'?'positive':'negative'}>{t.direction}</span></td><td>{t.plan.strategy}</td><td>{t.plan.risk_percent}%</td><td><Badge tone={t.status==='CLOSED'?'blue':'green'}>{t.status}</Badge></td><td>{formatDate(t.created_at)}</td><td><button className="text-button" onClick={()=>openHistory({id:t.id})}>Versions</button>
  {t.recording_origin?<span>Research only</span>:t.status==='PLANNED'?<><button className="text-button" onClick={()=>setCloseId(t.id)}>Record outcome <ArrowRight size={14}/></button>
    <button className="text-button" onClick={()=>setDeclineId(t.id)}>No trade</button></>:t.outcome?`${t.outcome.result_r} R`:'—'}</td></tr>)}</tbody></table></div>:<Empty icon={<Target/>} title="Your trade log is empty" body="Start with a structured plan. Your decisions will be versioned and preserved here."/>}</Card>
  {history&&<PlanHistory key={history.id+(history.versions?.[0]?.version??0)} trade={history} onSignal={ref=>void openSignal(ref).catch(e=>setError(e.message))} initialVersion={historyVersion} onRevise={editLatest} onLesson={version=>onLesson({trade_id:history.id,version},history.versions?.find(item=>item.version===version)?.plan.snapshot_id)} onClose={()=>setHistory(undefined)}/>}
  {declineId&&<AccessibleDialog className="modal-dialog" label="Record no-trade decision" onClose={()=>setDeclineId('')}><section className="small-modal">
    <div className="modal-top"><h2>Record no-trade decision</h2><button className="icon-btn" aria-label="Close no-trade decision" onClick={()=>setDeclineId('')}><X/></button></div><TextArea label="Reason for passing" value={reason} onChange={setReason}/>
    <div className="research-controls"><button className="small-tool" onClick={()=>setDeclineId('')}>Cancel</button>
      <button className="btn btn-primary" disabled={busy||reason.trim().length<5} onClick={()=>void decline()}>Save no-trade decision</button></div>
    {error&&<Notice tone="red">{error}</Notice>}
  </section></AccessibleDialog>}
  {closeId&&<AccessibleDialog className="modal-dialog" label="Record outcome" onClose={()=>setCloseId('')}><div className="small-modal"><div className="modal-top"><h2>Record outcome</h2><button className="icon-btn" aria-label="Close record outcome" onClick={()=>setCloseId('')}><X/></button></div><p className="muted">Manual journal result; this is not broker-reconciled execution accounting.</p><TextField label="Realized P&L (USD)" value={outcome.pnl} onChange={v=>setOutcome(s=>({...s,pnl:v}))}/><TextField label="Result in R" value={outcome.r} onChange={v=>setOutcome(s=>({...s,r:v}))}/><TextArea label="Review notes" value={outcome.notes} onChange={v=>setOutcome(s=>({...s,notes:v}))}/><button className="btn btn-primary full" disabled={busy} onClick={()=>void finalize()}>Save immutable outcome</button></div></AccessibleDialog>}
  {formOpen&&<AccessibleDialog className="drawer-dialog" label="Trade plan builder" onClose={()=>setFormOpen(false)}><div className="drawer"><div className="drawer-heading"><div><span className="eyebrow">PLAN BUILDER / V1</span><h2>{revision?`Revise ${revision.id} · from v${revision.version}`:'New trade hypothesis'}</h2><p>Complete each evidence field to create an auditable plan.</p></div><button className="icon-btn" aria-label="Close trade plan builder" onClick={()=>setFormOpen(false)}><X size={20}/></button></div><div className="drawer-body">
    <div className="research-controls"><label><Input type="checkbox" checked={guided}
      onChange={event=>setGuided(event.target.checked)}/> Guided planner</label>
      {guided&&['Context and evidence','Levels and risk'].map((label,index)=><button className="small-tool" key={label}
        aria-pressed={step===index} onClick={()=>setStep(index)}>{label}</button>)}</div>
    {plan.knowledge_cutoff_utc&&<p>Decision cutoff · <time dateTime={plan.knowledge_cutoff_utc}>{plan.knowledge_cutoff_utc}</time></p>}
    {plan.strategy_reference&&<StrategyDraftSource reference={plan.strategy_reference}/>}
    <section hidden={guided&&step!==0}>
    <div className="form-subtitle">Market parameters</div><div className="form-grid three"><label className="field"><span>Instrument</span><Select value={plan.symbol} disabled={Boolean(plan.strategy_reference)} onChange={v=>modify('symbol',v as SymbolName)} options={plan.strategy_reference?[plan.symbol]:['EURUSD','GBPUSD','USDJPY','XAUUSD']}/></label><label className="field"><span>Direction</span><Select value={plan.direction} disabled={Boolean(plan.strategy_reference)} onChange={v=>modify('direction',v as 'BUY'|'SELL')} options={['BUY','SELL']}/></label><label className="field"><span>Timeframe</span><Select value={plan.timeframe} disabled={Boolean(plan.strategy_reference)} onChange={v=>modify('timeframe',v as Timeframe)} options={['M1','M3','M5','M15','M30','H1','H4','D1']}/></label></div>
    <div className="form-grid"><TextField label="Strategy / model" value={plan.strategy} onChange={v=>modify('strategy',v)}/><label className="field"><span>Session</span><Select value={plan.session} onChange={v=>modify('session',v as Plan['session'])} options={['ASIA','LONDON','NEW_YORK','OTHER']}/></label></div>
    {plan.snapshot_id&&<p><a href={`/research/api/chart-snapshots/${encodeURIComponent(plan.snapshot_id)}/image`} target="_blank" rel="noreferrer">Open linked chart capture</a>
      <button className="text-button" onClick={()=>modify('snapshot_id',undefined)}>Remove chart capture</button></p>}
    {plan.snapshot_id&&!revision&&<details><summary>Pass on this setup</summary>
      <TextArea label="Reason to pass" value={reason} onChange={setReason}/>
      <button className="small-tool" disabled={busy||reason.trim().length<5} onClick={async()=>{
        setBusy(true);setError('');
        try{
          await api.addJournal('CHART','No trade · '+plan.symbol,reason.trim(),plan.signal_reference,
            {snapshot_id:plan.snapshot_id,tags:['no-trade'],origin:'CHART_PASS'});
          clearDraft();onPassSaved();
        }catch(e){setError((e as Error).message);}finally{setBusy(false);}
      }}>Save pass to journal</button>{error&&<p role="alert">{error}</p>}
    </details>}
    {plan.snapshot_id&&<SnapshotDetails id={plan.snapshot_id}/>}
    {plan.signal_reference&&<p role="status">Linked SMT revision · {plan.signal_reference.status} · {plan.signal_reference.event_key.slice(0,12)}</p>}
    <div className="form-subtitle">Evidence chain <button className="text-button" onClick={()=>setPlan(p=>({...p,...snippets}))}>Fill example wording (edit before saving)</button></div>
    {(['context','observation','evidence','hypothesis','setup','trigger','invalidation'] as const).map((key,index)=><TextArea key={key} label={`${String(index+1).padStart(2,'0')} · ${key.charAt(0).toUpperCase()+key.slice(1)}`} value={plan[key]} onChange={v=>modify(key,v)} placeholder={`Enter ${key} with observed levels, times, or rules` } rows={2}/>)}
    <TextArea label="Management plan" value={plan.management} onChange={v=>modify('management',v)} rows={2}/>
    </section>
    <section hidden={guided&&step!==1}>
    <div className="form-subtitle">Levels and risk</div><div className="form-grid three"><TextField label="Entry" value={plan.entry} onChange={v=>modify('entry',v)}/><TextField label="Stop" value={plan.stop} onChange={v=>modify('stop',v)}/><TextField label="Target" value={plan.target} onChange={v=>modify('target',v)}/></div>
    <div className="form-grid three"><TextField label="Equity USD" value={plan.equity_usd} onChange={v=>modify('equity_usd',v)}/><TextField label="Risk % (max 2)" value={plan.risk_percent} onChange={v=>modify('risk_percent',v)}/><TextField label="Pip value / lot USD" value={plan.pip_value_per_lot_usd} onChange={v=>modify('pip_value_per_lot_usd',v)}/></div>
    <Notice>The pip value and proposed lot step are illustrative; verify broker contract specifications before any real order.</Notice>
    <PlanAssessment plan={plan}/>
    {risk&&<div className="risk-preview"><div><span>Planned maximum loss</span><strong>${risk.maximum_planned_loss_usd}</strong></div><div><span>Illustrative size</span><strong>{risk.illustrative_lots} lots</strong></div><div><span>Reward/risk</span><strong>1 : {risk.reward_risk}</strong></div></div>}
    </section>
    {error&&<Notice tone="red">{error}</Notice>}
  </div><div className="drawer-footer"><button className="btn btn-outline" disabled={busy} onClick={()=>void calculate()}><ShieldCheck size={16}/> Calculate Risk</button><button className="btn btn-primary" disabled={busy} onClick={()=>void save()}><FileCheck2 size={16}/> {revision?'Save revision':'Save plan'} <ArrowRight size={16}/></button></div></div></AccessibleDialog>}
 </>
}

function AIPage({refresh,initialTrade}:{refresh:()=>void;initialTrade:string}){
  const formatDate=useTimestampFormat();
 const [trades,setTrades]=useState<Trade[]>([]);const [packages,setPackages]=useState<Package[]>([]);const [reviews,setReviews]=useState<Review[]>([]);const [chosen,setChosen]=useState(initialTrade);const [input,setInput]=useState('');const [busy,setBusy]=useState(false);const [result,setResult]=useState('');const [error,setError]=useState('');
 const selectedTrade=trades.find(trade=>trade.id===chosen);
 const load=useCallback(async(selectFirst=false)=>{
   const [eligible,history,assessments]=await Promise.all([api.preTradePlans(),api.packages(),api.reviews()]);
   setTrades(eligible);setPackages(history);setReviews(assessments);
   setChosen(previous=>eligible.some(trade=>trade.id===previous)?previous:selectFirst&&!previous?(eligible[0]?.id??''):'');
 },[]);
 useEffect(()=>{void load(true).catch(e=>setError(e.message))},[load]);
 async function exportPackage(){
   if(!selectedTrade)return;
   setBusy(true);setError('');setResult('');
   try{
     const item=await api.createExport(selectedTrade.id,selectedTrade.version);
     if(isSafeResearchApiUrl(item.download_url)){
       setResult(`Package ${item.package_id} created. Ready for download.`);
       window.open(item.download_url,'_blank','noopener,noreferrer');
     }else{
       setError(`Package ${item.package_id} was created, but its download URL was blocked for safety.`);
     }
     await load();refresh();
   }catch(e){
     setError((e as Error).message);
     try{await load()}catch{setTrades([]);setChosen('')}
   }finally{setBusy(false)}
 }
 async function importResponse(){setBusy(true);setError('');try{JSON.parse(input);const review=await api.importReview(input);setResult(`Imported ${review.id} — ${review.verification}`);setInput('');await load();refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 const example=(p=packages[0],corrects?:string)=>{if(!p)return;setInput(JSON.stringify({schema_version:1,...(corrects?{corrects_review_id:corrects}:{}),package_id:p.id,trade_decision_id:p.trade_id,plan_version:p.plan_version,review_type:'PRE_TRADE',assessment:'INSUFFICIENT_DATA',findings:[{summary:'Sample observation only: verify spread and completed session structure.',evidence_refs:['PLAN','RISK'],metric_refs:[]}],evidence_refs:['PLAN','RISK'],missing_evidence:['Historical analog records'],contradictions:[],risk_concerns:[],suggested_actions:[],limitations:['Free-text claims require manual verification.']},null,2))};
 return <><PageHeading title="AI Review Center" daily="archive" action={<Badge tone="blue"><CloudOff size={13}/> NO API REQUIRED</Badge>}/>
  <div className="ai-feature"><div className="ai-feature-icon"><BrainCircuit size={28}/></div><div><p>Export a versioned plan for review, then import the response. Each package includes rationale, risk calculations and the review cutoff.</p></div><div className="ai-feature-path"><span>01 EXPORT</span><ArrowRight size={15}/><span>02 REVIEW</span><ArrowRight size={15}/><span>03 IMPORT</span></div></div>
  {error&&<Notice tone="red">{error}</Notice>}{result&&<Success>{result}</Success>}
  <div className="two-column"><Card><SectionTitle eyebrow="STEP 01" title="Generate review package"/><p className="muted">Open plans without paper fills are eligible. Each export freezes the selected version.</p><label className="field"><span>Trade decision</span><div className="select-wrap"><SelectControl value={chosen} onChange={e=>setChosen(e.target.value)}><option value="">{trades.length?'Select trade plan':'No eligible trade plans'}</option>{trades.map(t=><option key={t.id} value={t.id}>{t.id} · {t.symbol} {t.direction} · v{t.version}</option>)}</SelectControl></div></label><div className="export-checks"><div><CheckCircle2 size={17}/> Immutable plan snapshot</div><div><CheckCircle2 size={17}/> Local risk calculation</div><div><CheckCircle2 size={17}/> Cutoff-filtered event timeline</div><div><CheckCircle2 size={17}/> Versioned response template</div></div><button className="btn btn-primary full" disabled={!selectedTrade||busy} onClick={()=>void exportPackage()}><Download size={17}/> Generate & Download ZIP</button><Notice tone="blue">Current exports include local plans and risk evidence. Historical analogs are not invented or automatically attached.</Notice></Card>
  <Card><SectionTitle eyebrow="STEP 02 + 03" title="Import frontier AI review"/><p className="muted">Upload the package manually to a chat AI. Paste its structured JSON response here.</p><label className="field"><span>AI response (JSON)</span><Textarea className="json-area" value={input} onChange={e=>setInput(e.target.value)} placeholder={'{\n  "package_id": "PKG-...",\n  "assessment": "INSUFFICIENT_DATA",\n  "findings": []\n}'} rows={10}/></label><div className="split-buttons"><button className="btn btn-outline" disabled={!packages.length} onClick={()=>example()}>Load example template</button><button className="btn btn-primary" disabled={!input.trim()||busy} onClick={()=>void importResponse()}><Upload size={16}/> Validate & Import</button></div><small className="muted">The importer checks IDs, schema and evidence references, but cannot independently verify free-text claims.</small></Card></div>
  <Card><SectionTitle eyebrow="HISTORY" title="Review packages"/><div className="table-scroll"><table><thead><tr><th>PACKAGE</th><th>TRADE DECISION</th><th>PLAN</th><th>CREATED</th><th>ACTION</th></tr></thead><tbody>{packages.map(p=><tr key={p.id}><td className="mono">{p.id}</td><td className="mono">{p.trade_id}</td><td>v{p.plan_version}</td><td>{formatDate(p.created_at)}</td><td><a className="text-button" href={`/research/api/ai/packages/${encodeURIComponent(p.id)}/download`} target="_blank" rel="noreferrer"><Download size={14}/> Download</a></td></tr>)}</tbody></table>{!packages.length&&<Empty icon={<FolderOpen/>} title="No exported packages" body="Export your first trade plan to begin a versioned AI review thread."/>}</div></Card>
  {reviews.length>0&&<Card><SectionTitle eyebrow="REVIEW RESULTS" title="Imported assessments"/><div className="review-list">{reviews.map(r=><div className="review-item" key={r.id}><div><strong>{r.assessment}</strong><small>{r.id} · {formatDate(r.created_at)}</small></div><Badge tone="amber">CONTENT UNVERIFIED</Badge>{r.original_integrity==='DUPLICATE_JSON_KEY'&&<><strong>Ambiguous original · duplicate JSON key {r.duplicate_key}</strong><button className="small-tool" onClick={async()=>{if(r.recorded_package){try{const p=await api.get<{template:object}>('/ai/packages/'+encodeURIComponent(r.package_id)+'/recorded');setInput(JSON.stringify({...p.template,corrects_review_id:r.id},null,2))}catch(e){setError(String(e))}}else{const p=packages.find(p=>p.id===r.package_id);if(p)example(p,r.id)}}}>Prepare linked correction</button></>}{r.corrects_review_id&&<small>Corrects original {r.corrects_review_id}</small>}{!!r.recorded_package&&<a className="text-button" href={`/research/api/ai/packages/${encodeURIComponent(r.package_id)}/recorded`} target="_blank" rel="noreferrer">Frozen replay evidence</a>}{r.has_original&&<a className="text-button" href={`/research/api/ai/reviews/${encodeURIComponent(r.id)}/original`}><Download size={14}/> Original JSON</a>}</div>)}</div></Card>}
 </>
}

function StrategyLab(){
  const formatDate=useTimestampFormat();
  const [range,setRange]=useState<CandleRange>();
 const [symbol,setSymbol]=useState<SymbolName>('EURUSD');const [timeframe,setTimeframe]=useState<Timeframe>('M5');const [source,setSource]=useState<SourceName|'AUTO'>(mt5Disabled?'MT5_SAVED':'AUTO');const [result,setResult]=useState<BacktestResult|null>(null);const [error,setError]=useState('');const [loading,setLoading]=useState(false);
 const [savedRun,setSavedRun]=useState<BacktestRun>();
 const [runs,setRuns]=useState<BacktestRunSummary[]>([]);
 const [compareRun,setCompareRun]=useState('');
 const [archiveError,setArchiveError]=useState('');
 const refreshRuns=useCallback(()=>api.backtestRuns().then(value=>{setRuns(value);setArchiveError('');})
   .catch(error=>setArchiveError(error.message)),[]);
 useEffect(()=>{void refreshRuns();},[refreshRuns]);
 async function openRun(id:string){
   if(!id)return;
   setLoading(true);setError('');
   try{const snapshot=await api.backtestRun(id);setSavedRun(snapshot);setResult(snapshot.result);}
   catch(reason){setError((reason as Error).message);}finally{setLoading(false);}
 }
 const [tickArchives,setTickArchives]=useState<Dataset[]>([]);
 const [tickId,setTickId]=useState("");
 const [slippage,setSlippage]=useState("0");
 const [commission,setCommission]=useState("0");
 const [maxGap,setMaxGap]=useState("60");
 const saved=source.endsWith("_SAVED");
 useEffect(()=>{
   if(!saved)return;
   let active=true;
   api.datasets().then(data=>{if(active)setTickArchives(data)}).catch(error=>{if(active)setError(error.message)});
   return()=>{active=false};
 },[saved]);
 const choices=tickArchives.filter(dataset=>dataset.kind==="ticks"&&dataset.symbol===symbol&&dataset.provider+"_SAVED"===source);
 const tick=saved&&(tickId==="archive-range"||choices.some(dataset=>dataset.id===tickId))?{id:tickId,slippage,commission,maxGap}:undefined;
 const validGap=Number.isInteger(Number(maxGap))&&Number(maxGap)>=1&&Number(maxGap)<=60;
 const validCosts=[slippage,commission].every(value=>value.trim()!==""&&Number(value)>=0&&Number(value)<=100);
 async function run(){
   setLoading(true);setError('');setResult(null);setSavedRun(undefined);
   try{
     const snapshot=source==='AUTO'?await api.post<BacktestRun>('/markets/breakout',
       {venue:'FX',symbol,timeframe,priority:policy('FX').daily}):
       await api.saveBacktest(symbol,timeframe,source,saved?range:undefined,tick);
     setSavedRun(snapshot);setResult(snapshot.result);void refreshRuns();
   }catch(e){setError((e as Error).message)}finally{setLoading(false);}
 }
 const comparisonRun=runs.find(item=>item.id===compareRun);
 const currentRun=runs.find(item=>item.id===savedRun?.id);
 return <><Notice tone="amber">This laboratory tests one breakout rule. Bid/ask replay supports slippage and commission. OHLC simulation excludes execution costs.</Notice><div className="two-column lab-layout"><Card><SectionTitle eyebrow="SIMULATION SETUP" title="Research parameters"/><label className="field"><span>Instrument</span><Select value={symbol} onChange={v=>{setSymbol(v as SymbolName);if(v==='XAUUSD'&&source==='AUTO')setSource('MT5');}} options={['EURUSD','GBPUSD','USDJPY','XAUUSD']}/></label><label className="field"><span>Timeframe</span><Select value={timeframe} onChange={v=>setTimeframe(v as Timeframe)} options={['M1','M3','M5','M15','M30','H1','H4','D1']}/></label><label className="field"><span>Data source</span><Select value={source} onChange={v=>setSource(v as SourceName|'AUTO')} options={mt5Disabled?localSources:[...(symbol==='XAUUSD'?[]:['AUTO']),'DEMO','MT5','MT5_SAVED','DUKASCOPY_SAVED']}/></label>
  {source==='AUTO'&&<p>{policy('FX').daily.join(' → ')} · {timeframe==='D1'?'Two years of completed daily sessions.':'Longest continuous run of up to 700 complete bars over the last '+(timeframe==='H4'?'complete Monday–Friday UTC window':timeframe==='H1'?'two consecutive UTC weekdays':'UTC weekday')+'.'}</p>}{source.endsWith('_SAVED')&&<SavedRange range={range} onChange={setRange}/>}{saved&&<label className="field"><span>Execution data</span><div className="select-wrap"><SelectControl value={tick?.id??""} onChange={event=>setTickId(event.target.value)}>
    <option value="">OHLC candles</option><option value="archive-range">Bid/ask ticks across saved range</option>{choices.map(dataset=><option key={dataset.id} value={dataset.id}>Bid/ask ticks · {dataset.rows_count.toLocaleString()} · {dataset.id.slice(0,8)}</option>)}
  </SelectControl></div></label>}
  {tick&&<div className="two-column"><label className="field"><span>Slippage per side (bps)</span><Input type="number" min="0" max="100" step="any" value={slippage} onChange={event=>setSlippage(event.target.value)}/></label><label className="field"><span>Commission per side (bps)</span><Input type="number" min="0" max="100" step="any" value={commission} onChange={event=>setCommission(event.target.value)}/></label><label className="field"><span>Maximum quote gap (seconds)</span><Input type="number" min="1" max="60" step="1" value={maxGap} onChange={event=>setMaxGap(event.target.value)}/></label></div>}
  <div className="lab-model"><strong>Mechanical baseline</strong><p>Previous-bar breakout → enter at next bar open → 2R target → stop at recent extreme → max 12 bars. Ambiguous exits contribute to expectancy bounds.</p></div><button className="btn btn-primary full" disabled={loading||Boolean(tick&&(!validCosts||!validGap))} onClick={()=>void run()}>{loading?<Spinner/>:<Zap size={17}/>} Run historical simulation</button></Card>
 <Card className="lab-results"><SectionTitle eyebrow="RESEARCH OUTPUT" title="Simulation summary"/>{result?<><p>{result.source} · {result.symbol} · {result.timeframe} {result.bars&&result.first_bar&&result.last_bar?
    ' · '+result.bars+' bars · '+new Date(result.first_bar*1000).toISOString().slice(0,16)+' – '+new Date(result.last_bar*1000).toISOString().slice(0,16):''}</p>
  {result.warnings?.map(w=><Notice key={w} tone="amber">{w}</Notice>)}
  {!!result.omitted_intervals&&<Notice tone="amber">{result.omitted_intervals} missing or incomplete intervals in the requested window. No prices were filled.</Notice>}
  <div className="lab-metrics"><div><span>Eligible signals</span><strong>{result.eligible_signals}</strong></div><div><span>Win rate</span><strong>{result.win_rate==null?'—':result.win_rate+'%'}</strong></div><div><span>Expectancy</span><strong className={result.expectancy_r!=null&&result.expectancy_r>=0?'positive':'negative'}>{result.expectancy_r==null?'—':`${result.expectancy_r} R`}</strong></div><div><span>Ambiguous exits</span><strong>{result.ambiguous_excluded}{result.ambiguous_rate==null?'':` (${result.ambiguous_rate}%)`}</strong></div></div><Badge tone={result.synthetic?'amber':'blue'}>{result.synthetic?'SYNTHETIC · NOT EVIDENCE':'BROKER/DATASET SOURCE'}</Badge><p className="muted small">{result.data_note}</p>{result.unresolved_outcomes?.map(outcome=><Notice key={outcome.signal_time}>Replay stopped at {new Date(outcome.signal_time*1000).toISOString()}. {outcome.reason.toLowerCase().replaceAll('_',' ')}.</Notice>)}{Boolean(result.candle_gaps?.length)&&<Notice>The selected range has candle gaps. Only verified individual trades are shown.</Notice>}{result.ambiguous_excluded>0&&result.expectancy_bounds_r&&<Notice>Expectancy is indeterminate from OHLC. Bounds: {result.expectancy_bounds_r.worst} to {result.expectancy_bounds_r.best} R per signal. Tick replay is required.</Notice>}</>:<Empty icon={<FlaskConical/>} title="No simulation results" body="Choose a dataset and run the mechanical baseline to inspect its limitations."/>}</Card></div>
 {error&&<Notice tone="red">{error}</Notice>}<Card><SectionTitle title="Saved simulation runs"/>
   {archiveError&&<Notice tone="red">{archiveError}</Notice>}
   {runs.length>0?<div className="research-controls">
     <label>Open saved run<SelectControl value={savedRun?.id??''} disabled={loading} onChange={event=>void openRun(event.target.value)}>
       <option value="">Choose a run</option>{runs.map(item=><option key={item.id} value={item.id}>{item.symbol} · {item.timeframe} · {item.model} · {formatDate(item.created_at)}</option>)}
     </SelectControl></label>
     {currentRun&&<label>Compare with<SelectControl value={compareRun===currentRun.id?'':compareRun} onChange={event=>setCompareRun(event.target.value)}>
       <option value="">Choose another run</option>{runs.filter(item=>item.id!==currentRun.id).map(item=><option key={item.id} value={item.id}>{item.symbol} · {item.model} · {formatDate(item.created_at)}</option>)}
     </SelectControl></label>}
   </div>:!archiveError&&<p className="muted">No saved simulations yet.</p>}
   {currentRun&&comparisonRun&&currentRun.id!==comparisonRun.id&&<div className="evidence-pairs">
     {[currentRun,comparisonRun].map(item=><section key={item.id}><h3>{item.symbol} · {item.timeframe} · {item.model}</h3>
       <p>{item.source} · {item.count} recorded trades</p><p>Expectancy {item.expectancy_r===null?'Unavailable':`${item.expectancy_r} R`}</p>
     </section>)}
   </div>}
 </Card>{result&&<SimulationEvidence key={savedRun?.id} result={result} run={savedRun}/>}{result&&<Card><SectionTitle eyebrow="SIMULATION DETAILS" title="Recorded sample trades"/><div className="table-scroll"><table><thead><tr><th>ENTRY TIME</th><th>DIRECTION</th><th>ENTRY</th><th>STOP</th><th>TARGET</th><th>RESULT</th></tr></thead><tbody>{result.trades.map((t,i)=><tr key={i}><td>{formatDate(t.entry_time*1000)}</td><td>{t.side}</td><td>{t.entry.toFixed(5)}</td><td>{t.stop.toFixed(5)}</td><td>{t.target.toFixed(5)}</td><td className={t.result_r>=0?'positive':'negative'}>{t.result_r>0?'+':''}{t.result_r} R</td></tr>)}</tbody></table>{!result.trades.length&&<p className="muted">No eligible unambiguous simulated trades.</p>}</div></Card>}
 </>
}

function Journal({refresh,incoming,clearLink,openSignal,initialEntry,initialContext,openPlan,onReturn}:{onReturn:(location:DecisionLocation)=>void;
  refresh:()=>void;incoming?:SignalRecord;initialEntry?:JournalEntry;initialContext?:JournalContext;clearLink:()=>void;openPlan:(id:string,version:number)=>void;openSignal:(reference:import('./types').SignalReference)=>Promise<void>;
}){
  const selection=useCaptureSelection(onReturn);
  const formatDate=useTimestampFormat();
 const [filters,setFilters]=useState({instrument:'',session:'',setup:'',decision:'',category:'',q:''});
 const [history,setHistory]=useState<string[]>([]);
 const [refreshCount,setRefreshCount]=useState(0);
 const load=useCallback(()=>setRefreshCount(n=>n+1),[]);
 const changeFilter=(k:keyof typeof filters,v:string)=>{setHistory([]);setFilters({...filters,[k]:v});};
 const filterLabels={instrument:'Pair',session:'Session',setup:'Setup',kind:'Decision',category:'Filter by category'};
 type Facet=keyof typeof filterLabels;
 type Page={items:JournalEntry[];matching:number;total:number;next_cursor:string|null;choices:Record<Facet,string[]>;choice_after:Record<Facet,string|null>};
 const params=new URLSearchParams(Object.entries(filters).filter(([,v])=>v));
 if(history.length)params.set('cursor',history[history.length-1]);
 const query=params.toString();
 const requestKey=JSON.stringify([query,refreshCount]);
 const [loaded,setLoaded]=useState<{key:string;page:Page}>();
 const page=loaded?.key===requestKey?loaded.page:undefined;
 const [failed,setFailed]=useState<{key:string;message:string}>();
 const listError=failed?.key===requestKey?failed.message:'';
 const [extras,setExtras]=useState<Partial<Record<Facet,{items:string[];next:string|null}>>>({});
 const [optionsError,setOptionsError]=useState('');
 const [loadingFacet,setLoadingFacet]=useState<Facet>();
 useEffect(()=>{
   let active=true;
   setFailed(undefined);
   api.get<Page>('/journal/page?'+query).then(value=>{if(active)setLoaded({key:requestKey,page:value});})
     .catch(reason=>{if(active)setFailed({key:requestKey,message:reason.message});});
   return ()=>{active=false;};
 },[query,requestKey]);
 async function moreChoices(k:Facet,after:string){
   setLoadingFacet(k);setOptionsError('');
   try{
     const next=await api.get<{items:string[];next:string|null}>('/journal/choices?'+new URLSearchParams({field:k,after}));
     setExtras(current=>({...current,[k]:{items:[...new Set([...(current[k]?.items??[]),...next.items])],next:next.next}}));
   }catch(reason){setOptionsError((reason as Error).message);}
   finally{setLoadingFacet(undefined);}
 }

 const [tags,setTags]=useState('');
 const [revisionEntry,setRevisionEntry]=useState<JournalEntry>();
 useEffect(()=>setRevisionEntry(undefined),[initialContext]);
 const [focusEntry,setFocusEntry]=useState(initialEntry);
 useEffect(()=>setFocusEntry(initialEntry),[initialEntry]);const [title,setTitle]=useState('');const [content,setContent]=useState('');const [kind,setKind]=useState(incoming||initialContext?.snapshot_id?'CHART':'T');const [error,setError]=useState('');const [message,setMessage]=useState('');const [busy,setBusy]=useState(false);

 async function add(){setBusy(true);setError('');try{const e=await api.addJournal(kind,title,content,revisionEntry?.signal_reference??(incoming?{event_key:incoming.event_key,status:incoming.status}:undefined),{
   snapshot_id:revisionEntry?.snapshot_id??initialContext?.snapshot_id,plan_reference:revisionEntry?.plan_reference??initialContext?.plan_reference,
   supersedes:revisionEntry?.id,tags:tags.split(',').map(tag=>tag.trim()).filter(Boolean),
 });setMessage(`${e.id} appended to Master Journal`);setTitle('');setContent('');setTags('');setRevisionEntry(undefined);clearLink();await load();refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 return <><PageHeading title="Master Learning Journal" daily="archive" action={<><a className="btn btn-outline" href="?practice">Review a historical decision</a><a href="/research/api/journal/download" className="btn btn-secondary"><Download size={16}/> Export Markdown</a></>}/>
    <MethodLibrary/>
 <div className="two-column journal-layout"><Card><SectionTitle eyebrow="CAPTURE KNOWLEDGE" title={revisionEntry?'Revision of '+revisionEntry.id:'New journal entry'}/>
 {revisionEntry&&<button className="text-button" onClick={()=>{setRevisionEntry(undefined);setTitle('');setContent('');setTags('');}}>Cancel revision</button>}
 {initialContext?.plan_reference&&<p>Linked plan {initialContext.plan_reference.trade_id} · v{initialContext.plan_reference.version}</p>}
 {initialContext?.snapshot_id&&<SnapshotDetails id={initialContext.snapshot_id}/>}
 {initialContext?.snapshot_id&&<p><a href={`/research/api/chart-snapshots/${encodeURIComponent(initialContext.snapshot_id)}/image`} target="_blank" rel="noreferrer">Open attached chart capture</a></p>}
 {incoming&&<p>{signalSummary(incoming)} <button className="text-button" onClick={clearLink}>Remove signal link</button></p>}<label className="field"><span>Entry category</span><Select value={kind} onChange={setKind} options={['T','Q','CHART','RM','M','R']}/></label><TextField label="Title" value={title} onChange={setTitle} placeholder="What did you learn?"/><TextField label="Tags (comma separated)" value={tags} onChange={setTags}/><DecisionTags value={tags.split(',').map(t=>t.trim()).filter(Boolean)} onChange={t=>setTags(t.join(', '))}/><TextArea label="Observation / explanation" value={content} onChange={setContent} placeholder="Record the evidence, uncertainty, and what changed in your thinking." rows={7}/><button className="btn btn-primary full" disabled={busy||title.trim().length<2||content.trim().length<5} onClick={()=>void add()}><Plus size={17}/> Append to journal</button>{message&&<Success>{message}</Success>}{error&&<Notice tone="red">{error}</Notice>}</Card>
 <Card>{focusEntry&&<div className="data-trust">
   <h3>{focusEntry.id} · {focusEntry.title}</h3><p><MidnightJournalLink value={focusEntry.content}/></p>
   <button className="text-button" onClick={()=>setFocusEntry(undefined)}>Close selected entry</button></div>}
   <div className="research-controls">
     {(Object.keys(filterLabels) as Facet[]).map(k=>{
       const field=k==='kind'?'decision':k;
       const values=new Set([...(loaded?.page.choices[k]??[]),...(extras[k]?.items??[])]);
       if(filters[field])values.add(filters[field]);
       const after=extras[k]?extras[k]?.next:page?.choice_after[k];
       return <span key={k}><label>{filterLabels[k]}<SelectControl aria-label={filterLabels[k]} value={filters[field]} onChange={e=>changeFilter(field,e.target.value)}>
         <option value="">All</option>{[...values].map(v=><option key={v}>{v}</option>)}</SelectControl></label>
         {after&&<button disabled={Boolean(loadingFacet)} className="small-tool" onClick={()=>void moreChoices(k,after)}>More {filterLabels[k].toLowerCase()} choices</button>}</span>;
     })}
     <SearchInput label="Search journal" type="text" placeholder="Search journal…" value={filters.q} maxLength={256} onValueChange={value=>changeFilter('q',value)}/>
     {optionsError&&<span role="alert">{optionsError}</span>}
   </div><SectionTitle eyebrow="CUMULATIVE TIMELINE" title="Learning history" action={page&&<Badge tone="neutral">{page.matching} of {page.total} entries</Badge>}/>
   {listError?<p role="alert">{listError} <button onClick={load}>Retry journal</button></p>:!page&&<p role="status">Loading journal…</p>}
   {(history.length>0||page?.next_cursor)&&<nav aria-label="Journal pages">
     <button disabled={!history.length} onClick={()=>setHistory(h=>h.slice(0,-1))}>Previous page</button>
     <span> Page {history.length+1} </span><button disabled={!page?.next_cursor} onClick={()=>page?.next_cursor&&setHistory([...history,page.next_cursor])}>Next page</button></nav>}
   <div className="journal-feed">{page?.items.map(e=><div className="journal-item" key={e.id}><div className="journal-rail"><div className="journal-dot"/></div><div><span className="mono tag-id">{e.id}</span><h4>{e.title}</h4><p><MidnightJournalLink value={e.content}/></p>
 {e.decision_summary&&<p>{[e.decision_summary.kind,e.decision_summary.instrument,e.decision_summary.setup,e.decision_summary.session,e.decision_summary.source].filter(Boolean).join(' · ')}
   {e.decision_summary.cutoff!=null&&' · Decision cutoff '+formatDate(e.decision_summary.cutoff*1000)}</p>}
 {e.decision_summary?.can_reopen&&e.snapshot_id&&<ReopenCapture id={e.snapshot_id} selection={selection}/>}
 {e.tags?.length?<small>{e.tags.join(' · ')}</small>:null}
 {e.supersedes&&<small>Supersedes {e.supersedes}</small>}
 {e.plan_reference&&<button className="text-button" onClick={()=>openPlan(e.plan_reference!.trade_id,e.plan_reference!.version)}>
   Open linked plan v{e.plan_reference.version}</button>}
 {e.plan_reference&&<JournalPaper trade={e.plan_reference.trade_id} version={e.plan_reference.version}/>}
 {e.snapshot_id&&<SnapshotDetails id={e.snapshot_id} selection={selection}/>}
 {e.snapshot_id&&<a className="text-button" href={`/research/api/chart-snapshots/${encodeURIComponent(e.snapshot_id)}/image`} target="_blank" rel="noreferrer">Open chart capture</a>}
 {!e.is_superseded&&<button className="text-button" onClick={()=>{
   setRevisionEntry(e);setKind(e.kind);setTitle(e.title);setContent(e.content);setTags(e.tags?.join(', ')??'');
 }}>Revise entry</button>}{e.signal_reference&&<button className="text-button" onClick={()=>void openSignal(e.signal_reference!).catch(reason=>setError(reason.message))}>Open linked signal revision</button>}<small>{formatDate(e.created_at)}</small></div></div>)}{page&&page.total>0&&!page.items.length&&<p role="status">No entries match these filters.</p>}{page?.total===0&&<Empty icon={<BookOpen/>} title="Build your knowledge base" body="Start a topic (T) or a question (Q); every entry receives a stable ID."/>}</div></Card></div>
 <div className="workspace-stack journal-practice">
 <LearningDrill saved={()=>{void load();refresh()}}
   openJournal={async id=>{setFocusEntry(await api.get<JournalEntry>('/journal/entries/'+encodeURIComponent(id)))}}/>
 <LearningCoach saved={()=>{void load();refresh()}}
   openJournal={async id=>{setFocusEntry(await api.get<JournalEntry>('/journal/entries/'+encodeURIComponent(id)))}}/>
 </div>
 </>
}

function DataLibrary({refresh,initialDataset,openReplay,onRecording}:{onRecording:(key:string)=>void;refresh:()=>void;initialDataset?:Dataset;openReplay:(range:CandleRange)=>void}){
  const formatDate=useTimestampFormat();
 const [datasets,setDatasets]=useState<Dataset[]>([]);const [symbol,setSymbol]=useState<SymbolName>('EURUSD');const [timeframe,setTimeframe]=useState<Timeframe>('M5');const [day,setDay]=useState('2026-11-12');const [hour,setHour]=useState('');const [file,setFile]=useState<File|null>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [msg,setMsg]=useState('');
 const [inspected,setInspected]=useState<Dataset|undefined>(initialDataset);
 useEffect(()=>{if(initialDataset)setInspected(initialDataset);},[initialDataset]);
 const [reviewedFile,setReviewedFile]=useState<File|null>(null);
 async function registerReviewed(){
   if(!reviewedFile)return;
   setBusy(true);setMsg('');setError('');
   try{
     const receipt=await api.importReviewed(reviewedFile);
     setMsg('Verified '+receipt.partitions.length+' partitions. Source SHA-256 '+receipt.source_sha256);
     await load();refresh();
   }catch(reason){setError((reason as Error).message)}finally{setBusy(false)}
 }
 const [trust,setTrust]=useState<CandleResponse>();
 const [trustError,setTrustError]=useState('');
 useEffect(()=>{
   if(!inspected)return;
   let active=true;
   setTrust(undefined);setTrustError('');
   api.get<CandleResponse>('/datasets/'+encodeURIComponent(inspected.id)+'/coverage')
     .then(value=>{if(active)setTrust(value);}).catch(reason=>{if(active)setTrustError(reason.message);});
   return()=>{active=false;};
 },[inspected]);
 const [datasetsLoading,setDatasetsLoading]=useState(true);
 const load=useCallback(()=>api.datasets().then(setDatasets).catch(e=>setError(e.message)).finally(()=>setDatasetsLoading(false)),[]);useEffect(()=>{void load()},[load]);
 async function importMT5(){setBusy(true);setError('');try{const d=await api.importMt5(symbol,timeframe,500) as {rows:number};setMsg(`Imported ${d.rows} verified MT5 bars`);await load();refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function importBi5(){if(!file)return;setBusy(true);setMsg('');setError('');try{const d=await api.importBi5(symbol,day,file,hour);setMsg(`Imported ${d.tick_dataset.rows} source ticks, ${d.candle_rows} M5 bars`);await load();refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 return <><PageHeading title="Market data library" action={<><div className="page-links"><a href="#data-archive">Archives</a><a href="#data-recorder">Recording</a><a href="#data-imports">Imports</a><a href="#data-catalog">Datasets</a></div><a className="btn btn-secondary" href="/catalog.html">Open fixed-point catalog</a></>}/>
 <div className="workspace-stack data-library">
    <YahooDaily venue="FX"/>
 {error&&<Notice tone="red">{error}</Notice>}{msg&&<Success>{msg}</Success>}
 <div className="archive-tools" id="data-archive" tabIndex={-1}>
 <ForexCoverage openReplay={openReplay} imported={()=>{void load();refresh();}}/>
 <Card><SectionTitle title="Register a reviewed local archive"/>
 <p>Choose an EURUSD BI5 hour from 13 November 2025 (13:00 or 14:00 UTC), or the EURUSD or GBPUSD M5 BID Parquet partition from 13 November 2026. Each file is identified by checksum. To resume an interrupted import, choose the same file again.</p>
 <label className="field">Reviewed archive file<Input type="file" accept=".bi5,.parquet" onChange={e=>setReviewedFile(e.target.files?.[0]??null)}/></label>
 <button className="btn btn-secondary" disabled={busy||!reviewedFile} onClick={()=>void registerReviewed()}>Register or resume file</button></Card></div>
 {mt5Disabled&&<Notice>{offlineMessage} Saved recordings and imports from local files are available.</Notice>}<DukascopyImport reload={async()=>{await load();refresh();}}/>
 <div id="data-recorder" className="workspace-stack" tabIndex={-1}><QuoteRecorder onRecording={onRecording}/><ArchiveSmtWatch datasets={datasets}/><ArrivalPanel datasets={datasets}/></div>
 <Card><SectionTitle eyebrow="PROVENANCE INSPECTION" title="Inspect archived candle coverage"/>
   <label className="field"><span>Candle partition</span><div className="select-wrap"><SelectControl value={inspected?.id??''}
     onChange={event=>setInspected(datasets.find(item=>item.id===event.target.value)??(initialDataset?.id===event.target.value?initialDataset:undefined))}>
       <option value="">Choose a candle partition</option>{[...new Map([...(initialDataset?[initialDataset]:[]),...datasets].map(item=>[item.id,item])).values()].filter(item=>item.kind==='candles').map(item=>
         <option key={item.id} value={item.id}>{item.symbol} · {item.timeframe} · {item.id.slice(0,12)}</option>)}
   </SelectControl></div></label>
   {inspected?.timeframe&&<DataTrust data={trust} symbol={inspected.symbol} timeframe={inspected.timeframe as Timeframe} error={trustError}/>}
 </Card>
 <div id="data-imports" tabIndex={-1} className="two-column"><Card><SectionTitle eyebrow="PRIMARY SOURCE" title="Import from MetaTrader 5"/><p className="muted">Read-only import of completed broker bars through the local Windows MT5 terminal.</p><label className="field"><span>Instrument</span><Select value={symbol} onChange={v=>setSymbol(v as SymbolName)} options={['EURUSD','GBPUSD','USDJPY','XAUUSD']}/></label><label className="field"><span>Timeframe</span><Select value={timeframe} onChange={v=>setTimeframe(v as Timeframe)} options={['M1','M3','M5','M15','M30','H1','H4','D1']}/></label><button className="btn btn-primary full" disabled={busy||mt5Disabled} onClick={()=>void importMT5()}><ArrowDownToLine size={17}/> Import last 500 completed bars</button><small className="muted">Requires MT5 terminal, connected broker account, MetaTrader5 package and pyarrow on Windows.</small></Card>
 <Card><SectionTitle eyebrow="SECONDARY SOURCE" title="Import Dukascopy .bi5"/><p className="muted">Import an existing daily or legacy hourly Dukascopy tick file. No paid bucket access is initiated.</p><label className="field"><span>Source date (UTC)</span><Input type="date" value={day} onChange={e=>setDay(e.target.value)}/></label><label className="field"><span>Legacy hourly file? Hour 0–23 (leave blank for daily)</span><Input type="number" min="0" max="23" value={hour} onChange={e=>setHour(e.target.value)}/></label><label className="field"><span>Compressed .bi5 file</span><Input type="file" accept=".bi5" onChange={e=>setFile(e.target.files?.[0]||null)}/></label><button className="btn btn-secondary full" disabled={!file||busy} onClick={()=>void importBi5()}><Upload size={17}/> Validate & import file</button><small className="muted">Current Dukascopy documented bulk S3 access may incur requester-pays fees. Browser import is free after you obtain a file.</small></Card></div>
 <div id="data-catalog" tabIndex={-1}><Card><SectionTitle eyebrow="LOCAL ARCHIVE" title="Verified dataset catalog" action={<Badge tone="blue">{datasets.length} partitions</Badge>}/>{datasetsLoading?<div className="loading-zone" role="status"><Spinner/><span>Loading dataset catalog…</span></div>:<div className="table-scroll" role="region" aria-label="Dataset partitions" tabIndex={0}><table><thead><tr><th>SOURCE</th><th>INSTRUMENT</th><th>TYPE</th><th>TIMEFRAME</th><th>RECORDS</th><th>IMPORTED</th></tr></thead><tbody>{datasets.map(d=><tr key={d.id}><td><Badge tone="blue">{d.provider}</Badge></td><td><strong>{d.symbol}</strong></td><td>{d.kind}</td><td>{d.timeframe||'tick'}</td><td>{d.rows_count.toLocaleString()}</td><td>{formatDate(d.created_at)}</td></tr>)}</tbody></table>{!datasets.length&&<Empty icon={<Database/>} title="No real datasets imported" body="Add MT5 candles or a Dukascopy .bi5 file to begin persistent historical research."/>}</div>}</Card></div>
 </div>
 </>
}

function SettingsPage({density,onDensity}:{density:"compact"|"comfortable";onDensity:(value:"compact"|"comfortable")=>void}){return <>
    <PageHeading title="Platform settings"/>
    <div className="settings-layout">
      <Card className="settings-display">
        <SectionTitle title="Application configuration"/>
        <TimezonePicker/>
        <label className="field">Workspace density <SelectControl value={density} onChange={e=>onDensity(e.target.value==="comfortable"?"comfortable":"compact")}><option value="compact">Compact</option><option value="comfortable">Comfortable</option></SelectControl></label>
        <CandleColorSettings/>
      </Card>
      <div className="settings-tools">
        <WorkspacePresets/>
        <CommandSettings/>
      </div>
    </div>
    <ResearchStatus venue="FX"/>
    {!mt5Disabled&&<ProviderSettings venue="FX"/>}
    <div className="settings-layout">
      <Card><SectionTitle title="Local environment"/><div className="settings-list"><div><span>Persistence</span><strong>SQLite (WAL)</strong></div><div><span>Market archive</span><strong>Parquet · Zstandard</strong></div><div><span>Network binding</span><strong>127.0.0.1</strong></div><div><span>AI workflow</span><strong>Manual ZIP / JSON</strong></div><div><span>Order execution</span><Badge tone="green">DISABLED</Badge></div></div></Card><Card><SectionTitle title="Important operational notes"/><div className="settings-notes"><div><ShieldCheck size={18}/><span>Live trading functions are intentionally unavailable.</span></div><div><Archive size={18}/><span>Copy data directory and verify database recovery on a separate storage device.</span></div><div><CloudOff size={18}/><span>Historical research and journal work offline once datasets are imported.</span></div><div><BookOpen size={18}/><span>AI findings are untrusted until checked against source evidence.</span></div></div><a href="/research/docs" className="btn btn-outline full" target="_blank" rel="noreferrer">Open API documentation <ExternalLink size={15}/></a></Card></div></>}

function IsolatedMarketPreview() {
  const [market,select]=useWorkspacePreference<Market>('preview-market','india',['forex','india']);
  return <main style={{padding:'clamp(8px,2vw,28px)',background:'#091419',minHeight:'100vh',height:'100dvh',overflow:'auto'}}>
    <p role="status" style={{color:'#ffd281',marginBottom:16}}>
      Isolated preview · saved history and local imports · broker connections disabled ·{' '}
      <a href="/preview/info" target="_blank" rel="noreferrer">Sources and checksums</a>
    </p>
    <MarketWorkspace market={market} select={select} preview/>
  </main>;
}

const isolated = typeof document !== 'undefined' &&
  document.querySelector('meta[name="tradeforge-preview"]')?.getAttribute('content') === 'isolated';
export default isolated ? IsolatedMarketPreview : App;
