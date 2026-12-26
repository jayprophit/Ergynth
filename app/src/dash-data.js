/* Polsia Free v1 — dashboard data registries.
   Pure data only (no DOM): imported by the browser app, vite.config.js and the
   route generator. All values come from capture/dashboard/ and TEAM-BRIEF.md.
   Nothing here is a paid gate — every control works for free. */

/* ------------------------------------------------------------------
   SECTION 5e — SOCIAL_CONNECTIONS. Sixteen platforms. Each has scopes,
   numbered connect steps, a read-only default, a test-mode preview and a
   status. No secret is ever stored: connecting only records a status and a
   preview; credentials stay in the person's own OAuth flow or webhook.
   ------------------------------------------------------------------ */
const conn = (id, name, category, scopes, steps, preview, readOnly = true) => ({
  id, name, category, scopes, connectSteps: steps, status: 'disconnected',
  readOnly, preview, secretFields: []
});

export const SOCIAL_CONNECTIONS = [
  conn('x', 'X / Twitter', 'social', ['read:tweets', 'write:tweets'],
    ['Open X developer settings', 'Choose the app that may post', 'Grant read and write access', 'Return here — test mode records the connection'],
    'Test mode: a sample post is shown locally. Nothing is published.'),
  conn('linkedin', 'LinkedIn', 'social', ['read:profile', 'write:posts'],
    ['Open LinkedIn developers', 'Create an app with the Posts API', 'Grant the post permission', 'Return here to finish in test mode'],
    'Test mode: a sample company update is shown locally.'),
  conn('facebook', 'Facebook', 'social', ['pages_manage_posts', 'read:insights'],
    ['Open Meta for Developers', 'Add the Pages Messaging / Posts product', 'Grant page access', 'Return here to finish in test mode'],
    'Test mode: a sample page post is shown locally.'),
  conn('instagram', 'Instagram', 'social', ['instagram_content_publish'],
    ['Convert the account to a business account', 'Link it to a Meta app', 'Grant content publishing', 'Return here to finish in test mode'],
    'Test mode: a sample caption and image placeholder.'),
  conn('youtube', 'YouTube', 'video', ['youtube.upload', 'read:channel'],
    ['Open Google Cloud consent screen', 'Enable the YouTube Data API', 'Grant upload scope', 'Return here to finish in test mode'],
    'Test mode: a sample video title and thumbnail placeholder.'),
  conn('tiktok', 'TikTok', 'video', ['video.publish', 'user.info.basic'],
    ['Open TikTok for Developers', 'Create a content-posting app', 'Grant publish access', 'Return here to finish in test mode'],
    'Test mode: a sample short-video caption.'),
  conn('reddit', 'Reddit', 'social', ['read', 'submit'],
    ['Create a Reddit script app', 'Copy the redirect URI', 'Authorise the account', 'Return here to finish in test mode'],
    'Test mode: a sample subreddit post.'),
  conn('bluesky', 'Bluesky', 'social', ['app.bsky.feed.post'],
    ['Open Bluesky settings → App passwords', 'Create an app password', 'Enter the handle only (never the password here)', 'Return here to finish in test mode'],
    'Test mode: a sample post; no password is stored.'),
  conn('threads', 'Threads', 'social', ['threads_basic', 'threads_content_publish'],
    ['Open Threads developer portal', 'Create an app', 'Grant publishing', 'Return here to finish in test mode'],
    'Test mode: a sample Threads post.'),
  conn('pinterest', 'Pinterest', 'social', ['pins:write', 'boards:read'],
    ['Open Pinterest developers', 'Create an app', 'Grant board and pin access', 'Return here to finish in test mode'],
    'Test mode: a sample pin with a placeholder image.'),
  conn('discord', 'Discord', 'community', ['webhook.incoming', 'read:messages'],
    ['Open Discord server settings', 'Create a webhook', 'Copy only the channel label here', 'Return here to finish in test mode'],
    'Test mode: a sample channel message; no webhook URL is stored.'),
  conn('slack', 'Slack', 'community', ['chat:write', 'channels:read'],
    ['Create a Slack app', 'Enable incoming webhooks', 'Choose a channel', 'Return here to finish in test mode'],
    'Test mode: a sample channel message.'),
  conn('telegram', 'Telegram', 'messaging', ['send:message'],
    ['Create a Telegram bot with BotFather', 'Note the bot username', 'Choose a chat label', 'Return here to finish in test mode'],
    'Test mode: a sample chat message; no token is stored.'),
  conn('whatsapp', 'WhatsApp', 'messaging', ['messages.send'],
    ['Open Meta for Developers', 'Set up the WhatsApp Business API', 'Grant message sending', 'Return here to finish in test mode'],
    'Test mode: a sample business message.'),
  conn('github', 'GitHub', 'dev', ['repo', 'workflow'],
    ['Open GitHub developer settings', 'Create an OAuth app', 'Grant repository access', 'Return here to finish in test mode'],
    'Test mode: a sample commit / issue report.'),
  conn('email', 'Email', 'email', ['send:mail'],
    ['Choose the address reports come from', 'Set it in Personal accounts', 'Optionally add your own mail webhook', 'Return here to finish in test mode'],
    'Test mode: a report draft opens in your mail app.')
];

