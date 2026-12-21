(function () {
  const form = document.getElementById('forecast-form');
  const updateBtn = document.getElementById('forecast-update-btn');
  if (form && updateBtn) {
    let submitting = false;
    form.addEventListener('submit', (ev) => {
      if (submitting) {
        ev.preventDefault();
        return;
      }
      submitting = true;
      updateBtn.disabled = true;
      updateBtn.textContent = 'Updating…';
    });
  }

  const node = document.getElementById('forecast-chart-data');
  const svg = document.getElementById('forecast-chart');
  if (!node || !svg) return;

  let data;
  try {
    data = JSON.parse(node.textContent);
  } catch (_err) {
    return;
  }

  const NS = 'http://www.w3.org/2000/svg';
  const W = 760, H = 290, PAD = { top: 20, right: 24, bottom: 42, left: 74 };
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;
  const sym = data.currency_symbol || '';
  const allKeys = ['expense', 'income', 'savings'];
  const visible = { expense: true, income: true, savings: true };

  function fmtVal(v) {
    const neg = v < 0;
    const abs = Math.abs(v);
    const num = abs.toLocaleString(undefined, { maximumFractionDigits: abs < 10 ? 2 : 0 });
    return `${neg ? '-' : ''}${sym}${num}`;
  }

  function el(tag, attrs, text, parent) {
    const e = document.createElementNS(NS, tag);
    Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
    if (text !== undefined) e.textContent = text;
    (parent || svg).appendChild(e);
    return e;
  }

  function render() {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    const activeKeys = allKeys.filter((k) => visible[k]);
    if (!activeKeys.length) return;

    const monthSet = new Set();
    const values = [];
    activeKeys.forEach((k) => {
      const s = data[k];
      if (!s) return;
      (s.history || []).forEach((p) => { monthSet.add(p.month); values.push(p.value); });
      (s.predictions || []).forEach((p) => { monthSet.add(p.month); values.push(p.value); });
    });
    const months = Array.from(monthSet).sort();
    if (!months.length) return;

    let minV = Math.min(0, ...values);
    let maxV = Math.max(0, ...values);
    if (minV === maxV) maxV = minV + 100;
    const pad = (maxV - minV) * 0.1;
    minV = minV < 0 ? minV - pad : 0;
    maxV = maxV + pad;

    const xOf = (idx) => PAD.left + (months.length === 1 ? plotW / 2 : (idx / (months.length - 1)) * plotW);
    const yOf = (val) => PAD.top + plotH - ((val - minV) / (maxV - minV)) * plotH;
    const mIndex = {};
    months.forEach((m, i) => { mIndex[m] = i; });

    const css = getComputedStyle(document.documentElement);
    const cBorder = css.getPropertyValue('--border').trim() || '#e2e8f0';
    const cMuted = css.getPropertyValue('--muted').trim() || '#64748b';
    const colors = {
      expense: css.getPropertyValue('--danger').trim() || '#e11d48',
      income: css.getPropertyValue('--ok').trim() || '#059669',
      savings: css.getPropertyValue('--primary').trim() || '#4f46e5',
    };

    for (let i = 0; i <= 4; i++) {
      const v = minV + ((maxV - minV) * i) / 4;
      const y = yOf(v);
      el('line', { x1: PAD.left, y1: y, x2: W - PAD.right, y2: y, stroke: cBorder, 'stroke-width': 1 });
      el('text', { x: PAD.left - 8, y: y + 4, 'text-anchor': 'end', fill: cMuted, 'font-size': 11 }, fmtVal(v));
    }

    const step = Math.max(1, Math.ceil(months.length / 10));
    months.forEach((m, i) => {
      if (i % step === 0 || i === months.length - 1) {
        el('text', { x: xOf(i), y: H - 14, 'text-anchor': 'middle', fill: cMuted, 'font-size': 11 }, m);
      }
    });

    const firstPred = activeKeys
      .flatMap((k) => (data[k] && data[k].predictions) ? data[k].predictions.map((p) => p.month) : [])
      .sort()[0];
    if (firstPred && mIndex[firstPred] > 0) {
      const xDiv = (xOf(mIndex[firstPred] - 1) + xOf(mIndex[firstPred])) / 2;
      el('line', { x1: xDiv, y1: PAD.top, x2: xDiv, y2: H - PAD.bottom, stroke: cMuted, 'stroke-dasharray': '4 4', 'stroke-width': 1 });
      el('text', { x: xDiv + 6, y: PAD.top + 12, fill: cMuted, 'font-size': 10 }, 'Forecast →');
    }

    function drawSeries(key) {
      const s = data[key];
      if (!s) return;
      const col = colors[key];
      const hist = s.history || [];
      const pred = s.predictions || [];

      if (hist.length >= 2) {
        const d = hist.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(mIndex[p.month]).toFixed(1)},${yOf(p.value).toFixed(1)}`).join(' ');
        el('path', { d, fill: 'none', stroke: col, 'stroke-width': 2.5 });
      }
      hist.forEach((p) => {
        const c = el('circle', { cx: xOf(mIndex[p.month]), cy: yOf(p.value), r: 3.5, fill: col });
        el('title', {}, `${s.label} (${p.month}, actual): ${fmtVal(p.value)}`, c);
      });

      const bridge = hist.length && pred.length ? [hist[hist.length - 1], ...pred] : pred;
      if (bridge.length >= 2) {
        const d = bridge.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(mIndex[p.month]).toFixed(1)},${yOf(p.value).toFixed(1)}`).join(' ');
        el('path', { d, fill: 'none', stroke: col, 'stroke-width': 2.5, 'stroke-dasharray': '6 5' });
      }
      pred.forEach((p) => {
        const c = el('circle', { cx: xOf(mIndex[p.month]), cy: yOf(p.value), r: 4, fill: 'var(--surface)', stroke: col, 'stroke-width': 2 });
        el('title', {}, `${s.label} (${p.month}, predicted): ${fmtVal(p.value)}`, c);
      });
    }

    activeKeys.forEach(drawSeries);
  }

  const legend = document.getElementById('forecast-legend');
  if (legend) {
    legend.querySelectorAll('button[data-series]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.series;
        const activeCount = allKeys.filter((k) => visible[k]).length;
        if (visible[key] && activeCount === 1) {
          allKeys.forEach((k) => { visible[k] = true; });
        } else {
          visible[key] = !visible[key];
          if (!allKeys.some((k) => visible[k])) visible[key] = true;
        }
        legend.querySelectorAll('button[data-series]').forEach((b) => {
          const on = visible[b.dataset.series];
          b.setAttribute('aria-pressed', on ? 'true' : 'false');
          b.style.opacity = on ? '1' : '0.4';
        });
        render();
      });
    });
  }

  render();
})();
