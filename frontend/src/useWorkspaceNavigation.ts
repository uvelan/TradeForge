import {useLayoutEffect, useRef, useState} from 'react';

export function useWorkspaceNavigation(page: string) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const sidebar = useRef<HTMLElement>(null);
  const main = useRef<HTMLElement>(null);
  const previous = useRef(page);

  useLayoutEffect(() => {
    if (previous.current !== page) {
      main.current?.scrollTo(0, 0);
      previous.current = page;
    }
  }, [page]);

  useLayoutEffect(() => {
    if (!open) return;
    const menu = sidebar.current!;
    const opener = trigger.current;
    menu.querySelector<HTMLButtonElement>('[aria-current="page"]')?.focus();
    const desktop = matchMedia('(min-width: 801px)');
    const close = () => setOpen(false);
    function handleKey(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
      }
      if (event.key !== 'Tab') return;
      const items = menu.querySelectorAll('button');
      const first = items[0], last = items[items.length - 1];
      if (document.activeElement === (event.shiftKey ? first : last)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
    }
    desktop.addEventListener('change', close);
    menu.addEventListener('keydown', handleKey);
    return () => {
      desktop.removeEventListener('change', close);
      menu.removeEventListener('keydown', handleKey);
      opener?.focus({preventScroll: true});
    };
  }, [open]);
  return {open, setOpen, trigger, sidebar, main};
}
