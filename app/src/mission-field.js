// Each tab owns its DOM so late responses cannot paint over a different session.
export function mountField(main, api, esc, tab) {
  const panel = document.createElement('div');
  main.replaceChildren(panel);
  panel.style.overflowWrap = 'anywhere';
  const path = '/' + tab;
  const $ = selector => panel.querySelector(selector);
  const coords = `<div class="row">
    <label>Latitude <input type="number" step="any" min="-90" max="90" name="latitude"></label>
    <label>Longitude <input type="number" step="any" min="-180" max="180" name="longitude"></label>
    </div><small>Optional · Enter both coordinates or leave both blank.</small>`;
  const location = `<input name="location" aria-label="Location" placeholder="Location" required maxlength="240">${coords}`;
  const option = (id, label) => `<option value="${esc(id)}">${esc(label)}</option>`;
  const position = item => esc(item.location) + (item.latitude == null ? '' :
    ' · '+esc(item.latitude)+', '+esc(item.longitude));
  panel.innerHTML = (tab === 'equipment' ? `
    <section class="card"><h2>Equipment locations</h2>
      <form class="row" id="find"><input type="search" name="q" maxlength="200" placeholder="Filter by location" aria-label="Filter by location"><button>Filter</button></form>
      <div id="list"></div>
    </section>
    <section class="card"><h2>Register equipment</h2>
      <form class="stack" id="register">
        <input name="equipment_id" aria-label="Asset ID" placeholder="Asset ID" maxlength="120" required>
        <input name="name" aria-label="Equipment name" placeholder="Equipment name" maxlength="120" required>
        ${location}<button class="primary">Register equipment</button>
      </form>
    </section>` : `
    <section class="card"><h2>Project dependencies</h2>
      <p class="muted">Select a business project. Required projects affect readiness. Informational links do not block work. This view is advisory.</p>
      <select id="project" aria-label="Business project" style="max-width:100%"></select>
      <div id="list"></div>
    </section>`) + '<p role="status" id="field-status"></p>';
  const list = $('#list'), status = $('#field-status');
  let busy = false;
  async function run(action) {
    if (busy) return;
    busy = true;
    panel.inert = true;
    status.textContent = 'Loading…';
    try { status.textContent = await action() || ''; }
    catch (error) { status.textContent = error.message; }
    finally { panel.inert = false; busy = false; }
  }
  async function inventory(selected = '') {
    const items = await api.get(path+'?location='+encodeURIComponent($('#find').elements.q.value));
    list.innerHTML = items.map(item => `<article class="subcard">
      <strong>${esc(item.name)}</strong> · ${esc(item.equipment_id)}
      <p>${position(item)}</p>
      <button data-view="${esc(item.equipment_id)}">History &amp; move</button>
      <button data-delete="${esc(item.equipment_id)}" aria-label="Delete ${esc(item.name)}">Delete</button>
      <div class="history"></div></article>`).join('') || '<p>No matching equipment.</p>';
    const button = [...list.querySelectorAll('[data-view]')].find(b => b.dataset.view === selected);
    if (button) await history(button);
  }
  async function history(button) {
    const id = button.dataset.view;
    const entries = await api.get(path+'/'+encodeURIComponent(id)+'/history');
    button.closest('article').querySelector('.history').innerHTML = `<ol>${entries.map(e =>
      `<li>${position(e)} · ${esc(e.changed_at)}</li>`).join('')}</ol>
      <form class="stack" data-move="${esc(id)}">${location}
      <small>Leaving both blank clears the previous coordinates.</small>
      <button class="primary">Save move</button></form>`;
  }
  async function dependencies() {
    const select = $('#project'), id = select.value;
    const query = '?project_id='+encodeURIComponent(id);
    const [projects, links, blocked, prerequisites, dependents] = await Promise.all([
      api.get(path+'/projects'), ...(id ? [
        api.get(path+query), api.get(path+'/blocked'),
        api.get(path+'/prerequisites'+query), api.get(path+'/dependents'+query)
      ] : [])
    ]);
    const result = {projects, links, blocked_by: blocked?.[id] || [], prerequisites, dependents};
    const names = new Map(result.projects.map(p => [p.id, p.business+' · '+p.customer_name+' · '+p.brief.slice(0,50)+' · '+p.id.slice(-8)]));
    const choices = except => [...names].filter(([key]) => key !== except)
      .map(([key,label]) => option(key,label)).join('');
    select.innerHTML = option('', names.size ? 'Select project' : 'Create projects in Businesses first') + choices('');
    select.value = id;
    if (!id) { list.replaceChildren(); return; }
    const labels = ids => ids.map(key => esc(names.get(key) || key)).join(', ') || 'None';
    list.innerHTML = `<p><strong>${result.blocked_by.length ? 'Blocked by ' + labels(result.blocked_by) : 'No outstanding direct requirements'}</strong></p>
      <p>All prerequisites · ${labels(result.prerequisites)}</p>
      <p>Dependent projects · ${labels(result.dependents)}</p>
      ${result.links.map(l => `<div class="subcard">${esc(l.relation_type)} · ${labels([l.depends_on_project_id])}
        <button data-remove="${esc(l.depends_on_project_id)}">Remove link</button></div>`).join('')}
      ${names.size < 2 ? '<p>Add another business project to create a link.</p>' : `
      <form class="stack" id="link">
        <select aria-label="Link type" name="relation_type"><option value="requires">Requires</option><option value="informs">Informs</option></select>
        <select aria-label="Related project" style="max-width:100%" name="depends_on_project_id" required>${option('', 'Select related project')+choices(id)}</select>
        <button class="primary">Add link</button></form>`}`;
  }
  panel.onclick = event => {
    const button = event.target.closest('button');
    if (button?.dataset.view) run(() => history(button));
    if (button?.dataset.delete) {
      const id = button.dataset.delete;
      if (button.dataset.confirm === 'yes' || window.confirm('Delete equipment "' + id + '"? This removal is permanent.')) {
        run(async () => {
          await api.request('DELETE', path+'/'+encodeURIComponent(id));
          $('#find').reset();
          await inventory();
          return 'Equipment deleted.';
        });
      }
    }
    if (button?.dataset.remove) run(async () => {
      await api.post(path+'/remove', { project_id: $('#project').value, depends_on_project_id: button.dataset.remove });
      await dependencies();
      return 'Link removed.';
    });
  };
  panel.onsubmit = event => {
    event.preventDefault();
    const form = event.target, data = Object.fromEntries(new FormData(form));
    run(async () => {
      if (form.id === 'find') return inventory();
      if (form.id === 'link') {
        await api.post(path, {...data, project_id: $('#project').value});
        await dependencies();
        return 'Link saved.';
      }
      for (const key of ['latitude', 'longitude']) data[key] = data[key] === '' ? null : Number(data[key]);
      const id = form.dataset.move || data.equipment_id.trim();
      if (id === '.' || id === '..') throw new Error('Choose a different asset ID.');
      if (form.dataset.move) await api.request('PATCH', path+'/'+encodeURIComponent(id), data);
      else await api.post(path, data);
      form.reset();
      $('#find').reset();
      await inventory(id);
      return 'Location saved.';
    });
  };
  if (tab === 'dependencies') $('#project').onchange = () => run(dependencies);
  run(tab === 'equipment' ? inventory : dependencies);
}
