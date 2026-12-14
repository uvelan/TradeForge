import { useState } from 'react';
import { useData } from '../useResearchData';
import { Session } from './History';
import { root } from './model';
import type { Day, Venue } from './model';

type Archive = {
  id: string; venue: Venue; day: string; symbol: string; provider: string; bars: number;
  basis: string; hour_utc?: number; ticks?: number; sha256: string; time_basis?: string;
};
type Receipt = {
  sources: Archive[];
  unavailable: {venue: Venue; symbol: string; provider: string; day?: string; reason: string}[];
};

function OpenArchive({entry}: {entry: Archive}) {
  const result = useData<Day>(root + '/history/' + entry.id, 0);
  if (!result?.data) return <p role="status">{result?.error ?? 'Opening saved history…'}</p>;
  const day = result.data;
  if (day.id !== entry.id || day.venue !== entry.venue || day.symbol !== entry.symbol ||
      day.day !== entry.day || day.bars.length !== entry.bars || day.provider !== entry.provider ||
      day.basis !== entry.basis) {
    return <p role="alert">Saved history differs from the import receipt.</p>;
  }
  return <>
    <details>
      <summary>Source details · {entry.provider} · {entry.basis}</summary>
      <p>{entry.time_basis ?? 'Historical UTC quotes'} · {entry.bars} minutes
        {entry.ticks != null && ' · ' + entry.ticks.toLocaleString('en-IN') + ' quotes'}</p>
      <small style={{overflowWrap:'anywhere'}}>File SHA-256 · {entry.sha256}</small>
    </details>
    <Session day={day}/>
  </>;
}

export function PublicArchives({venue}: {venue: Venue}) {
  const receipt = useData<Receipt>(root + '/public-sources', 0);
  const [chosen, choose] = useState('');
  const [selected, select] = useState('');
  if (!receipt?.data) return <p role="status">{receipt?.error ?? 'Reading public archives…'}</p>;
  const records = receipt.data.sources.filter(row => row.venue === venue);
  const symbols = Array.from(new Set(records.map(row => row.symbol)));
  const symbol = chosen || symbols[0];
  const sessions = records.filter(row => row.symbol === symbol)
    .sort((a,b) => b.day.localeCompare(a.day) || b.bars - a.bars);
  const entry = sessions.find(row => row.id === selected) ?? sessions[0];
  return <section>
    <h3>Public archives · {venue} · {venue === 'FX' ? 'UTC' : 'IST'}</h3>
    {receipt.data.unavailable.filter(row => row.venue === venue).map(row =>
      <p role="status" key={[row.provider,row.symbol,row.day].join('/')}>
        {row.symbol} · {row.day} · {row.provider} · {row.reason}
      </p>)}
    {entry ? <>
      <div className="md-inline">
        <label>Instrument
          <select value={symbol} onChange={e => {choose(e.target.value); select('');}}>
            {symbols.map(s => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="md-grow">Date and source
          <select value={entry.id} onChange={e => select(e.target.value)}>
            {sessions.map(row => <option key={row.id} value={row.id}>
              {row.day}{row.hour_utc != null ? ' ' + row.hour_utc + ':00 UTC' : ''} · {row.provider} · {row.bars} bars
            </option>)}
          </select>
        </label>
      </div>
      <OpenArchive key={entry.id} entry={entry}/>
    </> : <p>No public sessions available for this venue. Replay accepts local M1 files.</p>}
  </section>;
}
