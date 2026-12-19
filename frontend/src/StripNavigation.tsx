import {ChevronLeft, ChevronRight} from 'lucide-react';
import {useLayoutEffect, useState, type ReactNode, type RefObject} from 'react';

// Keep overflow reachable with a mouse even when the platform scrollbar is hidden.
export function StripNavigation({strip, children}: {strip: RefObject<HTMLElement | null>; children: ReactNode}) {
  const [edges, setEdges] = useState({before: false, after: false});
  useLayoutEffect(() => {
    const row = strip.current!;
    function measure() {
      const before = row.scrollLeft > 1;
      const after = row.scrollLeft + row.clientWidth < row.scrollWidth - 1;
      setEdges(prev => prev.before === before && prev.after === after ? prev : {before, after});
    }
    const observer = new ResizeObserver(measure);
    observer.observe(row);
    for (const child of row.children) observer.observe(child);
    row.addEventListener('scroll', measure);
    measure();
    return () => {
      observer.disconnect();
      row.removeEventListener('scroll', measure);
    };
  }, [strip]);

  function move(direction: number) {
    const row = strip.current!;
    row.scrollBy({left: direction * Math.max(120, row.clientWidth * .75)});
  }
  const overflow = edges.before || edges.after;
  return <div className="strip-navigation">
    {overflow && <button type="button" aria-label="Scroll tabs left" disabled={!edges.before} onClick={() => move(-1)}>
      <ChevronLeft aria-hidden size={16}/>
    </button>}
    {children}
    {overflow && <button type="button" aria-label="Scroll tabs right" disabled={!edges.after} onClick={() => move(1)}>
      <ChevronRight aria-hidden size={16}/>
    </button>}
  </div>;
}
