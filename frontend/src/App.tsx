import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowUpRight, CalendarClock, ChevronRight, CloudOff, Menu, RefreshCw, ShieldCheck, TrendingUp, TriangleAlert } from 'lucide-react';
import { api } from './api';
import { CommandPalette, type CommandTarget } from './CommandPalette';
import { ErrorBoundary } from './ErrorBoundary';
import { JournalNavigation } from './markets/JournalLink';
import { kiteReturn } from './markets/kiteCallback';
import { MarketSwitch, type Market } from './markets/MarketWorkspace';
import { SubTabNav } from './ObsidianComponents';
import { mt5Disabled, offlineMessage } from './providerMode';
import type { SignalRecord } from './SignalExplorer';
import { smtInstant } from './smtClock';
import { useTimezone } from './timezone';
import type { Dataset, JournalContext, JournalEntry, Overview, Plan, SignalReference, SymbolName } from './types';
import { useWorkspaceNavigation } from './useWorkspaceNavigation';
import { useWorkspacePreference } from './useWorkspacePreference';
import { menu, type Section } from './workspaceMenu';
import { LazyBoundary, initialPlan, loadDraft, revisionKey, watchSymbols, type ChartLocation } from './pages/shared';
import './style.css';
import './workspace.css';
import './terminalWorkspace.css';
import './terminalRail.css';
import './drawingTools.css';
import './obsidian.css';
import './workspaceDock.css';

const MarketWorkspace = lazy(() => import('./markets/MarketWorkspace').then(m => ({ default: m.MarketWorkspace })));
const MarketDesk = lazy(() => import('./markets/MarketDesk'));
const DecisionPage = lazy(() => import('./markets/DailyEvidence').then(m => ({ default: m.DecisionPage })));
const Agents = lazy(() => import('./Agents').then(m => ({ default: m.Agents })));
const DataCenter = lazy(() => import('./DataCenter').then(m => ({ default: m.DataCenter })));
const SignalExplorer = lazy(() => import('./SignalExplorer').then(m => ({ default: m.SignalExplorer })));
const StrategyBuilder = lazy(() => import('./StrategyBuilder').then(m => ({ default: m.StrategyBuilder })));
const MidnightReplay = lazy(() => import('./MidnightReplay').then(m => ({ default: m.MidnightReplay })));
const ForexLab = lazy(() => import('./ForexLab').then(m => ({ default: m.ForexLab })));
const DesktopAlerts = lazy(() => import('./ForexLab').then(m => ({ default: m.DesktopAlerts })));
const PaperWorkspace = lazy(() => import('./ForwardDesk').then(m => ({ default: m.PaperWorkspace })));
const RecordingHub = lazy(() => import('./RecordingHub').then(m => ({ default: m.RecordingHub })));
const EvidenceSmtMatrix = lazy(() => import('./EvidenceSmtMatrix'));
const WatchlistMarketDepth = lazy(() => import('./WatchlistMarketDepth'));
const TradeJournalAnalytics = lazy(() => import('./TradeJournalAnalytics'));
const EventInbox = lazy(() => import('./EventInbox').then(m => ({ default: m.EventInbox })));
const ChartButton = lazy(() => import('./PaperCharts').then(m => ({ default: m.ChartButton })));
const TerminalSurface = lazy(() => import('./TerminalSurface').then(m => ({ default: m.TerminalSurface })));

const Dashboard = lazy(() => import('./pages/Dashboard'));
const Terminal = lazy(() => import('./pages/TerminalChart'));
const Planner = lazy(() => import('./pages/Planner'));
const AIPage = lazy(() => import('./pages/AIPage'));
const StrategyLabPage = lazy(() => import('./pages/StrategyLab'));
const Journal = lazy(() => import('./pages/Journal'));
const DataLibraryPage = lazy(() => import('./pages/DataLibrary'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));

const signalLabels: Record<string, string> = {
  SMT_CANDIDATE: 'Candidate',
  SMT_CONFIRMED: 'Confirmed',
  SMT_INVALIDATED: 'Invalidated',
  SMT_SOURCE_CORRECTED: 'Source corrected',
};

function hasSignalLink(params: URLSearchParams) {
  const key = params.get('scan.event'),
    status = params.get('scan.revision');
  return Boolean(key && /^[0-9a-f]{64}$/.test(key) && status && Object.hasOwn(signalLabels, status));
}

