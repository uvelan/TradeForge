import { useState } from 'react';
import { api } from './api';
import { Notice } from './components';

type Receipt = {
  source: { symbol: string; start: number; sha256: string };
  quality: { valid_ticks: number; m5_incomplete_m1: number };
};

export function DukascopyImport({ reload }: { reload: () => Promise<void> }) {
  const [symbol, select] = useState('EURUSD');
  const [day, setDay] = useState('');
  const [hour, setHour] = useState('00');
  const [busy, lock] = useState(false);
  const [receipt, show] = useState<Receipt>();
  const [error, fail] = useState('');
  return (
    <details className="tf-review">
      <summary>Download historical Dukascopy ticks</summary>
      <p>One completed UTC hour of bid and ask ticks. This contacts Dukascopy when you submit.
        Missing intervals stay empty. Historical ticks have no recorded arrival clock.</p>
      <form onSubmit={async (event) => {
        event.preventDefault();
        if (busy) return;
        lock(true);
        show(undefined);
        fail('');
        try {
          const result = await api.post<Receipt>('/market/import/dukascopy-hour', { symbol, day, hour: Number(hour) });
          show(result);
          await reload();
        } catch (e) {
          fail((e as Error).message);
        } finally {
          lock(false);
        }
      }}>
        <fieldset className="pf-grid" disabled={busy} onChange={() => { show(undefined); fail(''); }}>
          <label>Archive instrument
            <select value={symbol} onChange={(e) => select(e.target.value)}>
              {['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD'].map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
          <label>Archive day UTC
            <input required type="date" min="2000-01-01" value={day} onChange={(e) => setDay(e.target.value)} />
          </label>
          <label>Starting hour UTC
            <select value={hour} onChange={(e) => setHour(e.target.value)}>
              {Array.from({length: 24}, (_, n) => String(n).padStart(2, '0')).map((h) => <option key={h}>{h}</option>)}
            </select>
          </label>
          <button type="submit" className="btn btn-primary">{busy ? 'Importing…' : 'Download and import hour'}</button>
        </fieldset>
      </form>
      {error && <Notice tone="red">{error}</Notice>}
      {receipt && <div role="status" style={{overflowWrap:'anywhere'}}>
        {receipt.source.symbol} · {new Date(receipt.source.start * 1000).toISOString()} · {receipt.quality.valid_ticks} ticks
        · {receipt.quality.m5_incomplete_m1} incomplete M5 bars · SHA-256 {receipt.source.sha256}
      </div>}
    </details>
  );
}
