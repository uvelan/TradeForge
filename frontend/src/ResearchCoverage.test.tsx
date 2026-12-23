import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ResearchCoverage, type CoverageReport} from './ResearchCoverage';
const base = (counts: Record<string, number>, rows: CoverageReport['rows']): CoverageReport => ({id: 'rev-1', query: {venue: 'XSYN', provider: 'synfeed', clock: 'RECEIVED'}, counts, rows});
describe('ResearchCoverage', () => {
  it('handles empty report', () => {
    const html = renderToStaticMarkup(<ResearchCoverage report={base({}, [])} />);
    expect(html).toContain('Expected symbol-days · 0');
    expect(html).toContain('XSYN / synfeed');
    expect(html).toContain('No coverage rows recorded.');
  });
  it('handles missing, unknown and disputed rows', () => {
    const html = renderToStaticMarkup(<ResearchCoverage report={base({COMPLETE: 1, MISSING: 1, DISPUTED: 1, INELIGIBLE: 2, UNKNOWN_CALENDAR: 1}, [
      {day: '2026-01-02', symbol: 'AAA', status: 'MISSING', reason: 'gap', expected: 10, observed: 0, strict_blockers: ['feed_down'], session: null, issuer: null, isin: null, sector: null},
      {day: '2026-01-03', symbol: 'BBB', status: 'UNKNOWN_CALENDAR', reason: 'no_cal', expected: null, observed: null, strict_blockers: [], session: null, issuer: null, isin: null, sector: null},
      {day: '2026-01-04', symbol: 'CCC', status: 'DISPUTED', reason: 'mismatch', expected: 10, observed: 9, strict_blockers: ['price_diff'], session: null, issuer: 'Corp', isin: 'XX0001', sector: 'Tech',
        calendar_id: 'exchange-calendar', evidence: ['listing-v1'], revisions: ['feed-v1','feed-v2']},
    ])} />);
    for (const s of ['Expected symbol-days · 3', 'Excluded · 2', 'Unknown calendar · 1', 'unknown', 'Import missing minutes', 'Verify calendar', 'Review revisions', 'rc-scroll']) expect(html).toContain(s);
    for (const s of ['exchange-calendar','listing-v1','feed-v1','feed-v2']) expect(html).toContain(s);
  });
});
