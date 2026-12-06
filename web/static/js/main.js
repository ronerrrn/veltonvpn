/**
 * VelTon VPN — Frontend JavaScript
 */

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
        toast.style.transform = 'translateY(10px)';
        toast.style.transition = 'all 0.3s ease';
        setTimeout(() => toast.remove(), 300);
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
    document.querySelectorAll('.modal-backdrop').forEach(backdrop => {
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
            const topModal = openModals[openModals.length - 1];
            closeModal(topModal.id);
        }
    });
}

// ── Admin Actions ───────────────────────────────────────────────────

async function adminIssueSubscription(event) {
    if (event) event.preventDefault();
    const form = document.getElementById('issueSubForm');
    const formData = new FormData(form);
    
    const payload = {
        telegram_id: formData.get('telegram_id') ? parseInt(formData.get('telegram_id')) : null,
        plan_key: formData.get('plan_key'),
        days: formData.get('days') ? parseInt(formData.get('days')) : null,
        traffic_gb: formData.get('traffic_gb') ? parseInt(formData.get('traffic_gb')) : 500,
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
            body: JSON.stringify({ sub_id: subId, days: days }),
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
            body: JSON.stringify({ sub_id: subId, active: active }),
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
        reward_days: formData.get('reward_days') ? parseInt(formData.get('reward_days')) : 30,
        reward_plan_key: formData.get('reward_plan_key'),
        reward_traffic_gb: formData.get('reward_traffic_gb') ? parseInt(formData.get('reward_traffic_gb')) : 500,
        max_uses: formData.get('max_uses') ? parseInt(formData.get('max_uses')) : 10,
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
    const filter = input.value.toLowerCase();
    const table = document.getElementById(tableId);
    if (!table) return;
    const rows = table.getElementsByTagName('tr');

    for (let i = 1; i < rows.length; i++) {
        let text = rows[i].textContent.toLowerCase();
        rows[i].style.display = text.indexOf(filter) > -1 ? '' : 'none';
    }
}

// ── Customer Server Lease Request ────────────────────────────────────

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
                container.innerHTML = `
                    <div style="text-align: center; padding: 24px 8px;">
                        <div style="width: 56px; height: 56px; background: #ffffff; color: #000000; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 28px; margin-bottom: 16px;">
                            ✓
                        </div>
                        <h3 style="font-size: 1.35rem; font-weight: 700; color: #ffffff; margin-bottom: 10px;">
                            Заявка #${data.request_id} принята!
                        </h3>
                        <p style="color: var(--text-secondary); font-size: 0.95rem; line-height: 1.6; margin-bottom: 24px;">
                            Мы зарезервируем конфигурацию сервера под ваши параметры. 
                            Менеджер напишет вам по контакту: <b>${payload.contact}</b>.
                        </p>

                        <div style="background: var(--bg-card); border: 1px solid var(--border-subtle); border-radius: var(--radius-md); padding: 18px; margin-bottom: 24px; text-align: left;">
                            <div style="font-size: 0.85rem; color: var(--text-muted); margin-bottom: 6px;">
                                Хотите ускорить подключение или уточнить локацию?
                            </div>
                            <div style="font-weight: 600; color: #fff; margin-bottom: 12px;">
                                Напишите менеджеру напрямую:
                            </div>
                            <a href="${data.manager_url || 'https://t.me/sidneyvpn'}" target="_blank" class="btn btn-primary btn-block">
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

// ── Motion Preferences Helper ───────────────────────────────────────

function prefersReducedMotion() {
    return (
        window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
        document.body.classList.contains('disable-animations')
    );
}

// ── Scroll Reveal Observer ───────────────────────────────────────────

function initScrollReveal() {
    const revealElements = document.querySelectorAll('.scroll-reveal');
    if (!revealElements.length) return;

    const settle = (el) => {
        el.classList.add('is-revealed');
        setTimeout(() => el.classList.add('is-settled'), 900);
    };

    if (prefersReducedMotion() || !('IntersectionObserver' in window)) {
        revealElements.forEach(el => settle(el));
        return;
    }

    const observer = new IntersectionObserver((entries, obs) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                settle(entry.target);
                obs.unobserve(entry.target);
            }
        });
    }, {
        threshold: 0.06,
        rootMargin: '0px 0px -24px 0px'
    });

    const vh = window.innerHeight || document.documentElement.clientHeight;
    revealElements.forEach(el => {
        const rect = el.getBoundingClientRect();
        if (rect.bottom <= 0) {
            // Elements already scrolled above viewport when loading an anchor
            settle(el);
        } else if (rect.top < vh * 0.96) {
            setTimeout(() => settle(el), 75);
        } else {
            observer.observe(el);
        }
    });
}

// ── Button Ripple Click Feedback & Magnetic Pull ─────────────────────

function initRippleEffects() {
    document.addEventListener('click', (e) => {
        if (prefersReducedMotion()) return;
        const btn = e.target.closest('.btn');
        if (!btn) return;

        const rect = btn.getBoundingClientRect();
        const ripple = document.createElement('span');
        ripple.className = 'ripple-wave';
        const diameter = Math.max(rect.width, rect.height);
        const radius = diameter / 2;

        ripple.style.width = ripple.style.height = `${diameter}px`;
        ripple.style.left = `${e.clientX - rect.left - radius}px`;
        ripple.style.top = `${e.clientY - rect.top - radius}px`;

        const existingRipple = btn.querySelector('.ripple-wave');
        if (existingRipple) existingRipple.remove();

        btn.appendChild(ripple);
        setTimeout(() => ripple.remove(), 600);
    });
}

function initMagneticButtons() {
    if (prefersReducedMotion()) return;
    if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;

    const buttons = document.querySelectorAll('.hero-cta .btn, .dedicated-actions .btn');
    buttons.forEach(btn => {
        let rafId = null;
        let tx = 0;
        let ty = 0;

        btn.addEventListener('mousemove', (e) => {
            const rect = btn.getBoundingClientRect();
            const relX = (e.clientX - rect.left) / rect.width - 0.5;
            const relY = (e.clientY - rect.top) / rect.height - 0.5;
            tx = relX * 5;
            ty = relY * 4;
            if (!rafId) {
                rafId = requestAnimationFrame(() => {
                    btn.style.transform = `translate3d(${tx.toFixed(2)}px, ${(ty - 2).toFixed(2)}px, 0)`;
                    rafId = null;
                });
            }
        }, { passive: true });

        btn.addEventListener('mouseleave', () => {
            if (rafId) {
                cancelAnimationFrame(rafId);
                rafId = null;
            }
            btn.style.transform = '';
        });
    });
}

// ── Unified Scroll Progress, Header State, Back-to-Top Ring & Hero Parallax ──

function initScrollSystem() {
    const bar = document.getElementById('scrollProgress');
    const backBtn = document.getElementById('backToTop');
    const ringProgress = document.getElementById('backToTopProgress');
    const header = document.querySelector('.header');
    const heroContainer = document.querySelector('.hero > .container');
    const rootStyle = document.documentElement.style;
    const CIRCUMFERENCE = 125.66; // 2 * Math.PI * 20

    let scrollRaf = null;

    const update = () => {
        scrollRaf = null;
        const scrollTop = window.scrollY || document.documentElement.scrollTop || 0;
        const docHeight = document.documentElement.scrollHeight - window.innerHeight;
        const ratio = docHeight > 0 ? Math.min(1, Math.max(0, scrollTop / docHeight)) : 0;

        rootStyle.setProperty('--scroll-y', `${scrollTop.toFixed(1)}px`);

        if (bar) {
            bar.style.width = `${(ratio * 100).toFixed(2)}%`;
        }

        if (header) {
            header.classList.toggle('scrolled', scrollTop > 24);
        }

        if (backBtn) {
            backBtn.classList.toggle('visible', scrollTop > 380);
        }

        if (ringProgress) {
            const offset = CIRCUMFERENCE * (1 - ratio);
            ringProgress.style.strokeDashoffset = offset.toFixed(2);
        }

        if (heroContainer && !prefersReducedMotion()) {
            const heroShift = Math.min(46, scrollTop * 0.12);
            const heroOpacity = Math.max(0.15, 1 - scrollTop / 520);
            heroContainer.style.setProperty('--hero-parallax-y', `${heroShift.toFixed(1)}px`);
            heroContainer.style.setProperty('--hero-parallax-opacity', heroOpacity.toFixed(3));
        } else if (heroContainer) {
            heroContainer.style.removeProperty('--hero-parallax-y');
            heroContainer.style.removeProperty('--hero-parallax-opacity');
        }
    };

    const onScroll = () => {
        if (!scrollRaf) {
            scrollRaf = requestAnimationFrame(update);
        }
    };

    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll, { passive: true });
    update();

    if (backBtn) {
        backBtn.addEventListener('click', () => {
            window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
        });
    }
}

function initCardSpotlights() {
    if (!window.matchMedia('(hover: hover)').matches) return;

    const cards = document.querySelectorAll(
        '.plan-card, .feature-card, .dedicated-card, .dedicated-item, .onboard-card, .referral-card, .referral-stat-tile, .lookup-card, .faq-item, .sub-box'
    );

    cards.forEach(card => {
        if (!card.querySelector(':scope > .card-border-glow')) {
            const glow = document.createElement('span');
            glow.className = 'card-border-glow';
            glow.setAttribute('aria-hidden', 'true');
            card.appendChild(glow);
        }

        let rafId = null;
        let lastX = 0;
        let lastY = 0;

        card.addEventListener('mousemove', (e) => {
            const rect = card.getBoundingClientRect();
            lastX = e.clientX - rect.left;
            lastY = e.clientY - rect.top;
            if (!rafId) {
                rafId = requestAnimationFrame(() => {
                    card.style.setProperty('--mouse-x', `${lastX.toFixed(1)}px`);
                    card.style.setProperty('--mouse-y', `${lastY.toFixed(1)}px`);
                    rafId = null;
                });
            }
        }, { passive: true });
    });
}

// ── Active Nav Link Scroll-Spy & Sliding Indicator ──────────────────

function initNavScrollSpy() {
    const navLinksWrap = document.querySelector('.nav-links');
    const allNavLinks = Array.from(document.querySelectorAll('.nav-links .nav-link'));
    const sectionLinks = allNavLinks.filter(l => (l.getAttribute('href') || '').startsWith('/#'));
    if (!navLinksWrap || !allNavLinks.length) return;

    const indicator = document.createElement('span');
    indicator.className = 'nav-sliding-line';
    indicator.setAttribute('aria-hidden', 'true');
    navLinksWrap.appendChild(indicator);
    navLinksWrap.classList.add('has-sliding-line');

    let activeLink = allNavLinks.find(l => l.getAttribute('href') === window.location.pathname) || null;
    if (activeLink) activeLink.classList.add('active');
    let hoveredLink = null;

    const positionLine = (target) => {
        if (!target) {
            indicator.classList.remove('visible');
            return;
        }
        const wrapRect = navLinksWrap.getBoundingClientRect();
        const linkRect = target.getBoundingClientRect();
        if (linkRect.width === 0) {
            indicator.classList.remove('visible');
            return;
        }
        const left = linkRect.left - wrapRect.left;
        indicator.style.width = `${linkRect.width.toFixed(1)}px`;
        indicator.style.transform = `translate3d(${left.toFixed(1)}px, 0, 0)`;
        indicator.classList.add('visible');
    };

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

    const sections = sectionLinks
        .map(link => {
            const id = link.getAttribute('href').replace('/#', '');
            return { link, el: document.getElementById(id) };
        })
        .filter(item => item.el);

    const updateSpy = () => {
        if (!sections.length) {
            positionLine(hoveredLink || activeLink);
            return;
        }
        const scrollPos = window.scrollY + 150;
        let current = null;
        for (const item of sections) {
            if (item.el.offsetTop <= scrollPos) {
                current = item;
            }
        }
        activeLink = current ? current.link : null;
        sections.forEach(item => {
            item.link.classList.toggle('active', item === current);
        });
        if (!hoveredLink) {
            positionLine(activeLink);
        }
    };

    window.addEventListener('scroll', updateSpy, { passive: true });
    window.addEventListener('resize', () => positionLine(hoveredLink || activeLink), { passive: true });
    if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(() => positionLine(hoveredLink || activeLink));
    }
    updateSpy();
}

// ── Hero Stats Count-Up ─────────────────────────────────────────────

function initHeroStatCountUp() {
    const vals = document.querySelectorAll('.hero-stats .stat-val');
    if (!vals.length || prefersReducedMotion()) return;

    const specs = [];
    vals.forEach(el => {
        const raw = el.textContent.trim();
        const match = raw.match(/^(\d+(?:\.\d+)?)(.*)$/);
        if (!match) return;
        const target = parseFloat(match[1]);
        if (target === 0) return;

        specs.push({
            el,
            raw,
            target,
            suffix: match[2],
            decimals: (match[1].split('.')[1] || '').length
        });
    });

    if (!specs.length) return;

    // Sync start with .hero-stats reveal animation delay (0.36s)
    setTimeout(() => {
        const duration = 900;
        const start = performance.now();

        const tick = (now) => {
            const progress = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - progress, 3.2);

            for (const s of specs) {
                const current = (s.target * eased).toFixed(s.decimals);
                s.el.textContent = `${current}${s.suffix}`;
            }

            if (progress < 1) {
                requestAnimationFrame(tick);
            } else {
                for (const s of specs) {
                    s.el.textContent = s.raw;
                }
            }
        };

        requestAnimationFrame(tick);
    }, 320);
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
        }, 140);
    });
}

// ── FAQ Accordion ───────────────────────────────────────────────────

function toggleFaq(triggerBtn) {
    const item = triggerBtn.closest('.faq-item');
    if (!item) return;
    item.classList.toggle('open');
    const isOpen = item.classList.contains('open');
    triggerBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
}

// ── Ambient Monochrome Background (Network Mesh + Packet Routing + Parallax) ──

function initAmbientBackground() {
    const ambient = document.querySelector('.bg-ambient');
    const glow = document.getElementById('bgCursorGlow');
    const canvas = document.getElementById('ambientBgCanvas');

    if (prefersReducedMotion()) return;

    const finePointer = window.matchMedia('(pointer: fine)').matches;
    let mouseX = -999;
    let mouseY = -999;
    let glowX = -999;
    let glowY = -999;
    let prevGlowX = -999;
    let prevGlowY = -999;
    let hasMoved = false;

    if (finePointer) {
        window.addEventListener('mousemove', (e) => {
            mouseX = e.clientX;
            mouseY = e.clientY;
            if (!hasMoved) {
                glowX = mouseX;
                glowY = mouseY;
                prevGlowX = mouseX;
                prevGlowY = mouseY;
                hasMoved = true;
                if (glow) glow.classList.add('active');
            }
        }, { passive: true });

        document.addEventListener('mouseleave', () => {
            if (glow) glow.classList.remove('active');
            hasMoved = false;
            if (ambient) {
                ambient.style.setProperty('--pointer-nx', '0');
                ambient.style.setProperty('--pointer-ny', '0');
            }
        });
    }

    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = 0;
    let height = 0;
    let particles = [];
    let rings = [];
    let sparks = [];
    let packets = [];
    let lastScrollY = window.scrollY || 0;
    let scrollVelocity = 0;

    const getParticleCount = () => {
        const area = Math.max(1, width * height);
        return Math.min(72, Math.max(36, Math.floor(area / 21500)));
    };

    const spawnPacket = (originParticle = null) => {
        if (particles.length < 2) return;
        const a = originParticle || particles[Math.floor(Math.random() * particles.length)];
        let best = null;
        let bestDist = Infinity;

        for (let i = 0; i < particles.length; i++) {
            const b = particles[i];
            if (b === a) continue;
            const d = Math.hypot(a.x - b.x, a.y - b.y);
            if (d > 42 && d < 170 && d < bestDist) {
                bestDist = d;
                best = b;
            }
        }

        if (best) {
            packets.push({
                a,
                b: best,
                progress: 0,
                speed: 0.95 + Math.random() * 0.75
            });
        }
    };

    window.addEventListener('pointerdown', (e) => {
        const cx = e.clientX;
        const cy = e.clientY;
        const now = performance.now();

        rings.push({
            x: cx,
            y: cy,
            start: now,
            duration: 620,
            startR: 4,
            maxR: 84,
            startAlpha: 0.45,
            lineWidth: 1.25
        });
        rings.push({
            x: cx,
            y: cy,
            start: now + 90,
            duration: 780,
            startR: 6,
            maxR: 122,
            startAlpha: 0.22,
            lineWidth: 0.75
        });

        const sparkCount = 10;
        for (let i = 0; i < sparkCount; i++) {
            const angle = (Math.PI * 2 * i) / sparkCount + (Math.random() - 0.5) * 0.45;
            const speed = 90 + Math.random() * 115; // px/sec
            sparks.push({
                x: cx,
                y: cy,
                vx: Math.cos(angle) * speed,
                vy: Math.sin(angle) * speed,
                r: 0.8 + Math.random() * 1.0,
                alpha: 0.7 + Math.random() * 0.25
            });
        }

        // Velocity shockwave push & signal packet burst on nearby nodes
        let nearest = null;
        let nearestDist = Infinity;
        for (const p of particles) {
            const dx = p.x - cx;
            const dy = p.y - cy;
            const dist = Math.hypot(dx, dy);
            if (dist < nearestDist) {
                nearestDist = dist;
                nearest = p;
            }
            if (dist > 0 && dist < 175) {
                const force = (1 - dist / 175) * 125;
                p.vx += (dx / dist) * force;
                p.vy += (dy / dist) * force;
            }
        }
        if (nearest) {
            spawnPacket(nearest);
        }
    }, { passive: true });

    window.addEventListener('scroll', () => {
        const currentY = window.scrollY || 0;
        scrollVelocity += (currentY - lastScrollY) * 0.55;
        lastScrollY = currentY;
    }, { passive: true });

    const createParticles = () => {
        const count = getParticleCount();
        particles = Array.from({ length: count }, () => {
            const depth = 0.45 + Math.random() * 1.2;
            const baseVx = (Math.random() - 0.5) * 11;
            const baseVy = (-6 - Math.random() * 12) * (0.65 + depth * 0.35);
            return {
                x: Math.random() * width,
                y: Math.random() * height,
                r: 0.7 + depth * 0.82,
                depth,
                baseVx,
                baseVy,
                vx: baseVx,
                vy: baseVy,
                alpha: 0.16 + depth * 0.18 + Math.random() * 0.12,
                phase: Math.random() * Math.PI * 2
            };
        });
    };

    const resize = () => {
        const prevW = width || window.innerWidth;
        const prevH = height || window.innerHeight;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        width = window.innerWidth;
        height = window.innerHeight;
        canvas.width = Math.floor(width * dpr);
        canvas.height = Math.floor(height * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

        if (particles.length && prevW > 0 && prevH > 0) {
            const sx = width / prevW;
            const sy = height / prevH;
            for (const p of particles) {
                p.x *= sx;
                p.y *= sy;
            }
        } else {
            createParticles();
        }
    };

    resize();
    window.addEventListener('resize', resize, { passive: true });

    let lastTime = performance.now();
    let lastRingTime = lastTime;
    let lastPacketTime = lastTime;
    let rafId = null;

    const frame = (now) => {
        if (document.hidden) {
            rafId = null;
            return;
        }

        const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
        lastTime = now;

        if (hasMoved) {
            const lerp = 1 - Math.exp(-10 * dt);
            glowX += (mouseX - glowX) * lerp;
            glowY += (mouseY - glowY) * lerp;

            const pointerSpeed = Math.min(1, Math.hypot(glowX - prevGlowX, glowY - prevGlowY) / 28);
            prevGlowX = glowX;
            prevGlowY = glowY;

            if (glow) {
                const scale = 1 + pointerSpeed * 0.14;
                glow.style.transform = `translate3d(${(glowX - 220).toFixed(1)}px, ${(glowY - 220).toFixed(1)}px, 0) scale(${scale.toFixed(3)})`;
            }

            if (ambient) {
                const nx = width > 0 ? (glowX / width - 0.5) * 2 : 0;
                const ny = height > 0 ? (glowY / height - 0.5) * 2 : 0;
                ambient.style.setProperty('--pointer-nx', nx.toFixed(3));
                ambient.style.setProperty('--pointer-ny', ny.toFixed(3));
            }
        }

        ctx.clearRect(0, 0, width, height);

        const scrollStep = scrollVelocity * dt * 2.2;
        scrollVelocity *= Math.exp(-8 * dt);

        // Emit subtle ambient ping ring
        if (now - lastRingTime > 2200 && particles.length) {
            const src = particles[Math.floor(Math.random() * particles.length)];
            rings.push({
                x: src.x,
                y: src.y,
                start: now,
                duration: 950,
                startR: 2,
                maxR: 38,
                startAlpha: 0.28,
                lineWidth: 0.8
            });
            lastRingTime = now;
        }

        // Periodically route encrypted packet pulses between mesh nodes
        if (now - lastPacketTime > 950 && packets.length < 7) {
            spawnPacket();
            lastPacketTime = now;
        }

        // Draw rings
        for (let i = rings.length - 1; i >= 0; i--) {
            const ring = rings[i];
            const elapsed = now - ring.start;
            if (elapsed < 0) continue;

            const t = elapsed / ring.duration;
            if (t >= 1) {
                rings.splice(i, 1);
                continue;
            }

            const eased = 1 - Math.pow(1 - t, 3);
            const r = ring.startR + (ring.maxR - ring.startR) * eased;
            const alpha = ring.startAlpha * Math.pow(1 - t, 1.6);
            if (alpha < 0.008) continue;

            ctx.strokeStyle = `rgba(255, 255, 255, ${alpha.toFixed(3)})`;
            ctx.lineWidth = ring.lineWidth;
            ctx.beginPath();
            ctx.arc(ring.x, ring.y, r, 0, Math.PI * 2);
            ctx.stroke();
        }

        // Draw click sparks
        const sparkDamp = Math.exp(-5 * dt);
        for (let i = sparks.length - 1; i >= 0; i--) {
            const s = sparks[i];
            s.x += s.vx * dt;
            s.y += s.vy * dt;
            s.vx *= sparkDamp;
            s.vy *= sparkDamp;
            s.alpha *= Math.exp(-4.2 * dt);
            if (s.alpha < 0.02) {
                sparks.splice(i, 1);
                continue;
            }
            ctx.fillStyle = `rgba(255, 255, 255, ${s.alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
            ctx.fill();
        }

        // Update & draw nodes
        const velRelax = 1 - Math.exp(-2.8 * dt);
        const scrollStreak = Math.min(18, Math.abs(scrollVelocity) * 0.06);

        for (const p of particles) {
            // Smoothly relax velocity back to base drift
            p.vx += (p.baseVx - p.vx) * velRelax;
            p.vy += (p.baseVy - p.vy) * velRelax;

            p.x += p.vx * dt;
            p.y += p.vy * dt - scrollStep * p.depth * 0.45;
            p.phase += 0.9 * dt;

            if (p.y < -16) p.y = height + 16;
            if (p.y > height + 16) p.y = -16;
            if (p.x < -16) p.x = width + 16;
            if (p.x > width + 16) p.x = -16;

            let boost = 0;
            if (hasMoved) {
                const dx = p.x - glowX;
                const dy = p.y - glowY;
                const dist = Math.hypot(dx, dy);
                if (dist < 135) {
                    const strength = 1 - dist / 135;
                    boost = strength * 0.65;
                    p.vx += (dx / (dist || 1)) * strength * 48 * dt;
                    p.vy += (dy / (dist || 1)) * strength * 48 * dt;
                }
            }

            const pulse = 0.72 + 0.28 * Math.sin(p.phase);
            const a = Math.min(0.95, p.alpha * pulse + boost);

            if (p.depth > 1.15 || boost > 0.18) {
                ctx.fillStyle = `rgba(255, 255, 255, ${(a * 0.18).toFixed(3)})`;
                ctx.beginPath();
                ctx.arc(p.x, p.y, p.r * 3.1, 0, Math.PI * 2);
                ctx.fill();
            }

            ctx.fillStyle = `rgba(255, 255, 255, ${a.toFixed(3)})`;
            if (scrollStreak > 1.8 && p.depth > 0.9) {
                ctx.beginPath();
                ctx.moveTo(p.x, p.y - scrollStreak * 0.5 * p.depth);
                ctx.lineTo(p.x, p.y + scrollStreak * 0.5 * p.depth);
                ctx.strokeStyle = `rgba(255, 255, 255, ${(a * 0.55).toFixed(3)})`;
                ctx.lineWidth = p.r * 1.1;
                ctx.stroke();
            } else {
                ctx.beginPath();
                ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
                ctx.fill();
            }
        }

        // Ambient & cursor constellation links
        ctx.lineWidth = 0.7;
        for (let i = 0; i < particles.length; i++) {
            const a = particles[i];
            const dMouseA = hasMoved ? Math.hypot(a.x - glowX, a.y - glowY) : Infinity;
            const nearCursor = dMouseA < 155;

            for (let j = i + 1; j < particles.length; j++) {
                const b = particles[j];
                const dAB = Math.hypot(a.x - b.x, a.y - b.y);
                if (nearCursor && dAB < 130) {
                    const proximity = (1 - dMouseA / 155) * (1 - dAB / 130);
                    const lineAlpha = proximity * 0.36;
                    if (lineAlpha > 0.01) {
                        ctx.strokeStyle = `rgba(255, 255, 255, ${lineAlpha.toFixed(3)})`;
                        ctx.beginPath();
                        ctx.moveTo(a.x, a.y);
                        ctx.lineTo(b.x, b.y);
                        ctx.stroke();
                    }
                } else if (dAB < 96) {
                    const ambientAlpha = (1 - dAB / 96) * 0.065;
                    ctx.strokeStyle = `rgba(255, 255, 255, ${ambientAlpha.toFixed(3)})`;
                    ctx.beginPath();
                    ctx.moveTo(a.x, a.y);
                    ctx.lineTo(b.x, b.y);
                    ctx.stroke();
                }
            }
        }

        // Draw encrypted packet pulses traveling along mesh links
        for (let i = packets.length - 1; i >= 0; i--) {
            const pkt = packets[i];
            pkt.progress += pkt.speed * dt;
            if (pkt.progress >= 1) {
                packets.splice(i, 1);
                continue;
            }

            const { a, b, progress } = pkt;
            const dist = Math.hypot(b.x - a.x, b.y - a.y);
            if (dist > 240) {
                packets.splice(i, 1);
                continue;
            }

            const px = a.x + (b.x - a.x) * progress;
            const py = a.y + (b.y - a.y) * progress;
            const tailP = Math.max(0, progress - 0.24);
            const tx = a.x + (b.x - a.x) * tailP;
            const ty = a.y + (b.y - a.y) * tailP;
            const fade = Math.sin(progress * Math.PI);

            // Faint carrier line
            ctx.strokeStyle = `rgba(255, 255, 255, ${(fade * 0.14).toFixed(3)})`;
            ctx.lineWidth = 0.65;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();

            // Glowing packet trail
            const grad = ctx.createLinearGradient(tx, ty, px, py);
            grad.addColorStop(0, 'rgba(255, 255, 255, 0)');
            grad.addColorStop(1, `rgba(255, 255, 255, ${(fade * 0.72).toFixed(3)})`);
            ctx.strokeStyle = grad;
            ctx.lineWidth = 1.4;
            ctx.beginPath();
            ctx.moveTo(tx, ty);
            ctx.lineTo(px, py);
            ctx.stroke();

            // Packet head node
            ctx.fillStyle = `rgba(255, 255, 255, ${(fade * 0.92).toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(px, py, 1.6, 0, Math.PI * 2);
            ctx.fill();
        }

        rafId = requestAnimationFrame(frame);
    };

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && !rafId) {
            lastTime = performance.now();
            rafId = requestAnimationFrame(frame);
        }
    });

    rafId = requestAnimationFrame(frame);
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

const ONBOARD_CLIENT_LABELS = {
    ios: 'Happ · iOS',
    android: 'Happ · Android',
    windows: 'Happ / Incy · Windows',
    macos: 'Happ / Incy · macOS',
};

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

    if (!prefersReducedMotion()) {
        mockup.classList.remove('is-burst');
        void mockup.offsetWidth;
        mockup.classList.add('is-burst');
        setTimeout(() => mockup.classList.remove('is-burst'), 580);
    }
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
    initRippleEffects();
    initMagneticButtons();
    initScrollSystem();
    initCardSpotlights();
    initNavScrollSpy();
    initHeroStatCountUp();
    initAmbientBackground();
    initMobileMenu();
    initOsDetection();
    initSlidingTabs();
});
