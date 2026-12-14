'use strict';

const tg = window.Telegram?.WebApp;
const checkout = $('#checkout');
const payButton = checkout.querySelector('[type=submit]');
const method = checkout.elements.namedItem('method');
const bonus = checkout.elements.namedItem('use_bonus');
let profile;
let pendingBill;
let checking = false;

function miniRequest(path, data) {
  return requestJSON('/api/miniapp/' + path, {
    headers: {'X-Telegram-Init-Data': tg.initData},
    method: data ? 'POST' : 'GET', data
  });
}

function setText(selector, text) {
  $(selector).textContent = text;
}

function openExternal(url) {
  if (new URL(url).hostname === 't.me' && tg.openTelegramLink) tg.openTelegramLink(url);
  else tg.openLink(url);
}

function showPage(id) {
  for (const section of $$('.pocket section')) section.hidden = section.id !== id;
  switchTo($(`.dock [data-goto="${id}"]`));
  if (tg.BackButton && tg.isVersionAtLeast('6.1')) {
    if (id === 'home') tg.BackButton.hide();
    else tg.BackButton.show();
  }
  window.scrollTo({top: 0, behavior: 'instant'});
}
for (const button of $$('[data-goto]')) button.onclick = () => showPage(button.dataset.goto);

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function list(selector, rows, empty) {
  const container = $(selector);
  container.replaceChildren();
  if (!rows.length && empty) container.append(element('small', empty));
  for (const [label, value, meta] of rows) {
    const row = document.createElement('div');
    row.className = 'line-item';
    const title = element('div', label);
    if (meta) title.append(element('small', meta));
    row.append(title, element('strong', value));
    container.append(row);
  }
}

function renderSubscription(sub) {
  const active = sub.isActive;
  $('#subscription-status').classList.toggle('good', active);
  setText('#subscription-status', active ? 'Активна' : 'Нет активной подписки');
  setText('#days', active ? sub.planName : 'VelTon VPN');
  setText('#expires', active ? (sub.expiresAt === 'Бессрочно' ? sub.expiresAt :
    'До ' + sub.expiresAt + ' · ' + sub.daysLeft + ' дн.') : 'До ' + sub.devicesLimit + ' устройств');
  setText('#home [data-goto]', active ? 'Продлить подписку' : 'Выбрать тариф');
  $('#copy-sub').hidden = !active || !sub.subUrl;
  $('#copy-sub').dataset.copy = sub.subUrl;
  setText('#instructions', active
    ? 'Установите Happ или Incy. Нажмите «+» в приложении и добавьте ссылку из буфера обмена.'
    : 'Выберите тариф и установите Happ или Incy. После оплаты здесь появится ссылка для подключения.');
  $('#traffic').hidden = !active;
  if (!active) return;

  const available = sub.usageAvailable !== false;
  setText('#usage', available ? sub.usedGb + ' / ' + sub.limitGb + ' GB' : 'Данные недоступны');
  const progress = $('#traffic progress');
  progress.hidden = !available;
  progress.value = 100 * sub.usedGb / sub.limitGb;
  const days = sub.history?.days || [];
  const bars = $('.bars');
  bars.replaceChildren();
  const max = Math.max(...days.map(item => item.gb ?? 0), .01);
  bars.hidden = !days.some(item => item.gb != null);
  for (const {day, gb} of days) {
    const column = element('div', gb == null ? '—' : gb);
    const bar = document.createElement('i');
    bar.style.height = Math.max(2, 52 * gb / max) + 'px';
    if (gb == null) bar.style.background = 'var(--line)';
    column.append(bar, element('small', day));
    bars.append(column);
  }
  const estimate = sub.history?.remainingDays;
  setText('#estimate', estimate != null ? 'При таком расходе трафика хватит примерно на ' + estimate + ' дн.' :
    (bars.hidden ? 'Статистика появится после первых замеров.' : 'Расход в GB за последние 7 дней. Прочерк — нет данных.'));
}

