import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { price, root, stamp, useAction } from './model';
import type { CatalogItem, Day, Scope } from './model';
import { Studies } from './Studies';

function Chart({ day, index }: { day: Day; index: number }) {
  const { bars, scale, venue } = day;
  const first = Math.max(0, index - 79);
  const points = bars.slice(first, index + 1);
  const high = Math.max(...points.map((b) => b[2]));
  const low = Math.min(...points.map((b) => b[3]));
  const range = Math.max(high - low, 1);
  const peak = Math.max(1, ...points.map((b) => b[5]));
  const y = (p: number) => 18 + 200 * (high - p) / range;
  const gap = 714 / Math.max(12, points.length);
  const x = (i: number) => 16 + (i + .5) * gap;
  const last = bars[index];
  const totals = useMemo(() => {
    let sum = 0, volume = 0;
    return bars.map(([, , h, l, c, v]) => {
      volume += v; sum += (h + l + c) / 3 * v;
      return volume ? sum / volume : null;
    });
  }, [bars]);
  const weighted = venue === 'NSE' && day.basis === 'TRADE';
  const down = '#ff8079', up = '#36cbae';
  const count = day.basis.startsWith('SAMPLED') ? 'Observations' : venue === 'FX' ? 'Tick volume' : 'Shares';
  return <>
    <div className="md-readout">
      <strong>{stamp(venue, last[0])} {venue === 'NSE' ? 'IST' : 'UTC'}</strong>
      {['O','H','L','C'].map((key, i) => <span key={key}>{key} {price(last[i+1], scale)}</span>)}
      <span>{count} {last[5].toLocaleString('en-IN')}</span>
      {weighted && <span>Observed VWAP ≈ {price(totals[index], scale)}</span>}
    </div>
    <svg className="md-chart" viewBox="0 0 840 320" role="img" aria-label={day.symbol + ' M1 candles through ' + stamp(venue, last[0])}>
      {[0, .25, .5, .75, 1].map((n) => <g key={n}>
        <path d={'M12 ' + (18 + n * 200) + ' H736'} stroke="#233942" />
        <text x="746" y={23 + n*200}>{price(high - n * range, scale)}</text>
      </g>)}
      {points.map(([ms,o,h,l,c,v],i) => {
        const color = c >= o ? up : down;
        const missing = i > 0 && ms - points[i-1][0] > 60000;
        const width = Math.min(gap * .68, 27);
        const avg = totals[first+i], prev = totals[first+i-1];
        return <g key={ms}>
          <title>{stamp(venue, ms)} · {price(c, scale)} · {count} {v}</title>
          {missing && <line x1={x(i)-gap/2} x2={x(i)-gap/2} y1={10} y2={284} stroke="#edb662" strokeDasharray="5 3"/>}
          <line x1={x(i)} x2={x(i)} y1={y(h)} y2={y(l)} stroke={color}/>
          <rect x={x(i)-width/2} width={width} y={Math.min(y(c),y(o))} height={Math.max(1.5,Math.abs(y(o)-y(c)))} fill={color}/>
          <rect x={x(i)-width/2} width={width} y={282-v/peak*46} height={v/peak*46} fill={color} opacity=".58"/>
          {weighted && i > 0 && !missing && avg != null && prev != null && avg >= low && avg <= high && prev >= low && prev <= high &&
            <line x1={x(i-1)} y1={y(prev)} x2={x(i)} y2={y(avg)} stroke="#ffd885" strokeWidth="1.7"/>}
          {i % Math.ceil(88/gap) === 0 && <text x={x(i)-8} y="307">{stamp(venue, ms).slice(0,5)}</text>}
        </g>;
      })}
    </svg>
  </>;
}

