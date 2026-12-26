/* Polsia Free v1 — local AI human (free, open-source stack only).
   A time-synchronised interaction controller: perceive → think → speak →
   render, with interruption handling and local memory. It is an AI interface,
   not a person: it discloses that fact and makes no emotion/consciousness
   claims. No paid avatar service, no API credits, no keys in browser state. */

import { bus } from './actions.js';
import { runTask } from './solo.js';
import { webFetch } from './web.js';

const KEY = 'pfv1_human_v1';

export const IDENTITY = {
  name: 'Polsia Human',
  kind: 'AI assistant',
  disclosure: 'I am an AI assistant running locally in your browser. I do not have feelings or consciousness.',
  modelNote: 'Backends are swappable engines; none is presented as a self-trained model.'
};

export const HOUSE_RULES = [
  'Always disclose that this is an AI; never present deception as success',
  'No claims of emotion, consciousness or a first-party trained model where none exists',
  'Sensitive and irreversible actions still require the existing human gate',
  'All conversation memory is local and exportable; no silent upload',
  'Free and open-source by default; no subscription, credits or paid avatar service',
  'Optional Ollama backends must be labelled temporary test backends'
];

export const INTENTS = ['work', 'research', 'read', 'chat'];

/* Deterministic intent classification; no external call needed. */
export function classifyIntent(text = '') {
  const value = String(text).trim().toLowerCase();
  if (!value) return 'chat';
  if (/https?:\/\//.test(value) || /^(fetch|read|scrape|open)\b/.test(value)) return 'read';
  if (/^(research|find|look up|investigate|compare)\b/.test(value)) return 'research';
  if (/^(build|make|create|write|plan|do|implement|fix|test|organise|organize)\b/.test(value)) return 'work';
  return 'chat';
}

export function replyFor(intent, result) {
  if (!result || result.ok === false) return 'I could not complete that locally. ' + (result && result.output ? result.output : 'Nothing was changed.');
  if (intent === 'work') return 'Work queued through the team: ' + (result.output || 'task recorded') + ' No sensitive action was taken.';
  if (intent === 'read') {
    const data = result.data || {};
    return 'Read ' + (data.title || 'a public page') + '. I kept the source link and did not bypass any access control.';
  }
  if (intent === 'research') return 'Research intent recorded. Verify every fact at its original source.';
  return 'I understand. ' + (result.output || 'What would you like me to do next?');
}

function read() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    return raw && Array.isArray(raw.memory) ? raw : { memory: [], voice: true, camera: false, name: IDENTITY.name };
  } catch { return { memory: [], voice: true, camera: false, name: IDENTITY.name }; }
}
function write(model) {
  try { localStorage.setItem(KEY, JSON.stringify(model)); } catch { /* ignore */ }
}

export function memory() { return read().memory.slice(); }

export function snapshot() {
  return { exportedAt: new Date().toISOString(), identity: IDENTITY, memory: memory(), note: 'Local user-owned conversation data. No secrets are stored here.' };
}

export function eraseMemory() {
  const model = read();
  model.memory = [];
  write(model);
  bus.dispatch('human-memory-erased', { detail: 'local conversation cleared' });
  return { ok: true, output: 'Local conversation cleared. Nothing remote was touched.' };
}

let state = {
  mode: 'idle', recognition: null, stream: null, speaking: false, frame: null, blink: 0
};

export function mode() { return state.mode; }

export function interrupt() {
  try { if (state.recognition) state.recognition.stop(); } catch { /* ignore */ }
  try { if (typeof window !== 'undefined' && window.speechSynthesis) window.speechSynthesis.cancel(); } catch { /* ignore */ }
  state.speaking = false;
  state.mode = 'idle';
  bus.dispatch('human-interrupt', { detail: 'user interrupted' });
  return state.mode;
}

export function speak(text, force = false) {
  const model = read();
  if (!model.voice && !force) return { ok: true, output: 'Voice disabled; reply shown as text.' };
  if (typeof window === 'undefined' || !window.speechSynthesis) {
    return { ok: false, configured: false, output: 'Browser speech is unavailable. The reply is still in the transcript.' };
  }
  try {
    window.speechSynthesis.cancel();
    const utterance = new window.SpeechSynthesisUtterance(String(text).slice(0, 500));
    utterance.rate = 1; utterance.pitch = 1;
    utterance.onstart = () => { state.speaking = true; state.mode = 'speaking'; };
    utterance.onend = utterance.onerror = () => { state.speaking = false; state.mode = 'idle'; };
    window.speechSynthesis.speak(utterance);
    return { ok: true, output: 'Speaking locally with the browser voice.' };
  } catch (err) {
    return { ok: false, output: 'Speech failed: ' + String(err) };
  }
}

