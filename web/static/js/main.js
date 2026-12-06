/**
 * VelTon VPN — Frontend JavaScript (Optimized)
 */

// ── Motion Preferences Helper ───────────────────────────────────────

function prefersReducedMotion() {
    return (
        window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
        document.body.classList.contains('disable-animations')
    );
}

function escapeHtml(str) {
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// ── Toast Notifications ─────────────────────────────────────────────

function showToast(message, duration = 3000) {
    let container = document.querySelector('.toast-container');
    if (!container) {
        container = document.createElement('div');
        container.className = 'toast-container';
        document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    toast.className = 'toast';
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateY(8px)';
        toast.style.transition = 'opacity 0.25s ease, transform 0.25s ease';
        setTimeout(() => toast.remove(), 260);
    }, duration);
}

// ── Copy to Clipboard ───────────────────────────────────────────────

function copyToClipboard(text, successMessage = 'Скопировано в буфер!') {
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(() => {
            showToast(successMessage);
        }).catch(() => {
            fallbackCopy(text, successMessage);
        });
    } else {
        fallbackCopy(text, successMessage);
    }
}

function fallbackCopy(text, successMessage) {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    try {
        document.execCommand('copy');
        showToast(successMessage);
    } catch (e) {
        prompt('Скопируйте ссылку вручную:', text);
    }
    document.body.removeChild(textarea);
}

// ── Admin Tabs ──────────────────────────────────────────────────────

function switchTab(tabId) {
    document.querySelectorAll('.admin-tab-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.tab === tabId);
    });
    document.querySelectorAll('.tab-pane').forEach(pane => {
        pane.classList.toggle('active', pane.id === tabId);
    });
}

// ── Modals ──────────────────────────────────────────────────────────

function openModal(modalId) {
    const el = document.getElementById(modalId);
    if (!el) return;
    el.classList.add('show');
    el.setAttribute('aria-hidden', 'false');
}

function closeModal(modalId) {
    const el = document.getElementById(modalId);
    if (!el) return;
    el.classList.remove('show');
    el.setAttribute('aria-hidden', 'true');
}

function initModalBehaviors() {
    const backdrops = document.querySelectorAll('.modal-backdrop');
    if (!backdrops.length) return;

    backdrops.forEach(backdrop => {
        backdrop.addEventListener('click', (e) => {
            if (e.target === backdrop) {
                closeModal(backdrop.id);
            }
        });
    });

    document.addEventListener('keydown', (e) => {
        if (e.key !== 'Escape') return;
        const openModals = document.querySelectorAll('.modal-backdrop.show');
        if (openModals.length) {
            closeModal(openModals[openModals.length - 1].id);
        }
    });
}

// ── Admin Actions ───────────────────────────────────────────────────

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

// ── Table Search Filter ─────────────────────────────────────────────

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

// ── Customer Server Lease Request ───────────────────────────────────

