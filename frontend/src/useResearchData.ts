import { useState, useEffect } from 'react';
import { api } from './api';

export function useData<T>(url: string, revision: number, loop = false) {
  const [result, set] = useState<{ url: string; data?: T; error?: string }>();
  useEffect(() => {
    let active = true,
      timer: number | undefined;
    async function fetchData() {
      try {
        const data = await api.get<T>(url);
        if (active) set({ url, data });
      } catch (e) {
        if (active) set({ url, error: (e as Error).message });
      } finally {
        if (active && loop) timer = window.setTimeout(fetchData, 1250);
      }
    }
    void fetchData();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [url, revision, loop]);
  return result?.url === url ? result : undefined;
}
