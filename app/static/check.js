// Фильтры на странице проверки: уровень (ошибки / все проблемы), тип проверки,
// поиск по оригиналу и переводу — обычный или регулярным выражением.
(function () {
  var table = document.getElementById('ptable');
  if (!table) return;
  var q = document.getElementById('q');
  var rx = document.getElementById('rx');
  var ruleSel = document.getElementById('rule');
  var qerr = document.getElementById('qerr');
  var nothing = document.getElementById('nothing');
  var rows = Array.prototype.slice.call(table.tBodies[0].rows);
  // Ищем по исходным текстам (data-tr), а не по показанному HTML с пометками.
  var texts = rows.map(function (r) {
    var td = r.querySelector('td.editable');
    var src = r.querySelector('.src');
    return (src ? src.textContent : '') + '\n' + (td ? td.dataset.tr : '');
  });

  function apply() {
    var level = (document.querySelector('input[name=level]:checked') || {}).value || 'all';
    var rule = ruleSel.value;
    var needle = q.value;
    var re = null;
    qerr.hidden = true;
    if (needle && rx.checked) {
      try { re = new RegExp(needle, 'i'); }
      catch (e) { qerr.textContent = 'Ошибка в регулярном выражении: ' + e.message; qerr.hidden = false; }
    }
    var lower = needle.toLowerCase();
    var shown = 0;
    rows.forEach(function (r, i) {
      var lv = r.dataset.level;
      var ok = level === 'all' || (level === 'error' ? lv === 'error' : !!lv);
      if (ok && rule) ok = (' ' + r.dataset.rules + ' ').indexOf(' ' + rule + ' ') !== -1;
      if (ok && needle) ok = re ? re.test(texts[i]) : (rx.checked ? true : texts[i].toLowerCase().indexOf(lower) !== -1);
      r.hidden = !ok;
      if (ok) shown++;
    });
    nothing.hidden = shown > 0;
    document.querySelectorAll('.rule-pick').forEach(function (b) {
      b.setAttribute('aria-pressed', b.dataset.rule === rule);
    });
  }

  q.addEventListener('input', apply);
  rx.addEventListener('change', apply);
  ruleSel.addEventListener('change', apply);
  document.querySelectorAll('input[name=level]').forEach(function (i) { i.addEventListener('change', apply); });

  // Клик по правилу в сводке слева — показать только эти строки (повторный клик снимает фильтр).
  document.querySelectorAll('.rule-pick').forEach(function (b) {
    b.addEventListener('click', function () {
      ruleSel.value = ruleSel.value === b.dataset.rule ? '' : b.dataset.rule;
      var any = document.querySelector('input[name=level][value=any]');
      if (ruleSel.value && any) any.checked = true;
      apply();
      var box = document.querySelector('.preview');
      if (box) box.scrollTop = 0;
      if (window.innerWidth < 960) document.querySelector('.preview-col').scrollIntoView({ behavior: 'smooth' });
    });
  });
  apply();
})();
