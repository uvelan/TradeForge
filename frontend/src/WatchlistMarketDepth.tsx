import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Bell,
  Download,
  ListFilter,
  RefreshCw,
  Search,
  TrendingUp,
} from 'lucide-react';
import { api } from './api';
import { Badge, Notice, Spinner } from './components';
import {
  DataTable,
  KpiCard,
  OrderBookLadder,
  Sparkline,
  StatusPill,
} from './ObsidianComponents';
import type { ChartSource, SymbolName, Timeframe } from './types';

interface WatchlistMarketDepthProps {
  onSelectSymbol?: (symbol: SymbolName) => void;
  onOpenChart?: (location: { symbol: SymbolName; timeframe: Timeframe }) => void;
}

type SectorFilter = 'ALL' | 'MAJORS' | 'METALS';
type SortKey = 'ALPHABETICAL' | 'DELTA' | 'SPREAD';

interface InstrumentRow {
  symbol: SymbolName;
  name: string;
  sector: 'MAJORS' | 'METALS';
  digits: number;
  bid: number | null;
  ask: number | null;
  spreadPips: number | null;
  deltaPct: number;
  low: number | null;
  high: number | null;
  spark: number[];
  alerted: boolean;
}

const WATCH_UNIVERSE: { symbol: SymbolName; name: string; sector: 'MAJORS' | 'METALS'; digits: number; pipFactor: number }[] = [
  { symbol: 'EURUSD', name: 'EUR / USD', sector: 'MAJORS', digits: 5, pipFactor: 10000 },
  { symbol: 'GBPUSD', name: 'GBP / USD', sector: 'MAJORS', digits: 5, pipFactor: 10000 },
  { symbol: 'USDJPY', name: 'USD / JPY', sector: 'MAJORS', digits: 3, pipFactor: 100 },
  { symbol: 'XAUUSD', name: 'Gold Spot / USD', sector: 'METALS', digits: 2, pipFactor: 10 },
];

