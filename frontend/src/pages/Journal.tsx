import { useCallback, useEffect, useState } from 'react';
import { BookOpen, Download, Plus } from 'lucide-react';
import { api } from '../api';
import { Badge, Card, Empty, Notice, SectionTitle, Select, Success, TextArea, TextField } from '../components';
import { SearchInput, SelectControl } from '../FormControls';
import LearningCoach from '../LearningCoach';
import LearningDrill from '../LearningDrill';
import { MethodLibrary } from '../MethodLibrary';
import { MidnightJournalLink } from '../MidnightReplay';
import { JournalPaper } from '../PlanPaper';
import { signalSummary, type SignalRecord } from '../SignalExplorer';
import { ReopenCapture, SnapshotDetails, useCaptureSelection, type DecisionLocation } from '../SnapshotDetails';
import { DecisionTags } from '../TerminalSurface';
import { useTimestampFormat } from '../timezone';
import type { JournalContext, JournalEntry, SignalReference } from '../types';
import { PageHeading } from './shared';

export default function Journal({
  refresh,
  incoming,
  clearLink,
  openSignal,
  initialEntry,
  initialContext,
  openPlan,
  onReturn,
}: {
  onReturn: (location: DecisionLocation) => void;
  refresh: () => void;
  incoming?: SignalRecord;
  initialEntry?: JournalEntry;
  initialContext?: JournalContext;
  clearLink: () => void;
  openPlan: (id: string, version: number) => void;
  openSignal: (reference: SignalReference) => Promise<void>;
}) {
  const selection = useCaptureSelection(onReturn);
  const formatDate = useTimestampFormat();
  const [filters, setFilters] = useState({ instrument: '', session: '', setup: '', decision: '', category: '', q: '' });
  const [history, setHistory] = useState<string[]>([]);
  const [refreshCount, setRefreshCount] = useState(0);
  const load = useCallback(() => setRefreshCount(n => n + 1), []);
  const changeFilter = (k: keyof typeof filters, v: string) => {
    setHistory([]);
    setFilters({ ...filters, [k]: v });
  };
  const filterLabels = {
    instrument: 'Pair',
    session: 'Session',
    setup: 'Setup',
    kind: 'Decision',
    category: 'Filter by category',
  };
  type Facet = keyof typeof filterLabels;
  type Page = {
    items: JournalEntry[];
    matching: number;
    total: number;
    next_cursor: string | null;
    choices: Record<Facet, string[]>;
    choice_after: Record<Facet, string | null>;
  };
  const params = new URLSearchParams(Object.entries(filters).filter(([, v]) => v));
  if (history.length) params.set('cursor', history[history.length - 1]);
  const query = params.toString();
  const requestKey = JSON.stringify([query, refreshCount]);
  const [loaded, setLoaded] = useState<{ key: string; page: Page }>();
  const page = loaded?.key === requestKey ? loaded.page : undefined;
  const [failed, setFailed] = useState<{ key: string; message: string }>();
  const listError = failed?.key === requestKey ? failed.message : '';
  const [extras, setExtras] = useState<Partial<Record<Facet, { items: string[]; next: string | null }>>>({});
  const [optionsError, setOptionsError] = useState('');
  const [loadingFacet, setLoadingFacet] = useState<Facet>();
  useEffect(() => {
    let active = true;
    setFailed(undefined);
    api
      .get<Page>('/journal/page?' + query)
      .then(value => {
        if (active) setLoaded({ key: requestKey, page: value });
      })
      .catch(reason => {
        if (active) setFailed({ key: requestKey, message: reason.message });
      });
    return () => {
      active = false;
    };
  }, [query, requestKey]);
  async function moreChoices(k: Facet, after: string) {
    setLoadingFacet(k);
    setOptionsError('');
    try {
      const next = await api.get<{ items: string[]; next: string | null }>(
        '/journal/choices?' + new URLSearchParams({ field: k, after }),
      );
      setExtras(current => ({
        ...current,
        [k]: { items: [...new Set([...(current[k]?.items ?? []), ...next.items])], next: next.next },
      }));
    } catch (reason) {
      setOptionsError((reason as Error).message);
    } finally {
      setLoadingFacet(undefined);
    }
  }

  const [tags, setTags] = useState('');
  const [revisionEntry, setRevisionEntry] = useState<JournalEntry>();
  useEffect(() => setRevisionEntry(undefined), [initialContext]);
  const [focusEntry, setFocusEntry] = useState(initialEntry);
  useEffect(() => setFocusEntry(initialEntry), [initialEntry]);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [kind, setKind] = useState(incoming || initialContext?.snapshot_id ? 'CHART' : 'T');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  async function add() {
    setBusy(true);
    setError('');
    try {
      const e = await api.addJournal(
        kind,
        title,
        content,
        revisionEntry?.signal_reference ?? (incoming ? { event_key: incoming.event_key, status: incoming.status } : undefined),
        {
          snapshot_id: revisionEntry?.snapshot_id ?? initialContext?.snapshot_id,
          plan_reference: revisionEntry?.plan_reference ?? initialContext?.plan_reference,
          supersedes: revisionEntry?.id,
          tags: tags
            .split(',')
            .map(tag => tag.trim())
            .filter(Boolean),
        },
      );
      setMessage(`${e.id} appended to Master Journal`);
      setTitle('');
      setContent('');
      setTags('');
      setRevisionEntry(undefined);
      clearLink();
      await load();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeading
        title="Master Learning Journal"
        daily="archive"
        action={
          <>
            <a className="btn btn-outline" href="?practice">
              Review a historical decision
            </a>
            <a href="/research/api/journal/download" className="btn btn-secondary">
              <Download size={16} /> Export Markdown
            </a>
          </>
        }
      />
      <MethodLibrary />
      <div className="two-column journal-layout">
        <Card>
          <SectionTitle eyebrow="CAPTURE KNOWLEDGE" title={revisionEntry ? 'Revision of ' + revisionEntry.id : 'New journal entry'} />
          {revisionEntry && (
            <button
              className="text-button"
              onClick={() => {
                setRevisionEntry(undefined);
                setTitle('');
                setContent('');
                setTags('');
              }}
            >
              Cancel revision
            </button>
          )}
          {initialContext?.plan_reference && (
            <p>
              Linked plan {initialContext.plan_reference.trade_id} · v{initialContext.plan_reference.version}
            </p>
          )}
          {initialContext?.snapshot_id && <SnapshotDetails id={initialContext.snapshot_id} />}
          {initialContext?.snapshot_id && (
            <p>
              <a
                href={`/research/api/chart-snapshots/${encodeURIComponent(initialContext.snapshot_id)}/image`}
                target="_blank"
                rel="noreferrer"
              >
                Open attached chart capture
              </a>
            </p>
          )}
          {incoming && (
            <p>
              {signalSummary(incoming)}{' '}
              <button className="text-button" onClick={clearLink}>
                Remove signal link
              </button>
            </p>
          )}
          <label className="field">
            <span>Entry category</span>
            <Select value={kind} onChange={setKind} options={['T', 'Q', 'CHART', 'RM', 'M', 'R']} />
          </label>
          <TextField label="Title" value={title} onChange={setTitle} placeholder="What did you learn?" />
          <TextField label="Tags (comma separated)" value={tags} onChange={setTags} />
          <DecisionTags value={tags.split(',').map(t => t.trim()).filter(Boolean)} onChange={t => setTags(t.join(', '))} />
          <TextArea
            label="Observation / explanation"
            value={content}
            onChange={setContent}
            placeholder="Record the evidence, uncertainty, and what changed in your thinking."
            rows={7}
          />
          <button
            className="btn btn-primary full"
            disabled={busy || title.trim().length < 2 || content.trim().length < 5}
            onClick={() => void add()}
          >
            <Plus size={17} /> Append to journal
          </button>
          {message && <Success>{message}</Success>}
          {error && <Notice tone="red">{error}</Notice>}
        </Card>
        <Card>
          {focusEntry && (
            <div className="data-trust">
              <h3>
                {focusEntry.id} · {focusEntry.title}
              </h3>
              <p>
                <MidnightJournalLink value={focusEntry.content} />
              </p>
              <button className="text-button" onClick={() => setFocusEntry(undefined)}>
                Close selected entry
              </button>
            </div>
          )}
          <div className="research-controls">
            {(Object.keys(filterLabels) as Facet[]).map(k => {
              const field = k === 'kind' ? 'decision' : k;
              const values = new Set([...(loaded?.page.choices[k] ?? []), ...(extras[k]?.items ?? [])]);
              if (filters[field]) values.add(filters[field]);
              const after = extras[k] ? extras[k]?.next : page?.choice_after[k];
              return (
                <span key={k}>
                  <label>
                    {filterLabels[k]}
                    <SelectControl aria-label={filterLabels[k]} value={filters[field]} onChange={e => changeFilter(field, e.target.value)}>
                      <option value="">All</option>
                      {[...values].map(v => (
                        <option key={v}>{v}</option>
                      ))}
                    </SelectControl>
                  </label>
                  {after && (
                    <button disabled={Boolean(loadingFacet)} className="small-tool" onClick={() => void moreChoices(k, after)}>
                      More {filterLabels[k].toLowerCase()} choices
                    </button>
                  )}
                </span>
              );
            })}
            <SearchInput
              label="Search journal"
              type="text"
              placeholder="Search journal…"
              value={filters.q}
              maxLength={256}
              onValueChange={value => changeFilter('q', value)}
            />
            {optionsError && <span role="alert">{optionsError}</span>}
          </div>
          <SectionTitle
            eyebrow="CUMULATIVE TIMELINE"
            title="Learning history"
            action={page && <Badge tone="neutral">{page.matching} of {page.total} entries</Badge>}
          />
          {listError ? (
            <p role="alert">
              {listError} <button onClick={load}>Retry journal</button>
            </p>
          ) : (
            !page && <p role="status">Loading journal…</p>
          )}
          {(history.length > 0 || page?.next_cursor) && (
            <nav aria-label="Journal pages">
              <button disabled={!history.length} onClick={() => setHistory(h => h.slice(0, -1))}>
                Previous page
              </button>
              <span> Page {history.length + 1} </span>
              <button disabled={!page?.next_cursor} onClick={() => page?.next_cursor && setHistory([...history, page.next_cursor])}>
                Next page
              </button>
            </nav>
          )}
          <div className="journal-feed">
            {page?.items.map(e => (
              <div className="journal-item" key={e.id}>
                <div className="journal-rail">
                  <div className="journal-dot" />
                </div>
                <div>
                  <span className="mono tag-id">{e.id}</span>
                  <h4>{e.title}</h4>
                  <p>
                    <MidnightJournalLink value={e.content} />
                  </p>
                  {e.decision_summary && (
                    <p>
                      {[
                        e.decision_summary.kind,
                        e.decision_summary.instrument,
                        e.decision_summary.setup,
                        e.decision_summary.session,
                        e.decision_summary.source,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                      {e.decision_summary.cutoff != null && ' · Decision cutoff ' + formatDate(e.decision_summary.cutoff * 1000)}
                    </p>
                  )}
                  {e.decision_summary?.can_reopen && e.snapshot_id && <ReopenCapture id={e.snapshot_id} selection={selection} />}
                  {e.tags?.length ? <small>{e.tags.join(' · ')}</small> : null}
                  {e.supersedes && <small>Supersedes {e.supersedes}</small>}
                  {e.plan_reference && (
                    <button className="text-button" onClick={() => openPlan(e.plan_reference!.trade_id, e.plan_reference!.version)}>
                      Open linked plan v{e.plan_reference.version}
                    </button>
                  )}
                  {e.plan_reference && <JournalPaper trade={e.plan_reference.trade_id} version={e.plan_reference.version} />}
                  {e.snapshot_id && <SnapshotDetails id={e.snapshot_id} selection={selection} />}
                  {e.snapshot_id && (
                    <a
                      className="text-button"
                      href={`/research/api/chart-snapshots/${encodeURIComponent(e.snapshot_id)}/image`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open chart capture
                    </a>
                  )}
                  {!e.is_superseded && (
                    <button
                      className="text-button"
                      onClick={() => {
                        setRevisionEntry(e);
                        setKind(e.kind);
                        setTitle(e.title);
                        setContent(e.content);
                        setTags(e.tags?.join(', ') ?? '');
                      }}
                    >
                      Revise entry
                    </button>
                  )}
                  {e.signal_reference && (
                    <button
                      className="text-button"
                      onClick={() => void openSignal(e.signal_reference!).catch(reason => setError(reason.message))}
                    >
                      Open linked signal revision
                    </button>
                  )}
                  <small>{formatDate(e.created_at)}</small>
                </div>
              </div>
            ))}
            {page && page.total > 0 && !page.items.length && <p role="status">No entries match these filters.</p>}
            {page?.total === 0 && (
              <Empty
                icon={<BookOpen />}
                title="Build your knowledge base"
                body="Start a topic (T) or a question (Q); every entry receives a stable ID."
              />
            )}
          </div>
        </Card>
      </div>
      <div className="workspace-stack journal-practice">
        <LearningDrill
          saved={() => {
            void load();
            refresh();
          }}
          openJournal={async id => {
            setFocusEntry(await api.get<JournalEntry>('/journal/entries/' + encodeURIComponent(id)));
          }}
        />
        <LearningCoach
          saved={() => {
            void load();
            refresh();
          }}
          openJournal={async id => {
            setFocusEntry(await api.get<JournalEntry>('/journal/entries/' + encodeURIComponent(id)));
          }}
        />
      </div>
    </>
  );
}