async function submitServerRequest(event) {
    if (event) event.preventDefault();
    const form = document.getElementById('serverLeaseForm');
    const submitBtn = document.getElementById('serverSubmitBtn');
    if (!form) return;

    const formData = new FormData(form);
    const payload = {
        contact: (formData.get('contact') || '').trim(),
        country: formData.get('country') || null,
        purpose: formData.get('purpose') || null,
        comment: (formData.get('comment') || '').trim() || null,
    };

    if (!payload.contact) {
        showToast('Пожалуйста, укажите контакт для связи');
        return;
    }

    const originalText = submitBtn ? submitBtn.textContent : '';
    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = 'Отправка...';
    }

    try {
        const resp = await fetch('/api/server-request', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });

        const data = await resp.json();

        if (resp.ok && data.success) {
            showToast('✅ Заявка отправлена! Менеджер скоро свяжется с вами.');

            const container = document.getElementById('serverModalContent');
            if (container) {
                const safeContact = escapeHtml(payload.contact);
                const safeManagerUrl = escapeHtml(data.manager_url || 'https://t.me/sidneyvpn');
                const safeRequestId = escapeHtml(data.request_id);
                container.innerHTML = `
                    <div style="text-align: center; padding: 24px 8px;">
                        <div style="width: 56px; height: 56px; background: #ffffff; color: #000000; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 28px; margin-bottom: 16px;">
                            ✓
                        </div>
                        <h3 style="font-size: 1.35rem; font-weight: 700; color: #ffffff; margin-bottom: 10px;">
                            Заявка #${safeRequestId} принята!
                        </h3>
                        <p style="color: var(--text-secondary); font-size: 0.95rem; line-height: 1.6; margin-bottom: 24px;">
                            Мы зарезервируем конфигурацию сервера под ваши параметры.
                            Менеджер напишет вам по контакту: <b>${safeContact}</b>.
                        </p>

                        <div style="background: var(--bg-card); border: 1px solid var(--border-subtle); border-radius: var(--radius-md); padding: 18px; margin-bottom: 24px; text-align: left;">
                            <div style="font-size: 0.85rem; color: var(--text-muted); margin-bottom: 6px;">
                                Хотите ускорить подключение или уточнить локацию?
                            </div>
                            <div style="font-weight: 600; color: #fff; margin-bottom: 12px;">
                                Напишите менеджеру напрямую:
                            </div>
                            <a href="${safeManagerUrl}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-block">
                                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                    <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"></path>
                                </svg>
                                Написать менеджеру
                            </a>
                        </div>

                        <button type="button" class="btn btn-secondary btn-sm" onclick="closeModal('serverModal')">
                            Закрыть окно
                        </button>
                    </div>
                `;
            }
        } else {
            showToast('❌ Ошибка: ' + (data.detail || 'Не удалось отправить заявку'));
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.textContent = originalText;
            }
        }
    } catch (err) {
        showToast('❌ Ошибка сети: ' + err.message);
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = originalText;
        }
    }
}

// ── Scroll Reveal Observer ──────────────────────────────────────────

function initScrollReveal() {
    const revealElements = Array.from(document.querySelectorAll('.scroll-reveal'));
    if (!revealElements.length) return;

    if (prefersReducedMotion() || !('IntersectionObserver' in window)) {
        revealElements.forEach(el => el.classList.add('is-revealed'));
        return;
    }

    const pending = new Set();

    const reveal = (el, obs) => {
        el.classList.add('is-revealed');
        pending.delete(el);
        if (obs) obs.unobserve(el);
    };

    const observer = new IntersectionObserver((entries, obs) => {
        for (const entry of entries) {
            if (entry.isIntersecting || entry.boundingClientRect.top < window.innerHeight) {
                reveal(entry.target, obs);
            }
        }
    }, {
        threshold: 0.01,
        rootMargin: '0px 0px 80px 0px'
    });

    const vh = window.innerHeight || document.documentElement.clientHeight;
    for (const el of revealElements) {
        if (el.getBoundingClientRect().top < vh * 0.98) {
            el.classList.add('is-revealed');
        } else {
            pending.add(el);
            observer.observe(el);
        }
    }

    if (pending.size) {
        let checkRaf = null;
        const onScrollRevealCheck = () => {
            if (checkRaf) return;
            checkRaf = requestAnimationFrame(() => {
                checkRaf = null;
                const viewBottom = (window.innerHeight || document.documentElement.clientHeight) + 80;
                for (const el of pending) {
                    if (el.getBoundingClientRect().top < viewBottom) {
                        reveal(el, observer);
                    }
                }
                if (!pending.size) {
                    window.removeEventListener('scroll', onScrollRevealCheck);
                }
            });
        };
        window.addEventListener('scroll', onScrollRevealCheck, { passive: true });
    }
}

// ── Unified Zero-Reflow Scroll & Nav Spy System ─────────────────────

