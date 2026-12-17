/* Mini App subscription actions. Uses the same Telegram session as the checkout. */
(() => {
  const byId = id => document.getElementById(id);
  const dialog = byId('tools');
  const message = byId('tool-message');
  const deviceList = byId('device-list');
  const code = byId('promo-code');
  const deviceName = byId('device-name');
  let selected;
  let busy = false;

  function showPanel(name, title) {
    message.textContent = '';
    byId('tool-title').textContent = title;
    for (const panel of dialog.querySelectorAll(':scope > [id$="-panel"]')) {
      panel.hidden = panel.id !== name + '-panel';
    }
    if (!dialog.open) {
      haptic('selection');
      dialog.showModal();
    }
    dialog.scrollTop = 0;
    byId('close-tool').focus({preventScroll: true});
  }

  byId('close-tool').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    byId('qr-image').replaceChildren();
    code.value = '';
  });
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientY < rect.top || event.clientX < rect.left || event.clientX > rect.right) dialog.close();
  });

  async function request(path, method = 'GET', body) {
    if (!tg?.initData) throw new Error('Откройте приложение в Telegram.');
    const res = await fetch('/api/miniapp/' + path, {
      method, cache: 'no-store',
      headers: {'Content-Type': 'application/json', 'X-Telegram-Init-Data': tg.initData},
      body: JSON.stringify(body)
    });
    const data = await res.json();
    if (showChannelGate(data)) throw Error(data.detail.message);
    if (!res.ok) {
      throw new Error(typeof data.detail === 'string' ? data.detail : 'Проверьте введённые данные.');
    }
    return data;
  }

  async function run(action) {
    if (busy) return;
    busy = true;
    message.textContent = '';
    const buttons = dialog.querySelectorAll('button:not(#close-tool), input');
    buttons.forEach(el => { el.disabled = true; });
    try {
      await action();
    } catch (error) {
      const text = error instanceof TypeError || error instanceof SyntaxError
        ? 'Нет ответа от сервера. Попробуйте ещё раз.' : error.message;
      if (dialog.open) message.textContent = text;
      else showToast(text);
    } finally {
      buttons.forEach(el => { el.disabled = false; });
      busy = false;
    }
  }

  byId('qr-btn').onclick = async () => {
    if (!state.currentSubUrl || busy) return;
    showPanel('qr', 'Подключить устройство');
    if (!tg?.initData) byId('qr-info').textContent = 'Демонстрационный код. Для подключения откройте профиль в Telegram.';
    try {
      await loadAsset(assets['js/qrcode.min.js']);
    } catch (error) {
      if (dialog.open && !byId('qr-panel').hidden) message.textContent = error.message;
      return;
    }
    if (!dialog.open || byId('qr-panel').hidden || !state.currentSubUrl) return;
    byId('qr-image').replaceChildren();
    if (window.QRCode) new QRCode('qr-image', {text: state.currentSubUrl, width: 256});
    if (!byId('qr-image').querySelector('svg')) {
      byId('qr-image').replaceChildren();
      message.textContent = 'Не удалось создать QR-код. Скопируйте ключ подписки в профиле.';
    }
  };

  document.querySelectorAll('.promo-btn').forEach(button => {
    button.onclick = () => {
      if (busy) return;
      showPanel('promo', 'Промокод');
      code.focus();
    };
  });

  byId('promo-panel').onsubmit = event => {
    event.preventDefault();
    const value = code.value.trim();
    if (!value) {
      message.textContent = 'Введите промокод.';
      return;
    }
    run(async () => {
      message.textContent = 'Проверяем промокод…';
      const result = await request('promo', 'POST', {code: value});
      dialog.close();
      haptic('success');
      switchTab('profile');
      showToast('Промокод активирован. Подписка до ' + result.expiresAt);
      await loadProfile();
    });
  };

  const lastSeen = new Intl.DateTimeFormat('ru-RU', {dateStyle: 'short', timeStyle: 'short'});
  const deviceLabel = device => device.name || device.model || device.platform;
  const deviceInfo = device => 'Обновлено ' + lastSeen.format(new Date(device.lastSeen));

  function renderDevices(devices) {
    showPanel('devices', 'Мои устройства');
    deviceList.replaceChildren();
    if (!devices.length) deviceList.textContent = 'Устройств пока нет. Обновите подписку в Happ и проверьте список ещё раз.';
    for (const device of devices) {
      const row = document.createElement('button');
      row.className = 'device-row';
      const label = document.createElement('span');
      label.textContent = deviceLabel(device);
      const details = document.createElement('small');
      details.textContent = device.blocked ? 'Обновления отключены' : deviceInfo(device);
      label.append(details);
      row.append(label);
      row.onclick = () => edit(device);
      deviceList.append(row);
    }
  }

  function loadDevices() {
    if (busy) return;
    showPanel('devices', 'Мои устройства');
    deviceList.textContent = '';
    run(async () => {
      message.textContent = 'Загрузка…';
      const list = await request('devices');
      if (dialog.open) renderDevices(list);
    });
  }

  byId('devices-btn').onclick = byId('reload-devices').onclick = loadDevices;
  dialog.querySelectorAll('[data-back]').forEach(button => {
    button.onclick = () => showPanel('devices', 'Мои устройства');
  });

  function edit(device) {
    selected = device;
    showPanel('edit', 'Устройство');
    deviceName.value = deviceLabel(device).slice(0, 40);
    byId('device-details').textContent = [device.platform, device.model, deviceInfo(device)].filter(Boolean).join(' · ');
    byId('toggle-device').textContent = device.blocked ? 'Разрешить обновления' : 'Отключить обновления';
  }

  function save(changes) {
    run(async () => {
      message.textContent = 'Сохраняем…';
      const devices = await request('devices/' + selected.id, changes ? 'PATCH' : 'DELETE', changes);
      haptic('success');
      if (dialog.open) renderDevices(devices);
    });
  }

  byId('rename-device').onsubmit = event => {
    event.preventDefault();
    const name = deviceName.value.trim();
    if (!name) message.textContent = 'Введите название устройства.';
    else save({name});
  };

  function confirmChange(title, explanation, action, changes) {
    showPanel('confirm', title);
    byId('confirm-name').textContent = deviceLabel(selected);
    byId('confirm-text').textContent = explanation;
    byId('confirm-action').textContent = action;
    byId('confirm-action').onclick = () => save(changes);
  }

  byId('toggle-device').onclick = () => {
    if (selected.blocked) return save({blocked: false});
    confirmChange('Отключить обновления?',
      'VelTon перестанет выдавать этому устройству обновления подписки. Уже загруженная конфигурация может продолжить работать.',
      'Отключить обновления', {blocked: true});
  };

  byId('forget-device').onclick = () => {
    confirmChange('Убрать устройство?',
      'Название и ограничения будут удалены. При следующем обновлении подписки устройство снова появится в списке.',
      'Убрать из списка');
  };
})();
