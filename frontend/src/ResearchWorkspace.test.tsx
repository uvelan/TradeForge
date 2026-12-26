import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ExecutionChart } from './ResearchWorkspace';

describe('synthetic execution journal chart', () => {
  const fill = (price_paise: number, at_ms: number) => ({
    at_ms, price_paise, quantity: 1, side: 'BUY', fees_paise: {},
  });

  it('scales the full price range into the visible SVG', () => {
    const html = renderToStaticMarkup(<ExecutionChart fills={[
      fill(10000, 1700000000000), fill(10100, 1700000060000), fill(10200, 1700000120000),
    ]} />);
    expect(html).toContain('points="16,72 160,45 304,18"');
  });

  it('keeps flat and single-fill charts finite and visible', () => {
    expect(renderToStaticMarkup(<ExecutionChart fills={[fill(10000, 1700000000000)]} />)).toContain('points="16,72"');
    expect(renderToStaticMarkup(<ExecutionChart fills={[fill(10000, 1700000000000), fill(10000, 1700000060000)]} />)).toContain('points="16,72 304,72"');
  });
});
