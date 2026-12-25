import { lazy, Suspense, useEffect, useRef, type ReactNode } from 'react';
import { ErrorBoundary } from '../ErrorBoundary';
import { mt5Disabled } from '../providerMode';
import type { EvidenceChartLocation } from '../StrategyEvaluation';
import type { DecisionLocation } from '../SnapshotDetails';
import type { ChartSource, Plan, SourceName, SymbolName, Timeframe } from '../types';

const DailyOverview = lazy(() => import('../markets/DailyEvidence').then(m => ({ default: m.DailyOverview })));
const DailyRecords = lazy(() => import('../markets/DailyEvidence').then(m => ({ default: m.DailyRecords })));

export type ChartLocation = Partial<EvidenceChartLocation> & {
  brokerSymbol?: string;
  indicator?: string;
  decision?: DecisionLocation['decision'];
  pairedCoverage?: boolean;
  sequence: number;
};

export type TerminalSource = ChartSource | 'YAHOO';
export type TerminalProps = {
  onJournalReturn?: (location: DecisionLocation) => void;
  onLeaveDecision?: () => void;
  expanded?: boolean;
  active?: boolean;
  onPlan?: (seed: Partial<Plan>) => void;
  onSignal?: (reference: import('../types').SignalReference) => Promise<void>;
  initialLocation?: ChartLocation;
  onChartLesson?: (snapshot: string) => void;
};

export const watchSymbols: SymbolName[] = ['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD'];
export const localSources: SourceName[] = ['MT5_SAVED', 'DUKASCOPY_SAVED', 'DEMO'];
export const chartSources: TerminalSource[] = mt5Disabled
  ? localSources
  : ['MT5', 'YAHOO', 'MT5_SAVED', 'DUKASCOPY_SAVED', 'BINANCE_SPOT', 'DEMO'];
export const chartTimeframes: Timeframe[] = ['M1', 'M3', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];

export const initialPlan: Plan = {
  symbol: 'EURUSD',
  direction: 'BUY',
  strategy: 'CRT / Market Structure',
  session: 'LONDON',
  timeframe: 'M5',
  context: '',
  observation: '',
  evidence: '',
  hypothesis: '',
  setup: '',
  trigger: '',
  invalidation: '',
  management: 'No automatic execution. Manual exit at planned levels.',
  entry: '',
  stop: '',
  target: '',
  equity_usd: '10000',
  risk_percent: '0.5',
  pip_value_per_lot_usd: '10',
};
export const draftKey = 'tradeforge.planner.draft.v1';
export const revisionKey = 'tradeforge.planner.revision.v1';
export function loadDraft(): Plan | null {
  try {
    const saved = JSON.parse(localStorage.getItem(draftKey) ?? 'null') as Plan | null;
    if (
      saved &&
      Object.entries(initialPlan).every(([key, value]) => typeof saved[key as keyof Plan] === typeof value) &&
      (['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD'].includes(saved.symbol) ||
        (saved.symbol === 'AUDUSD' && Boolean(saved.strategy_reference)))
    )
      return saved;
  } catch {
    /* Invalid drafts require a new plan. */
  }
  return null;
}
export const snippets = {
  context: 'H1 structure and session trend; verify higher timeframe bias.',
  observation: 'M5 price swept a prior session extreme and re-entered the range.',
  evidence: 'Document exact candle times and levels; no historical edge established.',
  hypothesis: 'If reclaim holds, next impulse may reach opposite range liquidity.',
  setup: 'Candidate range and sweep: unconfirmed until close.',
  trigger: 'Wait for M5 close back inside the reference range.',
  invalidation: 'Structure breaks beyond the sweep with a completed candle.',
};

export function LazyBoundary({
  label,
  resetKey,
  fallback,
  children,
}: {
  label: string;
  resetKey?: string | number;
  fallback?: ReactNode;
  children: ReactNode;
}) {
  return (
    <ErrorBoundary label={label} resetKey={resetKey}>
      <Suspense fallback={fallback ?? <p role="status">Loading {label}…</p>}>{children}</Suspense>
    </ErrorBoundary>
  );
}

export function PageHeading({
  title,
  action,
  daily,
}: {
  title: string;
  action?: ReactNode;
  daily?: 'overview' | 'archive';
}) {
  return (
    <div className="page-heading">
      <div>
        <h1>{title}</h1>
      </div>
      {daily === 'overview' && (
        <LazyBoundary label="daily overview" fallback={null}>
          <DailyOverview venue="FX" />
        </LazyBoundary>
      )}
      {daily === 'archive' && (
        <LazyBoundary label="daily records" fallback={null}>
          <DailyRecords venue="FX" />
        </LazyBoundary>
      )}
      {action && <div className="page-heading-actions">{action}</div>}
    </div>
  );
}

export function AccessibleDialog({
  label,
  className,
  onClose,
  children,
}: {
  label: string;
  className: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const pointerDownOutside = useRef(false);
  const isOutside = (event: React.MouseEvent<HTMLDialogElement>) => {
    const dialog = ref.current;
    if (!dialog || event.target !== dialog) return false;
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom;
  };
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => {
      if (dialog?.open) dialog.close();
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className={className}
      aria-label={label}
      onCancel={event => {
        event.preventDefault();
        onClose();
      }}
      onMouseDown={event => {
        pointerDownOutside.current = isOutside(event);
      }}
      onClick={event => {
        if (pointerDownOutside.current && isOutside(event)) onClose();
        pointerDownOutside.current = false;
      }}
    >
      {children}
    </dialog>
  );
}