function initNavigationAndScroll() {
    const bar = document.getElementById('scrollProgress');
    const backBtn = document.getElementById('backToTop');
    const ringProgress = document.getElementById('backToTopProgress');
    const header = document.querySelector('.header');
    const navLinksWrap = document.querySelector('.nav-links');
    const allNavLinks = navLinksWrap ? Array.from(navLinksWrap.querySelectorAll('.nav-link')) : [];
    const CIRCUMFERENCE = 125.66; // 2 * Math.PI * 20

    // Setup sliding nav indicator
    let indicator = null;
    let activeLink = allNavLinks.find(l => l.getAttribute('href') === window.location.pathname) || null;
    if (activeLink) activeLink.classList.add('active');
    let hoveredLink = null;
    const linkMetrics = new Map();

    if (navLinksWrap && allNavLinks.length) {
        indicator = document.createElement('span');
        indicator.className = 'nav-sliding-line';
        indicator.setAttribute('aria-hidden', 'true');
        navLinksWrap.appendChild(indicator);
        navLinksWrap.classList.add('has-sliding-line');

        allNavLinks.forEach(link => {
            link.addEventListener('mouseenter', () => {
                hoveredLink = link;
                positionLine(link);
            });
        });

        navLinksWrap.addEventListener('mouseleave', () => {
            hoveredLink = null;
            positionLine(activeLink);
        });
    }

    const sections = allNavLinks
        .filter(l => (l.getAttribute('href') || '').startsWith('/#'))
        .map(link => {
            const id = link.getAttribute('href').replace('/#', '');
            return { link, el: document.getElementById(id), top: 0 };
        })
        .filter(item => item.el);

    let maxScroll = 0;
    let lastScrolled = null;
    let lastBackVisible = null;
    let scrollRaf = null;
    let measureRaf = null;

    const positionLine = (target) => {
        if (!indicator) return;
        const m = target ? linkMetrics.get(target) : null;
        if (!m || m.width === 0) {
            indicator.classList.remove('visible');
            return;
        }
        indicator.style.width = `${m.width.toFixed(1)}px`;
        indicator.style.transform = `translate3d(${m.left.toFixed(1)}px, 0, 0)`;
        indicator.classList.add('visible');
    };

    const measureLayout = () => {
        measureRaf = null;
        maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);

        for (const item of sections) {
            item.top = item.el.offsetTop;
        }

        if (navLinksWrap && allNavLinks.length) {
            const wrapRect = navLinksWrap.getBoundingClientRect();
            for (const link of allNavLinks) {
                const rect = link.getBoundingClientRect();
                linkMetrics.set(link, {
                    left: rect.left - wrapRect.left,
                    width: rect.width
                });
            }
        }

        updateScrollState();
    };

    const updateScrollState = () => {
        scrollRaf = null;
        const scrollTop = window.scrollY || document.documentElement.scrollTop || 0;
        const ratio = maxScroll > 0 ? Math.min(1, Math.max(0, scrollTop / maxScroll)) : 0;

        if (bar) {
            bar.style.transform = `scaleX(${ratio.toFixed(4)})`;
        }

        if (header) {
            const isScrolled = scrollTop > 24;
            if (isScrolled !== lastScrolled) {
                lastScrolled = isScrolled;
                header.classList.toggle('scrolled', isScrolled);
            }
        }

        if (backBtn) {
            const isVisible = scrollTop > 380;
            if (isVisible !== lastBackVisible) {
                lastBackVisible = isVisible;
                backBtn.classList.toggle('visible', isVisible);
            }
            if (ringProgress && isVisible) {
                ringProgress.style.strokeDashoffset = (CIRCUMFERENCE * (1 - ratio)).toFixed(2);
            }
        }

        if (sections.length) {
            const scrollPos = scrollTop + 150;
            let current = null;
            for (const item of sections) {
                if (item.top <= scrollPos) {
                    current = item;
                }
            }
            const nextActive = current ? current.link : null;
            if (nextActive !== activeLink) {
                if (activeLink) activeLink.classList.remove('active');
                if (nextActive) nextActive.classList.add('active');
                activeLink = nextActive;
                if (!hoveredLink) {
                    positionLine(activeLink);
                }
            }
        } else if (!hoveredLink) {
            positionLine(activeLink);
        }
    };

    const onScroll = () => {
        if (!scrollRaf) {
            scrollRaf = requestAnimationFrame(updateScrollState);
        }
    };

    const scheduleMeasure = () => {
        if (!measureRaf) {
            measureRaf = requestAnimationFrame(measureLayout);
        }
    };

    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', scheduleMeasure, { passive: true });

    if ('ResizeObserver' in window) {
        const ro = new ResizeObserver(scheduleMeasure);
        ro.observe(document.body);
    }

    if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(scheduleMeasure);
    }

    measureLayout();
    positionLine(hoveredLink || activeLink);

    if (backBtn) {
        backBtn.addEventListener('click', () => {
            window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
        });
    }
}