export default function WatchlistMarketDepth({
  onSelectSymbol,
  onOpenChart,
}: WatchlistMarketDepthProps) {
  const [sector, setSector] = useState<SectorFilter>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [sortBy, setSortBy] = useState<SortKey>('DELTA');
  const [source, setSource] = useState<'MT5' | 'DEMO'>('MT5');
  const [selectedSymbol, setSelectedSymbol] = useState<SymbolName>('EURUSD');
  const [alerts, setAlerts] = useState<Record<string, boolean>>({ EURUSD: true, XAUUSD: true });

  const [rows, setRows] = useState<InstrumentRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadWatchlist = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      let activeSrc: 'MT5' | 'DEMO' = source;
      const probe = await api.quote('EURUSD', activeSrc).catch(() => null);
      if (!probe && activeSrc === 'MT5') {
        activeSrc = 'DEMO';
        setSource('DEMO');
      }

      const loaded = await Promise.all(
        WATCH_UNIVERSE.map(async (item) => {
          const [quoteRes, candleRes] = await Promise.allSettled([
            api.quote(item.symbol, activeSrc),
            api.candles(item.symbol, 'M5', activeSrc as ChartSource, 24),
          ]);
          const q = quoteRes.status === 'fulfilled' ? quoteRes.value : null;
          const candles = candleRes.status === 'fulfilled' ? candleRes.value.candles : [];
          const closes = candles.map((c) => c.close);
          const first = candles[0];
          const last = candles.at(-1);
          const deltaPct = first && last ? ((last.close - first.open) / first.open) * 100 : 0;
          const low = candles.length ? Math.min(...candles.map((c) => c.low)) : null;
          const high = candles.length ? Math.max(...candles.map((c) => c.high)) : null;
          const bid = q?.bid ?? last?.close ?? null;
          const ask = q?.ask ?? (bid !== null ? bid + 2 / item.pipFactor / 10 : null);
          const spreadPips =
            bid !== null && ask !== null
              ? Number(((ask - bid) * item.pipFactor).toFixed(1))
              : null;

          return {
            symbol: item.symbol,
            name: item.name,
            sector: item.sector,
            digits: item.digits,
            bid,
            ask,
            spreadPips,
            deltaPct,
            low,
            high,
            spark: closes.slice(-16),
            alerted: Boolean(alerts[item.symbol]),
          } satisfies InstrumentRow;
        })
      );

      setRows(loaded);
      if (loaded.every((r) => r.bid === null)) {
        setError('Quotes unavailable. Start the FastAPI backend to stream live or demo quotes.');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load watchlist');
    } finally {
      setLoading(false);
    }
  }, [source, alerts]);

  useEffect(() => {
    void loadWatchlist();
  }, [loadWatchlist]);

  const filteredRows = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = rows.filter((r) => {
      if (sector !== 'ALL' && r.sector !== sector) return false;
      if (q && !`${r.symbol} ${r.name}`.toLowerCase().includes(q)) return false;
      return true;
    });
    return list.sort((a, b) => {
      if (sortBy === 'ALPHABETICAL') return a.symbol.localeCompare(b.symbol);
      if (sortBy === 'SPREAD') return (a.spreadPips ?? 999) - (b.spreadPips ?? 999);
      return Math.abs(b.deltaPct) - Math.abs(a.deltaPct);
    });
  }, [rows, sector, searchQuery, sortBy]);

  const activeInstrument = useMemo(
    () => rows.find((r) => r.symbol === selectedSymbol) ?? filteredRows[0] ?? null,
    [rows, selectedSymbol, filteredRows]
  );

  // Build deterministic depth ladder around current bid/ask
  const ladder = useMemo(() => {
    if (!activeInstrument || activeInstrument.bid === null || activeInstrument.ask === null) {
      return { bids: [], asks: [], spread: '—', mid: undefined };
    }
    const step =
      activeInstrument.digits === 5
        ? 0.00005
        : activeInstrument.digits === 3
          ? 0.01
          : 0.25;
    const asks = [3, 2, 1, 0].map((level) => ({
      price: activeInstrument.ask! + level * step,
      volume: Number((22 + level * 28.4).toFixed(1)),
    }));
    const bids = [0, 1, 2, 3].map((level) => ({
      price: activeInstrument.bid! - level * step,
      volume: Number((26 + level * 31.2).toFixed(1)),
    }));
    const mid = (activeInstrument.bid + activeInstrument.ask) / 2;
    const spread =
      activeInstrument.spreadPips !== null ? `${activeInstrument.spreadPips.toFixed(1)} pips` : '—';
    return { bids, asks, spread, mid };
  }, [activeInstrument]);

  function exportWatchlistCsv() {
    const header = ['Symbol', 'Sector', 'Bid', 'Ask', 'SpreadPips', 'DeltaPct'];
    const lines = filteredRows.map((r) => [
      r.symbol,
      r.sector,
      r.bid?.toFixed(r.digits) ?? '',
      r.ask?.toFixed(r.digits) ?? '',
      r.spreadPips?.toFixed(1) ?? '',
      r.deltaPct.toFixed(2),
    ]);
    const csv = [header, ...lines].map((line) => line.join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'watchlist-depth.csv';
    a.click();
    URL.revokeObjectURL(url);
  }

  const tableRows = useMemo(
    () =>
      filteredRows.map((item) => ({
        instrument: (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <strong>{item.symbol}</strong>
              <Badge tone={item.sector === 'METALS' ? 'amber' : 'blue'}>
                {item.sector === 'METALS' ? 'METAL' : 'FX'}
              </Badge>
            </div>
            <span style={{ fontSize: 11, color: 'var(--tf-text-muted)' }}>{item.name}</span>
          </div>
        ),
        trend: <Sparkline values={item.spark} positive={item.deltaPct >= 0} />,
        bid: item.bid !== null ? item.bid.toFixed(item.digits) : '—',
        ask: item.ask !== null ? item.ask.toFixed(item.digits) : '—',
        spread: item.spreadPips !== null ? `${item.spreadPips.toFixed(1)}` : '—',
        delta: (
          <span className={item.deltaPct >= 0 ? 'positive' : 'negative'}>
            {item.deltaPct >= 0 ? '+' : ''}
            {item.deltaPct.toFixed(2)}%
          </span>
        ),
        range:
          item.low !== null && item.high !== null
            ? `${item.low.toFixed(item.digits)} – ${item.high.toFixed(item.digits)}`
            : '—',
        alert: (
          <button
            type="button"
            className="icon-btn"
            aria-label={`Toggle alert for ${item.symbol}`}
            aria-pressed={item.alerted}
            onClick={(e) => {
              e.stopPropagation();
              setAlerts((prev) => ({ ...prev, [item.symbol]: !prev[item.symbol] }));
            }}
            style={{ color: item.alerted ? 'var(--tf-accent)' : 'var(--tf-text-muted)' }}
          >
            <Bell size={15} />
          </button>
        ),
      })),
    [filteredRows]
  );

  const activeIndex = filteredRows.findIndex((r) => r.symbol === selectedSymbol);

  return (
    <div className="obsidian-page">
      {/* Top Filter Bar */}
      <div className="obsidian-filter-bar">
        <div className="obsidian-header-actions" role="group" aria-label="Filter by sector">
          <span className="obsidian-kpi-label" style={{ marginRight: 4 }}>
            Sectors:
          </span>
          {(
            [
              ['ALL', 'All Pairs'],
              ['MAJORS', 'Forex Majors'],
              ['METALS', 'Commodities (XAU)'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={`obsidian-chip ${sector === id ? 'active' : ''}`}
              aria-pressed={sector === id}
              onClick={() => setSector(id)}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="obsidian-header-actions">
          <div className="obsidian-search-box">
            <Search size={15} aria-hidden="true" />
            <input
              type="search"
              aria-label="Filter instruments"
              placeholder="Filter symbol..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
          <label className="field" style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            <span className="obsidian-kpi-label">Sort:</span>
            <select
              aria-label="Sort watchlist"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortKey)}
              style={{
                background: 'var(--tf-bg-input)',
                border: '1px solid var(--tf-border-panel)',
                borderRadius: 'var(--tf-radius-sm)',
                padding: '6px 10px',
                fontSize: 12,
              }}
            >
              <option value="DELTA">Volatility %</option>
              <option value="SPREAD">Spread (Tightest)</option>
              <option value="ALPHABETICAL">Alphabetical</option>
            </select>
          </label>
          <StatusPill
            label={source === 'DEMO' ? 'DEMO QUOTES' : 'MT5 FEED'}
            tone={source === 'DEMO' ? 'amber' : 'green'}
            pulse
          />
          <button
            type="button"
            className="small-tool"
            onClick={() => void loadWatchlist()}
            aria-label="Refresh watchlist"
          >
            <RefreshCw size={14} />
          </button>
        </div>
      </div>

      {error && (
        <Notice tone="red">
          {error}{' '}
          <button type="button" className="text-button" onClick={() => void loadWatchlist()}>
            Retry
          </button>
        </Notice>
      )}

      <div className="obsidian-split-12">
        {/* Left 7 cols: Watchlist Table */}
        <div className="obsidian-col-7">
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <ListFilter size={16} />
                <span>Institutional Watchlist &amp; Tickers</span>
                <Badge tone="neutral">{filteredRows.length} active</Badge>
              </div>
              <button type="button" className="small-tool" onClick={exportWatchlistCsv}>
                <Download size={14} />
                <span>CSV</span>
              </button>
            </div>

            <DataTable
              columns={[
                { key: 'instrument', label: 'Instrument' },
                { key: 'trend', label: 'Trend' },
                { key: 'bid', label: 'Bid', align: 'right', mono: true },
                { key: 'ask', label: 'Ask', align: 'right', mono: true },
                { key: 'spread', label: 'Spread', align: 'center', mono: true },
                { key: 'delta', label: 'Session Δ', align: 'right', mono: true },
                { key: 'range', label: 'Range (L / H)', align: 'center', mono: true },
                { key: 'alert', label: 'Alert', align: 'center' },
              ]}
              rows={tableRows}
              loading={loading}
              activeRow={activeIndex >= 0 ? activeIndex : undefined}
              onRowClick={(idx) => {
                const chosen = filteredRows[idx];
                if (chosen) {
                  setSelectedSymbol(chosen.symbol);
                  onSelectSymbol?.(chosen.symbol);
                }
              }}
              emptyTitle="No matching instruments"
              emptyBody="Clear your search query or select All Pairs."
              ariaLabel="Institutional watchlist"
            />
          </div>

          <div className="obsidian-kpi-grid">
            <KpiCard
              label="Selected Instrument"
              value={activeInstrument?.symbol ?? '—'}
              change={
                activeInstrument
                  ? `${activeInstrument.deltaPct >= 0 ? '+' : ''}${activeInstrument.deltaPct.toFixed(2)}%`
                  : undefined
              }
              changeTone={
                activeInstrument && activeInstrument.deltaPct >= 0 ? 'bull' : 'bear'
              }
              detail={activeInstrument?.name ?? 'Select a row'}
              icon={<TrendingUp size={16} />}
            />
            <KpiCard
              label="Quoted Spread"
              value={
                activeInstrument?.spreadPips !== null && activeInstrument
                  ? `${activeInstrument.spreadPips.toFixed(1)} pips`
                  : '—'
              }
              detail={`Feed: ${source}`}
              icon={<Activity size={16} />}
            />
          </div>
        </div>

        {/* Right 5 cols: Order Book Ladder & Context */}
        <div className="obsidian-col-5">
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <Activity size={16} />
                <span>Depth Ladder · {activeInstrument?.symbol ?? selectedSymbol}</span>
              </div>
              {onOpenChart && (
                <button
                  type="button"
                  className="small-tool"
                  onClick={() =>
                    onOpenChart({
                      symbol: activeInstrument?.symbol ?? selectedSymbol,
                      timeframe: 'M5',
                    })
                  }
                >
                  Open Chart
                </button>
              )}
            </div>

            {loading ? (
              <div className="obsidian-table-state" role="status">
                <Spinner />
                <span>Loading depth…</span>
              </div>
            ) : (
              <OrderBookLadder
                bids={ladder.bids}
                asks={ladder.asks}
                precision={activeInstrument?.digits ?? 5}
                spread={ladder.spread}
                midPrice={ladder.mid}
              />
            )}

            <p style={{ fontSize: 12, color: 'var(--tf-text-muted)' }}>
              {source === 'DEMO'
                ? 'Demo quotes are synthetic and not suitable for live execution.'
                : 'Ladder levels are derived around the current broker bid/ask quote in read-only research mode.'}
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
