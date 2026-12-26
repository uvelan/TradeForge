import { useState, useEffect } from 'react';
import { api } from './api';

export function useData<T>(url: string | null, revision: number, loop = false) {
  const [result, set] = useState<{ url: string; data?: T; error?: string }>();
  useEffect(() => {
    if (url===null) return;
    const path=url;
    const controller = new AbortController();
    let active = true,
      timer: number | undefined;
    async function fetchData() {
      try {
        const data = await api.get<T>(path, { signal: controller.signal });
        if (active && !controller.signal.aborted) set({ url:path, data });
      } catch (e) {
        if (active && !controller.signal.aborted) set({ url:path, error: (e as Error).message });
      } finally {
        if (active && !controller.signal.aborted && loop) timer = window.setTimeout(fetchData, 1250);
      }
    }
    void fetchData();
    return () => {
      active = false;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [url, revision, loop]);
  return result?.url === url ? result : undefined;
}
