// The two base64 inputs are generated from a pinned pack and its display metadata.
const $ = id => document.getElementById(id);
const put = (id, value) => { $(id).textContent = value; };
const decode = str => Uint8Array.from(atob(str), c => c.charCodeAt(0));
const parse = bytes => JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(bytes));
const button = (label, action) => {
  const b = document.createElement('button');
  b.textContent = label;
  b.addEventListener('click', action);
  return b;
};
function addPair(container, left, right, action) {
  const item = action ? button('', action) : document.createElement('div');
  for (const value of [left, right]) {
    const span = document.createElement('span');
    span.textContent = value;
    span.dir = 'auto';
    item.append(span);
  }
  container.append(item);
  return item;
}

async function startReview() {
  const info = parse(decode(info64)), bytes = decode(pack64);
  const labels = await openLabels(bytes, info.sha256);
  const data = parse(bytes);
  const groups = new Map(), changes = new Map(), errors = new Set(), tabs = new Map();
  const locales = labels.languages, list = data.entries, source = labels.source;
  const descriptions = info.context;
  for (const row of list) {
    if (!groups.has(row.original)) groups.set(row.original, []);
    groups.get(row.original).push(row);
  }
  const ambiguous = row => groups.get(row.original).some(r => r.id !== row.id);
  list.sort((a,b) => Number(ambiguous(b)) - Number(ambiguous(a)) ||
    a.original.localeCompare(b.original, source) || a.key.localeCompare(b.key));
  const meaning = row => {
    const value = descriptions[row.id];
    return value && !/^[a-z0-9_.-]+$/.test(value) ? value : '';
  };
  const keyOf = (row, lang) => JSON.stringify([row.key, lang]);
  const original = (row, lang) => labels.read(row.key, row.original, lang, {meaning:row.id});
  const current = (row, lang) => changes.get(keyOf(row, lang))?.value ?? original(row, lang);
  let lang = locales.at(-1).locale, mode = 'all', active = list[0], visible = [];
  const text = $('value');
  const query = $('query');
  const filters = [...$('filters').querySelectorAll('button')];
  const changed = row => changes.has(keyOf(row, lang));
  const modes = {all: () => true, senses: ambiguous, edits: changed};
  const displayName = locale => locales.find(item => item.locale === locale).nativeName;

  put('project', info.name);
  put('source',info.source);
  put('sourceHeading',info.source + ' · Оригинал');
  put('coverage',info.total === list.length ? 'Строк в пакете · ' + list.length :
    'В примере ' + list.length + ' из ' + info.total + ' строк интерфейса');
  for (const item of [...locales].reverse()) {
    const tab = button(item.nativeName, () => {
      lang = item.locale;
      if (mode === 'edits' && !list.some(changed)) mode = 'all';
      update(true);
    });
    tab.lang = item.locale;
    $('languages').append(tab);
    tabs.set(item.locale, tab);
  }

  function rowList(reset) {
    const typed = query.value.trim().toLowerCase();
    visible = list.filter(row => modes[mode](row) && (!typed ||
      [row.key,row.original,row.id,meaning(row),...locales.map(l=>current(row,l.locale))]
        .some(value => value.toLowerCase().includes(typed))));
    for (const filter of filters) {
      const group = filter.dataset.mode;
      filter.setAttribute('aria-pressed', group === mode);
      filter.querySelector('span').textContent = list.filter(modes[group]).length;
    }
    if (reset && visible.length && !visible.includes(active)) active = visible[0];
    const rows = $('rows');
    const scroll = rows.scrollTop;
    const fragment = document.createDocumentFragment();
    for (const row of visible) {
      const item = addPair(fragment,row.original,current(row,lang),() => {
        active = row;
        update(false);
        if (matchMedia('(max-width:670px)').matches) $('editor').scrollIntoView({block:'start'});
        else text.focus({preventScroll:true});
      });
      item.setAttribute('aria-current',row === active);
      item.title = [meaning(row),row.key].filter(Boolean).join(' · ');
      item.lastChild.lang = lang;
      item.firstChild.lang = source;
      item.className = 'row' + (ambiguous(row) ? ' dot':'') + (changed(row) ? ' changed':'');
      item.classList.toggle('invalid',errors.has(keyOf(row,lang)));
    }
    rows.replaceChildren(fragment);
    rows.scrollTop = reset ? 0 : scroll;
    const position = visible.indexOf(active);
    const selected = rows.children[position];
    if (selected && reset) {
      const distance = selected.getBoundingClientRect().top - rows.getBoundingClientRect().top;
      if (distance < 0 || distance + selected.offsetHeight > rows.clientHeight)
        rows.scrollTop += distance - (rows.clientHeight - selected.offsetHeight) / 2;
    }
    put('position', position === -1 ? '' : (position + 1) + ' / ' + visible.length);
    $('previous').disabled = position <= 0;
    $('next').disabled = position < 0 || position === visible.length - 1;
    $('empty').hidden = !!visible.length;
    $('editor').hidden = reset && !visible.length;
    put('emptyText', mode === 'edits' && !query.value ? 'Для этого языка пока нет правок' : 'Ничего не нашлось');
    put('count','Показано ' + visible.length + ' из ' + list.length);
  }

  function feedback() {
    const invalid = errors.has(keyOf(active, lang));
    const edited = changed(active);
    for (const [key,tab] of tabs) {
      const count = [...errors].filter(id => changes.get(id)?.locale === key).length;
      tab.classList.toggle('invalid', count !== 0);
    }
    text.setAttribute('aria-invalid',invalid);
    $('status').className = invalid ? 'error' : edited ? 'done' : '';
    put('status', invalid ? 'Проверьте текст и переменные. Уберите пробелы по краям.' :
      edited ? 'Правка сохранена в этой вкладке' : 'Текст можно изменить');
    $('reset').hidden = !edited;
    $('save').disabled = !changes.size || !!errors.size;
    put('editCount', changes.size ? '(' + changes.size + ')' : '');
    put('note', errors.size ? 'Есть ошибки в правках. Проверьте отмеченные строки перед скачиванием.' :
      'Локальная копия. Правки останутся во вкладке до её закрытия. Скачайте их, чтобы сохранить.');
  }

  function update(reset) {
    for (const [key,tab] of tabs) tab.setAttribute('aria-pressed',key === lang);
    put('targetHeading',displayName(lang));
    rowList(reset);
    put('original',active.original);
    $('original').lang = source;
    put('key', active.key + ' · ' + active.id);
    put('context',meaning(active));
    $('context').hidden = !meaning(active);
    put('target','Перевод · ' + displayName(lang));
    text.value = current(active,lang);
    text.lang = lang;
    const alternatives = groups.get(active.original).filter(row => row.id !== active.id);
    $('related').hidden = !alternatives.length;
    $('neighbors').replaceChildren();
    const seen = new Set();
    for (const other of alternatives) {
      const value = current(other,lang), key = JSON.stringify([other.id,value]);
      if (seen.has(key)) continue;
      seen.add(key);
      const button = addPair($('neighbors'),meaning(other) || other.key,value, () => {
        active = other;
        mode = 'all';
        query.value = '';
        update(true);
      });
      button.className = 'same';
      button.lastChild.lang = lang;
    }
    $('translations').hidden = locales.length === 1;
    $('others').replaceChildren();
    for (const {locale,nativeName} of locales) {
      if (locale === lang) continue;
      const line = addPair($('others'),nativeName,current(active,locale));
      line.className = 'other';
      line.lastChild.lang = locale;
    }
    feedback();
  }

  function change() {
    const value = text.value.normalize('NFC'), tag = keyOf(active,lang);
    if (value === original(active,lang)) changes.delete(tag);
    else changes.set(tag, {key:active.key,locale:lang,value});
    const remaining = value.replace(/\{[a-zA-Z][a-zA-Z0-9_]*\}/g,'');
    if (!value.trim() || value !== value.trim() || [...value].length > 1000 ||
        invalidContent(value) || /[{}<>\r\u202a-\u202e\u2066-\u2069]/.test(remaining) ||
        formatting(value) !== formatting(active.original)) errors.add(tag);
    else errors.delete(tag);
    rowList(false);
    feedback();
  }
  text.addEventListener('input',change);
  $('reset').onclick = () => {
    text.value = original(active,lang);
    change();
    text.focus();
  };
  $('previous').onclick = () => {active = visible[visible.indexOf(active)-1]; update(true);};
  $('next').onclick = () => {active = visible[visible.indexOf(active)+1]; update(true);};
  query.addEventListener('input',()=>update(true));
  $('clear').onclick = () => {query.value = ''; mode = 'all'; update(true); query.focus();};
  for (const filter of filters) filter.onclick = () => {mode = filter.dataset.mode; update(true);};
  $('save').onclick = () => {
    if (!changes.size || errors.size) return;
    const documentData = {format:info.edits, base:info.sha256, changes:[...changes.values()]};
    const file = new Blob([JSON.stringify(documentData,null,2)], {type:'application/json'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(file);
    a.download = 'wordbricks-' + info.sha256.slice(0,10) + '.edits.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href),5000);
  };
  $('loading').hidden = true;
  $('app').hidden = false;
  update(true);
}
startReview().catch(() => {
  $('loading').hidden = false;
  $('app').hidden = true;
  put('loading','Не удалось проверить пакет. Откройте исходный файл в современном браузере.');
});
