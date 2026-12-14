'use strict';

const $ = selector => document.querySelector(selector);
const $$ = selector => document.querySelectorAll(selector);
const motion = matchMedia('(prefers-reduced-motion: no-preference)');

let toastTimer;
function notify(message) {
  const toast = $('#toast');
  toast.textContent = message;
  toast.classList.add('visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('visible'), 3500);
}

async function requestJSON(url, { method = 'GET', data, headers = {} } = {}) {
  let response;
  try {
    response = await fetch(url, {
      method, headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify(data), signal: AbortSignal.timeout(35000)
    });
  } catch {
    throw new Error('Нет ответа от сервера. Проверьте соединение и повторите попытку.');
  }
  const result = await response.json().catch(() => null);
  if (!response.ok || !result || result.success === false) {
    if (typeof result?.detail === 'string') throw new Error(result.detail);
    if (response.status === 422) throw new Error('Проверьте заполненные поля.');
    throw new Error(result?.message || 'Не удалось выполнить запрос. Попробуйте позже.');
  }
  return result;
}

async function copyText(value) {
  try {
    await navigator.clipboard.writeText(value);
  } catch {
    const field = document.createElement('textarea');
    field.value = value;
    (document.querySelector('dialog[open]') || document.body).append(field);
    field.select();
    const copied = document.execCommand('copy');
    field.remove();
    if (!copied) {
      window.prompt('Скопируйте ссылку', value);
      return;
    }
  }
  notify('Ссылка скопирована');
}

document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (button?.dataset.open) document.getElementById(button.dataset.open).showModal();
  if (button?.hasAttribute('data-close')) button.closest('dialog').close();
  if (button?.dataset.copy) copyText(button.dataset.copy);
  if (event.target.matches('dialog')) {
    const box = event.target.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right ||
        event.clientY < box.top || event.clientY > box.bottom) event.target.close();
  }
});

const menu = $('.menu');
if (menu) {
  const toggleMenu = open => {
    $('#navigation').classList.toggle('open', open);
    menu.setAttribute('aria-expanded', open);
  };
  document.addEventListener('click', event => {
    toggleMenu(menu.contains(event.target) && menu.getAttribute('aria-expanded') === 'false');
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') {
      toggleMenu(false);
      menu.focus();
    }
  });
}

function switchTo(button) {
  for (const item of button.parentElement.children) item.setAttribute('aria-pressed', item === button);
}

const downloads = {
  iOS: {
    Happ: 'https://apps.apple.com/app/happ-proxy-utility/id6504287215',
    Incy: 'https://apps.apple.com/ru/app/incy/id6756943388'
  },
  Android: {
    Happ: 'https://play.google.com/store/apps/details?id=com.happproxy',
    Incy: 'https://play.google.com/store/apps/details?id=llc.itdev.incy'
  },
  Windows: {
    Happ: 'https://github.com/Happ-proxy/happ-desktop/releases/latest',
    Incy: 'https://github.com/INCY-DEV/incy-platforms#desktop'
  }
};
downloads.macOS = downloads.iOS;
const system = /Android|Win(dows|32)|Macintosh/.exec(navigator.userAgent)?.[0];
for (const group of $$('.clients')) {
  for (const button of group.querySelectorAll('[data-os]')) {
    button.addEventListener('click', () => {
      switchTo(button);
      for (const link of group.querySelectorAll('[data-client]')) {
        link.href = downloads[button.dataset.os][link.dataset.client];
      }
    });
  }
  const os = system === 'Macintosh' ? (navigator.maxTouchPoints > 1 ? 'iOS' : 'macOS') : system;
  group.querySelector(`[data-os="${os}"]`)?.click();
}

function showCurrency(button) {
  switchTo(button);
  const currency = button.dataset.currency;
  const format = amount => {
    if (currency === 'usd') return '$' + amount.toFixed(2);
    return Number(amount.toFixed(2)).toString().replace('.', ',') + (currency === 'rub' ? ' ₽' : ' ★');
  };
  for (const card of $$('.plan')) {
    const amount = Number(card.dataset[currency]);
    const price = card.querySelector('.price');
    price.textContent = format(amount);
    card.querySelector('.monthly').textContent = format(amount / card.dataset.months) + ' / мес.';
    if (motion.matches) price.animate([{opacity: .3, transform: 'translateY(4px)'}, {opacity: 1}], {duration: 260});
  }
}
for (const button of $$('[data-currency]')) button.onclick = () => showCurrency(button);
$('[data-currency="rub"]')?.click();

$('#lease-form')?.addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.target;
  const error = form.querySelector('[role=alert]');
  const data = Object.fromEntries(new FormData(form));
  if (data.contact.trim().length < 2) {
    error.textContent = 'Укажите Telegram или номер телефона.';
    return;
  }
  form.querySelector('button').disabled = true;
  error.textContent = '';
  try {
    const result = await requestJSON(form.action, { method: 'POST', data });
    form.hidden = true;
    $('#lease-success').hidden = false;
    $('#lease-success p').textContent = 'Заявка №' + result.request_id + ' отправлена. Менеджер свяжется с вами в Telegram.';
    form.reset();
  } catch (e) {
    error.textContent = e.message;
  } finally {
    form.querySelector('button').disabled = false;
  }
});
$('#request')?.addEventListener('close', () => {
  $('#lease-form').hidden = false;
  $('#lease-success').hidden = true;
});

if (motion.matches) {
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      entry.target.animate([{opacity: 0, transform: 'translateY(24px)'}, {opacity: 1, transform: 'none'}],
        {duration: 600, easing: 'cubic-bezier(.22, 1, .36, 1)'});
      observer.unobserve(entry.target);
    }
  });
  for (const section of $$('.reveal')) observer.observe(section);
}