function renderFriends(user) {
  setText('#bonus', user.bonusBalance + ' ₽');
  setText('#invites', user.referralsCount);
  setText('#rewarded', user.referralsRewarded);
  $('#copy-ref').dataset.copy = user.referralUrl;
  $('#share').onclick = () => openExternal('https://t.me/share/url?url=' + encodeURIComponent(user.referralUrl));
  $('#partner').hidden = !user.isAdvertiser;
  if (!user.isAdvertiser) return;

  const money = totals => Object.entries(totals || {}).map(([currency, value]) => value + ' ' + currency).join(' · ') || '—';
  const stats = [['Плательщики', user.advertiserPayers], ['Начислено', money(user.advertiserEarnings)]];
  $('#payouts').hidden = !user.advertiserPayoutsEnabled;
  if (user.advertiserPayoutsEnabled) {
    stats.push(['Доступно', money(user.advertiserAvailable)], ['Ожидает выплаты', money(user.advertiserPending)],
      ['Выплачено', money(user.advertiserPaid)]);
    list('#payouts', user.advertiserPayouts.map(p => ['Выплата №' + p.id, p.amount,
      (p.paidAt || p.createdAt) + ' · ' + p.status]), 'Пока нет выплат');
  }
  list('#totals', stats);
}

function planPrice(plan) {
  if (method.value === 'stars') return plan.stars + ' ★';
  if (method.value === 'cryptobot') return '$' + plan.usd.toFixed(2);
  if (method.value === 'bonus') return plan.rub + ' бонусов';
  return plan.rub + ' ₽';
}

function updateCheckout() {
  const plan = profile.plans.find(p => p.key === checkout.elements.plan_key.value);
  const balance = profile.user.bonusBalance;
  for (const p of profile.plans) document.getElementById('price-' + p.key).textContent = planPrice(p);
  const partial = method.value === 'sbp' && balance > 0;
  const discount = Math.min(balance, plan.rub - 1);
  $('#bonus-row').hidden = !partial;
  setText('#bonus-row span', 'Списать бонусы · ' + discount + ' ₽');
  const insufficient = method.value === 'bonus' && balance < plan.rub;
  payButton.disabled = insufficient || !!pendingBill;
  payButton.textContent = pendingBill ? 'Есть неоплаченный счёт' : insufficient
    ? 'Недостаточно бонусов' : 'Оплатить ' + (partial && bonus.checked ? (plan.rub - discount) + ' ₽' : planPrice(plan));
}

function renderCheckout() {
  const terms = $('#terms');
  const selected = checkout.elements.plan_key?.value;
  terms.replaceChildren();
  for (const [i, plan] of profile.plans.entries()) {
    const label = document.createElement('label');
    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'plan_key';
    radio.value = plan.key;
    radio.checked = selected ? selected === plan.key : i === 0;
    const price = element('strong', '');
    price.id = 'price-' + plan.key;
    label.append(radio, element('span', plan.name), price);
    terms.append(label);
  }
  method.querySelector('[value=bonus]').textContent = 'Бонусы · ' + profile.user.bonusBalance + ' ₽';
  updateCheckout();
}
checkout.onchange = () => {
  setText('#payment-error', '');
  updateCheckout();
};

// Keep only the identifiers needed to recheck the user's bill after a WebView reload.
function billKey() { return 'velton-bill-' + profile.user.id; }

function showBill(bill) {
  pendingBill = bill;
  $('#pending').hidden = !bill;
  $('#open-bill').hidden = !bill?.url;
  if (bill) setText('#pending p', 'Счёт №' + bill.payment_id + ' · ' + (bill.mode === 'crypto' ? 'CryptoBot' : 'СБП'));
  try {
    if (!bill) localStorage.removeItem(billKey());
    else {
      const {mode, payment_id, invoice_id, plan_key} = bill;
      localStorage.setItem(billKey(), JSON.stringify({mode, payment_id, invoice_id, plan_key}));
    }
  } catch { /* Storage is optional in Telegram WebViews. */ }
  updateCheckout();
}

