import { usd } from './PaperPortfolio';

export function Curve({ points, closed }: { points: number[]; closed: number }) {
  if (points.length < 2) return null;
  const low = Math.min(...points, 0),
    high = Math.max(...points, 0);
  const y = (v: number) => (high === low ? 50 : 94 - ((v - low) * 88) / (high - low));
  const path = points.map((p, i) => [(i * 600) / (points.length - 1), y(p)].join(',')).join(' ');
  return (
    <div className="pf-box">
      <strong>
        Cumulative net · last {points.length - 1} of {closed} closed trades
      </strong>
      <svg
        className="fw-curve"
        viewBox="0 0 600 100"
        preserveAspectRatio="none"
        role="img"
        aria-label="Cumulative closed trade net in USD"
      >
        <line x1="0" x2="600" y1={y(0)} y2={y(0)} stroke="#74818e" strokeDasharray="5 4" />
        <polyline
          points={path}
          vectorEffect="non-scaling-stroke"
          fill="none"
          stroke={points[points.length - 1] >= 0 ? '#4ed8b5' : '#ff9292'}
          strokeWidth="2"
        />
      </svg>
      <div>
        Start {usd(points[0])} · End {usd(points[points.length - 1])} · Range {usd(Math.min(...points))} to{' '}
        {usd(Math.max(...points))}
      </div>
    </div>
  );
}
