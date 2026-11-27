/* Dashboard: list of proposals (auto-refresh) + "Connect to Claude" panel. */

let currentFilter = '';
let lastSignature = '';

function renderStats(items) {
  qs('stat-total').textContent = items.length;
  qs('stat-live').textContent = items.filter(p => p.status === 'published').length;
  const approved = items.filter(p => p.status === 'approved');
  const byCurrency = {};
  approved.forEach(p => {
    const total = p.decision ? p.decision.total : p.totals.base_total;
    byCurrency[p.currency] = (byCurrency[p.currency] || 0) + total;
  });
  const parts = Object.keys(byCurrency).map(c => money(byCurrency[c], c));
  qs('stat-approved').textContent = parts.length ? parts.join(' + ') : money(0, 'USD');
  qs('stat-views').textContent = items.reduce((n, p) => n + (p.view_count || 0), 0);
}

function renderList(items) {
  const visible = currentFilter ? items.filter(p => p.status === currentFilter) : items;
  if (!visible.length) {
    qs('list').innerHTML = '<div class="empty">' +
      (items.length ? 'No proposals with this status.' :
        'No proposals yet. Ask Claude: <em>"Create a proposal for Acme Co based on these call notes…"</em> or click <strong>New proposal</strong>.') +
      '</div>';
    return;
  }
  const rows = visible.map(p => {
    const total = money(p.totals.base_total, p.currency);
    const optional = p.totals.optional_total ? '<div class="small muted">+ ' + money(p.totals.optional_total, p.currency) + ' optional</div>' : '';
    const decision = p.decision ? '<div class="small muted">' + (p.decision.decision === 'approved' ? 'Signed by ' : 'Changes requested by ') + esc(p.decision.signer_name) + '</div>' : '';
    return '<tr>' +
      '<td class="title-cell"><a href="/edit/' + p.id + '">' + esc(p.title) + '</a>' +
        (p.source === 'claude' ? ' <span class="tag" title="Created by Claude via MCP">Claude</span>' : '') +
        '<div class="sub">' + esc(p.client_name) + '</div></td>' +
      '<td>' + badge(p.status) + decision + '</td>' +
      '<td class="nowrap"><strong>' + total + '</strong>' + optional + '</td>' +
      '<td class="nowrap">' + (p.view_count || 0) + ' views<div class="small muted">' + (p.comments_count || 0) + ' comments</div></td>' +
      '<td class="nowrap muted small" title="' + esc(fmtDate(p.updated_at, true)) + '">' + timeAgo(p.updated_at) + '</td>' +
      '<td class="right nowrap"><div class="btn-row" style="justify-content:flex-end">' +
        '<a class="btn btn-sm" href="/edit/' + p.id + '">Edit</a>' +
        '<a class="btn btn-sm" href="' + esc(p.public_url) + '" target="_blank" rel="noopener">View</a>' +
        '<button class="btn btn-sm" data-copy="' + esc(p.public_url) + '">Copy link</button>' +
      '</div></td>' +
    '</tr>';
  }).join('');
  qs('list').innerHTML = '<table><thead><tr><th>Proposal</th><th>Status</th><th>Total</th><th>Activity</th><th>Updated</th><th></th></tr></thead><tbody>' + rows + '</tbody></table>';
  qs('list').querySelectorAll('[data-copy]').forEach(b => b.addEventListener('click', () => copyText(b.dataset.copy, 'Public link')));
}

async function refresh(force) {
  try {
    const data = await guard(api('GET', '/api/proposals'));
    const signature = JSON.stringify(data.proposals.map(p => [p.id, p.updated_at, p.view_count, p.comments_count, p.status]));
    if (!force && signature === lastSignature) return;
    const isNew = lastSignature && data.proposals.length > JSON.parse(lastSignature || '[]').length;
    lastSignature = signature;
    renderStats(data.proposals);
    renderList(data.proposals);
    if (isNew) toast('New proposal arrived');
  } catch (err) {
    if (err.status !== 401) toast(err.message, true);
  }
}

