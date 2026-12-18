import { useState } from 'react';
import { api } from './api';
import { Notice } from './components';
import { useData } from './useResearchData';
import { ScheduleOwnership } from './ScheduleOwnership';
import './operations.css';

const root = '/operations';
const formatTime = (ms: number) => new Date(ms).toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
const bytes = (n: number) => (n / 1024 ** 2).toLocaleString('en-US', { maximumFractionDigits: 1 }) + ' MiB';
const errorText = (e: unknown) => (e instanceof Error ? e.message : 'Request failed');
type Policy = {
  revision: number;
  recovery: boolean;
  backup_utc: string | null;
  template: string | null;
  relocated: boolean;
};
type Recording = {
  id: string;
  status: string;
  mode: string;
  reason: string | null;
  feed: string | null;
  parent: string | null;
  heartbeat_ms: number;
  duplicates: number | null;
  retries: number | null;
  empty: number | null;
  missed: number;
  samples: number;
  lanes: { symbol: string; age_ms: number | null; quality: string }[];
};
type Health = {
  at_ms: number;
  recording: Recording | null;
  db_bytes: number;
  free_bytes: number;
  backup_dir: string | null;
  latest_backup: { day: string; status: string; attempts: number; detail: string | null } | null;
  latest_start: { recording: string; run: string | null; reason: string | null } | null;
  watching: boolean;
  blocked: number;
  expired: number;
  paper_errors: number;
  automation: Record<string, number>;
  lab: Record<string, number>;
  forward: Record<string, number>;
  templates: { id: string; name: string; feed: string }[];
};
type Integrity = { checked_ms: number; catalogs: { fixed: string; research: string } };
const states = (data: Record<string, number>) =>
  Object.entries(data)
    .map(([key, n]) => n + ' ' + key.toLowerCase())
    .join(' · ') || 'None';

function Controls({
  settings,
  health,
  onReload,
}: {
  settings: Policy;
  health?: Health;
  onReload: () => void;
}) {
  const [backup, enableBackup] = useState(!!settings.backup_utc);
  const [time, editTime] = useState(settings.backup_utc ?? '01:00');
  const [recover, enableRecovery] = useState(settings.recovery);
  const [template, choose] = useState(settings.template ?? '');
  const [busy, lock] = useState(false);
  const [error, fail] = useState('');
  const options = health?.templates ?? [];
  async function save() {
    lock(true);
    fail('');
    try {
      await api.post(root + '/settings', {
        revision: settings.revision,
        recovery: recover,
        backup_utc: backup ? time : null,
        template: template || null,
      });
      onReload();
    } catch (e) {
      fail(errorText(e));
    } finally {
      lock(false);
    }
  }
  return (
    <fieldset disabled={busy}>
      <legend>Unattended jobs · revision {settings.revision}</legend>
      {settings.relocated && (
        <Notice tone="red">Database location changed. These jobs are disabled until saved again.</Notice>
      )}
      <div className="ops-grid">
        <div>
          <label>
            <input type="checkbox" checked={recover} onChange={(e) => enableRecovery(e.target.checked)} />{' '}
            Recover interrupted ticks
          </label>
          <p>
            Allows read-only MT5 reconnects on future tick recordings. Up to three linked attempts for the
            same feed. A manual stop, clock error or feed change blocks automatic recovery. A recovery never
            resumes a paper position.
          </p>
        </div>
        <div>
          <label htmlFor="ops-template">Scheduled paper account</label>
          <select id="ops-template" value={template} onChange={(e) => choose(e.target.value)}>
            <option value="">Off</option>
            {template && !options.some((x) => x.id === template) && (
              <option value={template}>{template}</option>
            )}
            {options.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} · {t.feed} · {t.id.slice(3, 11)}
              </option>
            ))}
          </select>
          <p>
            Use a completed tick backtest with closed trades. Each matching new scheduled recording starts a
            fresh paper account with those strategies and limits. Configure recording times under Schedule
            &amp; retention.
          </p>
        </div>
        <div>
          <label>
            <input type="checkbox" checked={backup} onChange={(e) => enableBackup(e.target.checked)} /> Daily
            verified backup
          </label>
          <label>
            Backup time (UTC)
            <input type="time" disabled={!backup} value={time} onChange={(e) => editTime(e.target.value)} />
          </label>
          <p>
            {health?.backup_dir
              ? 'Writes to ' + health.backup_dir + ' beside the storage folder. No automatic deletion.'
              : 'Requires both catalogs in the standard storage profile.'}
          </p>
        </div>
      </div>
      <p>
        These jobs require the local API. Saving replaces the policy for future work and cancels unclaimed
        retries from older revisions. Running jobs finish independently.
      </p>
      <div className="ops-actions">
        <button
          className="btn btn-primary"
          disabled={!health || (backup && (!time || !health.backup_dir))}
          onClick={() => void save()}
        >
          Save operations settings
        </button>
        <button className="small-tool" onClick={onReload}>
          Reload settings
        </button>
      </div>
      {error && <Notice tone="red">{error}</Notice>}
    </fieldset>
  );
}

