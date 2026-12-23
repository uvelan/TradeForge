import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { PriorEvidence, type FeedReport, type FeedRow } from './PriorEvidence';

const row = (over: Partial<FeedRow> = {}): FeedRow => ({
  day: '2026-12-16',
  status: 'matched',
  reason: 'ok',
  symbol: 'DEMO',
  source: 'offline-cache',
  missing: 0,
  session: 'REG',
  calendar_id: 'XDEMO',
  isin: 'XX0000000001',
  index: 'DEMO-SEC',
  ...over,
});

describe('PriorEvidence', () => {
  it('renders null fields, unknown days, zero missing minutes, and disclaimer', () => {
    const report: FeedReport = {
      venue: 'XDEMO',
      provider: 'sim-feed',
      prior: [
        row({ day: '2026-12-22', missing: 0 }),
        row({ day: null, status: 'unknown', reason: 'unknown_day', missing: null, source: null, isin: null }),
        row({ day: '2026-12-18', missing: 0 }),
        row({ day: '2026-12-17', missing: 0 }),
        row({ day: '2026-12-16', missing: 0 }),
      ],
      sector: row({ symbol: 'SEC-DEMO', index: null }),
      eligible: false,
      blockers: ['unknown_day'],
    };

    const html = renderToStaticMarkup(<PriorEvidence report={report} />);
    expect(html).toContain('<details>');
    expect(html).toContain('class="rc-scroll"');
    expect(html).toContain('4/5 matched, 1 unknown day');
    expect(html).toContain('0 min');
    expect(html).toContain('Unknown day');
    expect(html).toContain('History checks only. Execution remains unverified.');
    expect(html).toContain('—');
  });

  it('flags missing fifth day and disputed sector index', () => {
    const report: FeedReport = {
      venue: 'XDEMO',
      provider: 'sim-feed',
      prior: [
        row({ day: '2026-12-21' }),
        row({ day: '2026-12-18' }),
        row({ day: '2026-12-17' }),
        row({ day: '2026-12-16' }),
      ],
      sector: row({
        status: 'disputed',
        reason: 'disputed_index',
        index: 'DISPUTED:IDX-A/IDX-B',
        missing: 0,
      }),
      eligible: false,
      blockers: ['missing_fifth_day', 'disputed_index'],
    };

    const html = renderToStaticMarkup(<PriorEvidence report={report} />);
    expect(html).toContain('4/5 matched, 1 unknown day');
    expect(html).toContain('missing fifth day');
    expect(html).toContain('disputed index');
    expect(html).toContain('DISPUTED:IDX-A/IDX-B');
    expect(html).toContain('Blocked');
    expect(html).toMatch(/T-5<\/th><td>Unknown day<\/td>/);
  });
});
