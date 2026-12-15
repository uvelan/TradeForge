import { mt5Disabled } from './providerMode';
import { useEffect, useState } from 'react';
import { api } from './api';
import { Input, SelectControl } from './FormControls';
import { Notice } from './components';

type Settings = {
  enabled: boolean;
  utc: string;
  weekdays_only: boolean;
  archive_after_days: number;
  revision: number;
  recording: { symbols: string[]; interval_seconds: number; minutes: number; mode: 'TICKS' };
  last: { due_ms: number; status: string; state: string | null; reason: string | null } | null;
};
const path = '/market/engine/schedule';

export function RecordingSchedule() {
  const [settings, set] = useState<Settings>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    let active = true;
    api
      .get<Settings>(path)
      .then((r) => {
        if (active) set(r);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  const edit = (patch: Partial<Settings>) => {
    setSaved(false);
    set((s) => s && { ...s, ...patch });
  };
  async function save() {
    if (!settings || busy) return;
    setBusy(true);
    setError('');
    setSaved(false);
    try {
      const { last, ...payload } = settings;
      const symbols = payload.recording.symbols.map((s) => s.trim());
      const result = await api.post<Settings>(path, { ...payload, recording: { ...payload.recording, symbols } });
      set(result);
      setSaved(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const r = settings?.recording;
  return (
    <section className="engine-settings" aria-label="Recording schedule">
      {error && <Notice tone="red">{error}</Notice>}
      {!settings && !error && <p role="status">Loading schedule…</p>}
      {settings && r && (
        <>
          <p>{mt5Disabled ? 'Offline terminal · Live MT5 scheduling is unavailable.' : 'Runs while the local API is open. Missed minutes are skipped. A busy recorder keeps its session.'}</p>
          <fieldset disabled={busy}>
            <label>
              <input
                type="checkbox"
                checked={settings.enabled}
                disabled={mt5Disabled && !settings.enabled}
                onChange={(e) => edit({ enabled: e.target.checked })}
              />{' '}
              Enable daily MT5 tick reads
            </label>
            <label>
              <input
                type="checkbox"
                checked={settings.weekdays_only}
                onChange={(e) => edit({ weekdays_only: e.target.checked })}
              />{' '}
              Weekdays only
            </label>
            <label className="field">
              Start UTC
              <Input type="time" value={settings.utc} onChange={(e) => edit({ utc: e.target.value })} />
            </label>
            <label className="field">
              Scheduled symbols
              <Input
                value={r.symbols.join(',')}
                onChange={(e) => edit({ recording: { ...r, symbols: e.target.value.split(',') } })}
              />
            </label>
            <label className="field">
              Minutes
              <Input
                type="number"
                min={1}
                max={480}
                value={r.minutes}
                onChange={(e) => edit({ recording: { ...r, minutes: Number(e.target.value) } })}
              />
            </label>
            <label className="field">
              Poll seconds
              <SelectControl
                value={r.interval_seconds}
                onChange={(e) => edit({ recording: { ...r, interval_seconds: Number(e.target.value) } })}
              >
                {[1, 2, 5, 10].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </SelectControl>
            </label>
            <label className="field">
              Archive after days
              <Input
                type="number"
                min={0}
                max={3650}
                value={settings.archive_after_days}
                onChange={(e) => edit({ archive_after_days: Number(e.target.value) })}
              />
            </label>
            <button className="btn btn-primary" onClick={() => void save()}>
              Save schedule
            </button>
          </fieldset>
          <p>
            Auto-archive runs independently for all finished tick sessions. Zero disables it. Copies consume
            additional disk space. Original rows are retained.
          </p>
          {settings.last && (
            <p>
              Last scheduled start · {new Date(settings.last.due_ms).toISOString()} ·{' '}
              {settings.last.state ?? settings.last.status} {settings.last.reason}
            </p>
          )}
          {saved && (
            <p role="status">
              Schedule saved · Daily recording {settings.enabled ? 'on' : 'off'} · Auto-archive{' '}
              {settings.archive_after_days || 'off'}
            </p>
          )}
        </>
      )}
    </section>
  );
}