function formatSignalSummary(signal: SignalRecord) {
  const { primary, comparison, timeframe } = signal.provenance;
  return `SMT ${signal.direction} | ${primary.symbol} / ${comparison.symbol} ${timeframe} | ${signalLabels[signal.status]} | ${signal.event_key}`;
}

function parseDecisionLink() {
  const params = new URLSearchParams(location.search);
  const venue = params.get('venue'),
    symbol = params.get('symbol'),
    plan = params.get('daily_plan');
  if ((venue === 'FX' || venue === 'NSE' || venue === 'BSE') && symbol && /^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(symbol) && plan && /^[a-f0-9]{64}$/.test(plan))
    return { venue, symbol, plan } as const;
}

function desktopAlertsEnabled() {
  try {
    return typeof Notification !== 'undefined' && Notification.permission === 'granted' && localStorage.getItem('tf:lab-desktop') === 'on';
  } catch {
    return false;
  }
}

function ChartTabPanel({ active, children }: { active: boolean; children: React.ReactNode }) {
  const [visited, setVisited] = useState(active);
  useEffect(() => {
    if (active) setVisited(true);
  }, [active]);
  if (!active && !visited) return null;
  return (
    <div hidden={!active} inert={!active}>
      {children}
    </div>
  );
}

function readForexLink() {
  const query = new URLSearchParams(location.search);
  if (!kiteReturn && query.has('dataCenter')) return { page: 'collection' } as const;
  if (!kiteReturn && query.get('agentLive') === '1') return { page: 'agents' } as const;
  if (!kiteReturn && /^20\d\d-\d\d-\d\d$/.test(query.get('agentReplay') ?? '')) return { page: 'agents' } as const;
  if (query.has('midnight')) return { page: 'terminal' } as const;
  const id = query.get('plan'),
    version = Number(query.get('plan_version'));
  if (id && /^[A-Za-z0-9_-]{1,100}$/.test(id) && Number.isSafeInteger(version) && version > 0) return { page: 'plans', id, version } as const;
  if (hasSignalLink(query)) return { page: 'signals' } as const;
}

function clearForexLink(midnightOnly = false) {
  const url = new URL(location.href);
  const params = url.searchParams;
  if (params.has('midnight')) {
    for (const key of ['midnight', 'learning', 'regimes', 'paperMonitor', 'policy', 'reference', 'at', 'case', 'tf', 'run', 'strategy', 'version', 'strategy_run'])
      params.delete(key);
  }
  if (!midnightOnly) {
    for (const key of ['plan', 'plan_version', 'scan.event', 'scan.revision', 'agentReplay', 'agentLive', 'agentPace', 'agentAgreement', 'dataCenter'])
      params.delete(key);
  }
  if (url.href !== location.href) history.replaceState(history.state, '', url);
}

function App() {
  const [market, select] = useWorkspacePreference<Market>('market', 'forex', ['forex', 'india'], kiteReturn ? 'india' : undefined);
  const [link, setLink] = useState(readForexLink);
  const decision = parseDecisionLink();
  if (decision && !kiteReturn && !link)
    return (
      <LazyBoundary label="decision view">
        <DecisionPage scope={{ venue: decision.venue, symbol: decision.symbol }} plan={decision.plan} />
      </LazyBoundary>
    );
  if (market === 'india' && !link)
    return (
      <LazyBoundary label="India market workspace" resetKey={market}>
        <MarketWorkspace market="india" select={select} />
      </LazyBoundary>
    );
  function switchMarket(next: Market) {
    if (next === 'india') clearForexLink();
    setLink(undefined);
    select(next);
  }
  return <ForexWorkspace select={switchMarket} initialLink={link} />;
}