export function Operations() {
  const [revision, reload] = useState(0);
  const health = useData<Health>(root + '/health', revision, true);
  const settings = useData<Policy>(root + '/settings?refresh=' + revision, 0);
  const [proof, show] = useState<Integrity>();
  const [busy, lock] = useState(false);
  const [error, fail] = useState('');
  async function verify() {
    lock(true);
    fail('');
    show(undefined);
    try {
      show(await api.post<Integrity>(root + '/integrity', {}));
    } catch (e) {
      fail(errorText(e));
    } finally {
      lock(false);
    }
  }
  const h = health?.data,
    r = h?.recording,
    last = h?.latest_backup,
    start = h?.latest_start;
  const alert = health?.error || settings?.error || error;
  const warnings = h
    ? h.blocked +
      h.expired +
      h.paper_errors +
      (h.forward.UNPRICED ?? 0) +
      (h.lab.FAILED ?? 0) +
      (h.automation.ERROR ?? 0)
    : 0;
  return (
    <section className="ops-center" aria-label="Operations center">
      <div className="ops-actions">
        <h3>Operations center</h3>
        {h && <span>Updated {formatTime(h.at_ms)}</span>}
      </div>
      {alert && (
        <Notice tone="red">
          {alert}{' '}
          <button className="small-tool" onClick={() => reload((n) => n + 1)}>
            Retry checks
          </button>
        </Notice>
      )}
      {h && (
        <>
          <div className="ops-grid">
            <div>
              <span>Latest recording</span>
              <strong>{r?.status ?? 'Idle'}</strong>
              {r && (
                <>
                  <p>
                    {r.mode} · {r.feed ?? 'Awaiting feed'} · {r.samples.toLocaleString()} rows
                  </p>
                  {r.lanes.map((l) => (
                    <p key={l.symbol}>
                      {l.symbol} · {l.quality}
                      {l.age_ms == null ? '' : ' · ' + (l.age_ms / 1000).toFixed(1) + ' s ago'}
                    </p>
                  ))}
                  <p>
                    {r.mode === 'TICKS'
                      ? r.duplicates + ' duplicates · ' + r.empty + ' empty reads · ' + r.retries + ' retries'
                      : r.missed + ' missed polls'}
                  </p>
                  {r.parent && <p>Recovery of {r.parent}</p>}
                  {r.reason && <p>{r.reason}</p>}
                </>
              )}
            </div>
            <div>
              <span>Local workers</span>
              <strong>Strategy monitor {h.watching ? 'on' : 'off'}</strong>
              <p>Signals · {states(h.automation)}</p>
              <p>Forward desk · {states(h.forward)}</p>
              <p>Forex Lab · {states(h.lab)}</p>
              <p>
                {h.expired} expired leases · {h.blocked} blocked accounts · {h.paper_errors} paper errors
              </p>
              {start && <p>Last scheduled start · {start.run ?? start.reason}</p>}
            </div>
            <div>
              <span>Storage</span>
              <strong>{bytes(h.free_bytes)} free</strong>
              <p>Research database · {bytes(h.db_bytes)}</p>
              <p>
                {last
                  ? 'Backup ' + last.day + ' · ' + last.status + ' · attempt ' + last.attempts
                  : 'No scheduled backup recorded'}
              </p>
              {last?.detail && <p>{last.detail}</p>}
              <button className="small-tool" disabled={busy} onClick={() => void verify()}>
                {busy ? 'Checking catalogs…' : 'Check catalog integrity'}
              </button>
              {proof && (
                <p role="status">
                  Research {proof.catalogs.research} · Fixed {proof.catalogs.fixed} ·{' '}
                  {formatTime(proof.checked_ms)}
                </p>
              )}
            </div>
          </div>
          {warnings > 0 && (
            <Notice tone="red">
              Review worker errors, expired jobs or unresolved positions before starting another run.
            </Notice>
          )}
        </>
      )}
      {settings?.data && (
        <Controls key={revision} settings={settings.data} health={h} onReload={() => reload((n) => n + 1)} />
      )}
      <ScheduleOwnership key={'jobs-'+revision} />
    </section>
  );
}
