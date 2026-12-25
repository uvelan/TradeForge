
export type FeedRow = {
  day: string | null;
  status: string;
  reason: string;
  symbol: string | null;
  source: string | null;
  missing: number | null;
  session: string | null;
  calendar_id: string | null;
  isin: string | null;
  index: string | null;
  issuer?: string | null;
  indices?: string[];
  aligned_missing?: number | null;
  adjusted_revision?: string | null;
};

export type FeedReport = {
  venue: string;
  provider: string;
  prior: FeedRow[];
  sector: FeedRow;
  eligible: boolean;
  blockers: string[];
};

const fmtReason = (code: string) => code.replaceAll('_', ' ');
const fmtVal = (v: string | null) => v ?? '—';

const fmtMin = (m: number | null) => (m === null ? '—' : `${m} min`);

const RowCells = ({ row, label }: { row: FeedRow; label: string }) => (
  <tr>
    <th scope="row">{label}</th>
    <td>{row.day ?? 'Unknown day'}</td>
    <td>{row.status}</td>
    <td>{fmtReason(row.reason)}</td>
    <td>{fmtMin(row.missing)}</td>
    <td>{fmtVal(row.symbol)}</td>
    <td>{fmtVal(row.source)}</td>
    <td>{fmtVal(row.session)}</td>
    <td>{fmtVal(row.calendar_id)}</td>
    <td>{fmtVal(row.isin)}</td>
    <td>{fmtVal(row.index??row.indices?.join(', ')??null)}</td>
    <td>{fmtVal(row.issuer??null)}</td>
    <td>{fmtMin(row.aligned_missing??null)}</td>
    <td>{fmtVal(row.adjusted_revision??null)}</td>
  </tr>
);

export function PriorEvidence({ report }: { report: FeedReport }) {
  const slots = Array.from({ length: 5 }, (_, i) => report.prior[i] ?? null);
  const matched = slots.filter((r) => r?.status === 'matched').length;
  const unknownDays = slots.filter((r) => r === null || r.day === null).length;

  return (
    <details>
      <summary>
        Prior sessions · {matched}/5 matched, {unknownDays} unknown day
        {unknownDays === 1 ? '' : 's'} —{' '}
        {report.eligible ? 'History matched' : 'Blocked'} ({report.venue} /{' '}
        {report.provider})
      </summary>
      <p>History checks only. Execution remains unverified.</p>
      {report.blockers.length > 0 && (
        <p role="note">
          Blockers · {report.blockers.map(fmtReason).join(', ')}
        </p>
      )}
      <div
        className="rc-scroll"
        role="region"
        aria-label="Preceding sessions and sector reference"
        tabIndex={0}
      >
        <table>
          <caption>Previous sessions and sector reference · most recent first</caption>
          <thead>
            <tr>
              <th scope="col">Slot</th>
              <th scope="col">Day</th>
              <th scope="col">Status</th>
              <th scope="col">Reason</th>
              <th scope="col">Missing</th>
              <th scope="col">Symbol</th>
              <th scope="col">Source</th>
              <th scope="col">Session</th>
              <th scope="col">Calendar</th>
              <th scope="col">ISIN</th>
              <th scope="col">Index</th>
              <th scope="col">Issuer</th>
              <th scope="col">Unmatched minutes today</th>
              <th scope="col">Split and bonus revision</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((row, i) =>
              row ? (
                <RowCells key={i} row={row} label={`T-${i + 1}`} />
              ) : (
                <RowCells
                  key={i}
                  label={`T-${i + 1}`}
                  row={{
                    day: null,
                    status: 'missing',
                    reason: i === 4 ? 'missing_fifth_day' : 'missing_day',
                    symbol: null,
                    source: null,
                    missing: null,
                    session: null,
                    calendar_id: null,
                    isin: null,
                    index: null,
                  }}
                />
              ),
            )}
            <RowCells row={report.sector} label="Sector" />
          </tbody>
        </table>
      </div>
    </details>
  );
}
