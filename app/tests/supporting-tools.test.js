/* Supporting tools and expanded platform research: local-first, free by default. */
import { describe, it, expect, vi } from 'vitest';
import { ENGINE_RESEARCH } from '../src/rea-targets.js';
import {
  TOOL_REGISTRY, allTools, SEARCH_SOURCES, registerTool, searchWeb,
  fetchPublicUrl, addSnippet, importFiles, ocrHandoff
} from '../src/tools.js';
import { readLocalFiles } from '../src/chat.js';

describe('generic tool registry and local supporting tools', () => {
  it('registers every supporting tool with a free local route', () => {
    const ids = TOOL_REGISTRY.map(t => t.id);
    for (const id of ['search', 'fetch-url', 'file-import', 'file-export', 'snippets', 'ocr-handoff', 'paginator', 'analytics']) {
      expect(ids).toContain(id);
    }
    expect(allTools().length).toBeGreaterThanOrEqual(14);
  });

  it('adds a person-defined tool without editing the UI or storing a secret', () => {
    const r = registerTool('My research helper', 'Collects notes locally');
    expect(r.ok).toBe(true);
    expect(allTools().some(t => t.name === 'My research helper' && t.addedByUser)).toBe(true);
  });

  it('uses public search sources and caches a result locally', async () => {
    expect(SEARCH_SOURCES.length).toBeGreaterThanOrEqual(3);
    SEARCH_SOURCES.forEach(s => expect(s.url('x')).toMatch(/^https:\/\//));
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true,
      json: async () => ({ query: { search: [{ title: 'Open tool', snippet: '<span class="a">free</span>' }] } })
    })));
    const first = await searchWeb('polsia cache probe 9173', 'wikipedia');
    expect(first.ok).toBe(true);
    expect(first.results[0].title).toBe('Open tool');
    expect(first.results[0].snippet).not.toMatch(/<span/);
    const second = await searchWeb('polsia cache probe 9173', 'wikipedia');
    expect(second.cached).toBe(true);
    vi.unstubAllGlobals();
  });

  it('refuses private addresses and non-https URLs before any request', async () => {
    expect((await fetchPublicUrl('http://example.org')).ok).toBe(false);
    expect((await fetchPublicUrl('https://127.0.0.1/admin')).ok).toBe(false);
    expect((await fetchPublicUrl('https://localhost')).ok).toBe(false);
  });

  it('reads a text file locally and hands off a binary file honestly', async () => {
    const text = new File(['local note contents'], 'note.txt', { type: 'text/plain' });
    const rows = await importFiles([text]);
    expect(rows[0].kind).toBe('text');
    expect(rows[0].excerpt).toContain('local note contents');
    const pic = new File(['x'], 'scan.png', { type: 'image/png' });
    const handoff = await importFiles([pic]);
    expect(handoff[0].kind).toBe('handoff');
    expect(handoff[0].excerpt).toMatch(/OCR|not a text file/i);
  });

  it('reads chat attachments locally without uploading them', async () => {
    const text = await readLocalFiles([new File(['line one\nline two'], 'brief.md', { type: 'text/markdown' })]);
    expect(text[0].kind).toBe('text');
    expect(text[0].excerpt).toContain('line one');
    const image = await readLocalFiles([new File(['x'], 'photo.jpg', { type: 'image/jpeg' })]);
    expect(image[0].kind).toBe('handoff');
    expect(image[0].excerpt).toMatch(/OCR|paste the text/i);
  });

  it('saves snippets and produces a click-by-click OCR handoff', () => {
    expect(addSnippet('Probe', '').ok).toBe(false);
    expect(addSnippet('Probe', 'Some useful lines').ok).toBe(true);
    const card = ocrHandoff('scan.pdf');
    expect(card.steps.length).toBeGreaterThanOrEqual(3);
    expect(card.field).toBeTruthy();
    expect(card.fallback).toBeTruthy();
  });
});

describe('expanded research into the other named AI workers', () => {
  it('covers the six extra engines from public, source-linked pages', () => {
    expect(ENGINE_RESEARCH.map(e => e.id)).toEqual(['opencode', 'hermes', 'openclaw', 'codex', 'grokbot', 'copilot']);
    ENGINE_RESEARCH.forEach(e => {
      expect(e.source).toMatch(/^https:\/\//);
      expect(e.findings.length).toBeGreaterThanOrEqual(3);
      expect(e.equivalents.length).toBeGreaterThanOrEqual(2);
      expect(e.tier).toBeTruthy();
    });
  });

  it('records no credentials and never claims a paid gate here', () => {
    const text = JSON.stringify(ENGINE_RESEARCH);
    expect(text).not.toMatch(/password|bearer|sk-[a-z0-9]{8}/i);
    expect(text).not.toMatch(/buy credits|subscribe to finish|paid feature/i);
  });
});