// ── Sliding Pill Tabs Helper ────────────────────────────────────────

function positionSlidingPill(container) {
    if (!container) return;
    const pill = container.querySelector(':scope > .sliding-pill');
    const active = container.querySelector('.active');
    if (!pill || !active) return;

    const x = active.offsetLeft;
    const y = active.offsetTop;
    const w = active.offsetWidth;
    const h = active.offsetHeight;

    if (w === 0 || h === 0) return;

    pill.style.setProperty('--pill-x', `${x}px`);
    pill.style.setProperty('--pill-y', `${y}px`);
    pill.style.setProperty('--pill-w', `${w}px`);
    pill.style.setProperty('--pill-h', `${h}px`);

    if (!pill.classList.contains('ready')) {
        requestAnimationFrame(() => pill.classList.add('ready'));
    }
}

function initSlidingTabs() {
    const containers = document.querySelectorAll('.currency-switch, .onboard-tabs');
    if (!containers.length) return;

    containers.forEach(container => {
        if (!container.querySelector(':scope > .sliding-pill')) {
            const pill = document.createElement('span');
            pill.className = 'sliding-pill';
            pill.setAttribute('aria-hidden', 'true');
            container.prepend(pill);
            container.classList.add('has-sliding-pill');
        }
        positionSlidingPill(container);
    });

    window.addEventListener('resize', () => {
        containers.forEach(positionSlidingPill);
    }, { passive: true });

    if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(() => {
            containers.forEach(positionSlidingPill);
        });
    }
}

// ── Tariff Currency Switcher ────────────────────────────────────────

function setTariffCurrency(currency) {
    document.querySelectorAll('.currency-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.currency === currency);
    });

    const switchWrap = document.querySelector('.currency-switch');
    if (switchWrap) positionSlidingPill(switchWrap);

    const reduced = prefersReducedMotion();
    document.querySelectorAll('.plan-price[data-rub]').forEach(el => {
        const value = el.dataset[currency];
        if (!value) return;

        if (el._swapTimer) {
            clearTimeout(el._swapTimer);
            el._swapTimer = null;
        }

        if (reduced) {
            el.classList.remove('is-swapping', 'is-entering');
            el.textContent = value;
            return;
        }

        if (el.textContent.trim() === value && !el.classList.contains('is-swapping')) return;

        el.classList.remove('is-entering');
        el.classList.add('is-swapping');
        el._swapTimer = setTimeout(() => {
            el.textContent = value;
            el.classList.remove('is-swapping');
            el.classList.add('is-entering');
            el._swapTimer = null;
        }, 120);
    });
}

// ── FAQ Accordion ───────────────────────────────────────────────────

function toggleFaq(triggerBtn) {
    const item = triggerBtn.closest('.faq-item');
    if (!item) return;
    item.classList.toggle('open');
    triggerBtn.setAttribute('aria-expanded', item.classList.contains('open') ? 'true' : 'false');
}

// ── Lightweight Desktop-Only Ambient Particle Constellation ─────────

