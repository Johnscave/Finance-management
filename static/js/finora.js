(function () {
  'use strict';
  const csrf = () => document.querySelector('meta[name=csrf-token]').content;
  const $ = (s, r = document) => r.querySelector(s);
  const post = (url, data) => fetch(url, {
    method: 'POST', credentials: 'same-origin',
    headers: { 'X-CSRFToken': csrf(), 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams(data || {}),
  });

  const levelMap = { success: 'success', error: 'error', warning: 'warning', info: 'success', debug: 'success' };
  function toast(text, level) {
    const box = $('#toasts'); if (!box) return;
    const el = document.createElement('div');
    el.className = 'toast ' + (levelMap[level] || 'success');
    el.textContent = text;  
    box.appendChild(el);          
    setTimeout(() => el.remove(), 4500);
  }
  window.Finora = { toast };
  document.querySelectorAll('.toast-seed').forEach((s) => toast(s.textContent, s.dataset.level));

  const root = document.documentElement;
  function applyTheme(pref) {
    const dark = pref === 'dark' || (pref === 'system' && matchMedia('(prefers-color-scheme: dark)').matches);
    root.dataset.theme = dark ? 'dark' : 'light'; root.dataset.themeSetting = pref;
    localStorage.setItem('finora-theme', pref);
  }
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    if (root.dataset.themeSetting === 'system') applyTheme('system');
  });
  const themeBtn = $('#theme-btn');
  if (themeBtn) themeBtn.addEventListener('click', () => {
    const order = ['light', 'dark', 'system'];
    const next = order[(order.indexOf(root.dataset.themeSetting) + 1) % 3];
    applyTheme(next);
    post('/profile/theme/', { theme: next });
    toast('Theme: ' + next);
  });

  document.querySelectorAll('#theme-seg input[name=theme]').forEach((r) => {
    r.checked = r.value === root.dataset.themeSetting;
    r.addEventListener('change', () => { applyTheme(r.value); post('/profile/theme/', { theme: r.value }); toast('Theme: ' + r.value); });
  });

  const sb = $('#sidebar'), scrim = $('#scrim');
  const toggle = (open) => { sb.classList.toggle('open', open); scrim.classList.toggle('show', open); };
  if ($('#menu-btn')) { $('#menu-btn').onclick = () => toggle(true); scrim.onclick = () => toggle(false); }

  const g = $('#greeting-word');
  if (g) { const h = new Date().getHours(); g.textContent = h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'; }

  const btn = $('#notif-btn');
  if (btn) {
    const panel = $('#notif-panel'), list = $('#notif-list'), badge = $('#notif-badge');
    const ago = (iso) => {
      const s = (Date.now() - new Date(iso)) / 1000;
      return s < 60 ? 'just now' : s < 3600 ? Math.floor(s / 60) + ' min ago' : s < 86400 ? Math.floor(s / 3600) + ' h ago' : new Date(iso).toLocaleDateString();
    };
    async function load() {
      const r = await fetch(list.dataset.url, { credentials: 'same-origin' }); if (!r.ok) return;
      const d = await r.json();
      badge.hidden = d.unread === 0; badge.textContent = d.unread > 9 ? '9+' : d.unread;
      list.replaceChildren();
      if (!d.items.length) { const e = document.createElement('li'); e.className = 'notif-empty'; e.textContent = "You're all caught up."; list.appendChild(e); }
      d.items.forEach((n) => {
        const li = document.createElement('li'); if (!n.is_read) li.className = 'unread';
        const t = document.createElement('strong'); t.textContent = n.title;
        const m = document.createElement('span'); m.textContent = n.message;
        const a = document.createElement('small'); a.textContent = ago(n.created_at);
        li.append(t, m, a); list.appendChild(li);
      });
    }
    btn.onclick = async (e) => { e.stopPropagation(); panel.hidden = !panel.hidden; btn.setAttribute('aria-expanded', !panel.hidden); if (!panel.hidden) await load(); };
    $('#notif-read').onclick = async () => { await post(list.dataset.readUrl); load(); };
    document.addEventListener('click', (e) => { if (!panel.contains(e.target)) panel.hidden = true; });
    load();
  }

  const hint = $('#hint');
  if (hint) $('#hint-ok').onclick = () => { hint.remove(); post(hint.dataset.url, { key: hint.dataset.key }); };

  const dlg = $('#confirm-dialog');
  document.querySelectorAll('form.js-confirm').forEach((f) => f.addEventListener('submit', (e) => {
    if (!dlg || !dlg.showModal) return;       
    e.preventDefault();
    $('#confirm-text').textContent = f.dataset.confirm || '';
    dlg.returnValue = ''; dlg.showModal();
    dlg.onclose = () => { if (dlg.returnValue === 'ok') f.submit(); };
  }));

  const motionItems = document.querySelectorAll('.kpi, .card, .table-card, .form-card, .budget, .insight');
  if (motionItems.length && 'IntersectionObserver' in window && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.documentElement.classList.add('motion-ready');
    const reveal = new IntersectionObserver((entries, observer) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('motion-in');
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -24px 0px' });
    motionItems.forEach((item, index) => {
      item.style.transitionDelay = Math.min(index % 6, 5) * 55 + 'ms';
      reveal.observe(item);
    });
  }

  document.querySelectorAll('.btn, .icon-btn').forEach((control) => {
    control.addEventListener('pointerdown', () => control.classList.add('is-pressed'));
    ['pointerup', 'pointercancel', 'pointerleave'].forEach((eventName) => {
      control.addEventListener(eventName, () => control.classList.remove('is-pressed'));
    });
  });

  document.querySelectorAll('input[name=period], #period-select').forEach((el) => el.addEventListener('change', () => {
    const v = (document.querySelector('input[name=period]:checked') || $('#period-select') || {}).value;
    const c = $('#custom-fields'), b = $('#budget-field');
    if (c) c.hidden = v !== 'custom'; if (b) b.hidden = v !== 'budget';
  }));
})();
