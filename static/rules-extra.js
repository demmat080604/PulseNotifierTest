// rules-extra.js — hydrate + save rules keyed by token_id

document.addEventListener('DOMContentLoaded', () => {
  const host = document.getElementById('rules-page');
  if (!host) return;

  const userWalletId = host.getAttribute('data-user-wallet-id') || '0';
  const tbody = document.getElementById('rules-tbody');
  const btnSave = document.getElementById('btn-save-all');
  const btnEnableAll = document.getElementById('btn-enable-all');
  const btnDeselectAll = document.getElementById('btn-deselect-all');
  const tokenSearch = document.getElementById('token-search');

  let tokens = [];    // [{ id, address, symbol, name, decimals }]
  let rules = [];     // [{ token_id, direction, min_notify_amount, enabled }]

  // --- tiny fetch helper that adds JWT if present (uses app.js api() if available) ---
  async function fetchJSON(path, opts = {}) {
    if (window.api) return window.api(path, opts);
    const headers = Object.assign({ 'Accept': 'application/json' }, opts.headers || {});
    const tok = sessionStorage.getItem('jwt');
    if (tok) headers['Authorization'] = 'Bearer ' + tok;
    const res = await fetch(path, Object.assign({}, opts, { headers, credentials: 'include' }));
    if (!res.ok) throw new Error(`${res.status}`);
    return res.json();
  }

  function ruleByTokenId(id) {
    return rules.find(r => Number(r.token_id) === Number(id));
  }

  function formatMin(val) {
    const n = Number(val || 0);
    return Number.isFinite(n) ? n : 0;
  }

  function render() {
    if (!tbody) return;
    const q = (tokenSearch?.value || '').trim().toLowerCase();

    const visible = !q ? tokens : tokens.filter(t => {
      return (t.symbol || '').toLowerCase().includes(q)
          || (t.name || '').toLowerCase().includes(q)
          || (t.address || '').toLowerCase().includes(q);
    });

    if (visible.length === 0) {
      tbody.innerHTML = `<tr><td colspan="4" class="muted">No tokens found.</td></tr>`;
      return;
    }

    const rows = visible.map(t => {
      const r = ruleByTokenId(t.id) || {};
      const dir = r.direction || 'both';
      const min = formatMin(r.min_notify_amount);
      const enabled = r.enabled !== false; // default true

      return `
        <tr data-token-id="${t.id}" data-token-address="${t.address}">
          <td>
            <div style="display:flex;gap:.5rem;align-items:baseline">
              <strong>${t.symbol || '(?)'}</strong>
              <span class="muted">${t.name || ''}</span>
            </div>
            <div class="muted" style="font-size:.85em">${t.address}</div>
          </td>
          <td>
            <select class="dir">
              <option value="both" ${dir === 'both' ? 'selected' : ''}>In & Out</option>
              <option value="in"   ${dir === 'in'   ? 'selected' : ''}>In only</option>
              <option value="out"  ${dir === 'out'  ? 'selected' : ''}>Out only</option>
            </select>
          </td>
          <td>
            <input class="min" type="number" step="any" min="0" value="${min}">
          </td>
          <td style="text-align:center">
            <input class="en" type="checkbox" ${enabled ? 'checked' : ''}>
          </td>
        </tr>
      `;
    }).join('');

    tbody.innerHTML = rows;
  }

  function collectTableRules() {
    return Array.from(tbody.querySelectorAll('tr[data-token-id]')).map(row => {
      const token_id = Number(row.getAttribute('data-token-id'));
      const direction = row.querySelector('select.dir')?.value || 'both';
      const min_notify_amount = parseFloat(row.querySelector('input.min')?.value || '0') || 0;
      const enabled = !!row.querySelector('input.en')?.checked;
      return { token_id, direction, min_notify_amount, enabled };
    });
  }

  async function save() {
    const payload = { rules: collectTableRules() };
    await fetchJSON(`/api/rules/${userWalletId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    // re-fetch to reflect what server actually stored
    rules = await fetchJSON(`/api/rules/${userWalletId}`);
    render();
  }

  async function load() {
    tokens = await fetchJSON(`/api/rules/tokens`);
    rules  = await fetchJSON(`/api/rules/${userWalletId}`);
    render();
  }

  if (btnSave) btnSave.addEventListener('click', save);
  if (btnEnableAll) btnEnableAll.addEventListener('click', () => {
    tbody?.querySelectorAll('input.en').forEach(cb => cb.checked = true);
  });
  if (btnDeselectAll) btnDeselectAll.addEventListener('click', () => {
    tbody?.querySelectorAll('input.en').forEach(cb => cb.checked = false);
  });
  if (tokenSearch) tokenSearch.addEventListener('input', render);

  load().catch(() => {
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="4" class="muted">Please sign in first. <a href="/ui/login">Login</a></td></tr>`;
    }
  });
});
