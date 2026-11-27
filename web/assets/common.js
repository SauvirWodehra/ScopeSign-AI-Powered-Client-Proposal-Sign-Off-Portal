/* Shared helpers for all pages (no frameworks). */

async function api(method, path, body) {
  const options = { method, headers: { Accept: 'application/json' }, credentials: 'same-origin' };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const res = await fetch(path, options);
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok) {
    const err = new Error((data && data.error) || ('Request failed (' + res.status + ')'));
    err.status = res.status;
    err.errors = (data && data.errors) || [err.message];
    throw err;
  }
  return data;
}

function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function money(amount, currency) {
  const n = Number(amount) || 0;
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency: currency || 'USD' }).format(n);
  } catch (e) {
    return (currency || 'USD') + ' ' + n.toFixed(2);
  }
}

function fmtDate(iso, withTime) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const opts = withTime ? { dateStyle: 'medium', timeStyle: 'short' } : { dateStyle: 'medium' };
  return new Intl.DateTimeFormat(undefined, opts).format(d);
}

function timeAgo(iso) {
  if (!iso) return '—';
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (isNaN(diff)) return iso;
  if (diff < 60) return 'just now';
  if (diff < 3600) return Math.floor(diff / 60) + ' min ago';
  if (diff < 86400) return Math.floor(diff / 3600) + ' h ago';
  if (diff < 86400 * 14) return Math.floor(diff / 86400) + ' d ago';
  return fmtDate(iso);
}

function badge(status) {
  return '<span class="badge badge-' + esc(status) + '">' + esc(status) + '</span>';
}

let toastTimer = null;
function toast(message, isError) {
  let el = document.getElementById('toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'toast';
    el.className = 'toast';
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.className = 'toast show' + (isError ? ' error' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = 'toast'; }, isError ? 4500 : 2200);
}

async function copyText(text, label) {
  try {
    await navigator.clipboard.writeText(text);
    toast((label || 'Copied') + ' to clipboard');
  } catch (e) {
    window.prompt('Copy this value:', text);
  }
}

function qs(id) { return document.getElementById(id); }

function setupTopbarAuth() {
  const out = qs('logout');
  if (out) out.addEventListener('click', async () => { await api('POST', '/api/logout'); location.href = '/login'; });
}

// Redirect to login on any 401 from the owner API.
function guard(promise) {
  return promise.catch((err) => {
    if (err.status === 401) { location.href = '/login?next=' + encodeURIComponent(location.pathname); }
    throw err;
  });
}
