/* app.js — FULL REPLACEMENT */

/* ============== Shared helpers ============== */
function getJWT() { return sessionStorage.getItem('jwt') || ''; }
function setJWT(tok) { sessionStorage.setItem('jwt', tok); }
function clearJWT() { sessionStorage.removeItem('jwt'); }

async function api(path, opts = {}) {
  const headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
  const tok = getJWT();
  if (tok) headers['Authorization'] = 'Bearer ' + tok;

  const res = await fetch(path, Object.assign({}, opts, { headers, credentials: 'include' }));
  if (res.status === 401) throw new Error('unauthorized');
  if (!res.ok) {
    const t = await res.text().catch(() => '');
    throw new Error(t || ('HTTP ' + res.status));
  }
  const ct = res.headers.get('content-type') || '';
  return ct.includes('application/json') ? res.json() : res.text();
}

function setToggleBtn(btn, enabled) {
  if (!btn) return;
  btn.textContent = enabled ? 'Pause' : 'Resume';
  btn.dataset.enabled = String(!!enabled);
  btn.classList.toggle('btn--ghost', !enabled);
}

/* ============== Navbar auth state ============== */
document.addEventListener('DOMContentLoaded', () => {
  const btnLogin = document.getElementById('btn-login');
  const btnLogout = document.getElementById('btn-logout');
  const authed = !!getJWT();

  if (btnLogin) btnLogin.classList.toggle('hidden', authed);
  if (btnLogout) btnLogout.classList.toggle('hidden', !authed);

  if (btnLogout) {
    btnLogout.addEventListener('click', () => {
      clearJWT();
      // if backend uses server session too, let it clear cookies:
      window.location.href = '/ui/login';
    });
  }
});

/* ============== Login page (code exchange) ============== */
document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('form-login');
  const statusEl = document.getElementById('login-status');

  // If already signed in, skip login page.
  if (form && getJWT()) {
    window.location.href = '/';
    return;
  }
  if (!form) return;

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fd = new FormData(form);
    const code = (fd.get('code') || '').toString().trim().toUpperCase();

    if (statusEl) statusEl.textContent = 'Signing in…';
    try {
      const data = await api('/api/auth/exchange', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code })
      });
      if (!data || !data.access_token) throw new Error('Missing token');
      setJWT(data.access_token);

      if (statusEl) statusEl.textContent = 'Signed in! Redirecting…';
      setTimeout(() => (window.location.href = '/'), 350);
    } catch (e) {
      if (statusEl) statusEl.textContent = 'Login failed: ' + (e?.message || 'error');
    }
  });
});

/* ============== Dashboard: wallets table ============== */
document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('form-add-wallet');
  const tbody = document.getElementById('wallets-tbody');
  const empty = document.getElementById('wallets-empty');
  const rowTpl = document.getElementById('tpl-wallet-row');

  function setStatusChip(el, enabled) {
    if (!el) return;
    el.textContent = enabled ? 'Active' : 'Paused';
    el.classList.toggle('ok', enabled);
    el.classList.toggle('muted', !enabled);
  }

  async function refresh() {
    if (!tbody) return;
    try {
      const rows = await api('/api/wallets');
      tbody.innerHTML = '';

      rows.forEach((r) => {
        const tr = rowTpl ? rowTpl.content.firstElementChild.cloneNode(true) : document.createElement('tr');
        tr.dataset.walletId = r.user_wallet_id;

        const addrEl = tr.querySelector('.addr');
        const nameEl = tr.querySelector('.name');
        const statusEl = tr.querySelector('.status');
        const btnToggle = tr.querySelector('.btn-toggle');
        const btnDelete = tr.querySelector('.btn-del');
        const btnRules = tr.querySelector('.btn-rules');

        if (addrEl) addrEl.textContent = r.address;
        if (nameEl) nameEl.textContent = r.label || '—';
        setStatusChip(statusEl, r.enabled);
        setToggleBtn(btnToggle, r.enabled);

        if (btnToggle) {
          btnToggle.addEventListener('click', async () => {
            btnToggle.disabled = true;
            try {
              const data = await api(`/api/wallets/${r.user_wallet_id}/toggle`, { method: 'POST' });
              const newEnabled =
                data && typeof data.enabled === 'boolean' ? data.enabled : btnToggle.dataset.enabled !== 'true';
              setStatusChip(statusEl, newEnabled);
              setToggleBtn(btnToggle, newEnabled);
            } catch (e) {
              alert('Toggle failed: ' + (e?.message || 'error'));
            } finally {
              btnToggle.disabled = false;
            }
          });
        }

        if (btnDelete) {
          btnDelete.addEventListener('click', async () => {
            if (!confirm('Delete this wallet?')) return;
            btnDelete.disabled = true;
            try {
              await api(`/api/wallets/${r.user_wallet_id}`, { method: 'DELETE' });
              refresh();
            } catch (e) {
              alert('Delete failed: ' + (e?.message || 'error'));
              btnDelete.disabled = false;
            }
          });
        }

        if (btnRules) {
          btnRules.addEventListener('click', () => {
            window.location.href = `/ui/rules?user_wallet_id=${r.user_wallet_id}`;
          });
        }

        tbody.appendChild(tr);
      });

      if (empty) empty.classList.toggle('hidden', rows.length > 0);
    } catch (e) {
      // Not signed in or API error
      tbody.innerHTML =
        '<tr><td colspan="4" class="muted">Sign in to view your wallets. <a href="/ui/login">Login</a></td></tr>';
      if (empty) empty.classList.add('hidden');
    }
  }

  if (form) {
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(form);
      const address = (fd.get('address') || '').toString().trim();
      const name = (fd.get('name') || '').toString().trim();
      const enabled = !!fd.get('enabled');

      if (!address) {
        alert('Enter a wallet address.');
        return;
      }

      try {
        await api('/api/wallets', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ address, name, enabled })
        });
        form.reset();
        refresh();
      } catch (e) {
        alert('Add failed: ' + (e?.message || 'error'));
      }
    });
  }

  if (tbody) refresh();
});

/* ============== (Optional) small utilities ============== */
// Expose for debugging if needed
window.PulseUI = {
  getJWT,
  setJWT,
  clearJWT,
  api
};
