import {smtTime} from './smtClock';
import {SelectControl} from './FormControls';
import {useEffect, useRef, useState} from 'react';
import {comparisonLabels, smtCoverageNotice, type SmtCoverage, type SmtEvent, type SmtRules} from './smt';
import type {Timeframe} from './types';
import {StrictSmtEvidence, type StrictSmtContext} from './StrictSmtEvidence';

const endpoint = '/research/api/indicators/smt/monitor';

type Watch = SmtRules & {primary_symbol:string; comparison_symbol:string; timeframe:Timeframe};
type MonitorStatus = {
  configuration: Watch | null;
  last_poll_at?: number;
  error?: string | null;
  coverage?: SmtCoverage;
  latest_alert?: SmtEvent | null;
  latest_correction?: {source_correction:{observed_at:number; changes:unknown[]}} | null;
};

export function SmtMonitor({watch, strict}: {watch?:Watch; strict?:StrictSmtContext}) {
  const [status,setStatus] = useState<MonitorStatus>();
  const [error,setError] = useState('');
  const [saving,setSaving] = useState(false);
  const [refresh,setRefresh] = useState(0);
  const [mode,setMode] = useState<'legacy'|'strict'>('legacy');
  const statusSequence = useRef(0);

  useEffect(() => {
    let active = true;
    let pollController: AbortController | undefined;
    async function load() {
      if (document.hidden) return;
      pollController?.abort();
      const current = new AbortController();
      pollController = current;
      const sequence = ++statusSequence.current;
      const isCurrent = () => active && !current.signal.aborted && sequence === statusSequence.current;
      try {
        const response = await fetch(endpoint,{signal:current.signal});
        if (!response.ok) throw new Error('Background SMT status unavailable');
        const data:MonitorStatus = await response.json();
        if (isCurrent()) setStatus(data);
      } catch {
        if (isCurrent()) setStatus(undefined);
      }
    }
    const onVisibility = () => {if (!document.hidden) void load();};
    void load();
    const timer = window.setInterval(load,5000);
    document.addEventListener('visibilitychange',onVisibility);
    return () => {active=false; pollController?.abort(); window.clearInterval(timer); document.removeEventListener('visibilitychange',onVisibility);};
  },[refresh]);

  async function save(config:Watch, enabled:boolean) {
    setSaving(true);
    setError('');
    try {
      const response = await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...config,enabled})});
      if (!response.ok) throw new Error('Could not update background SMT monitoring');
      statusSequence.current++;
      setStatus({configuration:enabled ? config : null});
      setRefresh(previous => previous+1);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Background SMT settings unavailable');
    } finally {
      setSaving(false);
    }
  }

  const active = status?.configuration;
  const displayedWatch = active ?? watch;
  const coverageNotice = smtCoverageNotice(status?.coverage);
  const matches = watch && active && watch.relationship === active.relationship && (Object.keys(watch) as (keyof Watch)[]).every(key => watch[key] === active[key]);
  if (!watch && !active && !strict) return null;
  return <details>
    <summary>{strict ? 'SMT monitor' : 'Background SMT'}</summary>
    {strict && <label>SMT evidence mode <SelectControl value={mode}
      onChange={event => setMode(event.target.value === 'strict' ? 'strict' : 'legacy')}>
      <option value="legacy">Legacy research SMT</option>
      <option value="strict">Strict causal SMT</option>
    </SelectControl></label>}
    {mode === 'strict' && strict ? <StrictSmtEvidence context={strict}/> : <div className="smt-rules smt-monitor-body">
      <small role="status">{error || status?.error || coverageNotice || (active
        ? status?.last_poll_at ? 'Polling' : 'Starting'
        : status ? 'Monitoring off' : 'Checking monitor status…')}</small>
      {displayedWatch && <dl className="smt-rule-inputs smt-monitor-values">
        <div><dt>{active ? 'Monitored chart' : 'Current chart'}</dt>
          <dd>{displayedWatch.primary_symbol} / {displayedWatch.comparison_symbol} · {displayedWatch.timeframe}</dd></div>
        <div><dt>Comparison mode</dt><dd>{displayedWatch.relationship ? comparisonLabels[displayedWatch.relationship] : 'Auto'}</dd></div>
        <div><dt>Swing width</dt><dd>{displayedWatch.period}</dd></div>
        <div><dt>UTC match (bars)</dt><dd>{displayedWatch.alignment_bars}</dd></div>
        <div><dt>Tolerance (bps)</dt><dd>{displayedWatch.tolerance_bps}</dd></div>
        <div><dt>Confirmation bars</dt><dd>{displayedWatch.confirmation_bars}</dd></div>
      </dl>}
      {(active || watch) && <div className="smt-monitor-actions">
      {watch && !matches && <button type="button" className="small-tool" disabled={saving || !status}
        onClick={()=>void save(watch,true)}>{active?'Use current chart and rules':'Start monitoring'}</button>}
      {active && <button type="button" className="small-tool" disabled={saving} onClick={()=>void save(active,false)}>Stop monitoring</button>}
      </div>}
      {status?.latest_alert?.confirmed_at && <small>{coverageNotice ? 'Saved SMT_CONFIRMED' : 'SMT_CONFIRMED'} · {status.latest_alert.direction} · {smtTime(status.latest_alert,status.latest_alert.confirmed_at)}</small>}
      {status?.latest_correction && <small>SMT_SOURCE_CORRECTED · {new Date(status.latest_correction.source_correction.observed_at*1000).toISOString()} · {status.latest_correction.source_correction.changes.length} changed observations</small>}
    </div>}
  </details>;
}
