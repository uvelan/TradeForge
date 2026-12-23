export type CoverageReport = {
  id: string;
  query: {venue: string; provider: string; clock: string};
  counts: Record<string, number>;
  rows: {
    day: string; symbol: string; status: string; reason: string;
    expected: number | null; observed: number | null; strict_blockers: string[]; gaps?: number[][];
    session: string | null; issuer: string | null; isin: string | null; sector: string | null;
    calendar_id?: string | null; revisions?: string[]; evidence?: string[];
    indices?: string[]; actions?: string[][];
  }[];
};
const n = (v: number | undefined) => v ?? 0;
const fmt = (v: string | number | null) => (v === null ? 'unknown' : String(v));
const action: Record<string,string> = {
  COMPLETE: 'Check eligibility', MISSING: 'Import missing minutes', PARTIAL: 'Import missing minutes',
  INELIGIBLE: 'Review closure', UNKNOWN_CALENDAR: 'Verify calendar', DISPUTED: 'Review revisions',
};
const time = (ms:number)=>new Date(ms).toLocaleTimeString('en-GB',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'});

export function ResearchCoverage({report,onSignals}: {report: CoverageReport;onSignals?:(index:number)=>void}) {
  const c = report.counts;
  const denom = n(c.COMPLETE) + n(c.PARTIAL) + n(c.MISSING) + n(c.DISPUTED);
  return <section aria-label="Research coverage report" className="rc-report">
    <strong>{report.query.venue} / {report.query.provider} · {report.query.clock==='PUBLISHED'?'Retrospective publications':'Received by open'}</strong>
    <p>Expected symbol-days · {denom}   Complete · {n(c.COMPLETE)}   Partial · {n(c.PARTIAL)}   Missing · {n(c.MISSING)}   Disputed · {n(c.DISPUTED)}</p>
    <p>Excluded · {n(c.INELIGIBLE)}   Unknown calendar · {n(c.UNKNOWN_CALENDAR)}</p>
    <p>These counts describe saved bars. Trading eligibility and quote arrival require separate evidence.</p>
    <details open>
      <summary>Coverage rows ({report.rows.length})</summary>
      <div className="rc-scroll" role="region" aria-label="Coverage details" tabIndex={0}>
        {report.rows.length===0?<p>No coverage rows recorded.</p>:<table>
          <thead><tr>{['Day','Symbol','Status','Minutes saved / expected','Next step','Gaps · IST','Reason','Blockers','Issuer','ISIN','Sector','Evidence'].map(h=><th key={h}>{h}</th>)}</tr></thead>
          <tbody>{report.rows.map((r,index)=><tr key={r.day+'-'+r.symbol}>
            <td>{r.day}</td><td>{r.symbol}</td><td>{r.status.replaceAll('_',' ')}</td>
            <td>{fmt(r.observed)} / {fmt(r.expected)}</td>
            <td>{r.status==='INELIGIBLE'&&r.reason!=='CLOSED'?'Review listing history':action[r.status]}
              {r.session&&onSignals&&['PARTIAL','COMPLETE'].includes(r.status)&&
                <button type="button" onClick={()=>onSignals(index)}
                  aria-label={'Review windows for '+r.symbol+' '+r.day}>Review windows</button>}</td>
            <td>{r.gaps?.length?<details><summary>{r.gaps.length} intervals</summary>
              {r.gaps.map(([a,b])=><div key={a}>{time(a)}–{time(b)}</div>)}</details>:'—'}</td>
            <td>{r.reason.replaceAll('_',' ')}</td><td>{r.strict_blockers.join(', ').replaceAll('_',' ')||'—'}</td>
            <td>{fmt(r.issuer)}</td><td>{fmt(r.isin)}</td><td>{fmt(r.sector)}</td>
            <td><details>
              <summary>Sources ({r.revisions?.length??0} price revisions)</summary>
              <div>Calendar · {r.calendar_id??'unknown'}</div>
              <div>Selected session · {r.session??'none'}</div>
              {r.revisions?.map(id=><div key={id}>Price · {id}</div>)}
              {r.evidence?.map(id=><div key={id}>Issuer record · {id}</div>)}
              <div>Indices · {r.indices?.join(', ')||'unknown'}</div>
              {r.actions?.map(([day,kind],i)=><div key={i}>{day} · {kind}</div>)}
            </details></td>
          </tr>)}</tbody>
        </table>}
      </div>
    </details>
    <p>Saved receipt · <code>{report.id}</code></p>
  </section>;
}
