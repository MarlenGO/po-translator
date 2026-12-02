// Правка перевода прямо в таблице (страница импорта и страница проверки).
// Нажатие на перевод → поле ввода. Ctrl+Enter — сохранить, Esc — отмена.
// Ячейка: <td class="editable" data-url="…" data-tr="текущий перевод" data-n="№">.
// Кнопка <button data-fix-url="…"> — автоисправление строки.
// После сохранения страница перезагружается: прокрутка, фильтры и строка возвращаются на место.
(function () {
  var table = document.getElementById('ptable');
  if (!table) return;
  var box = document.querySelector('.preview');
  var KEY = 'edit-state-' + location.pathname + location.search;

  function urlFor(td) {
    return td.dataset.url || ('/imports/' + window.IMPORT_ID + '/rows/' + td.dataset.n);
  }

  // ---------------------------------------------------------- состояние страницы
  function remember(n) {
    var radios = {};
    document.querySelectorAll('.preview-tools input[type=radio]:checked').forEach(function (r) { radios[r.name] = r.value; });
    var rule = document.getElementById('rule');
    var q = document.getElementById('q');
    var rx = document.getElementById('rx');
    try {
      sessionStorage.setItem(KEY, JSON.stringify({
        n: n, win: window.scrollY, box: box ? box.scrollTop : 0, radios: radios,
        rule: rule ? rule.value : '', q: q ? q.value : '', rx: rx ? rx.checked : false
      }));
    } catch (e) {}
  }

  try {
    var saved = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    sessionStorage.removeItem(KEY);
    if (saved) {
      Object.keys(saved.radios || {}).forEach(function (name) {
        var r = document.querySelector('.preview-tools input[name="' + name + '"][value="' + saved.radios[name] + '"]');
        if (r) r.checked = true;
      });
      var rule = document.getElementById('rule');
      if (rule && saved.rule && rule.querySelector('option[value="' + saved.rule + '"]')) rule.value = saved.rule;
      var q = document.getElementById('q');
      if (q && saved.q) q.value = saved.q;
      var rx = document.getElementById('rx');
      if (rx) rx.checked = !!saved.rx;
      if (q) q.dispatchEvent(new Event('input'));
      // Фильтр после исправления опустел (ошибок больше нет) — показываем остальные строки.
      var visible = function () {
        return Array.prototype.some.call(table.tBodies[0].rows, function (r) { return !r.hidden; });
      };
      ['any', 'all'].forEach(function (v) {
        if (visible()) return;
        var radio = document.querySelector('.preview-tools input[type=radio][value="' + v + '"]');
        if (radio) { radio.checked = true; radio.dispatchEvent(new Event('change')); }
      });
      window.scrollTo(0, saved.win || 0);
      var row = document.getElementById('row-' + saved.n);
      if (row && !row.hidden && box) {
        box.scrollTop = row.offsetTop - box.clientHeight / 3;
        row.classList.add('flash');
      } else if (box) {
        box.scrollTop = saved.box || 0;
      }
    }
  } catch (e) {}

  // ------------------------------------------------------------------ запросы
  function post(url, data) {
    return fetch(url, { method: 'POST', body: new URLSearchParams(data || {}) })
      .then(function (r) { return r.json(); });
  }

  function done(n) { remember(n); location.reload(); }

  // ------------------------------------------------------------------ редактор
  function open(td) {
    if (td.classList.contains('editing')) return;
    var current = table.querySelector('td.editing');
    if (current) close(current);
    td.classList.add('editing');
    td.dataset.html = td.innerHTML;
    var edited = td.hasAttribute('data-edited');
    td.innerHTML =
      '<textarea class="input edit-area" rows="3" aria-label="Перевод строки ' + td.dataset.n + '"></textarea>' +
      '<div class="edit-bar">' +
        '<button type="button" class="btn small primary-soft" data-act="save">Сохранить</button>' +
        '<button type="button" class="btn small" data-act="cancel">Отмена</button>' +
        (edited ? '<button type="button" class="btn small ghost" data-act="revert" title="Вернуть перевод из загруженного файла">Как в файле</button>' : '') +
        '<span class="edit-msg small faint">Ctrl+Enter — сохранить</span>' +
      '</div>';
    var area = td.querySelector('textarea');
    area.value = td.dataset.tr || '';
    fit(area);
    area.focus();
    area.setSelectionRange(area.value.length, area.value.length);
    area.addEventListener('input', function () { fit(area); });
    area.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(td); }
      if (e.key === 'Escape') { e.preventDefault(); close(td); }
    });
  }

  function fit(area) {
    area.style.height = 'auto';
    area.style.height = Math.max(area.scrollHeight, 72) + 'px';
  }

  function close(td) {
    td.innerHTML = td.dataset.html;
    td.classList.remove('editing');
  }

  function busy(td, on) {
    td.querySelectorAll('button, textarea').forEach(function (el) { el.disabled = on; });
  }

  function fail(td, message) {
    busy(td, false);
    var msg = td.querySelector('.edit-msg');
    if (!msg) { alert(message || 'Не удалось сохранить'); return; }
    msg.textContent = message || 'Не удалось сохранить';
    msg.className = 'edit-msg small bad';
  }

  function save(td) {
    var text = td.querySelector('textarea').value;
    if (!text.trim()) { fail(td, 'Перевод не может быть пустым'); return; }
    busy(td, true);
    post(urlFor(td), { text: text }).then(function (res) {
      if (!res.ok) return fail(td, res.error);
      done(td.dataset.n);
    }).catch(function () { fail(td); });
  }

  function revert(td) {
    busy(td, true);
    post(urlFor(td), { revert: '1' }).then(function (res) {
      if (!res.ok) return fail(td, res.error);
      done(td.dataset.n);
    }).catch(function () { fail(td); });
  }

  table.addEventListener('click', function (e) {
    var fixBtn = e.target.closest('button[data-fix-url]');
    if (fixBtn) {
      e.stopPropagation();
      fixBtn.disabled = true;
      var td0 = fixBtn.closest('td');
      post(fixBtn.dataset.fixUrl).then(function (res) {
        if (!res.ok) { fixBtn.disabled = false; alert(res.error || 'Не удалось исправить'); return; }
        done(td0 ? td0.dataset.n : '');
      }).catch(function () { fixBtn.disabled = false; });
      return;
    }
    var btn = e.target.closest('button[data-act]');
    var td = e.target.closest('td.editable');
    if (!td) return;
    if (btn) {
      if (btn.dataset.act === 'save') save(td);
      else if (btn.dataset.act === 'cancel') close(td);
      else if (btn.dataset.act === 'revert') revert(td);
      return;
    }
    if (window.getSelection && String(window.getSelection()).length) return;  // выделяют текст, а не правят
    open(td);
  });
  table.addEventListener('keydown', function (e) {
    var td = e.target;
    if (td.matches && td.matches('td.editable') && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault(); open(td);
    }
  });
})();