function initAmbientParticles() {
    const canvas = document.getElementById('ambientBgCanvas');
    const glow = document.getElementById('bgCursorGlow');
    if (!canvas) return;

    if (
        prefersReducedMotion() ||
        document.querySelector('.admin-layout') ||
        window.innerWidth < 900 ||
        !window.matchMedia('(hover: hover) and (pointer: fine)').matches ||
        (navigator.connection && navigator.connection.saveData) ||
        (navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 2)
    ) {
        canvas.remove();
        if (glow) glow.remove();
        return;
    }

    const ctx = canvas.getContext('2d', { alpha: true });
    if (!ctx) return;

    let width = 0;
    let height = 0;
    let particles = [];
    let rafId = null;
    let lastDraw = 0;
    const FRAME_MS = 25; // ~40 fps cap: responsive cursor/click physics without 144Hz overhead
    const AMBIENT_DIST_SQ = 104 * 104;
    const CURSOR_RADIUS = 155;
    const CURSOR_RADIUS_SQ = CURSOR_RADIUS * CURSOR_RADIUS;
    const CURSOR_LINK_SQ = 135 * 135;
    const GLOW_HALF = 100; // Half of .bg-cursor-glow 200px size

    let mouseX = -999;
    let mouseY = -999;
    let glowX = -999;
    let glowY = -999;
    let hasMoved = false;
    let glowSettled = true;

    window.addEventListener('mousemove', (e) => {
        mouseX = e.clientX;
        mouseY = e.clientY;
        if (!hasMoved) {
            glowX = mouseX;
            glowY = mouseY;
            hasMoved = true;
            if (glow) {
                glow.style.transform = `translate3d(${(glowX - GLOW_HALF).toFixed(1)}px, ${(glowY - GLOW_HALF).toFixed(1)}px, 0)`;
                glow.classList.add('active');
            }
        }
        glowSettled = false;
    }, { passive: true });

    document.addEventListener('mouseleave', () => {
        hasMoved = false;
        glowSettled = true;
        if (glow) glow.classList.remove('active');
    });

    window.addEventListener('pointerdown', (e) => {
        if (window.innerWidth < 900) return;
        const cx = e.clientX;
        const cy = e.clientY;

        // Push nearby particles radially outward away from the click point (and each other)
        const pushRadius = 190;
        for (let i = 0; i < particles.length; i++) {
            const p = particles[i];
            const dx = p.x - cx;
            const dy = p.y - cy;
            const distSq = dx * dx + dy * dy;
            if (distSq > 0.01 && distSq < pushRadius * pushRadius) {
                const dist = Math.sqrt(distSq);
                const force = (1 - dist / pushRadius) * 165;
                p.vx += (dx / dist) * force;
                p.vy += (dy / dist) * force;
            }
        }
    }, { passive: true });

    const setupParticles = () => {
        const count = Math.min(34, Math.max(20, Math.floor((width * height) / 48000)));
        particles = Array.from({ length: count }, () => {
            const baseVx = (Math.random() - 0.5) * 10;
            const baseVy = -5.5 - Math.random() * 9.5;
            return {
                x: Math.random() * width,
                y: Math.random() * height,
                r: 0.9 + Math.random() * 1.15,
                baseVx,
                baseVy,
                vx: baseVx,
                vy: baseVy,
            };
        });
    };

    const resize = () => {
        if (window.innerWidth < 900) {
            if (rafId) {
                cancelAnimationFrame(rafId);
                rafId = null;
            }
            ctx.clearRect(0, 0, width, height);
            return;
        }
        const prevW = width || window.innerWidth;
        const prevH = height || window.innerHeight;
        width = window.innerWidth;
        height = window.innerHeight;
        canvas.width = width;
        canvas.height = height;

        if (particles.length && prevW > 0 && prevH > 0) {
            const sx = width / prevW;
            const sy = height / prevH;
            for (const p of particles) {
                p.x *= sx;
                p.y *= sy;
            }
        } else {
            setupParticles();
        }
    };

    const frame = (now) => {
        if (document.hidden || window.innerWidth < 900) {
            rafId = null;
            return;
        }

        if (now - lastDraw < FRAME_MS) {
            rafId = requestAnimationFrame(frame);
            return;
        }

        const dt = lastDraw ? Math.min(0.06, (now - lastDraw) / 1000) : 0.025;
        lastDraw = now;

        // Smoothly move cursor glow only until settled
        if (hasMoved && !glowSettled && glow) {
            const lerp = 1 - Math.exp(-16 * dt);
            glowX += (mouseX - glowX) * lerp;
            glowY += (mouseY - glowY) * lerp;
            if (Math.abs(mouseX - glowX) < 0.25 && Math.abs(mouseY - glowY) < 0.25) {
                glowX = mouseX;
                glowY = mouseY;
                glowSettled = true;
            }
            glow.style.transform = `translate3d(${(glowX - GLOW_HALF).toFixed(1)}px, ${(glowY - GLOW_HALF).toFixed(1)}px, 0)`;
        }

        ctx.clearRect(0, 0, width, height);

        // Update positions & separate ambient vs cursor-lit dots
        const velRelax = 1 - Math.exp(-2.6 * dt);
        const litParticles = [];

        ctx.fillStyle = 'rgba(255, 255, 255, 0.32)';
        ctx.beginPath();
        for (let i = 0; i < particles.length; i++) {
            const p = particles[i];
            p.vx += (p.baseVx - p.vx) * velRelax;
            p.vy += (p.baseVy - p.vy) * velRelax;

            p.x += p.vx * dt;
            p.y += p.vy * dt;

            if (p.y < -12) p.y = height + 12;
            else if (p.y > height + 12) p.y = -12;
            if (p.x < -12) p.x = width + 12;
            else if (p.x > width + 12) p.x = -12;

            let isLit = false;
            if (hasMoved) {
                const dx = p.x - glowX;
                const dy = p.y - glowY;
                const distSq = dx * dx + dy * dy;
                if (distSq < CURSOR_RADIUS_SQ) {
                    const dist = Math.sqrt(distSq);
                    const strength = 1 - dist / CURSOR_RADIUS;
                    isLit = true;
                    litParticles.push({ p, strength });
                    if (dist > 0.5) {
                        p.vx += (dx / dist) * strength * 26 * dt;
                        p.vy += (dy / dist) * strength * 26 * dt;
                    }
                }
            }
            p._lit = isLit;

            if (!isLit) {
                ctx.moveTo(p.x + p.r, p.y);
                ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
            }
        }
        ctx.fill();

        // Draw cursor-highlighted dots & soft halos
        if (litParticles.length) {
            for (let i = 0; i < litParticles.length; i++) {
                const { p, strength } = litParticles[i];
                const haloAlpha = (0.08 + strength * 0.16).toFixed(3);
                const coreAlpha = (0.45 + strength * 0.5).toFixed(3);

                ctx.fillStyle = `rgba(255, 255, 255, ${haloAlpha})`;
                ctx.beginPath();
                ctx.arc(p.x, p.y, p.r * 3.1, 0, Math.PI * 2);
                ctx.fill();

                ctx.fillStyle = `rgba(255, 255, 255, ${coreAlpha})`;
                ctx.beginPath();
                ctx.arc(p.x, p.y, p.r * (1 + strength * 0.35), 0, Math.PI * 2);
                ctx.fill();
            }
        }

        // Batch proximity links into 2 stroke() calls: ambient vs cursor-lit
        ctx.lineWidth = 0.7;
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.055)';
        ctx.beginPath();
        const litLinks = [];
        for (let i = 0; i < particles.length; i++) {
            const a = particles[i];
            for (let j = i + 1; j < particles.length; j++) {
                const b = particles[j];
                const dx = a.x - b.x;
                const dy = a.y - b.y;
                const distSq = dx * dx + dy * dy;
                if ((a._lit || b._lit) && distSq < CURSOR_LINK_SQ) {
                    litLinks.push(a, b);
                } else if (distSq < AMBIENT_DIST_SQ) {
                    ctx.moveTo(a.x, a.y);
                    ctx.lineTo(b.x, b.y);
                }
            }
        }
        ctx.stroke();

        if (litLinks.length) {
            ctx.strokeStyle = 'rgba(255, 255, 255, 0.24)';
            ctx.beginPath();
            for (let i = 0; i < litLinks.length; i += 2) {
                const a = litLinks[i];
                const b = litLinks[i + 1];
                ctx.moveTo(a.x, a.y);
                ctx.lineTo(b.x, b.y);
            }
            ctx.stroke();
        }

        rafId = requestAnimationFrame(frame);
    };

    const start = () => {
        resize();
        if (!rafId && !document.hidden && window.innerWidth >= 900) {
            lastDraw = 0;
            rafId = requestAnimationFrame(frame);
        }
    };

    window.addEventListener('resize', () => {
        resize();
        if (!rafId && !document.hidden && window.innerWidth >= 900) {
            lastDraw = 0;
            rafId = requestAnimationFrame(frame);
        }
    }, { passive: true });

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && !rafId && window.innerWidth >= 900) {
            lastDraw = 0;
            rafId = requestAnimationFrame(frame);
        }
    });

    if ('requestIdleCallback' in window) {
        requestIdleCallback(start, { timeout: 400 });
    } else {
        setTimeout(start, 100);
    }
}

