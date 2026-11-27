/* Editor: full manual editing of a proposal + live client activity. */

const proposalId = location.pathname.split('/').pop();
let state = null;      // editable copy of the proposal
let dirty = false;
let saving = false;

const SCALAR_FIELDS = ['title', 'client_name', 'client_email', 'currency', 'valid_until', 'status', 'summary', 'terms'];

function markDirty() {
  dirty = true;
  qs('dirty').textContent = 'Unsaved changes';
}

function markClean() {
  dirty = false;
  qs('dirty').textContent = '';
}

/* ---------- rendering ---------- */

function renderScalars() {
  SCALAR_FIELDS.forEach(f => { qs('f-' + f).value = state[f] == null ? '' : state[f]; });
  qs('status-badge').innerHTML = badge(state.status) + (state.source === 'claude' ? ' <span class="tag">Created by Claude</span>' : '');
  qs('view-public').href = state.public_url;
  qs('public-url').textContent = state.public_url;
  qs('share-help').textContent = state.status === 'draft'
    ? 'Draft: the public link shows "not available" until you publish.'
    : 'Live: anyone with this link can read, comment and approve.';
  const publishLabel = state.status === 'published' ? 'Unpublish' : (state.status === 'draft' ? 'Publish' : 'Reopen');
  ['publish', 'publish-2'].forEach(id => {
    const b = qs(id);
    b.textContent = publishLabel;
    b.className = 'btn ' + (state.status === 'published' ? '' : 'btn-success');
  });
  qs('meta-created').textContent = fmtDate(state.created_at, true);
  qs('meta-source').textContent = state.source === 'claude' ? 'Claude (via MCP)' : 'Manual';
  qs('meta-id').textContent = state.id;
  qs('meta-id-2').textContent = state.id;
}

function renderScope() {
  qs('scope-list').innerHTML = state.scope.map((it, i) =>
    '<div class="item" data-i="' + i + '">' +
      '<div class="item-head"><span class="idx">' + (i + 1) + '</span>' +
        '<input type="text" data-k="title" placeholder="Deliverable title" value="' + esc(it.title) + '">' +
        '<button class="icon-btn" data-remove title="Remove">×</button></div>' +
      '<div class="field"><textarea data-k="description" rows="2" placeholder="What is included">' + esc(it.description) + '</textarea></div>' +
    '</div>').join('') || '<div class="muted small">No scope items yet.</div>';
}

function renderTimeline() {
  qs('timeline-list').innerHTML = state.timeline.map((it, i) =>
    '<div class="item" data-i="' + i + '">' +
      '<div class="item-head"><span class="idx">' + (i + 1) + '</span>' +
        '<input type="text" data-k="milestone" placeholder="Milestone" value="' + esc(it.milestone) + '">' +
        '<input type="text" data-k="when" placeholder="When (e.g. Week 3)" value="' + esc(it.when) + '" style="max-width:180px">' +
        '<button class="icon-btn" data-remove title="Remove">×</button></div>' +
    '</div>').join('') || '<div class="muted small">No milestones yet.</div>';
}

function renderLines() {
  qs('line-list').innerHTML = state.line_items.map((it, i) =>
    '<div class="item" data-i="' + i + '">' +
      '<div class="item-head"><span class="idx">' + (i + 1) + '</span>' +
        '<input type="text" data-k="name" placeholder="Item name" value="' + esc(it.name) + '">' +
        '<button class="icon-btn" data-remove title="Remove">×</button></div>' +
      '<div class="field"><input type="text" data-k="description" placeholder="Short description (optional)" value="' + esc(it.description) + '"></div>' +
      '<div class="line-grid">' +
        '<div class="field"><label>Qty</label><input type="number" min="0" step="any" data-k="quantity" value="' + esc(it.quantity) + '"></div>' +
        '<div class="field"><label>Unit price</label><input type="number" min="0" step="any" data-k="unit_price" value="' + esc(it.unit_price) + '"></div>' +
        '<div class="field" style="align-self:end"><label class="check"><input type="checkbox" data-k="optional"' + (it.optional ? ' checked' : '') + '> Optional add-on (client chooses)</label></div>' +
      '</div>' +
      '<div class="small right muted">Line total: <strong class="line-total">' + money((+it.quantity || 0) * (+it.unit_price || 0), state.currency) + '</strong></div>' +
    '</div>').join('') || '<div class="muted small">No line items yet.</div>';
  renderTotals();
}

