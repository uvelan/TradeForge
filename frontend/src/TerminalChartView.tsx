import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  BookOpen,
  Clock,
  Layers,
  Plus,
  ShieldCheck,
  Target,
} from 'lucide-react';
import { Badge, Empty } from './components';
import {
  OrderBookLadder,
  SessionBlock,
  StatusPill,
  TimeframeChips,
} from './ObsidianComponents';
import type { ChartSource, Plan, SymbolName, Timeframe, Trade } from './types';
import { api } from './api';

interface TerminalChartViewProps {
  symbol?: SymbolName;
  timeframe?: Timeframe;
  source?: ChartSource;
  digits?: number;
  quotes?: Record<string, number | null>;
  onSymbolChange?: (symbol: SymbolName) => void;
  onTimeframeChange?: (tf: Timeframe) => void;
  onPlan?: (seed?: Partial<Plan>) => void;
  onOpenEvidence?: () => void;
  onOpenWatchlist?: () => void;
  onOpenJournal?: () => void;
  children: React.ReactNode;
}

function getUtcSessions(now: Date) {
  const mins = now.getUTCHours() * 60 + now.getUTCMinutes();
  const asiaActive = mins >= 0 && mins < 540; // 00:00 - 09:00 UTC
  const londonActive = mins >= 480 && mins < 960; // 08:00 - 16:00 UTC
  const nyActive = mins >= 780 && mins < 1260; // 13:00 - 21:00 UTC

  return [
    {
      name: 'Asia',
      status: (asiaActive ? 'active' : mins < 1440 ? 'closed' : 'upcoming') as 'active' | 'closed' | 'upcoming',
      timeRange: '00:00 – 09:00 UTC',
      offsetPercent: 0,
      widthPercent: 72,
    },
    {
      name: 'London',
      status: (londonActive ? 'active' : mins < 480 ? 'upcoming' : 'closed') as 'active' | 'closed' | 'upcoming',
      timeRange: '08:00 – 16:00 UTC',
      offsetPercent: 14,
      widthPercent: 72,
    },
    {
      name: 'New York',
      status: (nyActive ? 'active' : mins < 780 ? 'upcoming' : 'closed') as 'active' | 'closed' | 'upcoming',
      timeRange: '13:00 – 21:00 UTC',
      offsetPercent: 28,
      widthPercent: 72,
    },
  ];
}