function ForexWorkspace({ select, initialLink }: { select: (market: Market) => void; initialLink: ReturnType<typeof readForexLink> }) {
  const { zone } = useTimezone();
  const [section, setSection] = useWorkspacePreference<Section>('page', 'overview', menu.map(item => item.id), initialLink?.page);
  const [terminalTab, setTerminalTab] = useWorkspacePreference<'chart' | 'evidence' | 'watchlist' | 'journal' | 'recordings' | 'paper' | 'lab' | 'markets'>(
    'terminal-tab',
    'chart',
    ['chart', 'evidence', 'watchlist', 'journal', 'recordings', 'paper', 'lab', 'markets'],
  );
  const { open: sidebar, setOpen: setSidebar, trigger, sidebar: side, main } = useWorkspaceNavigation(section);
  const [reload, setReload] = useState(0);
  const [recording, setRecording] = useState('');
  const [midnight, setMidnight] = useState(initialLink?.page === 'terminal');
  const [alertsOn, setAlertsOn] = useState(desktopAlertsEnabled);
  useEffect(() => {
    const sync = () => setAlertsOn(desktopAlertsEnabled());
    window.addEventListener('tf:alert-change', sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener('tf:alert-change', sync);
      window.removeEventListener('storage', sync);
    };
  }, []);
  useEffect(() => {
    if (initialLink) setSection(initialLink.page);
    if (initialLink?.page === 'terminal') setTerminalTab('chart');
  }, [initialLink]);
  const [selectedSignal, selectSignal] = useState<SignalRecord>();
  const [terminalPlan, setTerminalPlan] = useState(false);
  const [incomingPlan, setIncomingPlan] = useState<Plan>();
  const [journalSignal, setJournalSignal] = useState<SignalRecord>();
  const [journalContext, setJournalContext] = useState<JournalContext>();
  function journalFrom(context: JournalContext, signal?: SignalRecord) {
    setJournalLocation(undefined);
    setJournalContext(context);
    setJournalSignal(signal);
    go('journal');
  }
  const [reviewPlan, setReviewPlan] = useState('');
  const [planLocation, setPlanLocation] = useState<{ id: string; version?: number } | undefined>(
    initialLink?.page === 'plans' ? initialLink : undefined,
  );
  const [journalLocation, setJournalLocation] = useState<JournalEntry>();
  const [dataLocation, setDataLocation] = useState<Dataset>();
  const [chartLocation, setChartLocation] = useState<ChartLocation>();
  const [indicatorCommands, setIndicatorCommands] = useState<{ id: string; label: string }[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    api
      .get<{ id: string; label: string }[]>('/indicators', { signal: controller.signal })
      .then(values => {
        if (!controller.signal.aborted) setIndicatorCommands(values);
      })
      .catch(() => {});
    return () => {
      controller.abort();
    };
  }, []);
  const openChart = (location: Omit<ChartLocation, 'sequence'>) => {
    setChartLocation(previous => ({ ...location, sequence: (previous?.sequence ?? 0) + 1 }));
    setTerminalTab('chart');
    go('terminal');
  };

  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [backendError, setBackendError] = useState('');
  const refresh = useCallback(() => setReload(v => v + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    setOverviewLoading(true);
    api
      .overview({ signal: controller.signal })
      .then(x => {
        if (!controller.signal.aborted) {
          setOverview(x);
          setBackendError('');
        }
      })
      .catch(e => {
        if (!controller.signal.aborted) setBackendError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setOverviewLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [reload]);
  const signalRequest = useRef(0);
  useLayoutEffect(
    () => () => {
      signalRequest.current++;
    },
    [],
  );
  const go = (s: Section) => {
    signalRequest.current++;
    const link = readForexLink();
    if (link && link.page !== s) clearForexLink();
    if (s !== 'terminal') setMidnight(false);
    if (s !== 'plans') setPlanLocation(undefined);
    setSection(s);
    setSidebar(false);
    setTerminalPlan(false);
  };
  function planFromChart(seed: Partial<Plan>) {
    if (loadDraft() && !window.confirm('Replace the unsaved local draft with this chart context?')) return;
    try {
      localStorage.removeItem(revisionKey);
    } catch {}
    setIncomingPlan({ ...initialPlan, ...seed });
    if (section === 'terminal') setTerminalPlan(true);
    else go('plans');
  }
  async function openSignal(reference: SignalReference) {
    const request = ++signalRequest.current;
    const record = await api.get<SignalRecord>(
      `/indicators/signals/${encodeURIComponent(reference.event_key)}?status=${encodeURIComponent(reference.status)}`,
    );
    if (request !== signalRequest.current) return;
    clearForexLink();
    const url = new URL(location.href);
    url.searchParams.set('scan.event', record.event_key);
    url.searchParams.set('scan.revision', record.status);
    history.replaceState(null, '', url);
    selectSignal(record);
    go('signals');
  }
  async function openCommand(target: CommandTarget) {
    if (target.type === 'signal' && target.status) {
      await openSignal({ event_key: target.id, status: target.status });
      return;
    }
    if (target.type === 'plan') {
      setPlanLocation({ id: target.id });
      go('plans');
      return;
    }
    if (target.type === 'journal') {
      setJournalLocation(await api.get<JournalEntry>('/journal/entries/' + encodeURIComponent(target.id)));
      go('journal');
      return;
    }
    if (target.type === 'dataset') {
      setDataLocation(await api.get<Dataset>('/datasets/' + encodeURIComponent(target.id)));
      go('data');
    }
  }
  const planner = (
    <LazyBoundary label="trade planner">
      <Planner
        embedded={section === 'terminal'}
        refresh={refresh}
        openSignal={openSignal}
        initialLocation={planLocation}
        onPassSaved={() => go('journal')}
        onLesson={(plan_reference, snapshot_id) => journalFrom({ plan_reference, snapshot_id })}
        incoming={incomingPlan}
        onConsume={() => setIncomingPlan(undefined)}
        onReview={id => {
          setReviewPlan(id);
          go('ai');
        }}
      />
    </LazyBoundary>
  );
  const [density, setDensity] = useWorkspacePreference<'compact' | 'comfortable'>('density', 'compact', ['compact', 'comfortable']);
  const [railOpen, setRailOpen] = useState(false);
  return (
    <div data-density={density} className={'app-shell ' + (section === 'terminal' ? 'terminal-shell ' + (railOpen ? 'nav-wide' : 'nav-rail') : '')}>
      <a className="skip-workspace" href="#workspace-content">
        Skip to workspace content
      </a>
      <aside id="forex-navigation" ref={side} className={'sidebar ' + (sidebar ? 'side-open' : '')}>
        <div className="brand">
          <div className="brand-mark">
            <TrendingUp size={20} strokeWidth={2.5} />
          </div>
          <div>
            <strong>
              Trade<span>Forge</span>
            </strong>
            <small>RESEARCH TERMINAL</small>
          </div>
        </div>
        <div className="workspace-name">
          <div className="workspace-avatar">TF</div>
          <div className="workspace-text">
            <strong>Forex workspace</strong>
            <span>Charts and research</span>
          </div>
        </div>
        <div className="nav-category">WORKSPACE</div>
        <nav>
          {menu.slice(0, 7).map(m => (
            <button
              className={'nav-item ' + (section === m.id ? 'selected' : '')}
              key={m.id}
              aria-current={section === m.id ? 'page' : undefined}
              aria-label={m.name}
              title={m.name}
              onClick={() => go(m.id)}
            >
              <m.icon size={18} strokeWidth={1.8} />
              <span>{m.name}</span>
            </button>
          ))}
        </nav>
        <div className="nav-category nav-category-second">LIBRARY &amp; CONFIG</div>
        <nav>
          {menu.slice(7).map(m => (
            <button
              className={'nav-item ' + (section === m.id ? 'selected' : '')}
              key={m.id}
              aria-current={section === m.id ? 'page' : undefined}
              aria-label={m.name}
              title={m.name}
              onClick={() => go(m.id)}
            >
              <m.icon size={18} strokeWidth={1.8} />
              <span>{m.name}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="risk-safety">
            <ShieldCheck size={18} />
            <div>
              <strong>Execution Locked</strong>
              <p>No automated orders enabled</p>
            </div>
          </div>
          <div className="profile">
            <div className="profile-avatar">U</div>
            <div>
              <strong>Local Trader</strong>
              <span>Single-user edition</span>
            </div>
          </div>
        </div>
      </aside>
      {sidebar && <button className="mobile-shade" aria-label="Close navigation" onClick={() => setSidebar(false)} />}
      <main className="main" ref={main} tabIndex={0}>
        <header className="topbar">
          <div className="topbar-start">
            <button className="icon-btn mobile-menu" onClick={() => setSidebar(true)} ref={trigger} aria-controls="forex-navigation" aria-expanded={sidebar} aria-label="Open navigation">
              <Menu size={21} />
            </button>
            {section === 'terminal' && (
              <button
                className="terminal-nav-switch icon-btn"
                aria-label={railOpen ? 'Collapse workspace navigation' : 'Expand workspace navigation'}
                aria-expanded={railOpen}
                onClick={() => setRailOpen(value => !value)}
              >
                <Menu size={18} />
              </button>
            )}
            <MarketSwitch market="forex" select={select} />
            <div className="breadcrumb">
              <ChevronRight size={15} /> <strong>{menu.find(m => m.id === section)?.name}</strong>
            </div>
          </div>
          <div className="topbar-end">
            {section === 'terminal' && <div id="terminal-layout-slot" hidden={terminalTab !== 'chart'} inert={terminalTab !== 'chart'} />}
            <CommandPalette
              onTarget={openCommand}
              commands={[
                ...menu.map(item => ({ id: item.id, label: item.name, run: () => go(item.id) })),
                ...watchSymbols.map(symbol => ({ id: 'instrument:' + symbol, label: 'Open ' + symbol, run: () => openChart({ symbol }) })),
                ...indicatorCommands.map(item => ({ id: 'indicator:' + item.id, label: 'Add ' + item.label, run: () => openChart({ indicator: item.id }) })),
              ]}
            />
            <div className="topbar-mode">
              <span className="dot green" /> LOCAL MODE
            </div>
            <div className="topbar-sep" />
            <span className="topbar-date">
              <CalendarClock size={16} /> {new Date().toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: zone })}
            </span>
            <button className="icon-btn" aria-label="Refresh data" onClick={refresh}>
              <RefreshCw size={17} />
            </button>
            <ErrorBoundary label="event inbox">
              <Suspense fallback={null}>
                <EventInbox />
              </Suspense>
            </ErrorBoundary>
          </div>
        </header>
        {backendError && (
          <div className="error-banner" role="alert">
            <CloudOff size={18} />
            <span>
              API offline: {backendError}. Start the API using <code>start-api.ps1</code>.
            </span>
            <button type="button" className="small-tool" onClick={refresh}>
              Retry
            </button>
          </div>
        )}
        {alertsOn && (
          <LazyBoundary label="desktop alerts" fallback={null}>
            <DesktopAlerts />
          </LazyBoundary>
        )}
        <div className="page-content" id="workspace-content" tabIndex={-1} key={section}>
          <ErrorBoundary label="workspace section" resetKey={section}>
            {section === 'overview' && (
              <LazyBoundary label="overview" resetKey={section}>
                <Dashboard onReplay={openChart} overview={overview} loading={overviewLoading} error={backendError} onRetry={refresh} go={go} />
              </LazyBoundary>
            )}
            {section === 'terminal' && (
              <>
                <SubTabNav
                  tabs={[
                    { id: 'chart', label: 'Terminal (Chart & Orders)' },
                    { id: 'evidence', label: 'Evidence & SMT Matrix' },
                    { id: 'watchlist', label: 'Watchlist & Order Book' },
                    { id: 'journal', label: 'Trade Journal & Analytics' },
                    { id: 'recordings', label: 'Recordings' },
                    { id: 'paper', label: 'Paper trading' },
                    { id: 'lab', label: 'Forex Lab' },
                    { id: 'markets', label: 'Connected markets' },
                  ]}
                  active={terminalTab}
                  onChange={id => setTerminalTab(id as typeof terminalTab)}
                  rightSlot={
                    <>
                      {terminalTab === 'chart' && (
                        <ErrorBoundary label="paper chart">
                          <Suspense fallback={null}>
                            <ChartButton />
                          </Suspense>
                        </ErrorBoundary>
                      )}
                      <span>{terminalTab === 'markets' ? 'EXPLICIT CONNECTIONS' : mt5Disabled ? 'OFFLINE · MT5 DISABLED' : 'RESEARCH ONLY'}</span>
                    </>
                  }
                />
                <div id="terminal-tab-content" role="tabpanel" aria-labelledby={`terminal-tab-${terminalTab}`}>
                  <ErrorBoundary label="terminal tab" resetKey={terminalTab}>
                    {({ recordings: 'Recordings', paper: 'Paper trading', lab: 'Forex Lab', markets: 'Connected markets' } as Partial<Record<typeof terminalTab, string>>)[terminalTab] && (
                      <h1 className="obsidian-visually-hidden">
                        {({ recordings: 'Recordings', paper: 'Paper trading', lab: 'Forex Lab', markets: 'Connected markets' } as Partial<Record<typeof terminalTab, string>>)[terminalTab]}
                      </h1>
                    )}

                    <ChartTabPanel active={terminalTab === 'chart'}>
                      {midnight ? (
                        <LazyBoundary label="Midnight FVG playbook">
                          <MidnightReplay
                            onClose={() => {
                              clearForexLink(true);
                              setMidnight(false);
                            }}
                          />
                        </LazyBoundary>
                      ) : (
                        <>
                          <div className="chart-resources">
                            <button className="text-button" onClick={() => setMidnight(true)}>
                              Midnight FVG playbook
                            </button>{' '}
                            <a className="text-button" href="/?midnight-study=gbp-short" target="_blank" rel="noopener">
                              June 12 annotated charts <ArrowUpRight size={14} aria-hidden />
                            </a>
                          </div>
                          <LazyBoundary label="market terminal">
                            <Terminal
                              expanded
                              active={terminalTab === 'chart'}
                              onJournalReturn={openChart}
                              onLeaveDecision={() => setChartLocation(undefined)}
                              onPlan={planFromChart}
                              onSignal={openSignal}
                              onChartLesson={snapshot_id => journalFrom({ snapshot_id })}
                              initialLocation={chartLocation}
                            />
                          </LazyBoundary>
                        </>
                      )}
                    </ChartTabPanel>
                    {terminalTab === 'markets' && (
                      <ErrorBoundary label="market desk" resetKey={terminalTab}>
                        <Suspense fallback={<p role="status">Loading market desk…</p>}>
                          <JournalNavigation.Provider
                            value={async id => {
                              const entry = await api.get<JournalEntry>('/journal/entries/' + encodeURIComponent(id));
                              setJournalSignal(undefined);
                              setJournalContext(undefined);
                              setJournalLocation(entry);
                              go('journal');
                            }}
                          >
                            <MarketDesk market="forex" />
                          </JournalNavigation.Provider>
                        </Suspense>
                      </ErrorBoundary>
                    )}
                    {terminalTab === 'lab' && (
                      <LazyBoundary label="Forex Lab" resetKey={terminalTab}>
                        <ForexLab paper={() => setTerminalTab('paper')} />
                      </LazyBoundary>
                    )}
                    {terminalTab === 'paper' && (
                      <LazyBoundary label="paper trading" resetKey={terminalTab}>
                        <PaperWorkspace />
                      </LazyBoundary>
                    )}
                    {terminalTab === 'recordings' && (
                      <LazyBoundary label="recordings" resetKey={terminalTab}>
                        <RecordingHub selected={recording} select={setRecording} library={() => go('data')} />
                      </LazyBoundary>
                    )}
                    {terminalTab === 'evidence' && (
                      <LazyBoundary label="Evidence & SMT Matrix" resetKey={terminalTab}>
                        <EvidenceSmtMatrix onRecordDecision={seed => planFromChart(seed ?? {})} onOpenChart={mt5Disabled ? undefined : loc => openChart(loc)} onOpenSignal={ref => void openSignal(ref)} />
                      </LazyBoundary>
                    )}
                    {terminalTab === 'watchlist' &&
                      (mt5Disabled ? (
                        <div className="notice notice-amber">
                          <TriangleAlert size={17} />
                          <span>{offlineMessage} Order book and live quotes require the connected terminal.</span>
                        </div>
                      ) : (
                        <LazyBoundary label="Watchlist & Order Book" resetKey={terminalTab}>
                          <WatchlistMarketDepth onOpenChart={({ symbol, timeframe, source }) => openChart({ brokerSymbol: symbol, timeframe, source })} />
                        </LazyBoundary>
                      ))}
                    {terminalTab === 'journal' && (
                      <LazyBoundary label="Trade Journal & Analytics" resetKey={terminalTab}>
                        <TradeJournalAnalytics dataRevision={reload} onPlan={() => planFromChart({})} onReturnToDecision={openChart} onOpenChart={loc => openChart(loc)} />
                      </LazyBoundary>
                    )}
                  </ErrorBoundary>
                </div>
              </>
            )}
            {section === 'signals' && (
              <LazyBoundary label="signal explorer" resetKey={section}>
                <SignalExplorer
                  onTerminal={openChart}
                  selected={selectedSignal}
                  onSelect={selectSignal}
                  onOpenPlan={(id, version) => {
                    setPlanLocation({ id, version });
                    go('plans');
                  }}
                  onJournal={(signal, snapshot_id) => journalFrom({ snapshot_id }, signal)}
                  onPlan={(signal, snapshot_id) => {
                    const { primary, timeframe } = signal.provenance;
                    const last = signal.transitions.at(-1)!;
                    const cutoff = signal.clock_domain === 'MT5_BROKER_LABEL' ? signal.knowledge_available_at_utc : smtInstant(signal, last.time, last.status);
                    planFromChart({
                      symbol: primary.symbol as SymbolName,
                      timeframe,
                      strategy: 'SMT research',
                      snapshot_id,
                      knowledge_cutoff_utc: snapshot_id || cutoff == null ? undefined : new Date(cutoff * 1000).toISOString(),
                      context: `${primary.source} · ${primary.feed_id} · ${primary.price_basis}`,
                      evidence: formatSignalSummary(signal),
                      signal_reference: { event_key: signal.event_key, status: signal.status },
                    });
                  }}
                />
              </LazyBoundary>
            )}
            {(section === 'plans' || (section === 'terminal' && terminalPlan)) &&
              (section === 'terminal' ? (
                <LazyBoundary label="trade plan">
                  <TerminalSurface title="Trade plan" active close={() => setTerminalPlan(false)}>
                    {planner}
                  </TerminalSurface>
                </LazyBoundary>
              ) : (
                planner
              ))}
            {section === 'agents' && (
              <LazyBoundary label="agents" resetKey={section}>
                <Agents venue="FX" refresh={reload} />
              </LazyBoundary>
            )}
            {section === 'collection' && (
              <LazyBoundary label="data center" resetKey={section}>
                <DataCenter />
              </LazyBoundary>
            )}
            {section === 'ai' && (
              <LazyBoundary label="AI Review Center" resetKey={section}>
                <AIPage refresh={refresh} initialTrade={reviewPlan} />
              </LazyBoundary>
            )}
            {section === 'lab' && (
              <LazyBoundary label="strategy laboratory" resetKey={section}>
                <StrategyLabPage openChart={openChart} />
              </LazyBoundary>
            )}
            {section === 'builder' && (
              <LazyBoundary label="strategy builder" resetKey={section}>
                <StrategyBuilder openChart={openChart} onPlan={planFromChart} />
              </LazyBoundary>
            )}
            {section === 'journal' && (
              <LazyBoundary label="Master Learning Journal" resetKey={section}>
                <Journal
                  onReturn={openChart}
                  refresh={refresh}
                  initialEntry={journalLocation}
                  incoming={journalSignal}
                  initialContext={journalContext}
                  clearLink={() => {
                    setJournalSignal(undefined);
                    setJournalContext(undefined);
                  }}
                  openPlan={(id, version) => {
                    setPlanLocation({ id, version });
                    go('plans');
                  }}
                  openSignal={openSignal}
                />
              </LazyBoundary>
            )}
            {section === 'data' && (
              <LazyBoundary label="market data library" resetKey={section}>
                <DataLibraryPage
                  onRecording={key => {
                    setRecording(key);
                    setTerminalTab('recordings');
                    go('terminal');
                  }}
                  refresh={refresh}
                  initialDataset={dataLocation}
                  openReplay={range => openChart({ symbol: 'EURUSD', timeframe: 'M5', source: 'DUKASCOPY_SAVED', range, pairedCoverage: true })}
                />
              </LazyBoundary>
            )}
            {section === 'settings' && (
              <LazyBoundary label="platform settings" resetKey={section}>
                <SettingsPage density={density} onDensity={setDensity} />
              </LazyBoundary>
            )}
          </ErrorBoundary>
        </div>
        <footer className="footer">
          <span>TRADEFORGE • RESEARCH ENVIRONMENT • SINGLE USER</span>
          <span>
            Charts by{' '}
            <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">
              TradingView
            </a>{' '}
            · UTC storage · {zone}
          </span>
        </footer>
      </main>
    </div>
  );
}

function IsolatedMarketPreview() {
  const [market, select] = useWorkspacePreference<Market>('preview-market', 'india', ['forex', 'india']);
  return (
    <main style={{ padding: 'clamp(8px,2vw,28px)', background: '#091419', minHeight: '100vh', height: '100dvh', overflow: 'auto' }}>
      <p role="status" style={{ color: '#ffd281', marginBottom: 16 }}>
        Isolated preview · saved history and local imports · broker connections disabled ·{' '}
        <a href="/preview/info" target="_blank" rel="noreferrer">
          Sources and checksums
        </a>
      </p>
      <LazyBoundary label="market workspace preview" resetKey={market}>
        <MarketWorkspace market={market} select={select} preview />
      </LazyBoundary>
    </main>
  );
}

const isolated = typeof document !== 'undefined' && document.querySelector('meta[name="tradeforge-preview"]')?.getAttribute('content') === 'isolated';
export default isolated ? IsolatedMarketPreview : App;