// ── Mobile Navigation Drawer ────────────────────────────────────────

function initMobileMenu() {
    const btn = document.getElementById('mobileMenuBtn');
    const nav = document.getElementById('mobileNav');
    if (!btn || !nav) return;

    const close = () => {
        btn.classList.remove('open');
        nav.classList.remove('open');
        btn.setAttribute('aria-expanded', 'false');
    };

    btn.addEventListener('click', () => {
        const isOpen = nav.classList.toggle('open');
        btn.classList.toggle('open', isOpen);
        btn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });

    nav.querySelectorAll('.mobile-nav-link').forEach(link => {
        link.addEventListener('click', close);
    });

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && nav.classList.contains('open')) {
            close();
        }
    });

    document.addEventListener('click', (e) => {
        if (!nav.classList.contains('open')) return;
        if (!nav.contains(e.target) && !btn.contains(e.target)) {
            close();
        }
    });
}

// ── Interactive Onboarding Wizard & OS Detection ────────────────────

function selectOnboardOs(os) {
    document.querySelectorAll('.onboard-tab[data-os]').forEach(tab => {
        tab.classList.toggle('active', tab.dataset.os === os);
    });
    document.querySelectorAll('.onboard-pane[data-os-pane]').forEach(pane => {
        pane.classList.toggle('active', pane.dataset.osPane === os);
    });
    const tabsWrap = document.querySelector('.onboard-tabs');
    if (tabsWrap) positionSlidingPill(tabsWrap);
}

