import {useLayoutEffect, useRef} from 'react';

// Scroll only the tab row, preserving the page and chart viewport.
export function useActiveStrip<T extends HTMLElement>(active: string, selector: string) {
  const bar = useRef<T>(null);
  useLayoutEffect(() => {
    const strip = bar.current;
    if (!strip) return;
    const revealActive = () => {
      const selected = strip.querySelector(selector);
      if (!selected) return;
      const {left, right} = selected.getBoundingClientRect();
      const bounds = strip.getBoundingClientRect();
      if (left < bounds.left || right > bounds.right) {
        strip.scrollLeft += (left + right - bounds.left - bounds.right) / 2;
      }
    };
    const observer = new ResizeObserver(revealActive);
    observer.observe(strip);
    // A font swap can widen the tab list without resizing the scroll viewport.
    for (const child of strip.children) observer.observe(child);
    revealActive();
    return () => observer.disconnect();
  }, [active, selector]);
  return bar;
}
