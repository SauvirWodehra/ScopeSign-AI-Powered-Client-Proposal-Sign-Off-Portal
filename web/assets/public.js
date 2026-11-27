/* Public proposal page for the client: read, pick add-ons, comment, approve / request changes. */

const slug = location.pathname.split('/').pop();
let p = null;
let selected = new Set();   // indexes of optional line items the client ticked

function locked() { return p.status === 'approved' || p.status === 'declined'; }

function renderBanner() {
  const d = p.decision;
  if (p.status === 'approved' && d) {
    qs('banner').innerHTML = '<div class="banner banner-success">✓ Approved and signed by <span class="sig">' + esc(d.signer_name) + '</span> on ' + fmtDate(d.created_at, true) +
      ' · Agreed total ' + money(d.total, p.currency) + '</div>';
  } else if (p.status === 'declined' && d) {
    qs('banner').innerHTML = '<div class="banner banner-danger">Changes requested by <strong>' + esc(d.signer_name) + '</strong> on ' + fmtDate(d.created_at, true) +
      (d.note ? '<div class="pre" style="margin-top:6px;font-weight:400">' + esc(d.note) + '</div>' : '') + '</div>';
  } else {
    qs('banner').innerHTML = p.valid_until && new Date(p.valid_until) < new Date(new Date().toDateString())
      ? '<div class="banner banner-warn">This quote expired on ' + fmtDate(p.valid_until) + '. You can still comment; please ask for an updated version.</div>' : '';
  }
}

function renderPricing() {
  const rows = p.line_items.map((it, i) => {
    const on = !it.optional || selected.has(i);
    const control = it.optional
      ? '<label class="check"><input type="checkbox" data-i="' + i + '"' + (selected.has(i) ? ' checked' : '') + (locked() ? ' disabled' : '') + '> <span class="tag">Optional</span></label>'
      : '';
    return '<tr class="price-row' + (it.optional ? ' optional' : '') + (on ? '' : ' off') + '">' +
      '<td style="width:34px">' + control + '</td>' +
      '<td><div class="name">' + esc(it.name) + '</div>' + (it.description ? '<div class="desc">' + esc(it.description) + '</div>' : '') + '</td>' +
      '<td class="right nowrap muted small">' + (+it.quantity !== 1 ? esc(it.quantity) + ' × ' + money(it.unit_price, p.currency) : '') + '</td>' +
      '<td class="right nowrap"><strong>' + money(it.line_total, p.currency) + '</strong></td>' +
    '</tr>';
  }).join('');
  qs('pricing').innerHTML = '<tbody>' + rows + '</tbody>';
  qs('pricing').querySelectorAll('input[type=checkbox]').forEach(cb => cb.addEventListener('change', () => {
    const i = +cb.dataset.i;
    if (cb.checked) selected.add(i); else selected.delete(i);
    renderPricing();
  }));
  const hasOptional = p.line_items.some(it => it.optional);
  qs('pricing-help').classList.toggle('hidden', !hasOptional || locked());

  let base = 0, addons = 0;
  p.line_items.forEach((it, i) => { if (!it.optional) base += it.line_total; else if (selected.has(i)) addons += it.line_total; });
  qs('totals').innerHTML =
    '<div><span>Base</span><span>' + money(base, p.currency) + '</span></div>' +
    (hasOptional ? '<div><span>Selected add-ons</span><span>' + money(addons, p.currency) + '</span></div>' : '') +
    '<div class="grand"><span>Total</span><span>' + money(base + addons, p.currency) + '</span></div>';
}

function renderComments() {
  const list = p.comments || [];
  qs('comments-count').textContent = list.length ? '(' + list.length + ')' : '';
  qs('comments').innerHTML = list.length
    ? list.map(c => '<div class="comment"><span class="who">' + esc(c.author_name) + '</span><span class="when">' + fmtDate(c.created_at, true) + '</span><div class="body">' + esc(c.body) + '</div></div>').join('')
    : '<div class="help">No comments yet.</div>';
}

function render() {
  document.title = p.title + ' · ScopeSign';
  qs('prepared-by').textContent = p.prepared_by || 'ScopeSign';
  qs('title').textContent = p.title;
  qs('client').textContent = p.client_name;
  qs('valid').textContent = p.valid_until ? ' · valid until ' + fmtDate(p.valid_until) : '';
  qs('summary').textContent = p.summary;
  qs('scope').innerHTML = p.scope.map((s, i) =>
    '<div class="scope-item"><span class="num">' + (i + 1) + '</span><div><div class="t">' + esc(s.title) + '</div>' +
    (s.description ? '<div class="muted">' + esc(s.description) + '</div>' : '') + '</div></div>').join('') || '<p class="muted">—</p>';
  qs('timeline-section').classList.toggle('hidden', !p.timeline.length);
  qs('timeline').innerHTML = p.timeline.map(t => '<li><div><strong>' + esc(t.milestone) + '</strong></div><div class="when">' + esc(t.when) + '</div></li>').join('');
  qs('terms-section').classList.toggle('hidden', !p.terms);
  qs('terms').textContent = p.terms;
  qs('views').textContent = (p.view_count || 0) + ' views';

  if (locked() && p.decision) selected = new Set(p.decision.selected_items || []);
  renderBanner();
  renderPricing();
  renderComments();
  qs('decision-section').classList.toggle('hidden', locked());
}

async function init() {
  try {
    p = await api('GET', '/api/public/' + slug);
  } catch (err) {
    qs('loading').classList.add('hidden');
    qs('unavailable').classList.remove('hidden');
    qs('unavailable-msg').textContent = err.message;
    return;
  }
  qs('loading').classList.add('hidden');
  qs('doc').classList.remove('hidden');
  render();

  qs('comment-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    qs('comment-error').textContent = '';
    qs('comment-btn').disabled = true;
    try {
      const res = await api('POST', '/api/public/' + slug + '/comments', { author_name: qs('c_name').value, body: qs('c_body').value });
      p.comments.push(res.comment);
      qs('c_body').value = '';
      renderComments();
      toast('Comment posted');
    } catch (err) {
      qs('comment-error').textContent = err.errors ? err.errors.join(' · ') : err.message;
    } finally { qs('comment-btn').disabled = false; }
  });

  async function decide(decision) {
    qs('approve-error').textContent = '';
    qs('approve-btn').disabled = true;
    try {
      p = await api('POST', '/api/public/' + slug + '/decision', {
        decision, signer_name: qs('signer_name').value, signer_email: qs('signer_email').value,
        agreed: qs('agreed').checked, note: qs('note').value, selected_items: Array.from(selected),
      });
      render();
      window.scrollTo({ top: 0, behavior: 'smooth' });
      toast(decision === 'approved' ? 'Thank you - proposal approved' : 'Change request sent');
    } catch (err) {
      qs('approve-error').textContent = err.errors ? err.errors.join(' · ') : err.message;
    } finally { qs('approve-btn').disabled = false; }
  }
  qs('approve-form').addEventListener('submit', (e) => { e.preventDefault(); decide('approved'); });
  qs('request-changes-btn').addEventListener('click', () => { qs('changes-box').classList.toggle('hidden'); qs('note').focus(); });
  qs('send-changes-btn').addEventListener('click', () => decide('declined'));
}

init();
