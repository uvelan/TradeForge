import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ResearchPractice, type Prompt, type Reveal } from './ResearchPractice';

const samplePrompt: Prompt = {
  id: 'syn-1',
  context: 'Synthetic range with incomplete volume.',
  cutoff: 120000,
  missing: ['liquidity'],
  bars: [
    [0, 1000, 1020, 990, 1010, 50],
    [60000, 1010, 1040, 1005, 1030, 60],
    [120000, 1030, 1150, 1025, 1140, 90], // past cutoff
  ],
};

describe('ResearchPractice SSR', () => {
  it('renders blind state without revealing future bars or outcome fields', () => {
    const html = renderToStaticMarkup(
      <ResearchPractice prompt={samplePrompt} onAnswer={() => {}} busy={false} />
    );
    expect(html).toContain('data-state="blind"');
    expect(html).toContain('blind close chart (2 bars)');
    expect(html).not.toContain('11.40');
    expect(html).not.toContain('type="hidden"');
    expect(html).not.toContain('Outcome ·');
    expect(html).not.toContain('Next ·');
  });

  it('reveals correct abstention', () => {
    const reveal: Reveal = {
      answer: { side: 'ABSTAIN', trigger: 'wait', invalidation: 'close>1050', risk: 0, cost: 0 },
      bars: samplePrompt.bars,
      net: null,
      score: 100,
      feedback: ['Correct abstention given missing liquidity.'],
      next: 'Proceed to syn-2',
    };
    const html = renderToStaticMarkup(
      <ResearchPractice prompt={samplePrompt} reveal={reveal} onAnswer={() => {}} busy={false} />
    );
    expect(html).toContain('data-state="revealed"');
    expect(html).toContain('revealed close chart (3 bars)');
    expect(html).toContain('Outcome · N/A | Score · 100');
    expect(html).toContain('Correct abstention given missing liquidity.');
    expect(html).toContain('Next · Proceed to syn-2');
  });

  it('penalizes profitable rule violation', () => {
    const reveal: Reveal = {
      answer: { side: 'BUY', trigger: 'guess', invalidation: '', risk: 500, cost: 20 },
      bars: samplePrompt.bars,
      net: 110,
      score: 20,
      feedback: ['Profitable violation · traded without invalidation and missing data.'],
      next: 'Review discipline checklist',
    };
    const html = renderToStaticMarkup(
      <ResearchPractice prompt={samplePrompt} reveal={reveal} onAnswer={() => {}} busy={false} />
    );
    expect(html).toContain('data-state="revealed"');
    expect(html).toContain('Outcome · ₹1.10 | Score · 20');
    expect(html).toContain('Profitable violation');
    expect(html).toContain('Review discipline checklist');
  });
});
