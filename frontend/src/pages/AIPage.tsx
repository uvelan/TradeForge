import { useCallback, useEffect, useState } from 'react';
import { ArrowRight, BrainCircuit, CheckCircle2, CloudOff, Download, FolderOpen, Upload } from 'lucide-react';
import { api, isSafeResearchApiUrl } from '../api';
import { Badge, Card, Empty, Notice, SectionTitle, Success } from '../components';
import { SelectControl, Textarea } from '../FormControls';
import { useTimestampFormat } from '../timezone';
import type { Package, Review, Trade } from '../types';
import { PageHeading } from './shared';

export default function AIPage({ refresh, initialTrade }: { refresh: () => void; initialTrade: string }) {
  const formatDate = useTimestampFormat();
  const [trades, setTrades] = useState<Trade[]>([]);
  const [packages, setPackages] = useState<Package[]>([]);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [chosen, setChosen] = useState(initialTrade);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState('');
  const [error, setError] = useState('');
  const selectedTrade = trades.find(trade => trade.id === chosen);
  const load = useCallback(async (selectFirst = false) => {
    const [eligible, history, assessments] = await Promise.all([api.preTradePlans(), api.packages(), api.reviews()]);
    setTrades(eligible);
    setPackages(history);
    setReviews(assessments);
    setChosen(previous =>
      eligible.some(trade => trade.id === previous) ? previous : selectFirst && !previous ? (eligible[0]?.id ?? '') : '',
    );
  }, []);
  useEffect(() => {
    void load(true).catch(e => setError(e.message));
  }, [load]);
  async function exportPackage() {
    if (!selectedTrade) return;
    setBusy(true);
    setError('');
    setResult('');
    try {
      const item = await api.createExport(selectedTrade.id, selectedTrade.version);
      if (isSafeResearchApiUrl(item.download_url)) {
        setResult(`Package ${item.package_id} created. Ready for download.`);
        window.open(item.download_url, '_blank', 'noopener,noreferrer');
      } else {
        setError(`Package ${item.package_id} was created, but its download URL was blocked for safety.`);
      }
      await load();
      refresh();
    } catch (e) {
      setError((e as Error).message);
      try {
        await load();
      } catch {
        setTrades([]);
        setChosen('');
      }
    } finally {
      setBusy(false);
    }
  }
  async function importResponse() {
    setBusy(true);
    setError('');
    try {
      JSON.parse(input);
      const review = await api.importReview(input);
      setResult(`Imported ${review.id} — ${review.verification}`);
      setInput('');
      await load();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const example = (p = packages[0], corrects?: string) => {
    if (!p) return;
    setInput(
      JSON.stringify(
        {
          schema_version: 1,
          ...(corrects ? { corrects_review_id: corrects } : {}),
          package_id: p.id,
          trade_decision_id: p.trade_id,
          plan_version: p.plan_version,
          review_type: 'PRE_TRADE',
          assessment: 'INSUFFICIENT_DATA',
          findings: [
            {
              summary: 'Sample observation only: verify spread and completed session structure.',
              evidence_refs: ['PLAN', 'RISK'],
              metric_refs: [],
            },
          ],
          evidence_refs: ['PLAN', 'RISK'],
          missing_evidence: ['Historical analog records'],
          contradictions: [],
          risk_concerns: [],
          suggested_actions: [],
          limitations: ['Free-text claims require manual verification.'],
        },
        null,
        2,
      ),
    );
  };
  return (
    <>
      <PageHeading
        title="AI Review Center"
        daily="archive"
        action={
          <Badge tone="blue">
            <CloudOff size={13} /> NO API REQUIRED
          </Badge>
        }
      />
      <div className="ai-feature">
        <div className="ai-feature-icon">
          <BrainCircuit size={28} />
        </div>
        <div>
          <p>
            Export a versioned plan for review, then import the response. Each package includes rationale, risk calculations and
            the review cutoff.
          </p>
        </div>
        <div className="ai-feature-path">
          <span>01 EXPORT</span>
          <ArrowRight size={15} />
          <span>02 REVIEW</span>
          <ArrowRight size={15} />
          <span>03 IMPORT</span>
        </div>
      </div>
      {error && <Notice tone="red">{error}</Notice>}
      {result && <Success>{result}</Success>}
      <div className="two-column">
        <Card>
          <SectionTitle eyebrow="STEP 01" title="Generate review package" />
          <p className="muted">Open plans without paper fills are eligible. Each export freezes the selected version.</p>
          <label className="field">
            <span>Trade decision</span>
            <div className="select-wrap">
              <SelectControl value={chosen} onChange={e => setChosen(e.target.value)}>
                <option value="">{trades.length ? 'Select trade plan' : 'No eligible trade plans'}</option>
                {trades.map(t => (
                  <option key={t.id} value={t.id}>
                    {t.id} · {t.symbol} {t.direction} · v{t.version}
                  </option>
                ))}
              </SelectControl>
            </div>
          </label>
          <div className="export-checks">
            <div>
              <CheckCircle2 size={17} /> Immutable plan snapshot
            </div>
            <div>
              <CheckCircle2 size={17} /> Local risk calculation
            </div>
            <div>
              <CheckCircle2 size={17} /> Cutoff-filtered event timeline
            </div>
            <div>
              <CheckCircle2 size={17} /> Versioned response template
            </div>
          </div>
          <button className="btn btn-primary full" disabled={!selectedTrade || busy} onClick={() => void exportPackage()}>
            <Download size={17} /> Generate & Download ZIP
          </button>
          <Notice tone="blue">
            Current exports include local plans and risk evidence. Historical analogs are not invented or automatically attached.
          </Notice>
        </Card>
        <Card>
          <SectionTitle eyebrow="STEP 02 + 03" title="Import frontier AI review" />
          <p className="muted">Upload the package manually to a chat AI. Paste its structured JSON response here.</p>
          <label className="field">
            <span>AI response (JSON)</span>
            <Textarea
              className="json-area"
              value={input}
              onChange={e => setInput(e.target.value)}
              placeholder={'{\n  "package_id": "PKG-...",\n  "assessment": "INSUFFICIENT_DATA",\n  "findings": []\n}'}
              rows={10}
            />
          </label>
          <div className="split-buttons">
            <button className="btn btn-outline" disabled={!packages.length} onClick={() => example()}>
              Load example template
            </button>
            <button className="btn btn-primary" disabled={!input.trim() || busy} onClick={() => void importResponse()}>
              <Upload size={16} /> Validate & Import
            </button>
          </div>
          <small className="muted">
            The importer checks IDs, schema and evidence references, but cannot independently verify free-text claims.
          </small>
        </Card>
      </div>
      <Card>
        <SectionTitle eyebrow="HISTORY" title="Review packages" />
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>PACKAGE</th>
                <th>TRADE DECISION</th>
                <th>PLAN</th>
                <th>CREATED</th>
                <th>ACTION</th>
              </tr>
            </thead>
            <tbody>
              {packages.map(p => (
                <tr key={p.id}>
                  <td className="mono">{p.id}</td>
                  <td className="mono">{p.trade_id}</td>
                  <td>v{p.plan_version}</td>
                  <td>{formatDate(p.created_at)}</td>
                  <td>
                    <a
                      className="text-button"
                      href={`/research/api/ai/packages/${encodeURIComponent(p.id)}/download`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <Download size={14} /> Download
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!packages.length && (
            <Empty
              icon={<FolderOpen />}
              title="No exported packages"
              body="Export your first trade plan to begin a versioned AI review thread."
            />
          )}
        </div>
      </Card>
      {reviews.length > 0 && (
        <Card>
          <SectionTitle eyebrow="REVIEW RESULTS" title="Imported assessments" />
          <div className="review-list">
            {reviews.map(r => (
              <div className="review-item" key={r.id}>
                <div>
                  <strong>{r.assessment}</strong>
                  <small>
                    {r.id} · {formatDate(r.created_at)}
                  </small>
                </div>
                <Badge tone="amber">CONTENT UNVERIFIED</Badge>
                {r.original_integrity === 'DUPLICATE_JSON_KEY' && (
                  <>
                    <strong>Ambiguous original · duplicate JSON key {r.duplicate_key}</strong>
                    <button
                      className="small-tool"
                      onClick={async () => {
                        if (r.recorded_package) {
                          try {
                            const p = await api.get<{ template: object }>(
                              '/ai/packages/' + encodeURIComponent(r.package_id) + '/recorded',
                            );
                            setInput(JSON.stringify({ ...p.template, corrects_review_id: r.id }, null, 2));
                          } catch (e) {
                            setError(String(e));
                          }
                        } else {
                          const p = packages.find(p => p.id === r.package_id);
                          if (p) example(p, r.id);
                        }
                      }}
                    >
                      Prepare linked correction
                    </button>
                  </>
                )}
                {r.corrects_review_id && <small>Corrects original {r.corrects_review_id}</small>}
                {!!r.recorded_package && (
                  <a
                    className="text-button"
                    href={`/research/api/ai/packages/${encodeURIComponent(r.package_id)}/recorded`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Frozen replay evidence
                  </a>
                )}
                {r.has_original && (
                  <a className="text-button" href={`/research/api/ai/reviews/${encodeURIComponent(r.id)}/original`}>
                    <Download size={14} /> Original JSON
                  </a>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}
    </>
  );
}
