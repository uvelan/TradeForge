import {RecordingQuality} from './RecordingReview';
import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { api } from './api';
import { Badge, Card, Notice, SectionTitle } from './components';
import { SelectControl } from './FormControls';
import { PriceChart, type Side, type Slot } from './RecordedCandles';
import { Operations } from './Operations';
import { RecordingSchedule } from './RecordingSchedule';
import { RecordingWatch, type RecordingAlert } from './RecordingWatch';
import { StrategyAutomation, type DecisionPin } from './StrategyAutomation';
import './recordingHub.css';

const root = '/market/engine/sessions';
const utc = (ms: number) => new Date(ms).toISOString().slice(0, 23).replace('T', ' ');
type Session = {
  id: string;
  symbols: string[];
  state: string;
  from_ms: number;
  started_ms: number;
  sha256: string | null;
  bytes: number | null;
};
type Page = { items: Session[]; next_cursor: number | null };
type Signal = { state: 'ABOVE' | 'BELOW' | 'INSIDE'; closed_ms: number; high: number; low: number; close: number };
type Lane = {
  symbol: string;
  slots: Slot[];
  tick_count: number;
  late_count: number;
  last_ms: number | null;
  gaps: [number, number][];
  silences: [number, number][];
  signal: Signal | null;
};
type Tick = {
  sequence: number;
  symbol: string;
  market_utc_ms: number;
  received_utc_ms: number;
  bid: number;
  ask: number;
  late: number;
  ordinal: number;
};
type Breakout = {
  symbol: string;
  closed_ms: number;
  detected_ms: number;
  state: 'ABOVE' | 'BELOW';
  price: number;
  high: number;
  low: number;
};
type Frame = {
  events: Breakout[];
  id: string;
  state: string;
  timeframe: string;
  side: Side;
  total: number;
  position: number;
  from_ms: number;
  end_ms: number;
  recover_until_ms: number | null;
  recovered_by: string | null;
  feed_id: string | null;
  parent_id: string | null;
  lanes: Lane[];
  tape: Tick[];
  latest_error: string | null;
  retries: number;
  duplicates: number | null;
  recovered_windows: number | null;
  watch?: {
    revision: number; state: string; evaluated: number; skipped: number; rule_name: string | null;
    symbol: string; closed_ms: number; direction: string;
  };
};

function countLabel(count: number, singular: string) {
  return `${count.toLocaleString('en-US')} ${singular}${count === 1 ? '' : 's'}`;
}

function LanePanel({ lane, side, frame }: { lane: Lane; side: Side; frame: string }) {
  const { symbol, signal, slots, gaps, silences } = lane;
  const current = slots.at(-1);
  const price = current?.[side];
  const average = current?.closed ? current : slots.at(-2);
  return (
    <article className="engine-lane" aria-label={symbol + ' recording'}>
      <div className="engine-line">
        <strong>{symbol}</strong>
        <span>
          {frame} · {side.toUpperCase()}
        </span>
        <span className="mono">{price?.close ?? '—'}</span>
        <Badge tone={current?.status === 'OBSERVED' ? 'blue' : 'amber'}>{current?.status ?? 'WAITING'}</Badge>
      </div>
      <div className="engine-metrics">
        <span>{countLabel(lane.tick_count, 'tick')}</span>
        <span>{lane.late_count} late</span>
        <span>{countLabel(gaps.length, 'empty range')}</span>
        <span>{countLabel(silences.length, 'pause')} over 60s</span>
        <span>{lane.last_ms === null ? 'No market time' : utc(lane.last_ms).slice(11) + ' UTC'}</span>
      </div>
      {lane.tick_count ? (
        <PriceChart slots={slots} side={side} averages />
      ) : (
        <div className="engine-placeholder">No ticks at this position</div>
      )}
      <div className="engine-metrics">
        <span>O {price?.open ?? '—'}</span>
        <span>H {price?.high ?? '—'}</span>
        <span>L {price?.low ?? '—'}</span>
        <span>C {price?.close ?? '—'}</span>
      </div>
      <div className="engine-metrics">
        <span className="engine-fast">SMA 5 · {average?.sma5?.toFixed(6) ?? '—'}</span>
        <span className="engine-slow">SMA 10 · {average?.sma10?.toFixed(6) ?? '—'}</span>
      </div>
      <div className="engine-line">
        <strong>5-bar breakout</strong>
        {signal ? (
          <>
            <Badge tone={signal.state === 'INSIDE' ? 'neutral' : 'blue'}>{signal.state}</Badge>
            <span>
              {signal.low} – {signal.high} · {utc(signal.closed_ms).slice(11, 16)} UTC
            </span>
          </>
        ) : (
          <span>Needs 6 consecutive observed closes</span>
        )}
      </div>
      {silences.length > 0 && (
        <details>
          <summary>Inspect pauses over 60s (UTC)</summary>
          <div className="engine-gaps">
            {silences.map(([start, end]) => (
              <div key={start}>
                {utc(start)} – {utc(end)}
              </div>
            ))}
          </div>
        </details>
      )}
      {gaps.length > 0 && (
        <details>
          <summary>Inspect empty intervals (UTC)</summary>
          <div className="engine-gaps">
            {gaps.map(([start, end]) => (
              <div key={start}>
                {utc(start)} – {utc(end)}
              </div>
            ))}
          </div>
        </details>
      )}
    </article>
  );
}