function Session({ day }: { day: Day }) {
  const [index, seek] = useState(0);
  const [playing, play] = useState(false);
  const [speed, setSpeed] = useState('500');
  const last = day.bars.length - 1;
  useEffect(() => {
    if (!playing) return;
    if (index >= last || day.bars[index+1][0] !== day.bars[index][0] + 60000) {
      play(false);
      return;
    }
    const timer = window.setTimeout(() => seek(index+1), Number(speed));
    return () => window.clearTimeout(timer);
  }, [day, index, last, speed, playing]);
  function jump(n: number) { play(false); seek(n); }
  return <>
    <div className="md-title"><h3>{day.symbol} · {day.day} · {day.currency}</h3>
      <a download href={'/research/api/markets/history/' + day.id + '/candles.csv'}>Export M1 CSV</a>
    </div>
    <p>{day.provider} · {day.basis} · {day.bars.length} bars · {day.missing} missing minutes through the source cutoff.
      Amber lines mark gaps. Playback pauses at gaps.</p>
    <Chart day={day} index={index} />
    <input className="md-seek" aria-label="Replay M1 bars" type="range" min={0} max={last} value={index}
      onChange={(e) => jump(Number(e.target.value))} />
    <div className="md-inline">
      <button onClick={() => jump(0)}>First</button>
      <button disabled={!index} onClick={() => jump(index-1)}>Back</button>
      <button disabled={index === last} onClick={() => play(!playing)}>{playing ? 'Pause' : 'Play'}</button>
      <button disabled={index === last} onClick={() => jump(index+1)}>Next</button>
      <button onClick={() => jump(last)}>Last</button>
      <select aria-label="Replay speed" value={speed} onChange={(e) => setSpeed(e.target.value)}>
        <option value="1000">1 bar/s</option><option value="500">2 bars/s</option><option value="200">5 bars/s</option>
      </select>
      <span>{index + 1} / {last + 1}</span>
    </div>
    <small>Source digest · {day.id}</small>
    <Studies day={day} index={index} pause={() => play(false)} jump={jump} />
  </>;
}

export function History({ scope, recording }: { scope: Scope; recording?: string }) {
  const { venue, symbol, provider } = scope;
  const [date, setDate] = useState(() => new Date(Date.now() + (venue === 'NSE' ? 19800000 : 0)).toISOString().slice(0,10));
  const [file, setFile] = useState<File>();
  const [day, show] = useState<Day>();
  const [epoch, refresh] = useState(0);
  const [before, cursor] = useState<number>();
  const query = new URLSearchParams({ venue, symbol });
  if (before) query.set('before', String(before));
  const catalog = useData<CatalogItem[]>(root + '/history?' + query, epoch);
  const { busy, error, run } = useAction();
  const load = (kind: 'csv' | 'provider' | 'recording') => run(async () => {
    const input = { venue, symbol, day: date };
    if (kind === 'csv' && (!file || file.size > 240000)) throw Error('Choose a CSV up to 240 KB.');
    const extra = kind === 'csv' ? { csv_text: await file!.text() } : kind === 'recording' ? { session: recording } : {};
    show(undefined);
    show(await api.post<Day>(root + '/history/' + kind, { ...input, ...extra }));
    cursor(undefined); refresh((e) => e + 1);
  });
  const rows = catalog?.data ?? [];
  return <section>
    <h3>History and replay · {symbol}</h3>
    <p>{venue === 'NSE' ? '09:15–15:30 IST · regular weekday cash session' : 'UTC calendar day · midpoint candles'}
      {' '}· completed minutes only. CSV columns in order are time,open,high,low,close,volume.
      Use ISO timestamps with offsets, sorted by minute. One instrument per file.</p>
    <fieldset disabled={busy}>
      <div className="md-inline">
        <label>Session date<input type="date" value={date} onChange={(e) => { setDate(e.target.value); show(undefined); }} /></label>
        <button disabled={!provider.configured || !date} onClick={() => load('provider')}>Fetch provider history</button>
        <button disabled={!recording || !date} onClick={() => load('recording')}>Use stopped recording</button>
      </div>
      <div className="md-inline">
        <label className="md-grow">Local M1 file<input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0])} /></label>
        <button disabled={!file || !date} onClick={() => load('csv')}>Import CSV for {symbol}</button>
      </div>
      <div className="md-inline">
        <label className="md-grow">Saved sessions
          <select value="" onChange={(e) => {
            const id = e.target.value;
            if (id) void run(async () => {
              show(undefined);
              const opened = await api.get<Day>(root + '/history/' + id);
              setDate(opened.day); show(opened);
            });
          }}>
            <option value="">Select from {rows.length} sessions</option>
            {rows.map((r) => <option key={r.id} value={r.id}>{r.day} · {r.provider} · {r.basis} · {r.count} bars · {r.id.slice(0,8)}</option>)}
          </select>
        </label>
        {rows.length === 50 && <button onClick={() => cursor(rows[49].cursor)}>Older</button>}
        {before && <button onClick={() => cursor(undefined)}>Newest</button>}
      </div>
    </fieldset>
    {busy && <p role="status">Reading session…</p>}
    {(error || catalog?.error) && <p role="alert">{error || catalog?.error}</p>}
    {day && <Session key={day.id} day={day} />}
  </section>;
}
