import React from 'react';
import { Empty, Spinner } from './components';

export interface SubTabItem {
  id: string;
  label: string;
  badge?: string;
}

export function SubTabNav({
  tabs,
  active,
  onChange,
  rightSlot,
}: {
  tabs: SubTabItem[];
  active: string;
  onChange: (id: string) => void;
  rightSlot?: React.ReactNode;
}) {
  return (
    <div className="obsidian-subtab-bar">
      <nav className="obsidian-subtab-nav" aria-label="Terminal workspace sections">
        {tabs.map((tab) => {
          const isActive = tab.id === active;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-current={isActive ? 'page' : undefined}
              className={`obsidian-subtab-btn ${isActive ? 'active' : ''}`}
              onClick={() => onChange(tab.id)}
            >
              <span>{tab.label}</span>
              {tab.badge && <span className="obsidian-subtab-badge">{tab.badge}</span>}
            </button>
          );
        })}
      </nav>
      {rightSlot && <div className="obsidian-subtab-right">{rightSlot}</div>}
    </div>
  );
}

export function KpiCard({
  label,
  value,
  change,
  changeTone = 'neutral',
  detail,
  icon,
  footer,
}: {
  label: string;
  value: string;
  change?: string;
  changeTone?: 'bull' | 'bear' | 'neutral';
  detail?: string;
  icon?: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <div className="obsidian-kpi-card">
      <div className="obsidian-kpi-header">
        <span className="obsidian-kpi-label">{label}</span>
        {icon && <span className="obsidian-kpi-icon">{icon}</span>}
      </div>
      <div className="obsidian-kpi-value-row">
        <span className={`obsidian-kpi-value tone-${changeTone}`}>{value}</span>
        {change && <span className={`obsidian-kpi-change tone-${changeTone}`}>{change}</span>}
      </div>
      {(detail || footer) && (
        <div className="obsidian-kpi-footer">
          {detail && <span className="obsidian-kpi-detail">{detail}</span>}
          {footer}
        </div>
      )}
    </div>
  );
}

export function ConfluenceGauge({
  score,
  label,
  status,
  factors,
  biasLabel,
}: {
  score: number;
  label: string;
  status: string;
  factors: string;
  biasLabel?: string;
}) {
  const clamped = Math.max(0, Math.min(100, score));
  const tone = clamped >= 70 ? 'bull' : clamped >= 45 ? 'warn' : 'bear';
  return (
    <div className="obsidian-kpi-card obsidian-confluence-card">
      <div className="obsidian-kpi-header">
        <span className="obsidian-kpi-label">{label}</span>
        <span className={`obsidian-status-tag tone-${tone}`}>{status}</span>
      </div>
      <div className="obsidian-kpi-value-row">
        <div className="obsidian-confluence-main">
          <span className={`obsidian-kpi-value tone-${tone}`}>{clamped}%</span>
          {biasLabel && <span className={`obsidian-confluence-bias tone-${tone}`}>{biasLabel}</span>}
        </div>
        <span className="obsidian-kpi-micro">{factors}</span>
      </div>
      <div
        className="obsidian-progress-track"
        role="progressbar"
        aria-valuenow={clamped}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={label}
      >
        <div className={`obsidian-progress-fill tone-${tone}`} style={{ width: `${clamped}%` }} />
      </div>
    </div>
  );
}

export interface DataTableColumn {
  key: string;
  label: string;
  align?: 'left' | 'center' | 'right';
  mono?: boolean;
  width?: string;
}