function renderConnect(info) {
  const cfg = JSON.stringify(info.claude_desktop_config, null, 2);
  qs('connect-body').innerHTML =
    '<p>Your workspace has its own MCP endpoint. Records Claude creates land in <strong>this</strong> dashboard. No AI runs inside the app - Claude (your subscription) does the thinking and calls these tools: <span class="mono">create_proposal, list_proposals, get_proposal, update_proposal</span>.</p>' +

    '<h3 style="margin-top:18px">1. MCP endpoint</h3>' +
    '<div class="copy-row"><code id="c-url">' + esc(info.mcp_url) + '</code><button class="btn" data-copy-id="c-url">Copy</button></div>' +
    '<div class="help">Send the token below as <span class="mono">Authorization: Bearer &lt;token&gt;</span> - or use the URL that carries the token:</div>' +
    '<div class="copy-row" style="margin-top:6px"><code id="c-url-token">' + esc(info.mcp_url_with_token) + '</code><button class="btn" data-copy-id="c-url-token">Copy</button></div>' +

    '<h3 style="margin-top:18px">2. Workspace token</h3>' +
    '<div class="copy-row"><code id="c-token">' + esc(info.token) + '</code><button class="btn" data-copy-id="c-token">Copy</button><button class="btn btn-danger" id="rotate">Regenerate</button></div>' +

    '<h3 style="margin-top:18px">3a. Claude Desktop on this computer (no deployment)</h3>' +
    '<ol class="steps">' +
      '<li>Keep <span class="mono">python3 server.py</span> running.</li>' +
      '<li>Claude Desktop → Settings → Developer → <strong>Edit Config</strong> (opens <span class="mono">claude_desktop_config.json</span>).</li>' +
      '<li>Paste this snippet (merge into <span class="mono">mcpServers</span> if you already have servers), save, restart Claude Desktop.</li>' +
    '</ol>' +
    '<div class="copy-row"><pre id="c-cfg">' + esc(cfg) + '</pre><button class="btn" data-copy-id="c-cfg">Copy</button></div>' +
    '<div class="help">The bridge script <span class="mono">' + esc(info.stdio_bridge_path) + '</span> forwards Claude\'s messages to the HTTP endpoint above.</div>' +

    '<h3 style="margin-top:18px">3b. Claude.ai / Claude Desktop custom connector (needs a public HTTPS URL)</h3>' +
    '<ol class="steps">' +
      '<li>Expose the server over HTTPS (deploy it, or run a tunnel such as <span class="mono">ngrok http 8000</span>).</li>' +
      '<li>Claude → Settings → <strong>Connectors</strong> → <strong>Add custom connector</strong>.</li>' +
      '<li>Paste <span class="mono">https://&lt;your-host&gt;/mcp/' + esc(info.token) + '</span> and save.</li>' +
    '</ol>' +

    '<h3 style="margin-top:18px">4. Try it</h3>' +
    '<div class="copy-row"><pre id="c-prompt">I just finished a call with Acme Logistics. They need a new customer portal: login, shipment tracking, invoice download, admin panel. Budget around $40k, 10 weeks, 50% upfront. Create a proposal in ScopeSign with a couple of optional add-ons and give me the links.</pre><button class="btn" data-copy-id="c-prompt">Copy</button></div>' +
    '<p class="help">Claude will call <span class="mono">create_proposal</span> and reply with the Edit link (this dashboard) and the Public link (what your client sees). Database: ' + esc(info.database) + '</p>';

  qs('connect-body').querySelectorAll('[data-copy-id]').forEach(b => {
    b.addEventListener('click', () => copyText(qs(b.dataset.copyId).textContent, 'Copied'));
  });
  qs('rotate').addEventListener('click', async () => {
    if (!confirm('Regenerate the token? Claude connections using the old token will stop working.')) return;
    const fresh = await guard(api('POST', '/api/connect-info/rotate'));
    renderConnect(fresh);
    toast('Token regenerated');
  });
}

async function openConnect() {
  qs('connect-modal').classList.remove('hidden');
  try {
    renderConnect(await guard(api('GET', '/api/connect-info')));
  } catch (err) {
    qs('connect-body').textContent = err.message;
  }
}

async function init() {
  setupTopbarAuth();
  try {
    const me = await guard(api('GET', '/api/me'));
    qs('workspace-name').textContent = me.workspace.name;
  } catch (e) { return; }

  qs('filters').addEventListener('click', (e) => {
    const tab = e.target.closest('.tab');
    if (!tab) return;
    qs('filters').querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
    currentFilter = tab.dataset.status;
    refresh(true);
  });
  qs('new-proposal').addEventListener('click', async () => {
    try {
      const created = await guard(api('POST', '/api/proposals'));
      location.href = '/edit/' + created.id;
    } catch (err) { toast(err.message, true); }
  });
  qs('open-connect').addEventListener('click', openConnect);
  qs('close-connect').addEventListener('click', () => qs('connect-modal').classList.add('hidden'));
  qs('connect-modal').addEventListener('click', (e) => { if (e.target === qs('connect-modal')) qs('connect-modal').classList.add('hidden'); });
  if (location.hash === '#connect') openConnect();

  await refresh(true);
  setInterval(() => refresh(false), 4000);
}

init();