function renderTotals() {
  let base = 0, optional = 0;
  state.line_items.forEach(it => {
    const t = (+it.quantity || 0) * (+it.unit_price || 0);
    if (it.optional) optional += t; else base += t;
  });
  qs('totals').innerHTML =
    '<div><span>Base total</span><strong>' + money(base, state.currency) + '</strong></div>' +
    (optional ? '<div><span>Optional add-ons</span><span>+ ' + money(optional, state.currency) + '</span></div>' : '') +
    '<div class="grand"><span>Client pays</span><span>' + money(base, state.currency) + (optional ? ' – ' + money(base + optional, state.currency) : '') + '</span></div>';
}

function renderActivity(p) {
  const views = p.view_count || 0;
  qs('activity-kv').innerHTML =
    '<dt>Status</dt><dd>' + badge(p.status) + '</dd>' +
    '<dt>Views</dt><dd>' + views + '</dd>' +
    '<dt>Published</dt><dd>' + (p.published_at ? fmtDate(p.published_at, true) : '—') + '</dd>';
  const d = p.decision;
  if (d) {
    const picked = (d.selected_items || []).map(i => p.line_items[i] ? esc(p.line_items[i].name) : '#' + i);
    qs('decision-box').innerHTML = d.decision === 'approved'
      ? '<div class="banner banner-success" style="margin:12px 0 0">✓ Approved &amp; signed by <strong>' + esc(d.signer_name) + '</strong>' +
          (d.signer_email ? ' (' + esc(d.signer_email) + ')' : '') + '<br><span class="small">' + fmtDate(d.created_at, true) +
          ' · Total ' + money(d.total, p.currency) + (picked.length ? ' · Add-ons: ' + picked.join(', ') : ' · No add-ons') + '</span></div>'
      : '<div class="banner banner-danger" style="margin:12px 0 0">Changes requested by <strong>' + esc(d.signer_name) + '</strong><br><span class="small">' + fmtDate(d.created_at, true) + '</span>' +
          (d.note ? '<div class="pre" style="margin-top:6px;font-weight:400">' + esc(d.note) + '</div>' : '') + '</div>';
  } else {
    qs('decision-box').innerHTML = '<div class="help" style="margin-top:8px">No decision yet.</div>';
  }
  const comments = p.comments || [];
  qs('comments-count').textContent = comments.length ? '(' + comments.length + ')' : '';
  qs('comments').innerHTML = comments.length
    ? comments.slice().reverse().map(c => '<div class="comment"><span class="who">' + esc(c.author_name) + '</span><span class="when">' + timeAgo(c.created_at) + '</span><div class="body">' + esc(c.body) + '</div></div>').join('')
    : '<div class="help">No comments from the client yet.</div>';
  qs('activity-updated').textContent = 'updated ' + new Date().toLocaleTimeString();
}

function renderAll() {
  renderScalars();
  renderScope();
  renderTimeline();
  renderLines();
  renderActivity(state);
}

/* ---------- state binding ---------- */

function bindList(containerId, key, afterChange) {
  const el = qs(containerId);
  el.addEventListener('input', (e) => {
    const item = e.target.closest('.item');
    if (!item) return;
    const i = +item.dataset.i, k = e.target.dataset.k;
    if (k == null) return;
    state[key][i][k] = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
    markDirty();
    if (afterChange) afterChange(item, i);
  });
  el.addEventListener('change', (e) => {
    if (e.target.type === 'checkbox') {
      const item = e.target.closest('.item');
      state[key][+item.dataset.i][e.target.dataset.k] = e.target.checked;
      markDirty();
      if (afterChange) afterChange(item, +item.dataset.i);
    }
  });
  el.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-remove]');
    if (!btn) return;
    const i = +btn.closest('.item').dataset.i;
    state[key].splice(i, 1);
    markDirty();
    renderers[key]();
  });
}

const renderers = { scope: renderScope, timeline: renderTimeline, line_items: renderLines };

