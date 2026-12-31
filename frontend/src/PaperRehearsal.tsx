import {useEffect, useState} from 'react';
import './rehearsal.css';

type Book = {
  observed: number; missed_complete: number; minutes: Record<string, number>;
  unknown: Record<string, number>; pending: number; fills: number; settled: number;
  open: number; protection: string | null; unpriced: number; reserved_paise: number; gross_paise: number;
  fees_paise: number; net_paise: number;
  decisions: {id: string; state: string; reason: string | null}[];
};
type Evidence = {
  source: 'SYNTHETIC'; revision: string; campaign: string; binding_version: 1; enabled: false; number: number; checkpoint: number; phase: string;
  as_of: number; last_ms: number; heartbeat_current: boolean; healthy: boolean; halt: boolean;
  paper_only: true; order_authority: false; books: Record<'NSE'|'BSE', Book>;
};

const rupee = new Intl.NumberFormat('en-IN', {style:'currency', currency:'INR'});
const time = new Intl.DateTimeFormat('en-IN', {
  dateStyle:'medium', timeStyle:'medium', timeZone:'Asia/Kolkata'
});

export default function PaperRehearsal() {
  const [report, setReport] = useState<Evidence>();
  const [failure, setFailure] = useState('');
  useEffect(() => {
    let disposed = false;
    let timer: number;
    const controller = new AbortController();
    async function poll() {
      try {
        const result = await fetch('/api/paper-rehearsal', {
          cache:'no-store', signal:AbortSignal.any([controller.signal, AbortSignal.timeout(6000)])
        });
        if (!result.ok) throw new Error();
        const value: Evidence = await result.json();
        if (value.source !== 'SYNTHETIC' || value.paper_only !== true || value.order_authority !== false
            || value.enabled !== false || value.binding_version !== 1 || !value.campaign
            || !value.books?.BSE || !value.books.NSE) throw new Error();
        if (!disposed) { setFailure(''); setReport(value); }
      } catch {
        if (!disposed) {
          setReport(undefined);
          setFailure('Verified rehearsal data unavailable. Check the isolated controller and its profile.');
        }
      } finally {
        if (!disposed) timer = window.setTimeout(poll, 10000);
      }
    }
    void poll();
    return () => {disposed = true; controller.abort(); window.clearTimeout(timer);};
  }, []);
  return <main className="rehearsal">
    <strong>SYNTHETIC · LOCAL SIMULATION</strong>
    <h1>Paper rehearsal</h1>
    <p>Fixture data only. These results are excluded from forward trading.</p>
    {!report ? <p role="status">{failure || 'Reading the controller checkpoint…'}</p> : <>
      <p role="status">Window {report.number} · Checkpoint {report.checkpoint} · {report.phase} · {
        report.halt ? 'Halted' : report.healthy ? 'Healthy' : 'Admissions unavailable'
      }</p>
      <p>Run {report.campaign} · Binding v{report.binding_version} · Feed disabled</p>
      <p>Last checkpoint {time.format(report.last_ms)} IST · Heartbeat {report.heartbeat_current ? 'current' : 'unconfirmed'} · Build {report.revision.slice(0, 10)}</p>
      <div className="rehearsal-books">{(['NSE','BSE'] as const).map(venue => {
        const book = report.books[venue];
        const metrics = [
          ['Observed minutes', book.observed+' / 1,440'], ['Missed complete minutes', book.missed_complete],
          ...Object.entries(book.minutes).map(([key, value]) => [
            key.replaceAll('_',' ')+' minutes', value+(book.unknown[key] ? ' · '+book.unknown[key]+' unknown' : '')
          ]),
          ['Fills',book.fills],['Settled',book.settled],['Pending',book.pending],['Open',book.open],
          ['Unpriced',book.unpriced],['Protection',book.protection ?? 'None reported'],['Reserved',rupee.format(book.reserved_paise/100)],
          ['Gross',rupee.format(book.gross_paise/100)],['Costs',rupee.format(book.fees_paise/100)],
          ['Net realized',rupee.format(book.net_paise/100)]
        ];
        return <section key={venue}><h2>{venue}</h2>
          <dl>{metrics.map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
          <h3>Decisions in this window</h3>
          {!book.decisions.length && <p>No decision changes recorded.</p>}
          {book.decisions.map(d=><p key={d.id}>{d.id} · {d.state} {d.reason}</p>)}
        </section>;
      })}</div>
    </>}
  </main>;
}
