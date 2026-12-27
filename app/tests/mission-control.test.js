import { describe, it, expect, vi, afterEach } from 'vitest';
import { escapeHtml, formatCents, parseJsonObject, MissionAPI } from '../src/mission-control.js';

afterEach(() => { vi.unstubAllGlobals(); });

describe('mission-control helpers', () => {
  it('escapes hostile html', () => {
    expect(escapeHtml('<img src=x onerror=1>')).toBe('&lt;img src=x onerror=1&gt;');
    expect(escapeHtml('"x" & y')).toContain('&quot;');
  });
  it('formats integer cents', () => {
    expect(formatCents(25000, 'USD')).toContain('250');
    expect(formatCents(0, 'GBP')).toContain('0');
  });
  it('rejects non-object json', () => {
    expect(parseJsonObject('{"q":"x"}')).toEqual({ q: 'x' });
    expect(() => parseJsonObject('[]')).toThrow('object');
    expect(() => parseJsonObject('not json')).toThrow('Invalid JSON');
  });
  it('sends bearer token and unwraps data', async () => {
    const calls = [];
    vi.stubGlobal('fetch', async (url, init) => {
      calls.push({ url, init });
      return { ok: true, status: 200, json: async () => ({ data: { items: [] } }) };
    });
    const api = new MissionAPI('https://api.example/', 'tok-1');
    expect(await api.get('/business')).toEqual({ items: [] });
    expect(calls[0].url).toBe('https://api.example/api/v1/business');
    expect(calls[0].init.headers.Authorization).toBe('Bearer tok-1');
  });
  it('surfaces backend error messages', async () => {
    vi.stubGlobal('fetch', async () => ({
      ok: false, status: 422, json: async () => ({ error: { message: 'budget denied' } })
    }));
    await expect(new MissionAPI('https://api.example', 't').post('/x', {})).rejects.toThrow('budget denied');
  });
});
