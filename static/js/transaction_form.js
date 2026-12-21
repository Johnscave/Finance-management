(function () {
  const kind = document.getElementById('id_kind'), cat = document.getElementById('id_category');
  const node = document.getElementById('category-kinds');
  if (!kind || !cat || !node) return;
  const kinds = JSON.parse(node.textContent);
  const options = Array.from(cat.options);
  function filter() {
    const keep = cat.value;
    cat.replaceChildren(...options.filter((o) => !o.value || kinds[o.value] === kind.value));
    cat.value = Array.from(cat.options).some((o) => o.value === keep) ? keep : '';
  }
  kind.addEventListener('change', filter); filter();
})();