/* ---------- persistence ---------- */

function payloadFromState() {
  const body = {};
  SCALAR_FIELDS.forEach(f => { body[f] = state[f] == null ? '' : state[f]; });
  body.currency = (body.currency || 'USD').toUpperCase();
  body.scope = state.scope;
  body.timeline = state.timeline;
  body.line_items = state.line_items.map(it => ({
    name: it.name, description: it.description || '',
    quantity: it.quantity === '' ? 1 : +it.quantity, unit_price: it.unit_price === '' ? 0 : +it.unit_price,
    optional: !!it.optional,
  }));
  return body;
}

async function save(extra) {
  if (saving) return;
  saving = true;
  ['save', 'save-2', 'publish', 'publish-2'].forEach(id => qs(id).disabled = true);
  try {
    const body = Object.assign(payloadFromState(), extra || {});
    const updated = await guard(api('PUT', '/api/proposals/' + proposalId, body));
    state = updated;
    markClean();
    renderAll();
    toast(extra && extra.status ? 'Saved · now ' + extra.status : 'Saved');
  } catch (err) {
    toast(err.errors ? err.errors.join(' · ') : err.message, true);
  } finally {
    saving = false;
    ['save', 'save-2', 'publish', 'publish-2'].forEach(id => qs(id).disabled = false);
  }
}

async function togglePublish() {
  const next = state.status === 'published' ? 'draft' : 'published';
  if (state.status === 'approved' || state.status === 'declined') {
    if (!confirm('This proposal already has a client decision. Reopen it as published? The client will be able to decide again.')) return;
  }
  await save({ status: next });
}

async function refreshActivity() {
  try {
    const fresh = await guard(api('GET', '/api/proposals/' + proposalId));
    renderActivity(fresh);
    // Keep status in sync if the client just approved/declined, without touching unsaved edits.
    if (fresh.status !== state.status && !dirty) { state = fresh; renderAll(); }
    else if (fresh.status !== state.status) { state.status = fresh.status; renderScalars(); }
  } catch (e) { /* ignore transient errors */ }
}

/* ---------- init ---------- */

async function init() {
  setupTopbarAuth();
  try {
    state = await guard(api('GET', '/api/proposals/' + proposalId));
  } catch (err) {
    if (err.status !== 401) qs('loading').textContent = err.message;
    return;
  }
  qs('loading').classList.add('hidden');
  qs('editor').classList.remove('hidden');
  renderAll();

  SCALAR_FIELDS.forEach(f => qs('f-' + f).addEventListener('input', (e) => {
    state[f] = e.target.value;
    markDirty();
    if (f === 'currency') renderLines();
    if (f === 'status') qs('status-badge').innerHTML = badge(state.status);
  }));

  bindList('scope-list', 'scope');
  bindList('timeline-list', 'timeline');
  bindList('line-list', 'line_items', (item, i) => {
    const it = state.line_items[i];
    item.querySelector('.line-total').textContent = money((+it.quantity || 0) * (+it.unit_price || 0), state.currency);
    renderTotals();
  });

  qs('add-scope').addEventListener('click', () => { state.scope.push({ title: '', description: '' }); markDirty(); renderScope(); });
  qs('add-timeline').addEventListener('click', () => { state.timeline.push({ milestone: '', when: '' }); markDirty(); renderTimeline(); });
  qs('add-line').addEventListener('click', () => { state.line_items.push({ name: '', description: '', quantity: 1, unit_price: 0, optional: false }); markDirty(); renderLines(); });

  ['save', 'save-2'].forEach(id => qs(id).addEventListener('click', () => save()));
  ['publish', 'publish-2'].forEach(id => qs(id).addEventListener('click', togglePublish));
  qs('copy-url').addEventListener('click', () => copyText(state.public_url, 'Public link'));
  qs('delete').addEventListener('click', async () => {
    if (!confirm('Delete this proposal and all its comments? This cannot be undone.')) return;
    try {
      await guard(api('DELETE', '/api/proposals/' + proposalId));
      location.href = '/';
    } catch (err) { toast(err.message, true); }
  });

  window.addEventListener('beforeunload', (e) => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });
  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
  });
  setInterval(refreshActivity, 6000);
}

init();