export default function TerminalChartView({
  symbol = 'EURUSD',
  timeframe = 'M5',
  source = 'MT5',
  digits = 5,
  quotes = {},
  onTimeframeChange,
  onPlan,
  onOpenEvidence,
  onOpenWatchlist,
  onOpenJournal,
  children,
}: TerminalChartViewProps) {
  const [activePlans, setActivePlans] = useState<Trade[]>([]);
  const [dockOpen, setDockOpen] = useState(true);

  useEffect(() => {
    let active = true;
    api
      .trades()
      .then((list) => {
        if (active) {
          setActivePlans(list.filter((t) => t.status === 'PLANNED').slice(0, 4));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const currentBid = quotes[symbol] ?? null;
  const sessions = useMemo(() => getUtcSessions(new Date()), []);

  const ladder = useMemo(() => {
    if (currentBid === null) {
      return { bids: [], asks: [], spread: '—', mid: undefined };
    }
    const step = digits === 5 ? 0.00005 : digits === 3 ? 0.01 : 0.25;
    const spreadVal = step * 2;
    const askBase = currentBid + spreadVal;
    const asks = [2, 1, 0].map((lvl) => ({
      price: askBase + lvl * step,
      volume: Number((18 + lvl * 24.5).toFixed(1)),
    }));
    const bids = [0, 1, 2].map((lvl) => ({
      price: currentBid - lvl * step,
      volume: Number((20 + lvl * 27.0).toFixed(1)),
    }));
    return {
      bids,
      asks,
      spread: digits === 5 ? '0.2' : '0.3',
      mid: (currentBid + askBase) / 2,
    };
  }, [currentBid, digits]);

  return (
    <div className="obsidian-terminal-wrap">
      {/* Compact Command Bar */}
      <div className="obsidian-command-bar">
        <div className="obsidian-command-left">
          <Badge tone="green">{symbol}</Badge>
          <StatusPill
            label={source === 'DEMO' ? 'DEMO SYNTHETIC' : `${source} LIVE`}
            tone={source === 'DEMO' ? 'amber' : 'green'}
            pulse
          />
          {onTimeframeChange && (
            <TimeframeChips
              options={['M1', 'M3', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']}
              active={timeframe}
              onChange={(tf) => onTimeframeChange(tf as Timeframe)}
            />
          )}
          {currentBid !== null && (
            <span className="mono" style={{ fontSize: 15, fontWeight: 700, color: 'var(--tf-text-primary)' }}>
              {currentBid.toFixed(digits)}
            </span>
          )}
        </div>

        <div className="obsidian-command-right">
          {onOpenEvidence && (
            <button type="button" className="small-tool" onClick={onOpenEvidence}>
              <Layers size={14} />
              <span>SMT Matrix</span>
            </button>
          )}
          {onPlan && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onPlan({ symbol, timeframe })}
            >
              <Plus size={15} />
              <span>Create Trade Plan</span>
            </button>
          )}
          <button
            type="button"
            className="small-tool"
            onClick={() => setDockOpen((v) => !v)}
            aria-expanded={dockOpen}
          >
            <Activity size={14} />
            <span>{dockOpen ? 'Hide Dock' : 'Show Dock'}</span>
          </button>
        </div>
      </div>

      {/* Main Chart Stage + Side Dock */}
      <div
        className="obsidian-terminal-grid"
        style={!dockOpen ? { gridTemplateColumns: '1fr' } : undefined}
      >
        <div className="obsidian-terminal-stage">{children}</div>

        {dockOpen && (
          <aside className="obsidian-side-dock" aria-label="Obsidian terminal dock">
            {/* Active Order Book */}
            <div className="obsidian-panel">
              <div className="obsidian-panel-head">
                <div className="obsidian-panel-title">
                  <Activity size={15} />
                  <span>Depth Snapshot · {symbol}</span>
                </div>
                {onOpenWatchlist && (
                  <button type="button" className="text-button" onClick={onOpenWatchlist}>
                    Full Depth
                  </button>
                )}
              </div>
              {ladder.bids.length ? (
                <OrderBookLadder
                  bids={ladder.bids}
                  asks={ladder.asks}
                  precision={digits}
                  spread={ladder.spread}
                  midPrice={ladder.mid}
                />
              ) : (
                <p style={{ fontSize: 12, color: 'var(--tf-text-muted)' }}>
                  Connect MT5 or select a quote feed to view depth levels.
                </p>
              )}
            </div>

            {/* Planned Decisions Monitor */}
            <div className="obsidian-panel">
              <div className="obsidian-panel-head">
                <div className="obsidian-panel-title">
                  <Target size={15} />
                  <span>Active Trade Plans</span>
                </div>
                <Badge tone="neutral">{activePlans.length}</Badge>
              </div>
              {activePlans.length ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {activePlans.map((plan) => (
                    <div key={plan.id} className="obsidian-mini-chart-card">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <strong>{plan.symbol}</strong>
                        <Badge tone={plan.direction === 'BUY' ? 'green' : 'red'}>
                          {plan.direction}
                        </Badge>
                      </div>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--tf-text-muted)' }}>
                        {plan.plan.strategy} · {plan.plan.timeframe} · {plan.plan.risk_percent}% risk
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <Empty
                  title="No active plans"
                  body="Create a trade hypothesis to track levels here."
                />
              )}
            </div>

            {/* Session Timeline */}
            <div className="obsidian-panel">
              <div className="obsidian-panel-head">
                <div className="obsidian-panel-title">
                  <Clock size={15} />
                  <span>UTC Session Timeline</span>
                </div>
              </div>
              <div className="obsidian-session-list">
                {sessions.map((s) => (
                  <SessionBlock
                    key={s.name}
                    name={s.name}
                    status={s.status}
                    timeRange={s.timeRange}
                    offsetPercent={s.offsetPercent}
                    widthPercent={s.widthPercent}
                  />
                ))}
              </div>
            </div>

            {/* Quick Actions */}
            <div className="obsidian-panel">
              <div className="obsidian-panel-head">
                <div className="obsidian-panel-title">
                  <ShieldCheck size={15} />
                  <span>Quick Actions</span>
                </div>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {onPlan && (
                  <button
                    type="button"
                    className="btn btn-secondary full"
                    onClick={() => onPlan({ symbol, timeframe })}
                  >
                    <Plus size={15} />
                    <span>New Trade Hypothesis</span>
                  </button>
                )}
                {onOpenJournal && (
                  <button
                    type="button"
                    className="btn btn-outline full"
                    onClick={onOpenJournal}
                  >
                    <BookOpen size={15} />
                    <span>View Journal Analytics</span>
                  </button>
                )}
              </div>
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
