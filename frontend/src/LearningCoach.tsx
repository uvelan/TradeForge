import { ChartPractice } from './RecordingReview';
import { useEffect, useRef, useState } from 'react';
import { api } from './api';
import { Card, Notice, SectionTitle } from './components';
import { useData } from './useResearchData';
import './learningCoach.css';

const root = '/learning/coach';
type Skill = {
  skill: string;
  revision: number;
  title: string;
  objective: string;
  evidence: string;
  choices: string[];
  prompt_id: string;
  level: number;
  due: number | null;
  correct: number;
  recent: { attempts: number; misses: number; high_confidence_errors: number; miss_streak: number; last_miss: string | null };
  ready: boolean;
};
type Course = { skills: Skill[]; recommended: string; reviews: { journal_id: string; note: string }[] };
type Result = {
  revision: number;
  submitted: number;
  correct: boolean;
  picked: string;
  expected: string;
  feedback: string;
  reasoning: string;
  confidence: string;
  review: string | null;
  due: number;
  level: number;
  journal_id: string;
  prompt: Pick<Skill, 'skill' | 'prompt_id' | 'title' | 'evidence' | 'choices' | 'revision' | 'objective'>;
};
type Props = { saved: () => void; openJournal: (id: string) => Promise<void> };
const date = (stamp: number) => new Date(stamp).toISOString().slice(0, 16).replace('T', ' ') + ' UTC';

function Listen({ text }: { text: string }) {
  const [voice, set] = useState<SpeechSynthesisVoice>();
  useEffect(() => {
    const audio = window.speechSynthesis;
    if (!audio) return;
    const load = () => set(audio.getVoices().find((v) => v.localService && /^en([-_]|$)/i.test(v.lang)));
    load();
    audio.addEventListener('voiceschanged', load);
    return () => {
      audio.removeEventListener('voiceschanged', load);
      audio.cancel();
    };
  }, [text]);
  if (!voice) return null;
  return (
    <div className="coach-actions">
      <button
        type="button"
        className="text-button"
        onClick={() => {
          const utterance = new SpeechSynthesisUtterance(text);
          utterance.voice = voice;
          speechSynthesis.cancel();
          speechSynthesis.speak(utterance);
        }}
      >
        Listen locally
      </button>
      <button type="button" className="text-button" onClick={() => speechSynthesis.cancel()}>
        Stop audio
      </button>
    </div>
  );
}

function Receipt({ result: r, openJournal }: Pick<Props, 'openJournal'> & { result: Result }) {
  const [error, fail] = useState('');
  return (
    <div className="coach-receipt">
      <strong>
        {r.correct ? 'Correct choice' : 'Revisit this step'} · {r.expected}
      </strong>
      <p>{r.feedback}</p>
      <p>
        Recorded choice · {r.picked} · {r.confidence.toLowerCase()} confidence
      </p>
      <p>{r.reasoning}</p>
      <p>
        Review due {date(r.due)} · level {r.level}/5
      </p>
      <div className="coach-actions">
        {[r.journal_id, r.review].map(
          (id) =>
            id && (
              <button
                type="button"
                key={id}
                className="text-button"
                onClick={() => void openJournal(id).catch((e) => fail(e.message))}
              >
                Open {id}
              </button>
            ),
        )}
      </div>
      {error && <Notice tone="red">{error}</Notice>}
    </div>
  );
}

