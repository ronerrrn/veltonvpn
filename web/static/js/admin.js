/**
 * VelTon VPN — Admin Panel JavaScript
 */

function switchTab(tabId) {
    document.querySelectorAll('.admin-tab-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.tab === tabId);
    });
    document.querySelectorAll('.tab-pane').forEach(pane => {
        pane.classList.toggle('active', pane.id === tabId);
    });
}

function filterTable(inputId, tableId) {
    const input = document.getElementById(inputId);
    const table = document.getElementById(tableId);
    if (!input || !table) return;
    const filter = input.value.toLowerCase();
    const rows = table.getElementsByTagName('tr');

    for (let i = 1; i < rows.length; i++) {
        const text = rows[i].textContent.toLowerCase();
        rows[i].style.display = text.indexOf(filter) > -1 ? '' : 'none';
    }
}

async function adminIssueSubscription(event) {
    if (event) event.preventDefault();
    const form = document.getElementById('issueSubForm');
    const formData = new FormData(form);

    const payload = {
        telegram_id: formData.get('telegram_id') ? parseInt(formData.get('telegram_id'), 10) : null,
        plan_key: formData.get('plan_key'),
        days: formData.get('days') ? parseInt(formData.get('days'), 10) : null,
        traffic_gb: formData.get('traffic_gb') ? parseInt(formData.get('traffic_gb'), 10) : 500,
        note: formData.get('note') || 'Issued via Admin Web',
    };

    try {
        const resp = await fetch('/api/admin/issue-subscription', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (resp.ok && data.success) {
            showToast('Подписка успешно выдана!');
            closeModal('issueModal');
            setTimeout(() => location.reload(), 1000);
        } else {
            alert('Ошибка выдачи подписки: ' + (data.detail || 'Неизвестная ошибка'));
        }
    } catch (err) {
        alert('Ошибка сети: ' + err.message);
    }
}

async function adminExtendSub(subId, days) {
    if (!confirm(`Продлить подписку #${subId} на ${days} дней?`)) return;
    try {
        const resp = await fetch('/api/admin/extend-subscription', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ sub_id: subId, days }),
        });
        const data = await resp.json();
        if (resp.ok && data.success) {
            showToast(`Подписка продлена до ${data.new_expires_at}!`);
            setTimeout(() => location.reload(), 1000);
        } else {
            alert('Ошибка: ' + (data.detail || 'Не удалось продлить'));
        }
    } catch (err) {
        alert('Ошибка сети: ' + err.message);
    }
}

async function adminResetTraffic(subId) {
    if (!confirm(`Сбросить использованный трафик для подписки #${subId}?`)) return;
    try {
        const resp = await fetch(`/api/admin/reset-traffic/${subId}`, { method: 'POST' });
        const data = await resp.json();
        showToast(data.message || 'Трафик сброшен');
        setTimeout(() => location.reload(), 1000);
    } catch (err) {
        alert('Ошибка: ' + err.message);
    }
}

async function adminToggleSub(subId, active) {
    const action = active ? 'активировать' : 'отключить';
    if (!confirm(`Вы действительно хотите ${action} подписку #${subId}?`)) return;
    try {
        const resp = await fetch('/api/admin/toggle-subscription', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ sub_id: subId, active }),
        });
        if (resp.ok) {
            showToast('Статус подписки обновлен');
            setTimeout(() => location.reload(), 1000);
        }
    } catch (err) {
        alert('Ошибка: ' + err.message);
    }
}

async function adminDeleteSub(subId) {
    if (!confirm(`ВНИМАНИЕ: Удалить подписку #${subId} навсегда из базы и панели Marzban?`)) return;
    try {
        const resp = await fetch(`/api/admin/subscription/${subId}`, { method: 'DELETE' });
        if (resp.ok) {
            showToast('Подписка удалена');
            setTimeout(() => location.reload(), 1000);
        }
    } catch (err) {
        alert('Ошибка: ' + err.message);
    }
}

async function adminCreatePromo(event) {
    if (event) event.preventDefault();
    const form = document.getElementById('createPromoForm');
    const formData = new FormData(form);

    const payload = {
        code: formData.get('code'),
        reward_type: formData.get('reward_type'),
        reward_days: formData.get('reward_days') ? parseInt(formData.get('reward_days'), 10) : 30,
        reward_plan_key: formData.get('reward_plan_key'),
        reward_traffic_gb: formData.get('reward_traffic_gb') ? parseInt(formData.get('reward_traffic_gb'), 10) : 500,
        max_uses: formData.get('max_uses') ? parseInt(formData.get('max_uses'), 10) : 10,
        description: formData.get('description'),
    };

    try {
        const resp = await fetch('/api/admin/promo/create', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (resp.ok && data.success) {
            showToast(`Промокод ${data.code} создан!`);
            closeModal('promoModal');
            setTimeout(() => location.reload(), 1000);
        } else {
            alert('Ошибка создания: ' + (data.detail || 'Не удалось создать промокод'));
        }
    } catch (err) {
        alert('Ошибка: ' + err.message);
    }
}

async function adminDeletePromo(code) {
    if (!confirm(`Удалить промокод ${code}?`)) return;
    try {
        const resp = await fetch(`/api/admin/promo/${code}`, { method: 'DELETE' });
        if (resp.ok) {
            showToast('Промокод удален');
            setTimeout(() => location.reload(), 1000);
        }
    } catch (err) {
        alert('Ошибка: ' + err.message);
    }
}
