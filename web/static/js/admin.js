'use strict';

const search = $('.tools input');
function filterRows() {
  const section = $('.records section:not([hidden])');
  const headers = Array.from(section.querySelectorAll('th'), th => th.textContent);
  const query = search.value.toLowerCase().trim();
  let count = 0;
  for (const tr of section.querySelectorAll('tbody tr')) {
    if (!tr.cells[0].dataset.title) {
      Array.from(tr.cells).forEach((td, i) => { td.dataset.title = headers[i]; });
    }
    tr.hidden = !tr.textContent.toLowerCase().includes(query);
    if (!tr.hidden) count++;
  }
  $('#empty').hidden = count > 0;
}

function selectSection(button) {
  const id = button.dataset.section;
  switchTo(button);
  for (const section of $$('.records section')) section.hidden = section.id !== id;
  for (const action of $$('[data-for]')) action.hidden = action.dataset.for !== id;
  search.value = '';
  filterRows();
  history.replaceState(null, '', '#' + id);
}
const tabs = Array.from($$('[data-section]'));
tabs.forEach(button => button.onclick = () => selectSection(button));
selectSection(tabs.find(button => button.dataset.section === location.hash.slice(1)) || tabs[0]);
search.addEventListener('input', filterRows);

function showField(name, show) {
  const field = $(`[name="${name}"]`);
  field.disabled = !show;
  field.closest('label').hidden = !show;
}
const duration = $('#issue [name=days]');
duration.oninput = () => showField('traffic_gb', !!duration.value);
const reward = $('[name=reward_type]');
reward.onchange = () => {
  showField('reward_plan_key', reward.value === 'plan');
  showField('reward_days', reward.value === 'days');
};
reward.onchange();

async function run(button, callback) {
  const dialog = button.closest('dialog');
  const error = dialog?.querySelector('[role=alert]');
  if (error) error.textContent = '';
  const group = dialog ? dialog.querySelectorAll('button') : [button];
  if (dialog) dialog.addEventListener('cancel', preventClose);
  for (const item of group) item.disabled = true;
  try {
    await callback();
  } catch (e) {
    if (error) error.textContent = e.message;
    else notify(e.message);
  } finally {
    for (const item of group) item.disabled = false;
    if (dialog) dialog.removeEventListener('cancel', preventClose);
  }
}
function preventClose(event) { event.preventDefault(); }

let selected;
for (const button of $$('[data-sub]')) {
  button.onclick = () => {
    selected = { id: Number(button.dataset.sub), active: button.dataset.status === 'active' };
    $('#manage h2 span').textContent = '#' + selected.id;
    $('#sub-name').textContent = button.dataset.name;
    $('[data-operation=toggle]').textContent = selected.active ? 'Отключить' : 'Включить';
    $('#manage [role=alert]').textContent = '';
    $('#manage form').reset();
    $('#manage').showModal();
  };
}

for (const form of $$('form[data-endpoint]')) {
  form.onsubmit = event => {
    event.preventDefault();
    const data = Object.fromEntries([...new FormData(form)].filter(([, value]) => value !== ''));
    for (const input of form.querySelectorAll('input[type=number]')) {
      if (input.name in data) data[input.name] = input.valueAsNumber;
    }
    const endpoint = form.dataset.endpoint;
    if (endpoint === 'extend-subscription') data.sub_id = selected.id;
    run(form.querySelector('button'), async () => {
      const result = await requestJSON('/api/admin/' + endpoint, {method: 'POST', data});
      if (endpoint !== 'issue-subscription') {
        location.reload();
        return;
      }
      form.hidden = true;
      $('#created').hidden = false;
      $('#created p').textContent = 'Выдана подписка №' + result.subscription_id + ' · ' + result.marzban_username;
      $('#created input').value = result.subscription_url || '';
      $('#created [data-copy]').dataset.copy = result.subscription_url || '';
      $('#created [data-copy]').hidden = !result.subscription_url;
      $('#issue').onclose = () => location.reload();
    });
  };
}

for (const button of $$('[data-operation]')) {
  button.onclick = () => {
    const {id, active} = selected;
    if (!confirm(button.textContent + ' для подписки №' + id + '?')) return;
    const methods = {
      reset: ['reset-traffic/' + id, {method: 'POST'}],
      toggle: ['toggle-subscription', {method: 'POST', data: {sub_id: id, active: !active}}],
      delete: ['subscription/' + id, {method: 'DELETE'}]
    };
    const [path, options] = methods[button.dataset.operation];
    run(button, async () => {
      await requestJSON('/api/admin/' + path, options);
      location.reload();
    });
  };
}
for (const button of $$('[data-delete-code]')) {
  button.onclick = () => {
    const code = button.dataset.deleteCode;
    if (!confirm('Удалить промокод «' + code + '»?')) return;
    run(button, async () => {
      await requestJSON('/api/admin/promo/' + encodeURIComponent(code), {method: 'DELETE'});
      button.closest('tr').remove();
      filterRows();
    });
  };
}

$('#lookup form').onsubmit = event => {
  event.preventDefault();
  $('#found').hidden = true;
  const query = event.target.elements.q.value.trim();
  run(event.target.querySelector('button'), async () => {
    const data = await requestJSON('/api/subscription/lookup?q=' + encodeURIComponent(query));
    if (!data.found) throw new Error('Подписка не найдена.');
    $('#found').hidden = false;
    $('#found p').textContent = [
      data.username, data.status, data.plan_key, 'До ' + data.expires_at,
      data.used_traffic_str + ' / ' + data.limit_traffic_str
    ].join(' · ');
    $('#found button').hidden = !data.subscription_url;
    $('#found button').dataset.copy = data.subscription_url || '';
  });
};

$('#load-requests').onclick = event => run(event.currentTarget, async () => {
  const {requests} = await requestJSON('/api/admin/server-requests');
  const body = $('#requests tbody');
  body.replaceChildren();
  for (const item of requests) {
    const row = body.insertRow();
    for (const name of ['id','contact','country','purpose','comment','status','created_at']) {
      row.insertCell().textContent = item[name] ?? '—';
    }
  }
  $('#request-count').textContent = 'заявок ' + requests.length;
  filterRows();
});