async function refreshProfile() {
  $('#refresh').disabled = true;
  setText('#app-error', '');
  try {
    const initial = !profile;
    profile = await miniRequest('me');
    const {user, payments, subscription} = profile;
    setText('#avatar', user.avatarLetter);
    setText('#username', user.name);
    setText('#telegram-id', 'ID ' + user.id);
    $('#support').href = profile.supportUrl || $('#support').href;
    renderSubscription(subscription);
    renderCheckout();
    renderFriends(user);
    list('#history', payments.map(p => [p.title, p.amount, p.date + ' · ' + p.method]), 'Пока нет оплаченных счетов');
    $('#startup').hidden = true;
    $('#profile').hidden = $('.dock').hidden = false;
    if (initial) {
      showPage('home');
      try {
        const saved = JSON.parse(localStorage.getItem(billKey()));
        if (saved?.payment_id && ['sbp','crypto'].includes(saved.mode)) {
          showBill({...saved, url: null});
          checkBill();
        }
      } catch { /* The user can also check payments in the bot. */ }
    }
  } catch (e) {
    if (!profile) showStartup(e.message);
    else setText('#app-error', e.message);
  } finally {
    $('#refresh').disabled = false;
  }
}

async function paid(message) {
  showBill(null);
  showPage('home');
  notify(message || 'Оплата принята. Обновляем профиль.');
  await refreshProfile();
}

async function checkBill() {
  if (checking || !pendingBill) return;
  checking = true;
  $('#check-bill').disabled = $('#dismiss-bill').disabled = true;
  const {mode, payment_id, invoice_id, plan_key} = pendingBill;
  try {
    const result = mode === 'crypto'
      ? await miniRequest('check-crypto', {payment_id, invoice_id, plan_key})
      : await miniRequest('check-platega', {payment_id});
    if (result.paid) await paid(result.message);
    else setText('#pending p', result.message);
  } catch (e) {
    setText('#pending p', e.message);
  } finally {
    checking = false;
    $('#check-bill').disabled = $('#dismiss-bill').disabled = false;
  }
}

$('#refresh').onclick = refreshProfile;
$('#check-bill').onclick = checkBill;
$('#open-bill').onclick = () => openExternal(pendingBill.url);
$('#dismiss-bill').onclick = () => {
  if (confirm('Скрыть счёт? Это не отменяет платёж.')) showBill(null);
};
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && pendingBill) checkBill();
});

checkout.onsubmit = async event => {
  event.preventDefault();
  if (payButton.disabled) return;
  setText('#payment-error', '');
  const data = {
    plan_key: checkout.elements.plan_key.value,
    method: method.value, use_bonus: method.value === 'sbp' && bonus.checked
  };
  if (data.method === 'bonus' && !confirm(payButton.textContent + '?')) return;
  for (const field of checkout.elements) field.disabled = true;
  try {
    const result = await miniRequest('pay', data);
    if (result.mode === 'bonus') await paid(result.message);
    else if (result.mode === 'invoice') {
      tg.openInvoice(result.url, status => {
        if (status === 'paid') paid('Оплата принята. Активация может занять несколько минут.');
        else if (status === 'pending') notify('Telegram обрабатывает платёж.');
        else notify('Платёж не завершён.');
      });
    } else {
      showBill(result);
      window.scrollTo({top: 0, behavior: 'instant'});
      openExternal(result.url);
    }
  } catch (e) {
    setText('#payment-error', e.message);
  } finally {
    for (const field of checkout.elements) field.disabled = false;
    updateCheckout();
  }
};

function showStartup(message) {
  setText('#startup p', message);
  $('#startup a').hidden = false;
  $('#startup button').hidden = !tg?.initData;
  $('#startup button').onclick = refreshProfile;
}

if (!tg?.initData) {
  showStartup('Откройте приложение через бота VelTon VPN в Telegram, чтобы управлять подпиской.');
} else {
  tg.ready();
  tg.expand();
  if (tg.isVersionAtLeast('6.1')) tg.BackButton?.onClick(() => showPage('home'));
  refreshProfile();
}
