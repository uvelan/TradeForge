import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { ResearchComparison, type Cohort } from './ResearchComparison';

const base = (over: Partial<Cohort> = {}): Cohort => ({
  id: 'A',
  feed: 'sim',
  horizon: 5,
  tariff: 'std',
  universe: 'u1',
  start: '2026-01-01',
  end: '2026-01-31',
  n: 25,
  missing: 2,
  net: 1250,
  slippage: 105,
  uncertainty: 50,
  rejections: { late: 3, gap: 1 },
  stale: false,
  ...over,
});

describe('ResearchComparison', () => {
  it('shows delta and details when cohorts are comparable', () => {
    const html = renderToStaticMarkup(
      <ResearchComparison left={base()} right={base({ id: 'B', net: 1505 })} />,
    );
    expect(html).toContain('Baseline delta (B - A) · +2.55');
    expect(html).toContain('12.50');
    expect(html).toContain('15.05');
    expect(html).toContain('±0.50');
    expect(html).toContain('gap · 1');
    expect(html).toContain('late · 3');
    expect(html).toContain('No pooling or promotion');
  });

  it('does not count rejected windows toward the priced threshold', () => {
    const html = renderToStaticMarkup(
      <ResearchComparison left={base({n:200, priced:5})} right={base({id:'B'})} />,
    );
    expect(html).toContain('Delta withheld.');
    expect(html).toContain('5 priced');
  });

  it('withholds delta and names incompatible fields', () => {
    const html = renderToStaticMarkup(
      <ResearchComparison left={base()} right={base({ id: 'B', feed: 'alt', horizon: 10 })} />,
    );
    expect(html).toContain('Delta withheld.');
    expect(html).toContain('Incompatible fields · feed, horizon.');
  });

  it('withholds delta and names unavailable evidence', () => {
    const html = renderToStaticMarkup(
      <ResearchComparison
        left={base({ n: 10, tariff: null, stale: true })}
        right={base({ id: 'B', net: null, uncertainty: null })}
      />,
    );
    expect(html).toContain('Delta withheld.');
    expect(html).toContain('tariff');
    expect(html).toContain('net');
    expect(html).toContain('uncertainty');
    expect(html).toContain('A (observed&lt;20)');
    expect(html).toContain('A (stale)');
  });
});
