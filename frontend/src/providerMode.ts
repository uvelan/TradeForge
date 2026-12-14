// A launcher capability is independent of quote freshness or order permissions.
// The standard two-process application has no offline marker.
export const mt5Disabled = typeof document !== 'undefined' &&
  document.querySelector('meta[name="tradeforge-mt5"]')?.getAttribute('content') === 'disabled';

export const offlineMessage = 'Offline terminal · Live MT5 is disabled.';

export function needsLiveMt5(path: string): boolean {
  const [route, query] = path.split('?', 2);
  if (route.startsWith('/market/mt5/') || route === '/market/import/mt5' ||
      route === '/market/import/mt5-deals') return true;
  return (route === '/market/candles' || route === '/market/quote') &&
    new URLSearchParams(query).get('source') === 'MT5';
}
