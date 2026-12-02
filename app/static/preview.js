// Фильтр таблицы предпросмотра: поиск по тексту и переключатель «все / проблемные».
// Строки с атрибутом data-missing (или data-problem) считаются «проблемными».
(function () {
  var table = document.getElementById('ptable');
  if (!table) return;
  var q = document.getElementById('q');
  var nothing = document.getElementById('nothing');
  var rows = Array.prototype.slice.call(table.tBodies[0].rows);
  var texts = rows.map(function (r) { return r.textContent.toLowerCase(); });

  function apply() {
    var needle = (q.value || '').trim().toLowerCase();
    var modeInput = document.querySelector('input[name=mode]:checked');
    var onlyProblems = modeInput && modeInput.value !== 'all';
    var shown = 0;
    rows.forEach(function (r, i) {
      var ok = (!needle || texts[i].indexOf(needle) !== -1) &&
               (!onlyProblems || r.hasAttribute('data-missing') || r.hasAttribute('data-problem'));
      r.hidden = !ok;
      if (ok) shown++;
    });
    nothing.hidden = shown > 0;
  }
  q.addEventListener('input', apply);
  document.querySelectorAll('input[name=mode]').forEach(function (i) { i.addEventListener('change', apply); });
  apply();
})();