export function DataTable({
  columns,
  rows,
  onRowClick,
  activeRow,
  emptyTitle = 'No records found',
  emptyBody = 'Adjust your filters or load market data to populate this table.',
  loading = false,
  ariaLabel,
}: {
  columns: DataTableColumn[];
  rows: Record<string, React.ReactNode>[];
  onRowClick?: (index: number) => void;
  activeRow?: number;
  emptyTitle?: string;
  emptyBody?: string;
  loading?: boolean;
  ariaLabel?: string;
}) {
  if (loading) {
    return (
      <div className="obsidian-table-state" role="status">
        <Spinner />
        <span>Loading records…</span>
      </div>
    );
  }
  if (!rows.length) {
    return (
      <div className="obsidian-table-state">
        <Empty title={emptyTitle} body={emptyBody} />
      </div>
    );
  }
  return (
    <div className="table-scroll obsidian-table-wrap">
      <table className="obsidian-table" aria-label={ariaLabel}>
        <thead>
          <tr>
            {columns.map((col) => (
              <th
                key={col.key}
                style={{
                  textAlign: col.align ?? 'left',
                  width: col.width,
                }}
              >
                {col.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => {
            const isActive = activeRow === idx;
            const clickable = Boolean(onRowClick);
            return (
              <tr
                key={idx}
                className={`${isActive ? 'active' : ''} ${clickable ? 'clickable' : ''}`}
                onClick={onRowClick ? () => onRowClick(idx) : undefined}
                tabIndex={clickable ? 0 : undefined}
                onKeyDown={
                  clickable
                    ? (e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onRowClick?.(idx);
                        }
                      }
                    : undefined
                }
              >
                {columns.map((col) => (
                  <td
                    key={col.key}
                    className={col.mono ? 'mono' : undefined}
                    style={{ textAlign: col.align ?? 'left' }}
                  >
                    {row[col.key]}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function StatusPill({
  label,
  tone,
  pulse = false,
}: {
  label: string;
  tone: 'green' | 'red' | 'amber' | 'blue' | 'neutral';
  pulse?: boolean;
}) {
  return (
    <span className={`obsidian-pill tone-${tone}`}>
      {pulse && <span className={`obsidian-pill-dot tone-${tone}`} aria-hidden="true" />}
      <span>{label}</span>
    </span>
  );
}

export function TimeframeChips({
  options,
  active,
  onChange,
  ariaLabel = 'Select timeframe',
}: {
  options: string[];
  active: string;
  onChange: (value: string) => void;
  ariaLabel?: string;
}) {
  return (
    <div className="obsidian-chip-group" role="group" aria-label={ariaLabel}>
      {options.map((opt) => {
        const isActive = opt === active;
        return (
          <button
            key={opt}
            type="button"
            className={`obsidian-chip ${isActive ? 'active' : ''}`}
            aria-pressed={isActive}
            onClick={() => onChange(opt)}
          >
            {opt}
          </button>
        );
      })}
    </div>
  );
}

export function EquityCurve({
  data,
  height = 200,
  color = 'var(--tf-accent)',
  benchmark,
  labels,
}: {
  data: number[];
  height?: number;
  color?: string;
  benchmark?: number[];
  labels?: string[];
}) {
  if (!data.length) {
    return (
      <div className="obsidian-equity-empty" style={{ height }}>
        <Empty title="No equity history" body="Close planned trades or record journal outcomes to plot equity." />
      </div>
    );
  }

  const width = 800;
  const padY = 18;
  const allValues = benchmark && benchmark.length === data.length ? [...data, ...benchmark] : data;
  const min = Math.min(...allValues);
  const max = Math.max(...allValues);
  const span = max - min || 1;

  const toPoints = (series: number[]) =>
    series.map((val, idx) => {
      const x = series.length === 1 ? width / 2 : (idx / (series.length - 1)) * width;
      const y = height - padY - ((val - min) / span) * (height - padY * 2);
      return [x, y] as const;
    });

  const pts = toPoints(data);
  const linePath = pts.map(([x, y], i) => `${i === 0 ? 'M' : 'L'} ${x.toFixed(1)} ${y.toFixed(1)}`).join(' ');
  const areaPath = `${linePath} L ${pts[pts.length - 1][0].toFixed(1)} ${height} L ${pts[0][0].toFixed(1)} ${height} Z`;

  const benchPath =
    benchmark && benchmark.length === data.length
      ? toPoints(benchmark)
          .map(([x, y], i) => `${i === 0 ? 'M' : 'L'} ${x.toFixed(1)} ${y.toFixed(1)}`)
          .join(' ')
      : null;

  const lastPt = pts[pts.length - 1];
  const gradId = 'obsidian-equity-grad';

  return (
    <div className="obsidian-equity-wrap">
      <svg
        className="obsidian-equity-svg"
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        style={{ height }}
        role="img"
        aria-label="Equity curve chart"
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.28" />
            <stop offset="100%" stopColor={color} stopOpacity="0.0" />
          </linearGradient>
        </defs>
        {[0.25, 0.5, 0.75].map((pct) => (
          <line
            key={pct}
            x1={0}
            x2={width}
            y1={height * pct}
            y2={height * pct}
            stroke="var(--tf-border-subtle)"
            strokeDasharray="3 4"
            strokeWidth="1"
          />
        ))}
        {benchPath && (
          <path
            d={benchPath}
            fill="none"
            stroke="var(--tf-text-muted)"
            strokeDasharray="4 4"
            strokeWidth="1.5"
            opacity="0.6"
          />
        )}
        <path d={areaPath} fill={`url(#${gradId})`} />
        <path d={linePath} fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx={lastPt[0]} cy={lastPt[1]} r="4" fill="#eef5fc" stroke={color} strokeWidth="2" />
      </svg>
      {labels && labels.length > 0 && (
        <div className="obsidian-equity-axis">
          {labels.map((lbl, idx) => (
            <span key={idx}>{lbl}</span>
          ))}
        </div>
      )}
    </div>
  );
}

export function SessionBlock({
  name,
  status,
  timeRange,
  elapsed,
  offsetPercent = 0,
  widthPercent = 100,
}: {
  name: string;
  status: 'active' | 'closed' | 'upcoming';
  timeRange: string;
  elapsed?: string;
  offsetPercent?: number;
  widthPercent?: number;
}) {
  const badgeText = status === 'active' ? 'In session' : status === 'upcoming' ? 'Upcoming' : 'Closed';
  return (
    <div className="obsidian-session-row">
      <div
        className={`obsidian-session-bar status-${status}`}
        style={{
          marginLeft: `${offsetPercent}%`,
          width: `${widthPercent}%`,
        }}
      >
        <div className="obsidian-session-meta">
          <span className="obsidian-session-name">{name}</span>
          <span className="obsidian-session-time">
            {timeRange}
            {elapsed ? ` (${elapsed})` : ''}
          </span>
        </div>
        <span className={`obsidian-session-badge status-${status}`}>{badgeText}</span>
      </div>
    </div>
  );
}

export function OrderBookLadder({
  bids,
  asks,
  precision,
  spread,
  midPrice,
  onSelectPrice,
}: {
  bids: { price: number; volume: number }[];
  asks: { price: number; volume: number }[];
  precision: number;
  spread?: string;
  midPrice?: number;
  onSelectPrice?: (price: number, side: 'BUY' | 'SELL') => void;
}) {
  const maxVol = Math.max(1, ...bids.map((b) => b.volume), ...asks.map((a) => a.volume));

  return (
    <div className="obsidian-ladder" role="region" aria-label="Order book depth ladder">
      <div className="obsidian-ladder-head">
        <span>Volume</span>
        <span className="center">Price</span>
        <span className="right">Depth</span>
      </div>
      <div className="obsidian-ladder-side asks">
        {asks.map((ask, idx) => {
          const pct = Math.min(100, Math.round((ask.volume / maxVol) * 100));
          const isBest = idx === asks.length - 1;
          return (
            <button
              key={`ask-${ask.price}-${idx}`}
              type="button"
              className={`obsidian-ladder-row ask ${isBest ? 'best' : ''}`}
              onClick={() => onSelectPrice?.(ask.price, 'SELL')}
            >
              <span className="obsidian-ladder-bar ask" style={{ width: `${pct}%` }} aria-hidden="true" />
              <span className="mono vol">{ask.volume.toFixed(1)}</span>
              <span className="mono price bear">{ask.price.toFixed(precision)}</span>
              <span className="mono depth bear">{isBest ? 'Best Ask' : `${pct}%`}</span>
            </button>
          );
        })}
      </div>

      <div className="obsidian-ladder-mid">
        <span className="mono muted">Spread {spread ?? '—'}</span>
        <strong className="mono">{midPrice !== undefined ? midPrice.toFixed(precision) : '—'}</strong>
        <span className="mono accent">Mid</span>
      </div>

      <div className="obsidian-ladder-side bids">
        {bids.map((bid, idx) => {
          const pct = Math.min(100, Math.round((bid.volume / maxVol) * 100));
          const isBest = idx === 0;
          return (
            <button
              key={`bid-${bid.price}-${idx}`}
              type="button"
              className={`obsidian-ladder-row bid ${isBest ? 'best' : ''}`}
              onClick={() => onSelectPrice?.(bid.price, 'BUY')}
            >
              <span className="obsidian-ladder-bar bid" style={{ width: `${pct}%` }} aria-hidden="true" />
              <span className="mono vol">{bid.volume.toFixed(1)}</span>
              <span className="mono price bull">{bid.price.toFixed(precision)}</span>
              <span className="mono depth bull">{isBest ? 'Best Bid' : `${pct}%`}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function Sparkline({
  values,
  positive,
  width = 64,
  height = 20,
}: {
  values: number[];
  positive: boolean;
  width?: number;
  height?: number;
}) {
  if (values.length < 2) {
    return <span className="mono muted">—</span>;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const d = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * width;
      const y = height - 2 - ((v - min) / span) * (height - 4);
      return `${i === 0 ? 'M' : 'L'} ${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="obsidian-sparkline"
      aria-hidden="true"
    >
      <path
        d={d}
        fill="none"
        stroke={positive ? 'var(--tf-bull)' : 'var(--tf-bear)'}
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