/* The main entry point: handle a user request entirely locally. */
export async function handleInput(text) {
  const value = String(text || '').trim();
  if (!value) return { ok: false, output: 'Type or say a request first.' };
  interrupt();
  state.mode = 'thinking';
  const intent = classifyIntent(value);
  let result;
  try {
    if (intent === 'work') result = runTask(value);
    else if (intent === 'read') {
      const urlMatch = value.match(/https?:\/\/\S+/);
      result = urlMatch
        ? await webFetch(urlMatch[0])
        : { ok: false, output: 'Give me a public http(s) URL to read. Nothing was fetched.' };
    }
    else result = { ok: true, output: 'Local reply: ' + value.slice(0, 160) };
  } catch (err) {
    result = { ok: false, output: String(err) };
  }
  const reply = replyFor(intent, result);
  const turn = { at: new Date().toISOString(), role: 'human', text: value, intent };
  const answer = { at: new Date().toISOString(), role: 'assistant', text: reply };
  const model = read();
  model.memory.unshift(turn, answer);
  model.memory = model.memory.slice(0, 100);
  write(model);
  state.mode = 'idle';
  speak(reply);
  bus.dispatch('human-turn', { detail: value.slice(0, 80) });
  return { ok: true, intent, reply, data: result.data || null };
}

export function startListening() {
  const Recognition = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
  if (!Recognition) return { ok: false, configured: false, output: 'Speech recognition is not available in this browser. Type instead.' };
  try {
    const r = new Recognition();
    r.lang = 'en-GB'; r.continuous = false; r.interimResults = false;
    r.onresult = e => {
      const text = e.results[e.results.length - 1][0].transcript;
      handleInput(text);
    };
    r.onerror = () => { state.mode = 'idle'; };
    r.onend = () => { if (state.mode === 'listening') state.mode = 'idle'; };
    state.recognition = r;
    r.start();
    state.mode = 'listening';
    return { ok: true, output: 'Listening locally. Speak now.' };
  } catch (err) {
    return { ok: false, output: 'Could not start listening: ' + String(err) };
  }
}

export async function startCamera() {
  if (typeof navigator === 'undefined' || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    return { ok: false, configured: false, output: 'Camera access is not available here.' };
  }
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640 }, audio: false });
    const model = read(); model.camera = true; write(model);
    bus.dispatch('human-camera', { detail: 'user-approved camera on' });
    return { ok: true, output: 'Camera on. Frames stay in this page.', data: state.stream };
  } catch {
    return { ok: false, output: 'Camera permission was not granted. Nothing was captured.' };
  }
}

export function stopCamera() {
  if (state.stream) {
    state.stream.getTracks().forEach(t => t.stop());
    state.stream = null;
  }
  const model = read(); model.camera = false; write(model);
  return { ok: true, output: 'Camera off.' };
}

/* Lightweight canvas avatar: blinking when idle, mouth movement when speaking.
   No neural rendering or photorealistic claim; it is an honest local proxy. */
export function startAvatar(canvas) {
  if (!canvas || !canvas.getContext) return { ok: false, output: 'No canvas available.' };
  const ctx = canvas.getContext('2d');
  const draw = () => {
    const w = canvas.width, h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = '#111111';
    ctx.beginPath(); ctx.arc(w / 2, h * 0.42, Math.min(w, h) * 0.22, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = '#ffffff';
    const blink = (Date.now() % 4200) < 140;
    const eyeY = h * 0.4;
    ctx.fillRect(w / 2 - 34, eyeY, 16, blink ? 2 : 8);
    ctx.fillRect(w / 2 + 18, eyeY, 16, blink ? 2 : 8);
    ctx.fillStyle = '#1f6f5c';
    const mouthH = state.speaking ? 6 + (Date.now() % 3) * 4 : 3;
    ctx.fillRect(w / 2 - 22, h * 0.55, 44, mouthH);
    state.frame = requestAnimationFrame(draw);
  };
  draw();
  return { ok: true, output: 'Local avatar rendering started.' };
}

export function stopAvatar() {
  if (state.frame) cancelAnimationFrame(state.frame);
  state.frame = null;
  return { ok: true, output: 'Avatar rendering stopped.' };
}

export const CAPABILITIES = [
  { id: 'listen', source: 'browser SpeechRecognition', optional: true },
  { id: 'speak', source: 'browser SpeechSynthesis', optional: true },
  { id: 'see', source: 'getUserMedia + optional FaceDetector', optional: true },
  { id: 'think', source: 'PFV1_SOLO.runTask + local capabilities', optional: false },
  { id: 'read', source: 'PFV1_WEB.webFetch (public pages)', optional: true },
  { id: 'render', source: 'canvas avatar', optional: false },
  { id: 'remember', source: 'localStorage', optional: false }
];

if (typeof window !== 'undefined') {
  window.PFV1_HUMAN = {
    IDENTITY, HOUSE_RULES, INTENTS, CAPABILITIES, classifyIntent, replyFor,
    memory, snapshot, eraseMemory, mode, interrupt, speak, handleInput,
    startListening, startCamera, stopCamera, startAvatar, stopAvatar
  };
}
