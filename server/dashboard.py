"""Functional server-rendered approval dashboard (WP-078).

The HTML is self-contained (inline CSS/JS, no third-party assets). It reads
and acts only through the authenticated JSON API using a bearer token the
operator enters (kept in sessionStorage, never rendered into the page). All
server-derived values are HTML-escaped; embedded JSON escapes ``</``.
"""
from __future__ import annotations

import html
import json

from . import approvals


def _esc(v) -> str:
    return html.escape(str(v if v is not None else ""), quote=True)


def _json_for_script(obj) -> str:
    return json.dumps(obj, sort_keys=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def summary(conn, tenant_id: str):
    rows = approvals.list_approvals(conn, tenant_id, limit=200)
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"tenant_id": tenant_id, "counts": counts, "approvals": rows,
            "notifications": approvals.notifications(conn, tenant_id)[:20]}


def render_approvals_dashboard(conn, tenant_id: str) -> str:
    data = summary(conn, tenant_id)
    rows = []
    for a in data["approvals"]:
        status = a["status"] or ""
        actions = ""
        if status == "pending":
            actions = (
                "<button data-id='%s' data-approve='1' class='ok'>Approve</button> "
                "<button data-id='%s' data-approve='0' class='no'>Reject</button>" % (_esc(a["id"]), _esc(a["id"]))
            )
        if status in ("pending", "approved"):
            actions += " <button data-revoke='%s' class='warn'>Revoke</button>" % _esc(a["id"])
        rows.append(
            "<tr><td class='mono'>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td class='mono'>%s</td><td>%s</td><td>%s</td></tr>" % (
                _esc(a["id"]), _esc(a["action"]), _esc(a["risk"]), _esc(status),
                _esc(a["requester"]), _esc(a["expires_at"]), _esc("L%d" % (a["escalation_level"] or 0)),
                actions))
    counts = "".join("<span class='pill'>%s: %d</span>" % (_esc(k), v) for k, v in sorted(data["counts"].items()))
    template = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Ergynth approval centre</title>
<style>
:root{color-scheme:light dark}
body{font-family:-apple-system,system-ui,sans-serif;margin:0;padding:16px;background:Canvas;color:CanvasText}
h1{font-size:1.25rem;margin:0 0 12px}
.bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
input,button{font:inherit;padding:8px 10px;border-radius:8px;border:1px solid GrayText;background:Canvas;color:CanvasText}
button{cursor:pointer}
button.ok{background:#1a7f37;color:#fff;border-color:#1a7f37}
button.no{background:#b42318;color:#fff;border-color:#b42318}
button.warn{background:#9a6700;color:#fff;border-color:#9a6700}
table{border-collapse:collapse;width:100%;font-size:.82rem}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid color-mix(in srgb,CanvasText 20%,transparent);vertical-align:top}
.mono{font-family:ui-monospace,Menlo,monospace;font-size:.75rem}
.pill{display:inline-block;padding:2px 8px;border-radius:999px;background:color-mix(in srgb,CanvasText 10%,transparent);margin-right:6px;font-size:.78rem}
#msg{margin:8px 0;min-height:1.2em;font-size:.85rem}
</style></head>
<body>
<h1>Ergynth approval centre</h1>
<div class="bar">__COUNTS__</div>
<div class="bar">
  <label for="token">Session token</label>
  <input id="token" type="password" autocomplete="off" placeholder="Bearer token" size="28">
  <button id="refresh">Refresh</button>
</div>
<div id="msg" role="status"></div>
<table><thead><tr><th>id</th><th>action</th><th>risk</th><th>status</th><th>requester</th><th>expires</th><th>esc</th><th>actions</th></tr></thead>
<tbody>__ROWS__</tbody></table>
<script>
const TENANT = __TENANT__;
const API = __API__;
function tok(){ return document.getElementById('token').value.trim(); }
function msg(t){ document.getElementById('msg').textContent = t; }
async function call(method, path, body){
  const t = tok(); if(!t){ msg('Enter a session token first.'); return null; }
  const r = await fetch('/api/v1' + path, {method, headers:{'Authorization':'Bearer '+t,'Content-Type':'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body)});
  let data = null; try { data = await r.json(); } catch(e) {}
  if(!r.ok){ msg((data && data.error && data.error.message) || ('HTTP ' + r.status)); return null; }
  return data;
}
document.getElementById('refresh').addEventListener('click', async () => {
  const d = await call('GET', '/approvals');
  if(!d) return;
  const tb = document.querySelector('tbody'); tb.innerHTML = '';
  for(const a of (d.data || [])){
    const tr = document.createElement('tr');
    for(const v of [a.id, a.action, a.risk, a.status, a.requester, a.expires_at, 'L' + (a.escalation_level||0)]){
      const td = document.createElement('td'); td.textContent = v == null ? '' : String(v); tr.appendChild(td);
    }
    const td = document.createElement('td');
    if(a.status === 'pending'){
      const ok = document.createElement('button'); ok.textContent='Approve'; ok.className='ok';
      ok.onclick = () => decide(a.id, true); td.appendChild(ok);
      const no = document.createElement('button'); no.textContent='Reject'; no.className='no';
      no.onclick = () => decide(a.id, false); td.appendChild(no);
    }
    if(a.status === 'pending' || a.status === 'approved'){
      const rv = document.createElement('button'); rv.textContent='Revoke'; rv.className='warn';
      rv.onclick = () => revoke(a.id); td.appendChild(rv);
    }
    tr.appendChild(td); tb.appendChild(tr);
  }
  msg('Loaded ' + ((d.data||[]).length) + ' approvals for tenant ' + TENANT);
});
async function decide(id, approve){
  const reason = prompt(approve ? 'Approval reason (optional)' : 'Rejection reason', '') || '';
  const d = await call('POST', '/approvals/' + encodeURIComponent(id) + '/decide', {approve, reason});
  if(d){ msg('Decision recorded: ' + d.data.status); document.getElementById('refresh').click(); }
}
async function revoke(id){
  const reason = prompt('Revocation reason', '') || '';
  const d = await call('POST', '/approvals/' + encodeURIComponent(id) + '/revoke', {reason});
  if(d){ msg('Approval revoked'); document.getElementById('refresh').click(); }
}
</script>
</body></html>"""
    html_doc = (template.replace("__COUNTS__", counts).replace("__ROWS__", "".join(rows))
                .replace("__TENANT__", _json_for_script(tenant_id)).replace("__API__", _json_for_script("/api/v1")))
    return html_doc