function Playback({ id, refresh, open, pin }: {
  id: string; refresh: () => void; open: (id: string) => void; pin?: RecordingAlert | DecisionPin;
}) {
  const [frame, setFrame] = useState(pin?.rule.frame ?? 'M1');
  const [side, setSide] = useState<Side>(pin?.rule.side ?? 'bid');
  const [data, setData] = useState<Frame>();
  const [position, seek] = useState<number>();
  const [playing, play] = useState(false);
  const [stride, setStride] = useState(1);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [stopping, setStopping] = useState(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [stopError, setStopError] = useState('');
  useEffect(() => {
    let active = true;
    let timer: number;
    async function read() {
      const params = new URLSearchParams({ timeframe: frame, side });
      if (pin) params.set(typeof pin.id === 'string' ? 'decision_id' : 'alert_id', String(pin.id));
      if (position !== undefined) params.set('position', String(position));
      try {
        const result = await api.get<Frame>(root + '/' + id + '/frame?' + params);
        if (!active) return;
        if (
          result.id !== id ||
          (pin && (result.state !== 'SNAPSHOT' || result.total !== pin.position || result.end_ms > pin.end_ms)) ||
          result.side !== side ||
          result.timeframe !== frame ||
          (position !== undefined && result.position !== position)
        )
          throw Error('Recording selection changed');
        setData(result);
        setError('');
        if (result.state === 'RUNNING') timer = window.setTimeout(read, 1000);
      } catch (e) {
        if (!active) return;
        play(false);
        setError((e as Error).message);
        if (position === undefined) timer = window.setTimeout(read, 3000);
      }
    }
    void read();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [id, frame, side, position, retry, pin]);
  const ready =
    data &&
    data.side === side &&
    data.timeframe === frame &&
    (position === undefined || data.position === position);
  useEffect(() => {
    if (!playing || !ready || !data) return;
    if (data.position >= data.total) {
      play(false);
      return;
    }
    const timer = window.setTimeout(() => seek(Math.min(data.total, data.position + stride)), 250);
    return () => window.clearTimeout(timer);
  }, [playing, ready, data, stride]);
  async function command(action: 'stop' | 'recover') {
    play(false);
    setStopping(true);
    setStopError('');
    try {
      const result = await api.post<{ id: string }>('/market/recordings/' + id + '/' + action, {});
      if (!mounted.current) return;
      if (action === 'recover') open(result.id);
      setRetry((x) => x + 1);
      refresh();
    } catch (e) {
      setStopError((e as Error).message);
    } finally {
      setStopping(false);
    }
  }
  function jump(n: number) {
    play(false);
    seek(n);
  }
  const live = data?.state === 'RUNNING';
  const display =
    data && data.side === side && data.timeframe === frame && (position === undefined || position >= data.position);
  return (
    <>
      <div className="engine-tools">
        <label className="field">
          Timeframe
          <SelectControl
            value={frame}
            onChange={(e) => {
              play(false);
              setFrame(e.target.value);
            }}
          >
            {['M1', 'M2', 'M3', 'M5', 'M10', 'M15', 'M30', 'H1', 'H4'].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </SelectControl>
        </label>
        {(['bid', 'ask'] as const).map((s) => (
          <button
            key={s}
            className={'btn ' + (side === s ? 'btn-primary' : 'btn-secondary')}
            aria-pressed={side === s}
            onClick={() => setSide(s)}
          >
            {s.toUpperCase()}
          </button>
        ))}
        {data && (
          <Badge tone={error ? 'amber' : live ? 'green' : 'blue'}>
            {error
              ? 'OFFLINE'
              : live
                ? data.retries
                  ? 'RETRYING'
                  : data.parent_id
                    ? 'RECOVERING'
                    : 'LIVE'
                : data.state}
          </Badge>
        )}
        {live && (
          <button className="btn btn-secondary" disabled={stopping} onClick={() => void command('stop')}>
            Stop recording
          </button>
        )}
      </div>
      {live && data?.watch && !error && (
        <div className="engine-line" role="status">
          <strong>Rules v{data.watch.revision} · {data.watch.state === 'ERROR' ? 'Check signal monitor' : 'Monitoring'}</strong>
          <span>{data.watch.evaluated} evaluated · {data.watch.skipped} incomplete</span>
          {data.watch.rule_name && (
            <span>Latest alert · {data.watch.symbol} {data.watch.direction} · {data.watch.rule_name} · {utc(data.watch.closed_ms)} UTC</span>
          )}
        </div>
      )}
      {stopError && <Notice tone="red">{stopError}</Notice>}
      {error && (
        <Notice tone="red">
          {error}{' '}
          <button className="small-tool" onClick={() => setRetry((x) => x + 1)}>
            Reconnect
          </button>
        </Notice>
      )}
      {data && !live && data.total > 0 && (
        <div className="engine-transport">
          <button className="small-tool" onClick={() => jump(0)}>
            Rewind
          </button>
          <button
            className="small-tool"
            disabled={!data.position || !ready}
            onClick={() => jump(data.position - 1)}
          >
            Previous tick
          </button>
          <button
            className="btn btn-primary"
            onClick={() => {
              if (!playing && data.position === data.total) seek(0);
              play(!playing);
            }}
          >
            {playing ? 'Pause' : 'Play'}
          </button>
          <button
            className="small-tool"
            disabled={data.position === data.total || !ready}
            onClick={() => jump(data.position + 1)}
          >
            Next tick
          </button>
          <input
            type="range"
            aria-label="Recording sequence"
            min={0}
            max={data.total}
            value={position ?? data.position}
            onChange={(e) => jump(Number(e.target.value))}
          />
          <span className="mono">
            {data.position} / {data.total}
            {!ready ? ' · seeking' : ''}
          </span>
          <button className="small-tool" onClick={() => jump(data.total)}>
            Latest
          </button>
          <SelectControl
            aria-label="Ticks per step"
            value={stride}
            onChange={(e) => setStride(Number(e.target.value))}
          >
            {[1, 10, 100, 1000].map((n) => (
              <option key={n} value={n}>
                {n} per step
              </option>
            ))}
          </SelectControl>
        </div>
      )}
      {!display && !error && <p role="status">Reading committed ticks…</p>}
      {display && data && !error && (
        <>
          <div className="engine-line">
            <span>
              {data.feed_id ?? 'Waiting for feed'} · {utc(data.from_ms)} – {utc(data.end_ms)} UTC (exclusive)
            </span>
            {data.duplicates !== null && (
              <span>
                {data.duplicates} duplicates · {data.recovered_windows} retries recovered
              </span>
            )}
          </div>
          {data.latest_error && (
            <Notice>
              {data.latest_error} · Last committed data only.{' '}
              {data.retries > 0 && live
                ? 'Retrying from the saved cursor.'
                : 'Inspect the recording in Data Library.'}
            </Notice>
          )}
          {ready && !playing && (
            <div className="engine-line">
              {data.parent_id && (
                <button className="small-tool" onClick={() => open(data.parent_id!)}>
                  Open parent
                </button>
              )}
              {data.recovered_by && (
                <button className="small-tool" onClick={() => open(data.recovered_by!)}>
                  Open linked recovery
                </button>
              )}
              {data.recover_until_ms && (
                <button className="small-tool" disabled={stopping} onClick={() => void command('recover')}>
                  Recover unread tail through {utc(data.recover_until_ms)} UTC
                </button>
              )}
            </div>
          )}
          <p>
            Sequence follows recording order. Candles use UTC market time. Amber indicates a partial interval.
            Coverage is unverified.
          </p>
          <div className="engine-lanes">
            {data.lanes.map((lane) => (
              <LanePanel key={lane.symbol + frame} lane={lane} side={side} frame={frame} />
            ))}
          </div>
          <details className="engine-tape">
            <summary>M1 bid monitor · {countLabel(data.events.length, 'recent breakout')}</summary>
            <p>
              Compares the bid close with the prior five observed minutes after overlap reconciliation. Recovery
              events use historical prices. Research only.
            </p>
            {data.events.length > 0 && (
              <div className="table-scroll">
                <table aria-label="Recorded breakouts">
                  <thead>
                    <tr>
                      <th>Symbol</th>
                      <th>Close UTC</th>
                      <th>Detected UTC</th>
                      <th>Range</th>
                      <th>Bid</th>
                      <th>Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.events.map((e) => (
                      <tr key={e.symbol + e.closed_ms}>
                        <td>{e.symbol}</td>
                        <td>{utc(e.closed_ms)}</td>
                        <td>{utc(e.detected_ms)}</td>
                        <td>
                          {e.low} – {e.high}
                        </td>
                        <td>{e.price}</td>
                        <td>{e.state}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </details>
          <details open className="engine-tape">
            <summary>Latest ticks at this position · UTC</summary>
            <div className="table-scroll">
              <table aria-label="Recorded tick sequence">
                <thead>
                  <tr>
                    <th>Sequence</th>
                    <th>Symbol</th>
                    <th>Market time</th>
                    <th>Receipt time</th>
                    <th>Occurrence</th>
                    <th>Bid</th>
                    <th>Ask</th>
                    <th>Late</th>
                  </tr>
                </thead>
                <tbody>
                  {data.tape.map((t) => (
                    <tr key={t.sequence}>
                      <td>{t.sequence}</td>
                      <td>{t.symbol}</td>
                      <td>{utc(t.market_utc_ms)}</td>
                      <td>{utc(t.received_utc_ms)}</td>
                      <td>{t.ordinal + 1}</td>
                      <td>{t.bid}</td>
                      <td>{t.ask}</td>
                      <td>{t.late ? 'Yes' : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </>
  );
}

export function RecordingHub({
  selected,
  select,
  library,
}: {
  selected: string;
  select: Dispatch<SetStateAction<string>>;
  library: () => void;
}) {
  const [automating, automate] = useState(false);
  const [decision, replay] = useState<DecisionPin>();
  const [watching, showWatch] = useState(false);
  const [pin, setPin] = useState<RecordingAlert>();
  const [quality, inspect] = useState(false);
  const [operations, showOperations] = useState(false);
  const [settings, showSettings] = useState(false);
  const [archived, setArchived] = useState(false);
  const [page, setPage] = useState<Page>();
  const [unavailable, setUnavailable] = useState(false);
  const [before, setBefore] = useState<number>();
  const [generation, reload] = useState(0);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const onScreen = useRef(false);
  useEffect(() => {
    onScreen.current = true;
    return () => {
      onScreen.current = false;
    };
  }, []);
  useEffect(() => {
    let active = true;
    let timer: number;
    const load = async () => {
      try {
        const result = await api.get<Page>(root + '?archived=' + archived + (before ? '&before=' + before : ''));
        if (!active) return;
        setPage(result);
        setUnavailable(false);
      } catch {
        if (active) setUnavailable(true);
      }
      if (active) timer = window.setTimeout(load, 5000);
    };
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [archived, before, generation]);
  useEffect(() => {
    // A session can be chosen after the list commits but before this effect runs.
    const first = page?.items[0]?.id;
    if (!selected && first) select(current => current || first);
  }, [page, selected, select]);
  const current = page?.items.find((r) => r.id === selected);
  const id = selected || page?.items[0]?.id;
  const session = current ?? page?.items.find((r) => r.id === id);
  function browse(cold: boolean, cursor?: number) {
    select('');
    setPage(undefined);
    setError('');
    setArchived(cold);
    setBefore(cursor);
    reload((x) => x + 1);
  }
  async function archive() {
    if (!id) return;
    setBusy(true);
    setError('');
    try {
      await api.post(root + '/' + id + '/archive', {});
      if (onScreen.current) {
        browse(true);
        select(id);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const snapshot = pin && (
    <>
        <div className="engine-line">
          <strong>{pin.symbol} · {pin.rule.name} · Rules v{pin.revision}</strong>
          <button className="small-tool" onClick={() => setPin(undefined)}>Back to alerts</button>
        </div>
        <p>Alert replay · {pin.origin === 'SCAN' ? 'Historical scan' : 'Capture'} · {utc(pin.end_ms)} UTC (exclusive)</p>
        <Playback key={pin.id} id={pin.recording_id} pin={pin} open={select} refresh={() => reload(n => n + 1)} />
    </>
  );
  return (
    <div className="recording-hub">
      <Card>
        {!pin && !decision && <>
        <SectionTitle
          eyebrow="MT5 · Research only"
          title="Tick recordings"
          action={
            <button className="small-tool" onClick={library}>
              Data Library
            </button>
          }
        />
        <div className="engine-tools">
          <label className="field">
            Collection
            <SelectControl
              disabled={busy}
              value={archived ? 'archive' : 'recent'}
              onChange={(e) => browse(e.target.value === 'archive')}
            >
              <option value="recent">Recent</option>
              <option value="archive">Archive</option>
            </SelectControl>
          </label>
          <label className="field engine-session">
            Tick session
            <SelectControl disabled={busy} value={id ?? ''} onChange={(e) => select(e.target.value)}>
              {selected && !current && <option value={selected}>Selected · {selected.slice(0, 8)}</option>}
              {page?.items.map((s) => (
                <option value={s.id} key={s.id}>
                  {utc(s.started_ms).slice(0, 19)} UTC · {s.symbols.join(', ')} · {s.id.slice(0, 8)}
                </option>
              ))}
            </SelectControl>
          </label>
          {before && (
            <button className="small-tool" disabled={busy} onClick={() => browse(archived)}>
              Newest
            </button>
          )}
          {page?.next_cursor && (
            <button className="small-tool" disabled={busy} onClick={() => browse(archived, page.next_cursor!)}>
              Older
            </button>
          )}
          {session && !archived && session.state !== 'RUNNING' && (
            <button className="small-tool" disabled={busy} onClick={() => void archive()}>
              {busy ? 'Archiving…' : 'Archive session'}
            </button>
          )}
          <button className="small-tool" aria-pressed={watching} onClick={() => { automate(false); showWatch(!watching); }}>
            {watching ? 'Back to recording' : 'Signal monitor'}
          </button>
          <button className="small-tool" aria-pressed={automating} onClick={() => { showWatch(false); automate(!automating); }}>
            {automating ? 'Close automation' : 'Strategy automation'}
          </button>
          <button className="small-tool" aria-expanded={settings} onClick={() => showSettings(!settings)}>
            Schedule & retention
          </button>
          {session && <button className="small-tool" aria-expanded={quality} onClick={()=>inspect(!quality)}>Tick quality</button>}
          <button className="small-tool" aria-expanded={operations} onClick={() => showOperations(!operations)}>
            Operations
          </button>
        </div>
        {quality && session && <RecordingQuality key={session.id} session={session.id}/>}
        {operations && <Operations />}
        {settings && <RecordingSchedule />}
        {unavailable && <Notice>Session list unavailable. Reconnecting…</Notice>}
        {error && <Notice tone="red">{error}</Notice>}
        {session?.sha256 && (
          <p className="engine-hash">
            <a href={'/research/api' + root + '/' + session.id + '/archive'}>Download verified archive</a> · SHA-256{' '}
            {session.sha256}
          </p>
        )}
        </>}
        {automating ? (
          <StrategyAutomation key={id} session={id || ''} replay={replay} snapshot={decision && <>
            <button className="small-tool" onClick={() => replay(undefined)}>Back to decision</button>
            <p>Decision replay · {utc(decision.end_ms)} UTC (exclusive)</p>
            <Playback key={decision.id} id={decision.recording_id} pin={decision} open={select} refresh={() => reload(n => n + 1)} />
          </>} />
        ) : watching ? (
          <RecordingWatch session={id} running={session?.state === 'RUNNING'} replay={setPin} snapshot={snapshot} />
        ) : id ? (
          <Playback
            id={id}
            key={id}
            open={(key) => {
              browse(false);
              select(key);
            }}
            refresh={() => reload((n) => n + 1)}
          />
        ) : (
          page && (
            <p>
              {archived
                ? 'No archived tick sessions.'
                : 'Start a Tick history recording in Data Library to monitor prices here.'}
            </p>
          )
        )}
      </Card>
    </div>
  );
}
