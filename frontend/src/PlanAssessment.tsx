import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from './api';
import { Notice } from './components';
import type { Plan } from './types';

type Report = {
  checks: { name: string; passed: boolean; action: string }[];
  matches: number;
  wins: number;
  mean_r: string | null;
  break_even_pct: string;
  feedback: string[];
  history: { trade_id: string; version: number; recorded: string; r: string }[];
  cutoff: string;
  digest: string;
  sizing: { illustrative_lots: string; illustrative_risk_usd: string; reward_risk: string };
};
export function PlanAssessment({ plan }: { plan: Plan }) {
  const planKey = useMemo(() => JSON.stringify(plan), [plan]);
  const [assessed, show] = useState<{ planKey: string; report: Report }>(),
    [hadAssessment, markAssessed] = useState(false),
    [error, fail] = useState(''),
    [busy, lock] = useState(false);
  const requestRef = useRef<{ generation: number; controller: AbortController | null }>({
    generation: 0,
    controller: null,
  });

  useEffect(() => {
    const req = requestRef.current;
    req.generation++;
    req.controller?.abort();
    req.controller = null;
    lock(false);
    fail('');
    show(current => (current && current.planKey !== planKey ? undefined : current));
  }, [planKey]);

  useEffect(() => {
    const req = requestRef.current;
    return () => {
      req.generation++;
      req.controller?.abort();
      req.controller = null;
    };
  }, []);

  async function evaluate() {
    const req = requestRef.current;
    req.controller?.abort();
    const generation = ++req.generation;
    const controller = new AbortController();
    req.controller = controller;
    const requestKey = planKey;
    lock(true);
    show(undefined);
    fail('');
    try {
      const result = await api.post<Report>('/risk/assess', plan, { signal: controller.signal });
      if (generation !== req.generation || controller.signal.aborted) return;
      markAssessed(true);
      show({ planKey: requestKey, report: result });
    } catch (e) {
      if (generation !== req.generation || controller.signal.aborted) return;
      fail((e as Error).message);
    } finally {
      if (generation === req.generation) {
        req.controller = null;
        lock(false);
      }
    }
  }

  const report = assessed?.planKey === planKey ? assessed.report : undefined;
  const staleNotice = hadAssessment && !report && !busy && !error;

  return (
    <section className="tf-review" aria-label="Draft assessment">
      <button type="button" className="small-tool" disabled={busy} onClick={() => void evaluate()}>
        {busy ? 'Checking evidence…' : 'Assess draft and compare history'}
      </button>
      {staleNotice && (
        <p role="status">Plan changed since the last assessment. Assess again to refresh.</p>
      )}
      {error && <Notice tone="red">{error}</Notice>}
      {report && (
        <>
          <h3>
            Process checks · {report.checks.filter((c) => c.passed).length}/{report.checks.length}
          </h3>
          {report.checks.map((c) => (
            <p key={c.name}>
              <strong>{c.name}</strong> · {c.passed ? 'Met' : c.action}
            </p>
          ))}
          <p>
            Illustrative size {report.sizing.illustrative_lots} lots · risk $
            {report.sizing.illustrative_risk_usd} · {report.sizing.reward_risk} R target · gross break-even{' '}
            {report.break_even_pct}% before costs.
          </p>
          <h3>Earlier journal outcomes</h3>
          <p>
            {report.matches} matches · {report.wins} wins · mean{' '}
            {report.mean_r === null ? 'unavailable' : report.mean_r + ' R'}
          </p>
          <p>
            Same model, symbol, direction, timeframe and session among the last 500 manual outcomes before{' '}
            {report.cutoff}. Self-reported results only.
          </p>
          {report.feedback.map((t) => (
            <p key={t}>{t}</p>
          ))}
          <details>
            <summary>Review evidence</summary>
            {report.history.map((t) => (
              <p key={t.trade_id}>
                {t.trade_id} v{t.version} · {t.recorded} · {t.r} R
              </p>
            ))}
            <small>{report.digest}</small>
          </details>
          <p>Local rule checks only. They do not validate your reasoning or authorize execution.</p>
        </>
      )}
    </section>
  );
}