function Exercise({
  card,
  reviews,
  submit,
  refresh,
}: {
  card: Skill;
  reviews: Course['reviews'];
  submit: (r: Result) => void;
  refresh: () => void;
}) {
  const [choice, pick] = useState(''),
    [reason, write] = useState(''),
    [review, link] = useState('');
  const [confidence, rate] = useState('MEDIUM');
  const [busy, lock] = useState(false),
    [error, fail] = useState('');
  const attempt = useRef({ body: '', request_id: '' });
  async function answer() {
    const data = {
      prompt_id: card.prompt_id,
      revision: card.revision,
      choice,
      reasoning: reason.trim(),
      confidence,
      review: review || null,
    };
    const body = JSON.stringify(data);
    if (attempt.current.body !== body) attempt.current = { body, request_id: crypto.randomUUID() };
    lock(true);
    fail('');
    try {
      submit(
        await api.post<Result>(root + '/' + card.skill + '/attempts', {
          ...data,
          request_id: attempt.current.request_id,
        }),
      );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <fieldset disabled={busy}>
      <legend>{card.title}</legend>
      <p>{card.objective}</p>
      <div className="coach-prompt">{card.evidence}</div>
      <Listen text={[card.objective, card.evidence, ...card.choices].join('. ')} />
      {card.choices.map((label, i) => (
        <label key={label} className="coach-choice">
          <input
            type="radio"
            name="coach-choice"
            checked={choice === 'AB'[i]}
            onChange={() => pick('AB'[i])}
          />
          {label}
        </label>
      ))}
      <label>
        Explain your choice
        <textarea
          rows={3}
          value={reason}
          maxLength={1000}
          onChange={(e) => write(e.target.value)}
          placeholder="Which observation supports your choice? What would invalidate it?"
        />
      </label>
      <div className="coach-actions">
        <label>
          Confidence
          <select value={confidence} onChange={(e) => rate(e.target.value)}>
            <option value="LOW">Low</option>
            <option value="MEDIUM">Medium</option>
            <option value="HIGH">High</option>
          </select>
        </label>
        {reviews.length > 0 && (
          <label>
            Link a forward deviation
            <select value={review} onChange={(e) => link(e.target.value)}>
              <option value="">No link</option>
              {reviews.map((r) => (
                <option key={r.journal_id} value={r.journal_id}>
                  {r.journal_id} · {r.note.slice(0, 55)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <p>Only the choice is graded. Your reasoning and confidence go into the journal.</p>
      <button
        type="button"
        className="btn btn-primary"
        disabled={!choice || reason.trim().length < 10}
        onClick={() => void answer()}
      >
        Save and check answer
      </button>
      {error && (
        <>
          <Notice tone="red">{error}</Notice>
          <button type="button" className="text-button" onClick={refresh}>
            Reload exercise
          </button>
        </>
      )}
    </fieldset>
  );
}

function History({ card, openJournal }: { card: Skill } & Pick<Props, 'openJournal'>) {
  const [before, page] = useState(0);
  const history = useData<Result[]>(
    root + '/' + card.skill + '/history' + (before ? '?before=' + before : ''),
    card.revision,
  );
  return (
    <details>
      <summary>Attempt history · {card.revision}</summary>
      {history?.error && <Notice tone="red">{history.error}</Notice>}
      {history?.data?.map((r) => (
        <details key={r.journal_id}>
          <summary>
            {date(r.submitted)} · {r.correct ? 'Correct' : 'Missed'} · {r.journal_id}
          </summary>
          <p>{r.prompt.evidence}</p>
          <Receipt result={r} openJournal={openJournal} />
        </details>
      ))}
      {before > 0 && (
        <button className="text-button" onClick={() => page(0)}>
          Latest attempts
        </button>
      )}
      {history?.data?.length === 10 && history.data[9].revision > 1 && (
        <button className="text-button" onClick={() => page(history.data![9].revision)}>
          Earlier attempts
        </button>
      )}
    </details>
  );
}

function CourseView({ saved, openJournal }: Props) {
  const [epoch, refresh] = useState(0);
  const [journalError, setJournalError] = useState('');
  const data = useData<Course>(root, epoch);
  const [selection, choose] = useState(''),
    [result, show] = useState<Result>();
  if (data?.error) return <Notice tone="red">{data.error}</Notice>;
  if (!data?.data) return <p role="status">Loading objectives…</p>;
  const { skills, recommended, reviews } = data.data;
  const card = skills.find((s) => s.skill === (selection || recommended)) ?? skills[0];
  const change = (id: string) => {
    show(undefined);
    setJournalError('');
    choose(id);
  };
  const update = () => refresh((v) => v + 1);
  const current = result && card.revision >= result.revision;
  return (
    <>
      <p>
        {skills.filter((s) => s.revision).length} of {skills.length} started ·{' '}
        {skills.filter((s) => s.revision && s.ready).length} due · {skills.filter((s) => s.level >= 3).length}{' '}
        at level 3 or higher
      </p>
      <p>
        Due topics with consecutive misses come first, then high-confidence errors.
          First correct answer schedules tomorrow. Later reviews use 3, 7, 14 and 30 days. Early practice cannot
        advance a level. A miss schedules a retry in ten minutes.
      </p>
      <div className="coach-grid">
        <div className="coach-steps">
          {skills.map((s, i) => (
            <button
              key={s.skill}
              disabled={!!result && !current}
              aria-pressed={s.skill === card.skill}
              onClick={() => change(s.skill)}
            >
              <span>
                {i + 1}. {s.title.split(' · ')[0]}
              </span>
              <small>{s.revision ? (s.ready ? 'Due' : 'Level ' + s.level) : 'New'}</small>
            </button>
          ))}
        </div>
        <div>
          {result ? (
            <>
              <p>{result.prompt.evidence}</p>
              <Receipt result={result} openJournal={openJournal} />
              <div className="coach-actions">
                <button className="btn btn-primary" disabled={!current} onClick={() => change(recommended)}>
                  Next objective
                </button>
                <button className="text-button" disabled={!current} onClick={() => change(card.skill)}>
                  Practice again
                </button>
              </div>
            </>
          ) : (
            <Exercise
              key={card.prompt_id}
              card={card}
              reviews={reviews}
              refresh={update}
              submit={(r) => {
                choose(card.skill);
                show(r);
                update();
                saved();
              }}
            />
          )}
          {card.revision > 0 && (
            <>
              <p>
                {card.correct} correct across {card.revision} attempts ·{' '}
                {card.ready ? 'Review due' : date(card.due!)}
              </p>
              <p>
                Last {card.recent.attempts} attempts · {card.recent.misses} missed ·{' '}
                {card.recent.high_confidence_errors} missed with high confidence · {card.recent.miss_streak} consecutive misses
              </p>
              {card.recent.last_miss && (
                <button className="text-button" onClick={() => void openJournal(card.recent.last_miss!).catch((e) => setJournalError(e.message))}>
                  Review last mistake
                </button>
              )}
              {journalError && <Notice tone="red">{journalError}</Notice>}
              <History key={card.prompt_id} card={card} openJournal={openJournal} />
            </>
          )}
        </div>
      </div>
      <a className="text-button" href="?practice">
        Practice a historical decision
      </a>
    </>
  );
}

export default function LearningCoach(props: Props) {
  const [open, toggle] = useState(false);
  const [chart, practice] = useState(false);
  return (
    <Card>
      <div className="learning-coach">
        <SectionTitle eyebrow="Learn · Synthetic exercises" title="Learning coach" />
        <button
          type="button"
          className="btn btn-secondary"
          aria-expanded={open}
          onClick={() => toggle(!open)}
        >
          {open ? 'Close coach' : 'Open coach'}
        </button>
        <button className="btn btn-secondary" aria-expanded={chart} onClick={() => practice(!chart)}>
          {chart ? 'Close recorded drill' : 'Recorded chart drill'}
        </button>
        {chart && <ChartPractice {...props} />}
        {open && <CourseView {...props} />}
      </div>
    </Card>
  );
}
