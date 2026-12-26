/* Polsia Free v1 - company creation.
   PageMurmur was only the captured example. The user chooses the type and
   name of the business; nothing is auto-created with a fixed name. */
import { bus } from './actions.js';

const KEY = 'pfv1_company_v1';

export const BUSINESS_TYPES = [
  { id: 'saas', name: 'Software / SaaS', description: 'A product people subscribe to', goals: ['Build the product', 'Onboard first users'] },
  { id: 'ecommerce', name: 'Online shop', description: 'Sell physical or digital goods', goals: ['Set up catalogue', 'Take first order'] },
  { id: 'agency', name: 'Agency / consultancy', description: 'Do work for clients', goals: ['Define offer', 'Win first client'] },
  { id: 'local', name: 'Local business', description: 'A service tied to a place', goals: ['Set up local presence', 'Get first booking'] },
  { id: 'media', name: 'Content / media', description: 'Publish articles, video or audio', goals: ['Publish first piece', 'Grow an audience'] },
  { id: 'nonprofit', name: 'Non-profit / community', description: 'Run a mission-led organisation', goals: ['Define mission', 'Recruit first supporters'] },
  { id: 'other', name: 'Something else', description: 'Describe it in your own words', goals: ['Define the idea', 'Take first step'] }
];

export const TYPE_BY_ID = Object.fromEntries(BUSINESS_TYPES.map(t => [t.id, t]));

function slugify(s) {
  return String(s || '').toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '').slice(0, 40) || 'my-company';
}

export function readCompany() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    return raw && raw.name ? raw : null;
  } catch {
    return null;
  }
}

export function writeCompany(company) {
  try { localStorage.setItem(KEY, JSON.stringify(company)); } catch { /* ignore */ }
  return company;
}

export function createCompany({ name, type = 'saas', mode = 'new', email = '' }) {
  const clean = String(name || '').trim();
  if (!clean) return null;
  const safeType = TYPE_BY_ID[type] ? type : 'other';
  const slug = slugify(clean);
  const company = {
    name: clean.slice(0, 80), type: safeType, mode, slug,
    email: String(email || '').trim().slice(0, 160),
    address: slug + '@polsia.app',
    site: 'https://' + slug + '.polsia.io',
    createdAt: new Date().toISOString()
  };
  writeCompany(company);
  bus.dispatch('company-created', { detail: company.name + ' (' + safeType + ')' });
  return company;
}

export function companyName() {
  const c = readCompany();
  return c ? c.name : 'Your company';
}
export function companyAddress() {
  const c = readCompany();
  return c ? c.address : 'your-company@polsia.app';
}
export function companySite() {
  const c = readCompany();
  return c ? c.site : 'https://your-company.polsia.io';
}
export function companyType() {
  const c = readCompany();
  return c ? (TYPE_BY_ID[c.type] || TYPE_BY_ID.other) : null;
}
export function clearCompany() {
  try { localStorage.removeItem(KEY); } catch { /* ignore */ }
}

/* Dashboard copy is generated from the chosen company, never hard-coded. */
export function companyCopy() {
  const name = companyName();
  return {
    name,
    tasks: [
      ['run-task-merchants', 'Let customers securely access their private ' + name + ' workspace',
        'Customers create an account with email and password and enter their private workspace immediately.'],
      ['run-task-admin', 'Give the verified ' + name + ' owner private administration access',
        'The ' + name + ' owner uses the company owner email from trusted context to establish a private admin account.'],
      ['run-task-competitors', 'Save and manage competitor products in your ' + name + ' workspace',
        'The team captures public product pages and logs useful changes.']
    ],
    profile: name + ' — Company Profile',
    emailSubject: 'Welcome to ' + name + '!',
    tweet: name + ' tracks public product pages, logs what changed, and sends timely alerts plus a clear daily report. Stock signals are estimates; decisions stay yours.'
  };
}

/* Explicit namespace key for per-company state. Keeping company records in
   separate namespaces is how cross-company leakage is prevented locally. */
export function companyNamespace(company = readCompany()) {
  const id = company && (company.slug || company.id || company.name);
  return 'company:' + String(id || 'default').toLowerCase().replace(/[^a-z0-9-]+/g, '-').slice(0, 40);
}

if (typeof window !== 'undefined') {
  window.PFV1_COMPANY = {
    businessTypes: BUSINESS_TYPES, createCompany, readCompany,
    companyName, companyAddress, companySite, companyType, clearCompany, companyCopy,
    companyNamespace
  };
}