export const CONNECTION_CATEGORIES = ['social', 'video', 'community', 'messaging', 'dev', 'email'];

/* ------------------------------------------------------------------
   SECTION 5g — DASHBOARD_ACTIONS. Every captured clickable control.
   mode: instant | long | destructive | toggle | navigation.
   Destructive and long actions get remembered approval / progress.
   ------------------------------------------------------------------ */
const A = (id, label, surface, owner, mode, extra = {}) =>
  ({ id, label, surface, owner, mode, gate: '', steps: [], undoKind: '', ...extra });

export const DASHBOARD_ACTIONS = [
  /* top bar and global */
  A('add-credits', '+ Free resources', 'credits', 'ledger', 'instant', { note: 'Informational only — nothing is metered or purchased.' }),
  A('notifications', 'Notifications', 'notifications', 'echo', 'navigation'),
  A('edit', 'Edit', 'overview', 'pixel', 'instant'),
  A('menu', 'Menu', 'overview', 'atlas', 'toggle'),
  A('logout', 'Logout', 'personal-account', 'warden', 'destructive', { gate: 'realPublish', note: 'Destructive — remembered human approval required.' }),
  A('connect-brex', 'Connect Brex', 'business', 'bridge', 'instant', { note: 'Test-mode preview; no credentials stored.' }),
  A('connect-mercury', 'Connect Mercury', 'business', 'bridge', 'instant', { note: 'Test-mode preview; no credentials stored.' }),
  A('save-address', 'Save address', 'settings', 'ledger', 'instant'),
  A('pause', 'Pause', 'overview', 'hermes', 'toggle'),
  A('review-change', 'Review change', 'overview', 'sentinel', 'instant'),
  A('try-again', 'Try again', 'overview', 'forge', 'instant'),
  A('close', 'Close', 'overview', 'atlas', 'instant'),
  A('view-all', 'View all', 'documents', 'quill', 'navigation'),
  A('refresh', 'Refresh', 'email', 'scout', 'instant'),

  /* Polsia */
  A('auto-mode', 'Auto Mode', 'overview', 'hermes', 'toggle', { note: 'One-time authorisation remembered from the workspace.' }),
  A('night-task', 'Night task', 'overview', 'manus', 'long', { steps: ['Queue overnight tasks', 'Assign roles', 'Set a morning report'], undoKind: 'nightTask' }),
  A('subscribe', 'Open team workspace', 'overview', 'atlas', 'instant', { note: 'No subscription exists — all features are already unlocked.' }),

  /* Business */
  A('setup-payments', 'Setup payments', 'business', 'ledger', 'long', { gate: 'paymentCredential', steps: ['Open provider test mode', 'Enter your own publishable key', 'Save locally', 'Record a test checkout'], undoKind: 'payments' }),
  A('all-business-capabilities', 'All Business capabilities', 'business', 'beam', 'toggle'),

  /* Tasks */
  A('run-task-merchants', 'Run task: Let merchants securely access their private your company workspace', 'tasks', 'codex', 'long', { steps: ['Intake + gap analysis', 'Plan', 'Discover + reverse', 'Build', 'Test + check', 'Report loop'], undoKind: 'task' }),
  A('run-task-admin', 'Run task: Give the verified your company owner private administration access', 'tasks', 'codex', 'long', { steps: ['Intake + gap analysis', 'Plan', 'Build access flow', 'Test + check', 'Report loop'], undoKind: 'task' }),
  A('run-task-competitors', 'Run task: Save and manage competitor products in your your company workspace', 'tasks', 'grok', 'long', { steps: ['Intake + gap analysis', 'Research sources', 'Build data model', 'Test + check', 'Report loop'], undoKind: 'task' }),
  A('see-all-tasks', 'See all tasks', 'tasks', 'atlas', 'navigation'),
  A('new-tasks', 'New tasks', 'tasks', 'nova', 'instant', { undoKind: 'task' }),

  /* Documents */
  A('open-roadmap', 'Product Roadmap 0 of 7 outcomes completed', 'documents', 'nova', 'instant'),
  A('open-design-guide', 'Design guide Nov 11', 'documents', 'pixel', 'instant'),
  A('open-company-profile', 'your company — Company Profile Nov 11', 'documents', 'quill', 'instant'),
  A('view-all-documents', 'View all (5)', 'documents', 'quill', 'navigation'),

  /* Twitter */
  A('connect-x-account', 'Connect X account', 'twitter', 'bridge', 'instant', { gate: '', note: 'Test-mode preview; no tokens stored.' }),
  A('delete-tweet', 'Delete tweet', 'twitter', 'warden', 'destructive', { gate: 'realPublish', note: 'Irreversible — remembered human approval required.' }),
  A('tweet', 'Tweet', 'twitter', 'beam', 'long', { gate: 'realPublish', steps: ['Draft copy', 'Human check', 'Publish in test mode', 'Log receipt'], undoKind: 'tweet' }),
  A('open-tweet', 'Competitor price and stock changes are easy to miss…', 'twitter', 'grok', 'instant'),
  A('open-profile', 'your company', 'overview', 'beam', 'navigation'),
  A('open-handle', '@newonpolsia', 'twitter', 'beam', 'navigation'),

  /* Email */
  A('refresh-email', 'Refresh', 'email', 'scout', 'instant'),
  A('open-last-email', 'Last sent Welcome to your company! jprophit@googlemail.com Nov 11', 'email', 'echo', 'instant'),
  A('view-all-email', 'View all', 'email', 'echo', 'navigation'),
  A('cold-outreach', 'Cold outreach', 'email', 'beam', 'long', { gate: 'realPublish', steps: ['Draft sequence', 'Human check', 'Send in test mode'], undoKind: 'email' }),
  A('support', 'Support', 'email', 'echo', 'instant'),

  /* Meta Ads */
  A('meta-ads', 'Meta Ads - Not running yet', 'meta-ads', 'beam', 'toggle'),

  /* Media */
  A('image', 'Image', 'media', 'pixel', 'long', { steps: ['Brief the image', 'Generate a placeholder', 'Review', 'Save to media'], undoKind: 'media' }),
  A('video', 'Video', 'media', 'pixel', 'long', { steps: ['Storyboard', 'Generate a placeholder', 'Review', 'Save to media'], undoKind: 'media' }),
  A('all-media-capabilities', 'All Media capabilities', 'media', 'beam', 'toggle'),
  A('new-capability', 'New capability', 'media', 'forge', 'instant', { undoKind: 'capability' }),
  A('open-inbox', 'Open inbox', 'media', 'echo', 'navigation'),

  /* Account menu */
  A('my-portfolio', 'My Portfolio', 'portfolio', 'quill', 'navigation'),
  A('new-company', 'New Company', 'new-company', 'atlas', 'instant', { undoKind: 'company' }),
  A('credits', 'Free usage', 'credits', 'ledger', 'instant', { note: 'Informational only — no credit balance is needed.' }),
  A('top-up-credits', 'Add resources (free)', 'top-up-credits', 'ledger', 'instant', { note: 'Informational only — there is nothing to buy.' }),
  A('usage-details', 'Usage details', 'usage', 'ledger', 'navigation'),
  A('upgrade', 'Upgrade', 'upgrade', 'atlas', 'instant'),
  A('billing', 'Billing', 'billing', 'ledger', 'navigation'),
  A('teams', 'Teams', 'teams', 'atlas', 'navigation'),
  A('settings', 'Settings', 'settings', 'quill', 'navigation'),
  A('personal-accounts', 'Personal accounts', 'personal-account', 'quill', 'navigation'),
  A('help-more', 'Help & More', 'help', 'echo', 'navigation'),
  A('give-feedback', 'Give Feedback', 'feedback', 'echo', 'navigation'),
  A('refer-earn', 'Refer & Earn', 'refer-earn', 'beam', 'navigation'),

  /* form and secondary controls */
  A('copy-refer-link', 'Copy link', 'refer-earn', 'beam', 'instant'),
  A('send-feedback', 'Send feedback', 'feedback', 'echo', 'instant', { undoKind: 'feedback' }),
  A('create-company', 'Create company', 'new-company', 'atlas', 'instant', { undoKind: 'company' }),
  A('save-account', 'Save account', 'personal-account', 'quill', 'instant'),
  A('save-settings', 'Save settings', 'settings', 'quill', 'instant'),
  A('mark-all-read', 'Mark all as read', 'notifications', 'echo', 'instant'),
  A('send-report', 'Send report', 'notifications', 'quill', 'long', { steps: ['Compose digest', 'Choose email / chat', 'Send in test mode'] }),
  /* Our own document-page signup: recorded in test mode, never sent without
     the one remembered human approval. No feature is gated by it. */
  A('stay-in-loop', 'Stay in the loop signup', 'documents', 'echo', 'instant', { gate: 'emailPublish', note: 'Test mode — stored locally and never sent without remembered approval.' }),

  /* Social connection controls — also real bus actions */
  A('connect-social', 'Connect (test mode)', 'social', 'bridge', 'instant', { note: 'Status only — no credential is stored.' }),
  A('test-social', 'Preview a report', 'social', 'quill', 'instant', { note: 'Shows a sample report for this channel.' }),
  A('disconnect-social', 'Disconnect', 'social', 'warden', 'destructive', { gate: 'realPublish', note: 'Remembers approval before changing a connection.' })
];

