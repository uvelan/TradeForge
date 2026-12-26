import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, escapeCsvCell, isSafeResearchApiUrl } from './api';

describe('isSafeResearchApiUrl', () => {
  it('allows relative /research/api/ URLs', () => {
    expect(isSafeResearchApiUrl('/research/api/ai/packages/PKG-1/download')).toBe(true);
    expect(isSafeResearchApiUrl('/research/api/chart-snapshots/abc/image?v=1')).toBe(true);
  });

  it('rejects external, protocol-relative, traversal, and non-API URLs', () => {
    expect(isSafeResearchApiUrl('https://evil.example/research/api/x')).toBe(false);
    expect(isSafeResearchApiUrl('//evil.example/research/api/x')).toBe(false);
    expect(isSafeResearchApiUrl('javascript:alert(1)')).toBe(false);
    expect(isSafeResearchApiUrl('/research/api/../../etc/passwd')).toBe(false);
    expect(isSafeResearchApiUrl('/research/api/..%2f..%2fetc/passwd')).toBe(false);
    expect(isSafeResearchApiUrl('/research/api/foo%5cbar')).toBe(false);
    expect(isSafeResearchApiUrl('/research/api/foo\\bar')).toBe(false);
    expect(isSafeResearchApiUrl('/research/api/foo\tbar')).toBe(false);
    expect(isSafeResearchApiUrl('/research/api/foo\r\nSet-Cookie: a=1')).toBe(false);
    expect(isSafeResearchApiUrl('/other/endpoint')).toBe(false);
  });
});

describe('escapeCsvCell', () => {
  it('neutralizes formula prefixes and applies RFC 4180 quoting', () => {
    expect(escapeCsvCell('EURUSD')).toBe('EURUSD');
    expect(escapeCsvCell('=1+1')).toBe("'=1+1");
    expect(escapeCsvCell('+cmd|calc')).toBe("'+cmd|calc");
    expect(escapeCsvCell('-2+3')).toBe("'-2+3");
    expect(escapeCsvCell('@SUM(A1)')).toBe("'@SUM(A1)");
    expect(escapeCsvCell('\tcmd')).toBe("'\tcmd");
    expect(escapeCsvCell('\rcmd')).toBe('"\'\rcmd"');
    expect(escapeCsvCell(' =1+1')).toBe("' =1+1");
    expect(escapeCsvCell('\n=1+1')).toBe('"\'\n=1+1"');
    expect(escapeCsvCell('a,b')).toBe('"a,b"');
    expect(escapeCsvCell('say "hi"')).toBe('"say ""hi"""');
    expect(escapeCsvCell('=a,"b"\nc')).toBe('"\'=a,""b""\nc"');
  });
});

describe('api abort and encoding behavior', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('rethrows abort errors instead of wrapping them as backend unreachable', async () => {
    const controller = new AbortController();
    const abortError = new DOMException('Aborted', 'AbortError');
    vi.stubGlobal('fetch', vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      expect(init?.signal).toBe(controller.signal);
      controller.abort();
      return Promise.reject(abortError);
    }));
    await expect(api.overview({ signal: controller.signal })).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('encodes interpolated path identifiers', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ package_id: 'pkg', download_url: '/research/api/ai/packages/pkg/download' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    await api.createExport('id/with space', 2);
    expect(fetchMock).toHaveBeenCalledWith(
      '/research/api/ai/exports/id%2Fwith%20space?plan_version=2',
      expect.objectContaining({ method: 'POST' }),
    );
    await api.closeTrade('tr/1?x=2', '10', '1', 'note');
    expect(fetchMock).toHaveBeenCalledWith(
      '/research/api/trades/tr%2F1%3Fx%3D2/close',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('surfaces 413 JSON and non-JSON responses clearly and allows retry', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Request body too large' }), {
          status: 413,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(new Response('<html>413</html>', { status: 413, headers: { 'Content-Type': 'text/html' } }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
      );
    vi.stubGlobal('fetch', fetchMock);
    await expect(api.overview()).rejects.toMatchObject({ status: 413, message: 'Request body too large' });
    await expect(api.overview()).rejects.toMatchObject({ status: 413, message: 'Request failed (413)' });
    await expect(api.overview()).resolves.toEqual({ ok: true });
  });
});
