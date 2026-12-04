const root = document.querySelector('#trial');
const error = document.querySelector('#error');
const storageKey = 'tyk2-review-trial-v1';
const orders = [
  [['a', 'manual'], ['b', 'app']], [['b', 'app'], ['a', 'manual']],
  [['b', 'manual'], ['a', 'app']], [['a', 'app'], ['b', 'manual']]
];
const ids = {
  a: ['BDBM332916', 'BDBM406676', 'BDBM332882', 'BDBM332968'],
  b: ['BDBM332998', 'BDBM332970', 'BDBM406679', 'BDBM332942']
};
const labels = { manual: 'Вручную', app: 'С прототипом' };
const escape = s => String(s ?? '').replaceAll('&', '&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const seconds = ms => (ms / 1000).toFixed(1);
let trial;
try { trial = JSON.parse(sessionStorage.getItem(storageKey)); } catch {}
function save() {
  try { sessionStorage.setItem(storageKey, JSON.stringify(trial)); }
  catch { error.textContent = 'Хранилище браузера недоступно. Держите вкладку открытой до скачивания результата.'; }
}
const stage = () => trial.rounds.find(r => !r.finished);
function intro() {
  root.innerHTML = '<p>По коду реестра найдите номер соединения в патенте, значение IC₅₀ в нМ и категорию. Для обоих комплектов границы одинаковы: A до 50 нМ включительно, B свыше 50 до 1000, C свыше 1000 до 10 000, D свыше 10 000. За строку засчитываются три верных поля.</p>' +
    '<p>Подготовьте непрерывный интервал времени. Таймер запустится кнопкой «Начать этап». Между этапами можно сделать перерыв. Ответы сверяются после второго этапа. Сведения остаются в этой вкладке.</p>' +
    '<label>Участник<select id="role"><option>Участник команды</option><option>Независимый специалист</option></select></label> <button id="prepare">Получить задания</button>';
}
function show() {
  if (!trial) { intro(); return; }
  const r = stage();
  if (!r) { finish().catch(showError); return; }
  const name = labels[r.mode] + ' · комплект ' + r.set.toUpperCase();
  if (!r.started) {
    root.innerHTML = '<h2>' + name + '</h2><p>Откройте материалы после запуска таймера. Если запись найти не удалось, оставьте поля пустыми.</p><button id="start">Начать этап</button>';
    return;
  }
  const url = r.mode === 'manual' ? './' + r.set + '/manual.html' : '../?series=tyk2-' + r.set;
  root.innerHTML = '<h2>' + name + '</h2><p class="timer">Время этапа <output id="clock"></output> с</p>' +
    '<p><a target="_blank" rel="noopener" href="' + url + '">Открыть ' + (r.mode === 'manual' ? 'исходные таблицы' : 'комплект в прототипе') + ' в отдельной вкладке</a></p>' +
    '<p>' + (r.mode === 'manual' ? 'В карточках найдите реестровый ID и номер Compound. По номеру найдите значение в таблице испытания.' : 'В таблице соединений введите реестровый ID в поиск. Нажмите категорию в столбце TYK2 для просмотра исходного номера и значения.') +
    ' Границы категорий в нМ: A ≤ 50, B ≤ 1000, C ≤ 10 000, далее D.</p><form id="answers">' + ids[r.set].map(id => {
      const row = r.answers[id] ?? {};
      return '<fieldset><legend>' + id + '</legend>' + [['id','№ в патенте'],['nm','IC₅₀, нМ']].map(([key,title]) =>
        '<label>' + title + '<input autocomplete="off" inputmode="decimal" data-row="' + id + '" data-field="' + key + '" value="' + escape(row[key]) + '"></label>').join('') +
        '<label>Категория<select data-row="' + id + '" data-field="grade">' + ['', 'A','B','C','D'].map(g => '<option value="' + g + '"' + (g === row.grade ? ' selected' : '') + '>' + (g || 'Выбрать') + '</option>').join('') + '</select></label></fieldset>';
    }).join('') + '<button>Завершить этап</button></form>';
  tick();
}
function tick() {
  const clock = document.querySelector('#clock');
  if (clock && trial && stage()?.started) clock.textContent = seconds(Date.now() - stage().started);
}
setInterval(tick, 500);
function showError(e) { error.textContent = e.message; }
let scored;
async function finish() {
  root.innerHTML = '<p>Сверяем ответы…</p>';
  const response = await fetch('./tyk2/reference.csv');
  if (!response.ok) throw new Error('Эталон недоступен. Обновите страницу для повторной сверки. Ответы сохранены.');
  const ref = new Map((await response.text()).trim().split(/\r?\n/).slice(1).map(line => {
    const [id,registry,value] = line.split(';');
    return [registry, { id, nm:Number(value), grade:Number(value) <= 50 ? 'A' : 'B' }];
  }));
  const rounds = trial.rounds.map(r => {
    const rows = ids[r.set].map(registry => {
      const answer = r.answers[registry] ?? {};
      const expected = ref.get(registry);
      const raw = String(answer.nm ?? '').trim().replace(',', '.');
      const correct = String(answer.id ?? '').trim() === expected.id && raw !== '' && Number(raw) === expected.nm && answer.grade === expected.grade;
      return { registry, answer, expected, correct };
    });
    return { ...r, seconds:Number(seconds(r.finished-r.started)), correct:rows.filter(v => v.correct).length, total:rows.length, rows };
  });
  scored = { protocol:'TYK2-1', participant:trial.role, order:trial.order, rounds };
  root.innerHTML = '<h2>Протокол участника</h2><div class="scroll"><table><tr><th>Этап</th><th>Время, с</th><th>Верных строк</th><th>Исправлено полей¹</th></tr>' +
    rounds.map(r => '<tr><td>' + labels[r.mode] + ' · ' + r.set.toUpperCase() + '</td><td>' + r.seconds + '</td><td>' + r.correct + ' из 4</td><td>' + r.corrections + '</td></tr>').join('') +
    '</table></div><p>¹ Повторное изменение уже заполненного поля после выхода из него. Пустая или ошибочная строка не засчитывается. Время и точность интерпретируются вместе.</p>' +
    '<details><summary>Посмотреть сверку по строкам</summary>' + rounds.flatMap(r => r.rows.map(v => '<p>' + v.registry + ' · ' + (v.correct ? 'верно' : 'есть расхождение') + ' · эталон: № ' + v.expected.id + ', ' + v.expected.nm + ' нМ, ' + v.expected.grade + '</p>')).join('') + '</details>' +
    '<p><button id="download">Скачать протокол JSON</button></p><button id="new">Новый участник</button>';
}
root.addEventListener('click', event => {
  const id = event.target.id;
  if (id === 'prepare') {
    const specified = new URLSearchParams(location.search).get('plan');
    const order = /^[0-3]$/.test(specified ?? '') ? Number(specified) : crypto.getRandomValues(new Uint8Array(1))[0] % 4;
    trial = { order, role:document.querySelector('#role').value, rounds:orders[order].map(([set,mode]) => ({ set,mode, started:null, finished:null, answers:{}, committed:{}, corrections:0 })) };
    save(); show();
  } else if (id === 'start') {
    stage().started = Date.now(); save(); show();
  } else if (id === 'download' && scored) {
    const blob = new Blob([JSON.stringify(scored,null,2)], {type:'application/json'});
    const url = URL.createObjectURL(blob);
    const a = Object.assign(document.createElement('a'), {href:url, download:'tyk2-trial-'+trial.rounds[0].started+'.json'});
    a.click(); setTimeout(() => URL.revokeObjectURL(url), 3000);
  } else if (id === 'new' && confirm('Начать новый замер? Сохраните текущий протокол перед продолжением.')) {
    trial = null; scored = null; save(); show();
  }
});
root.addEventListener('input', ({target}) => {
  const {row,field} = target.dataset;
  if (!row) return;
  const r = stage();
  (r.answers[row] ??= {})[field] = target.value;
  save();
});
root.addEventListener('change', ({target}) => {
  const {row,field} = target.dataset;
  if (!row) return;
  const r = stage(), key = row+'-'+field;
  if (r.committed[key] && r.committed[key] !== target.value) r.corrections++;
  r.committed[key] = target.value;
  (r.answers[row] ??= {})[field] = target.value;
  save();
});
root.addEventListener('submit', event => {
  event.preventDefault();
  const r=stage();
  if (ids[r.set].some(id => !['id','nm','grade'].every(k => r.answers[id]?.[k]?.trim())) && !confirm('Есть незаполненные поля. Завершить этап с пропусками?')) return;
  r.finished = Date.now(); save(); show();
});
show();