export const ACTION_BY_ID = Object.fromEntries(DASHBOARD_ACTIONS.map(a => [a.id, a]));
export const DESTRUCTIVE_ACTIONS = DASHBOARD_ACTIONS.filter(a => a.mode === 'destructive' || a.gate).map(a => a.id);

/* ------------------------------------------------------------------
   SECTION 5f — dashboard surfaces. One real route each. `panels` drive a
   generic renderer so every surface has a working state model.
   ------------------------------------------------------------------ */
const P = (kind, title, extra = {}) => ({ kind, title, ...extra });

export const SURFACES = [
  { slug: 'overview', path: '/dashboard/', label: 'Polsia', group: 'Company',
    title: 'Polsia', intro: 'Your company at a glance. Every panel works — nothing here is a subscription, a credit or a paid feature.',
    panels: [
      P('info', 'Mood: Triumphant', { text: 'YOUR COMPANY IS LIVE!', controls: ['auto-mode', 'night-task', 'edit', 'pause', 'review-change', 'try-again', 'close'] }),
      P('links', 'Company panels', { links: ['business', 'tasks', 'documents', 'twitter', 'email', 'meta-ads', 'media', 'notifications', 'social'] }),
      P('controls', 'Quick actions', { controls: ['new-tasks', 'tweet', 'image', 'video', 'open-inbox'] })
    ] },
  { slug: 'business', path: '/dashboard/business/', label: 'Business', group: 'Company',
    title: 'Business', intro: 'Updated 3m ago · Last 30 days. No traffic details yet — they show here once your app counts its first visit.',
    panels: [
      P('info', 'Payments', { text: 'Payments are test mode only and never gate a feature.', controls: ['setup-payments', 'connect-brex', 'connect-mercury', 'all-business-capabilities'] }),
      P('metrics', 'Test-mode summary')
    ] },
  { slug: 'tasks', path: '/dashboard/tasks/', label: 'Tasks', group: 'Company',
    title: 'Tasks', intro: 'One task goes to one team. Roles are chosen for you and work together through the shared message bus.',
    panels: [
      P('controls', 'Task actions', { controls: ['run-task-merchants', 'run-task-admin', 'run-task-competitors', 'see-all-tasks', 'new-tasks'] }),
      P('board', 'Task board')
    ] },
  { slug: 'documents', path: '/dashboard/documents/', label: 'Documents', group: 'Company',
    title: 'Documents', intro: 'Plans, guides and profiles the team writes and hands between roles.',
    panels: [
      P('controls', 'Documents', { controls: ['open-roadmap', 'open-design-guide', 'open-company-profile', 'view-all', 'view-all-documents'] })
    ] },
  { slug: 'twitter', path: '/dashboard/twitter/', label: 'Twitter', group: 'Company',
    title: 'Twitter', intro: 'Connect X in test mode, draft posts and hand them to the growth and oversight roles.',
    panels: [
      P('info', 'Account', { text: '@newonpolsia', controls: ['connect-x-account', 'open-handle', 'tweet', 'delete-tweet'] }),
      P('list', 'Posts', { list: 'tweets', controls: ['tweet', 'delete-tweet', 'open-tweet'] })
    ] },
  { slug: 'email', path: '/dashboard/email/', label: 'Email', group: 'Company',
    title: 'Email', intro: 'Reports and outreach. Everything opens in test mode or in your own mail app.',
    panels: [
      P('controls', 'Email actions', { controls: ['refresh', 'open-last-email', 'view-all-email', 'cold-outreach', 'support'] }),
      P('list', 'Sent', { list: 'emails', controls: ['open-last-email'] })
    ] },
  { slug: 'meta-ads', path: '/dashboard/meta-ads/', label: 'Meta Ads', group: 'Company',
    title: 'Meta Ads', intro: 'No campaign is running yet. Start one in test mode — no spend and no feature gate.',
    panels: [P('controls', 'Ads actions', { controls: ['meta-ads'] })] },
  { slug: 'media', path: '/dashboard/media/', label: 'Media', group: 'Company',
    title: 'Media', intro: 'No media yet. Generate a placeholder image or video, then review it with the team.',
    panels: [
      P('controls', 'Media actions', { controls: ['image', 'video', 'all-media-capabilities', 'new-capability', 'open-inbox'] }),
      P('list', 'Library', { list: 'media', controls: ['image', 'video'] })
    ] },
  { slug: 'notifications', path: '/dashboard/notifications/', label: 'Notifications', group: 'Company',
    title: 'Notifications', intro: 'Team events, handoff cards and finished reports appear here.',
    panels: [
      P('controls', 'Inbox', { controls: ['notifications', 'mark-all-read', 'send-report'] }),
      P('list', 'Recent', { list: 'notifications', controls: ['mark-all-read'] })
    ] },
  { slug: 'social', path: '/dashboard/social/', label: 'Social connections', group: 'Company',
    title: 'Social connections', intro: 'Sixteen platforms with status, scopes, numbered connect steps and a test-mode preview. No secret is ever stored here.',
    panels: [P('social', 'Connections')] },

  { slug: 'settings', path: '/dashboard/settings/', label: 'Settings', group: 'Account',
    title: 'Settings', intro: 'Workspace defaults you can change at any time. Stored in this browser only.',
    panels: [
      P('settings', 'Preferences', { fields: [['updates', 'Include learnings in reports', 'checkbox'], ['compact', 'Compact layout', 'checkbox'], ['address', 'Business address', 'text']], controls: ['save-settings', 'save-address'] })
    ] },
  { slug: 'teams', path: '/dashboard/teams/', label: 'Teams', group: 'Account',
    title: 'Teams', intro: 'One company team with one lead, many role-specialists, a shared task list and a mailbox.',
    panels: [
      P('info', 'Your AI team', { text: 'Open the workspace to watch the team work on a task together.', links: [{ label: 'Open workspace', href: '/studio/' }], controls: ['teams'] })
    ] },
  { slug: 'refer-earn', path: '/dashboard/refer-earn/', label: 'Refer & Earn', group: 'Account',
    title: 'Refer & Earn', intro: 'Share the workspace. There is no reward, credit or payment involved — just an invitation.',
    panels: [
      P('info', 'Your invite link', { text: 'Share this link with anyone who could use a free AI team.', field: 'refer', controls: ['refer-earn', 'copy-refer-link'] })
    ] },
  { slug: 'help', path: '/dashboard/help/', label: 'Help & More', group: 'Account',
    title: 'Help & More', intro: 'Guides, policies and a way to reach a human.',
    panels: [
      P('links', 'Help', { links: [{ label: 'About', href: '/about' }, { label: 'Privacy', href: '/privacy' }, { label: 'Terms', href: '/terms' }, { label: 'Changelog', href: '/changelog' }, { label: 'Support', href: 'mailto:support@polsia.com' }], controls: ['help-more', 'support'] })
    ] },
  { slug: 'feedback', path: '/dashboard/feedback/', label: 'Give Feedback', group: 'Account',
    title: 'Give Feedback', intro: 'Your note is stored here and added to the next team report.',
    panels: [
      P('settings', 'Your feedback', { fields: [['feedback', 'What should we improve?', 'text']], controls: ['give-feedback', 'send-feedback'] })
    ] },
  { slug: 'personal-account', path: '/dashboard/personal-account/', label: 'Personal accounts', group: 'Account',
    title: 'Personal accounts', intro: 'Your name and the address reports are sent to.',
    panels: [
      P('settings', 'Profile', { fields: [['name', 'Display name', 'text'], ['email', 'Email for reports', 'email']], controls: ['personal-accounts', 'save-account', 'logout'] })
    ] },
  { slug: 'billing', path: '/dashboard/billing/', label: 'Billing', group: 'Account',
    title: 'Billing', intro: 'No card, no invoice, no renewal. Billing is switched off on purpose.',
    panels: [P('info', 'Always free', { text: 'No payment method is required and no feature is locked.', controls: ['billing', 'setup-payments'] })] },
  { slug: 'upgrade', path: '/dashboard/upgrade/', label: 'Upgrade', group: 'Account',
    title: 'Upgrade', intro: 'There is no paid tier. Every feature, module, core and mechanism is unlocked from the start.',
    panels: [P('info', 'Already complete', { text: 'Nothing to upgrade — already complete.', controls: ['upgrade'] })] },
  { slug: 'usage', path: '/dashboard/usage/', label: 'Usage details', group: 'Account',
    title: 'Usage details', intro: 'Local counters for this browser only — nothing is billed.',
    panels: [P('metrics', 'Local counters', { controls: ['usage-details'] })] },
  { slug: 'top-up-credits', path: '/dashboard/top-up-credits/', label: 'Top up credits', group: 'Account',
    title: 'Top up credits', intro: 'No top-up is needed or possible, because nothing is metered.',
    panels: [P('info', 'Why there is no top-up', { text: 'Every core, module and mechanism is available from the start. Credits are unlimited and never expire.', controls: ['top-up-credits', 'add-credits'] })] },
  { slug: 'credits', path: '/dashboard/credits/', label: 'Credits', group: 'Account',
    title: 'Credits', intro: 'Credits are unlimited and never expire. There is no meter to run down.',
    panels: [P('info', 'Unlimited', { text: 'Unlimited · no balance to spend', controls: ['credits', 'add-credits'] })] },
  { slug: 'new-company', path: '/dashboard/new-company/', label: 'New Company', group: 'Account',
    title: 'New Company', intro: 'Start a fresh company workspace locally.',
    panels: [P('settings', 'Company', { fields: [['company', 'Company name', 'text']], controls: ['new-company', 'create-company'] })] },
  { slug: 'portfolio', path: '/dashboard/portfolio/', label: 'My Portfolio', group: 'Account',
    title: 'My Portfolio', intro: 'Finished work appears here on its own.',
    panels: [P('list', 'Finished work', { list: 'portfolio', controls: ['my-portfolio'] })]
  }
];

export const SURFACE_BY_SLUG = Object.fromEntries(SURFACES.map(s => [s.slug, s]));
export const SURFACE_BY_PATH = Object.fromEntries(SURFACES.map(s => [s.path.replace(/\/$/, ''), s]));

export function surfaceFromPath(pathname) {
  const clean = String(pathname || '').replace(/\/+$/, '') || '/';
  return SURFACE_BY_PATH[clean] || SURFACE_BY_PATH['/dashboard'] || SURFACES[0];
}
