(() => {
  const el = key => document.getElementById('manage-' + key);
  const panel = document.getElementById('manage');
  const notice = text => { el('notice').textContent = text; };
  const labels = {like:'Что нравится', problem:'Что не нравится', idea:'Идея'};
  let tab, before, person, busy = false;

  async function api(route, body) {
    const response = await fetch('/api/miniapp/admin/' + route, {
      method: body ? 'POST' : 'GET',
      headers: {'X-Telegram-Init-Data': window.Telegram?.WebApp?.initData || '', 'Content-Type':'application/json'},
      body: body && JSON.stringify(body)
    });
    const data = await response.json();
    if (showChannelGate(data)) throw Error(data.detail.message);
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Проверьте заполненные поля');
    return data;
  }

  function run(action) {
    return async event => {
      event?.preventDefault();
      if (busy) return;
      busy = true;
      notice('Загрузка…');
      const controls = panel.querySelectorAll('section input, section select, section textarea, section button, .manage-nav button');
      try {
        const job = action(event);
        controls.forEach(item => item.disabled = true);
        await job;
        if (el('notice').textContent === 'Загрузка…') notice('');
      } catch (error) {
        notice(error.message === 'Failed to fetch' ? 'Ошибка сети. Перед повтором проверьте журнал.' : error.message);
      } finally {
        controls.forEach(item => item.disabled = false);
        busy = false;
      }
    };
  }

  function confirmAction(text, label) {
    const dialog = el('confirm');
    dialog.returnValue = '';
    el('preview').textContent = text;
    dialog.querySelector('button').textContent = label;
    dialog.showModal();
    return new Promise(resolve => dialog.onclose = () => resolve(dialog.returnValue === 'ok'));
  }

  function add(parent, tag, text='', cls='') {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = cls;
    parent.append(node);
    return node;
  }

  function entry(parent, title, value, note='') {
    const box = add(parent,'div','','entry');
    add(box,'small',title);
    add(box,'strong',value);
    if (note) add(box,'small',note);
    return box;
  }

  function chart(parent, points, field, title) {
    const plot = add(parent,'div','','plot');
    const values = points.map(p => p[field]);
    add(plot,'strong',title + ' · ' + values.reduce((a,b) => a+b, 0));
    const bars = add(plot,'div','','bars');
    const max = Math.max(1,...values);
    points.forEach(p => {
      const col = add(bars,'div',p[field]);
      col.title = p.date + ' · ' + p[field];
      add(col,'i','',p[field] ? '' : 'zero').style.height = Math.max(2,80*p[field]/max) + 'px';
    });
    const range = add(plot,'div','','range');
    add(range,'small',points[0].date);
    add(range,'small',points.at(-1).date);
  }

  async function overview() {
    const data = await api('overview');
    const report = el('report');
    report.replaceChildren();
    const pct = (n,total) => total ? (100*n/total).toFixed(1) + '%' : '—';
    const money = row => Object.entries(row).map(([k,v]) => Number(v).toLocaleString('ru-RU') + ' ' + k).join(' · ') || 'Нет оплат';
    const metrics = add(report,'div','','metrics');
    entry(metrics,'Клиенты',data.users,'Активны · ' + data.active);
    entry(metrics,'Активны с оплатой',data.paid,'На пробном · ' + data.trial);
    entry(metrics,'Пробный → оплата',pct(data.converted,data.trials),data.converted + ' из ' + data.trials);
    entry(metrics,'Купили повторно',pct(data.repeat,data.buyers),data.repeat + ' из ' + data.buyers);
    entry(report,'Продлили действующую подписку, включая пробную',pct(data.renewed,data.buyers),data.renewed + ' из ' + data.buyers + ' покупателей');
    add(report,'h3','Выручка · МСК');
    entry(report,'Сегодня',money(data.revenue.today));
    entry(report,'С начала месяца',money(data.revenue.month));
    if (data.packs) entry(report,'Пакеты трафика за месяц',data.trafficGb + ' ГБ',data.packs + ' шт.');
    add(report,'h3','Последние 14 дней');
    chart(report,data.series,'sales','Оплаты');
    chart(report,data.series,'signups','Регистрации');
    add(report,'h3','Состояние сервисов');
    if (!data.checks.length) add(report,'small','Бот ещё не передал данные мониторинга.');
    for (const c of data.checks) {
      const item = entry(report,c.time + ' МСК',c.name + (c.ok ? ' · OK' : ' · Проверить'),c.detail);
      if (!c.ok) item.classList.add('failed');
    }
  }

  async function history() {
    const rows = await api('history/' + tab + '?before=' + before);
    const list = el('history');
    if (!before) list.replaceChildren();
    if (!rows.length) add(list,'small',before ? 'Конец списка' : 'Записей пока нет');
    for (const row of rows) {
      const box = entry(list,row.time + ' МСК · ' + row.user,labels[row.title] || row.title);
      add(box,'div',row.text);
      before = row.id;
    }
    el('more').hidden = rows.length < 30;
  }

  async function select(tabName) {
    tab = tabName;
    before = 0;
    panel.scrollTop = 0;
    const page = ['feedback','log'].includes(tab) ? 'history' : tab;
    panel.querySelectorAll('[data-page]').forEach(n => n.hidden = n.dataset.page !== page);
    panel.querySelectorAll('[data-tab]').forEach(n => n.setAttribute('aria-pressed',String(n.dataset.tab === tab)));
    if (page === 'overview') await overview();
    if (page === 'history') { el('history').replaceChildren(); await history(); }
  }

  async function search(query) {
    const box = el('person');
    box.replaceChildren();
    el('grant').hidden = true;
    person = await api('user?q=' + encodeURIComponent(query));
    const card = entry(box,person.id + (person.username ? ' · @' + person.username : ''),
      person.name || 'Клиент',person.blocked ? 'Заблокирован' : 'Бонусы · ' + person.balance);
    add(card,'div',person.plan ? person.plan + ' · ' + person.gb + ' ГБ · до ' + person.expires + ' МСК' : 'Нет активной подписки');
    for (const p of person.payments) add(card,'small',p);
    el('grant').hidden = person.blocked;
  }

  window.openMiniAdmin = run(async () => { panel.showModal(); await select('overview'); });
  el('close').onclick = () => panel.close();
  el('refresh').onclick = run(overview);
  el('more').onclick = run(history);
  panel.querySelectorAll('[data-tab]').forEach(n => n.onclick = run(() => select(n.dataset.tab)));
  el('search').onsubmit = run(() => search(el('search').elements.q.value));
  el('search').oninput = () => { el('grant').hidden = true; el('person').replaceChildren(); };
  for (const route of ['grant','promo','broadcast']) {
    const form = el(route);
    form.onsubmit = run(async () => {
      const req = Object.fromEntries(new FormData(form));
      req.request_id = crypto.randomUUID();
      let preview, label;
      if (route === 'grant') {
        req.user_id = person.id;
        preview = 'Клиент ' + person.id + '\n' + form.elements.kind.selectedOptions[0].text + ' +' + req.amount;
        label = 'Начислить';
      } else if (route === 'promo') {
        preview = req.code.toUpperCase() + ' · ' + req.days + ' дн. · ' + req.traffic + ' ГБ/мес.\nАктиваций — ' + req.uses;
        label = 'Создать';
      } else {
        const audience = await api('audience?group=' + req.group);
        if (!audience.count) throw Error('Нет получателей');
        req.audience = audience.audience;
        preview = form.elements.group.selectedOptions[0].text + ' · ' + audience.count + ' чел.\n\n' + req.message;
        label = 'Отправить ' + audience.count + ' чел.';
      }
      if (!await confirmAction(preview,label)) return;
      const result = await api(route,req);
      notice(result.message);
      form.reset();
      if (route === 'grant') await search(req.user_id);
    });
  }
})();
