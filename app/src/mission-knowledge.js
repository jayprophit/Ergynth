// Keep each view tied to one API session. Late responses only touch detached panels.
export function mountKnowledge(main, api, esc) {
  const view = document.createElement('div');
  main.replaceChildren(view);
  view.style.overflowWrap = 'anywhere';
  view.innerHTML = `
    <section class="card">
      <h2>Search knowledge</h2>
      <form class="row" id="kb-search">
        <input aria-label="Search knowledge" type="search" name="query" required minlength="2" maxlength="200" placeholder="Requirement or phrase">
        <button class="primary">Search</button>
      </form>
      <div id="kb-results" aria-live="polite"></div>
    </section>
    <section class="card">
      <h2>Add a specification</h2>
      <form class="stack" id="kb-add">
        <label>Filename <input required name="filename" maxlength="120" value="requirements.md"></label>
        <textarea required name="content" aria-label="Specification" placeholder="Paste Markdown or plain text" rows="5"></textarea>
        <button class="primary">Save document</button>
      </form>
      <p id="kb-saved" role="status"></p>
    </section>
    <section class="card">
      <h2>Project sources</h2>
      <p class="muted">Review extracted blocks or an imported repository before linking it to a project graph.</p>
      <form class="stack" id="kb-link">
        <label>Source <select required name="source" style="max-width:100%"></select></label>
        <div id="kb-preview"></div>
        <label>Project <select required name="project" style="max-width:100%"></select></label>
        <label><input type="checkbox" name="tasks"> Create tasks from document requirements</label>
        <button disabled>Link to project</button>
      </form>
      <p role="status" id="kb-status"></p>
    </section>`;
  const $ = selector => view.querySelector(selector);
  const link = $('#kb-link'), { source, project, tasks } = link.elements;
  const status = $('#kb-status'), preview = $('#kb-preview');
  const options = (items, label) => '<option value="">'+label+'</option>' +
    items.map(([id, name]) => `<option value="${esc(id)}">${esc(name)}</option>`).join('');
  const blocks = rows => rows.map(b => `<article class="subcard">
    <strong>${esc(b.name)}</strong> <span class="pill">${esc(b.entity_type)}</span>
    <p>${esc(b.description)}</p><small>${esc(b.document_title)} ${esc(b.source_location)} · ${esc(b.verification_state)}</small>
    </article>`).join('');
  let generation = 0, ready = false, linking = false;
  function update() {
    link.querySelector('button').disabled = linking || !ready || !project.value;
  }
  async function review() {
    const ticket = ++generation;
    ready = false;
    update();
    tasks.checked = false;
    tasks.closest('label').hidden = source.value.startsWith('repo:');
    preview.replaceChildren();
    status.textContent = '';
    if (!source.value) return;
    const [kind, id] = source.value.split(':');
    status.textContent = 'Reading source…';
    try {
      if (kind === 'repo') {
        const r = await api.get('/repositories/' + encodeURIComponent(id));
        if (ticket !== generation) return;
        preview.textContent = [r.provider, r.commit_sha, r.licence].filter(Boolean).join(' · ');
      } else {
        const rows = await api.get('/knowledge/blocks?document_id=' + encodeURIComponent(id));
        if (ticket !== generation) return;
        if (!rows.length) { status.textContent = 'No extracted blocks to link.'; return; }
        preview.innerHTML = `<details><summary>Review ${rows.length} blocks</summary>${blocks(rows)}</details>`;
      }
      ready = true;
      status.textContent = project.options.length === 1 ? 'Create a project in Create first.' : '';
      update();
    } catch (err) { if (ticket === generation) status.textContent = err.message; }
  }
  async function refresh(selected = '') {
    const ticket = ++generation;
    ready = false;
    update();
    status.textContent = 'Loading sources…';
    try {
      const [docs, repos, projects] = await Promise.all([
        api.get('/knowledge/documents'), api.get('/repositories'), api.get('/creation/projects')
      ]);
      if (ticket !== generation) return;
      source.innerHTML = options([
        ...docs.map(d => ['doc:'+d.id, d.source_name+' · '+d.version]),
        ...repos.map(r => ['repo:'+r.id, r.name+' · '+(r.commit_sha || r.provider)])
      ], docs.length + repos.length ? 'Choose a source' : 'No sources yet');
      const previous = project.value;
      project.innerHTML = options(projects.map(p => [p.id, p.name]), 'Choose a project');
      project.value = previous;
      source.value = selected;
      await review();
    } catch (err) { if (ticket === generation) status.textContent = err.message; }
  }
  source.onchange = review;
  project.onchange = update;
  function submit(form, output, action) {
    form.onsubmit = async event => {
      event.preventDefault();
      const button = form.querySelector('button');
      if (button.disabled) return;
      button.disabled = true;
      output.textContent = 'Working…';
      try { await action(new FormData(form)); }
      catch (err) { output.textContent = err.message; }
      finally { button.disabled = false; update(); }
    };
  }
  const results = $('#kb-results'), saved = $('#kb-saved');
  submit($('#kb-search'), results, async data => {
    const r = await api.get('/knowledge/search?q=' + encodeURIComponent(data.get('query').trim()));
    results.innerHTML = blocks(r.blocks) + r.chunks.map(c =>
      `<article class="subcard"><strong>${esc(c.title)}</strong> · ${esc(c.location)}<p>${esc(c.preview)}</p></article>`
    ).join('') || '<p>No matches found.</p>';
  });
  submit($('#kb-add'), saved, async data => {
    const r = await api.post('/knowledge/documents', Object.fromEntries(data));
    saved.textContent = r.duplicate ? 'Already saved.' : 'Saved · '+r.new_blocks+' new blocks';
    await refresh('doc:'+r.document.id);
  });
  submit(link, status, async data => {
    const [kind, id] = data.get('source').split(':');
    const pid = data.get('project'), ticket = generation;
    linking = true;
    source.disabled = project.disabled = tasks.disabled = true;
    try {
      const r = kind === 'repo'
        ? await api.post('/repositories/'+encodeURIComponent(id)+'/graph-sync', { project_id: pid })
        : await api.post('/creation/projects/'+encodeURIComponent(pid)+'/knowledge/sync',
          { document_id: id, create_tasks: data.has('tasks') });
      if (ticket === generation) status.textContent = kind === 'repo'
        ? r.nodes_linked+' nodes linked' : r.blocks_linked+' blocks linked · '+r.tasks_added+' tasks added';
    } finally {
      linking = false;
      source.disabled = project.disabled = tasks.disabled = false;
    }
  });
  refresh();
}
