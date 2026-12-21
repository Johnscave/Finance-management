(function () {
  const svg = document.getElementById('donut'), node = document.getElementById('chart-data');
  if (!svg || !node) return;
  const d = JSON.parse(node.textContent);
  const R = 80, C = 2 * Math.PI * R, NS = 'http://www.w3.org/2000/svg';
  const budget = parseFloat(d.budget), spent = parseFloat(d.spent);
  const total = Math.max(budget, spent);
  const css = getComputedStyle(document.documentElement);
  function arc(color, from, len) {
    const c = document.createElementNS(NS, 'circle');
    c.setAttribute('cx', 100); c.setAttribute('cy', 100); c.setAttribute('r', R);
    c.setAttribute('fill', 'none'); c.setAttribute('stroke', color); c.setAttribute('stroke-width', 26);
    c.setAttribute('stroke-dasharray', Math.max(len - 1.5, 0) + ' ' + C);   
    c.setAttribute('stroke-dashoffset', -from);
    svg.appendChild(c);
  }
  arc(css.getPropertyValue('--muted-track').trim() || '#d9deea', 0, C);       
  if (total <= 0) return;
  let pos = 0;
  d.categories.forEach((cat) => { const len = parseFloat(cat.total) / total * C; arc(cat.color, pos, len); pos += len; });
  if (budget > spent) { 
    
   }
})();