function toggleMockupPower() {
    const mockup = document.getElementById('onboardMockup');
    const btn = document.getElementById('mockupPowerBtn');
    const captionText = document.getElementById('mockupCaptionText');
    if (!mockup || !btn || !captionText) return;

    const isOn = btn.classList.toggle('active');
    btn.setAttribute('aria-pressed', isOn ? 'true' : 'false');
    mockup.classList.toggle('is-on', isOn);
    captionText.textContent = isOn ? 'Защита активна' : 'Отключено';
}

function initMockupVisibility() {
    const mockup = document.getElementById('onboardMockup');
    if (!mockup) return;

    if (!('IntersectionObserver' in window)) {
        mockup.classList.add('is-inview');
        return;
    }

    const observer = new IntersectionObserver((entries) => {
        for (const entry of entries) {
            mockup.classList.toggle('is-inview', entry.isIntersecting);
        }
    }, { threshold: 0.05 });

    observer.observe(mockup);
}

function initOsDetection() {
    const tabs = document.querySelectorAll('.onboard-tab[data-os]');
    if (!tabs.length) return;

    const ua = navigator.userAgent || '';
    let detected = null;
    if (/iPhone|iPad|iPod/i.test(ua)) {
        detected = 'ios';
    } else if (/Android/i.test(ua)) {
        detected = 'android';
    } else if (/Windows/i.test(ua)) {
        detected = 'windows';
    } else if (/Macintosh|Mac OS X/i.test(ua)) {
        detected = 'macos';
    }

    if (!detected) return;
    tabs.forEach(tab => {
        if (tab.dataset.os === detected && !tab.querySelector('.onboard-os-tag')) {
            const tag = document.createElement('span');
            tag.className = 'onboard-os-tag';
            tag.textContent = 'Ваша ОС';
            tab.appendChild(tag);
        }
    });
    selectOnboardOs(detected);
}

// Initialize on DOM ready
document.addEventListener('DOMContentLoaded', () => {
    initModalBehaviors();
    initScrollReveal();
    initNavigationAndScroll();
    initMobileMenu();
    initOsDetection();
    initSlidingTabs();
    initMockupVisibility();
    initAmbientParticles();
});
