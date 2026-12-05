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
    if (el) el.classList.add('show');
}

function closeModal(modalId) {
    const el = document.getElementById(modalId);
    if (el) el.classList.remove('show');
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
                        <div style="width: 56px; height: 56px; background: var(--status-active-bg); color: var(--status-active-light); border: 1px solid var(--status-active-border); box-shadow: 0 0 28px rgba(16, 185, 129, 0.22); border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 26px; margin-bottom: 16px;">
                            ✓
                        </div>
                        <h3 style="font-size: 1.35rem; font-weight: 700; color: var(--text-primary); margin-bottom: 10px;">
                            Заявка #${data.request_id} принята!
                        </h3>
                        <p style="color: var(--text-secondary); font-size: 0.95rem; line-height: 1.6; margin-bottom: 24px;">
                            Мы зарезервируем конфигурацию сервера под ваши параметры. 
                            Менеджер напишет вам по контакту: <b>${payload.contact}</b>.
                        </p>

                        <div style="background: var(--surface-inset); border: 1px solid var(--border-subtle); border-radius: var(--radius-md); padding: 18px; margin-bottom: 24px; text-align: left;">
                            <div style="font-size: 0.85rem; color: var(--text-muted); margin-bottom: 6px;">
                                Хотите ускорить подключение или уточнить локацию?
                            </div>
                            <div style="font-weight: 600; color: var(--text-primary); margin-bottom: 12px;">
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

// ── Scroll Reveal Observer ───────────────────────────────────────────

function initScrollReveal() {
    const revealElements = document.querySelectorAll('.scroll-reveal');
    if (!revealElements.length) return;

    if (!('IntersectionObserver' in window)) {
        revealElements.forEach(el => el.classList.add('is-revealed'));
        return;
    }

    const observer = new IntersectionObserver((entries, obs) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.classList.add('is-revealed');
                obs.unobserve(entry.target);
            }
        });
    }, {
        threshold: 0.08,
        rootMargin: '0px 0px -20px 0px'
    });

    revealElements.forEach(el => {
        const rect = el.getBoundingClientRect();
        if (rect.top < window.innerHeight && rect.bottom > 0) {
            setTimeout(() => el.classList.add('is-revealed'), 80);
        } else {
            observer.observe(el);
        }
    });
}

// ── Button Ripple Click Feedback ─────────────────────────────────────

function initRippleEffects() {
    document.addEventListener('click', (e) => {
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

// ── Scroll Progress Bar & Card Spotlight ────────────────────────────

function initScrollProgress() {
    const bar = document.getElementById('scrollProgress');
    if (!bar) return;

    const update = () => {
        const scrollTop = window.scrollY || document.documentElement.scrollTop;
        const docHeight = document.documentElement.scrollHeight - window.innerHeight;
        const pct = docHeight > 0 ? Math.min(100, Math.max(0, (scrollTop / docHeight) * 100)) : 0;
        bar.style.width = `${pct}%`;
    };

    window.addEventListener('scroll', update, { passive: true });
    update();
}

function initCardSpotlights() {
    const cards = document.querySelectorAll('.plan-card, .feature-card, .dedicated-card, .sub-box');
    cards.forEach(card => {
        card.addEventListener('mousemove', (e) => {
            const rect = card.getBoundingClientRect();
            card.style.setProperty('--mouse-x', `${e.clientX - rect.left}px`);
            card.style.setProperty('--mouse-y', `${e.clientY - rect.top}px`);
        });
    });
}

// ── Back to Top Button ──────────────────────────────────────────────

function initBackToTop() {
    const btn = document.getElementById('backToTop');
    if (!btn) return;

    const toggle = () => {
        btn.classList.toggle('visible', window.scrollY > 420);
    };

    window.addEventListener('scroll', toggle, { passive: true });
    toggle();

    btn.addEventListener('click', () => {
        window.scrollTo({ top: 0, behavior: 'smooth' });
    });
}

// ── Active Nav Link Scroll-Spy ──────────────────────────────────────

function initNavScrollSpy() {
    const links = Array.from(document.querySelectorAll('.nav-links .nav-link[href^="/#"]'));
    if (!links.length) return;

    const sections = links
        .map(link => {
            const id = link.getAttribute('href').replace('/#', '');
            return { link, el: document.getElementById(id) };
        })
        .filter(item => item.el);

    if (!sections.length) return;

    const update = () => {
        const scrollPos = window.scrollY + 140;
        let current = null;
        for (const item of sections) {
            if (item.el.offsetTop <= scrollPos) {
                current = item;
            }
        }
        sections.forEach(item => {
            item.link.classList.toggle('active', item === current);
        });
    };

    window.addEventListener('scroll', update, { passive: true });
    update();
}

// ── Hero Stats Count-Up ─────────────────────────────────────────────

function initHeroStatCountUp() {
    const vals = document.querySelectorAll('.hero-stats .stat-val');
    if (!vals.length) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    vals.forEach(el => {
        const raw = el.textContent.trim();
        const match = raw.match(/^(\d+(?:\.\d+)?)(.*)$/);
        if (!match) return;

        const target = parseFloat(match[1]);
        if (target === 0) return;

        const suffix = match[2];
        const decimals = (match[1].split('.')[1] || '').length;
        const duration = 750;
        const start = performance.now();

        const tick = (now) => {
            const progress = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - progress, 3);
            const current = (target * eased).toFixed(decimals);
            el.textContent = `${current}${suffix}`;
            if (progress < 1) {
                requestAnimationFrame(tick);
            } else {
                el.textContent = raw;
            }
        };

        requestAnimationFrame(tick);
    });
}

// ── Tariff Currency Switcher ────────────────────────────────────────

function setTariffCurrency(currency) {
    document.querySelectorAll('.currency-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.currency === currency);
    });

    document.querySelectorAll('.plan-price[data-rub]').forEach(el => {
        const value = el.dataset[currency];
        if (value) el.textContent = value;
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

// ── Ambient Tech Background (Cursor Glow + Topology Nodes) ──────────

function initAmbientBackground() {
    const glow = document.getElementById('bgCursorGlow');
    const canvas = document.getElementById('ambientBgCanvas');
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    let mouseX = -999;
    let mouseY = -999;
    let glowX = -999;
    let glowY = -999;
    let hasMoved = false;

    if (glow && !reducedMotion && window.matchMedia('(pointer: fine)').matches) {
        window.addEventListener('mousemove', (e) => {
            mouseX = e.clientX;
            mouseY = e.clientY;
            if (!hasMoved) {
                glowX = mouseX;
                glowY = mouseY;
                hasMoved = true;
                glow.classList.add('active');
            }
        }, { passive: true });

        document.addEventListener('mouseleave', () => {
            glow.classList.remove('active');
            hasMoved = false;
        });
    }

    if (!canvas || reducedMotion) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = 0;
    let height = 0;
    let particles = [];
    let rings = [];
    let sparks = [];
    let lastScrollY = window.scrollY || 0;
    let scrollDelta = 0;
    const COUNT = 56;
    const NODE_COLORS = [
        '125, 211, 252', // Sky cyan
        '125, 211, 252',
        '165, 180, 252', // Soft indigo
        '226, 232, 240', // Cool slate white
    ];

    window.addEventListener('pointerdown', (e) => {
        const cx = e.clientX;
        const cy = e.clientY;
        const now = performance.now();

        // Dual eased tech shockwave rings
        rings.push({
            x: cx,
            y: cy,
            start: now,
            duration: 580,
            startR: 4,
            maxR: 72,
            startAlpha: 0.44,
            lineWidth: 1.25,
            color: '56, 189, 248',
        });
        rings.push({
            x: cx,
            y: cy,
            start: now + 85,
            duration: 720,
            startR: 6,
            maxR: 108,
            startAlpha: 0.26,
            lineWidth: 0.8,
            color: '129, 140, 248',
        });

        // Subtle micro-sparks radiating from click point
        const sparkCount = 9;
        for (let i = 0; i < sparkCount; i++) {
            const angle = (Math.PI * 2 * i) / sparkCount + (Math.random() - 0.5) * 0.45;
            const speed = 1.4 + Math.random() * 1.9;
            sparks.push({
                x: cx,
                y: cy,
                vx: Math.cos(angle) * speed,
                vy: Math.sin(angle) * speed,
                r: 0.8 + Math.random() * 0.9,
                alpha: 0.65 + Math.random() * 0.25,
                decay: 0.925,
                color: i % 2 === 0 ? '125, 211, 252' : '165, 180, 252',
            });
        }

        // Physical shockwave push on nearby ambient particles
        for (const p of particles) {
            const dx = p.x - cx;
            const dy = p.y - cy;
            const dist = Math.hypot(dx, dy);
            if (dist > 0 && dist < 165) {
                const force = (1 - dist / 165) * 2.4;
                p.x += (dx / dist) * force * 4;
                p.y += (dy / dist) * force * 4;
            }
        }
    }, { passive: true });

    window.addEventListener('scroll', () => {
        const currentY = window.scrollY || 0;
        scrollDelta += (currentY - lastScrollY) * 0.22;
        lastScrollY = currentY;
    }, { passive: true });

    const resize = () => {
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        width = window.innerWidth;
        height = window.innerHeight;
        canvas.width = Math.floor(width * dpr);
        canvas.height = Math.floor(height * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const createParticles = () => {
        particles = Array.from({ length: COUNT }, () => {
            const depth = 0.5 + Math.random() * 1.1;
            const color = NODE_COLORS[Math.floor(Math.random() * NODE_COLORS.length)];
            return {
                x: Math.random() * width,
                y: Math.random() * height,
                r: 0.75 + depth * 0.8,
                depth,
                color,
                vx: (Math.random() - 0.5) * 0.18,
                vy: -0.09 - Math.random() * 0.19,
                alpha: 0.16 + Math.random() * 0.28,
                phase: Math.random() * Math.PI * 2,
            };
        });
    };

    resize();
    createParticles();
    window.addEventListener('resize', resize);

    let lastRingTime = performance.now();

    const frame = (now) => {
        if (hasMoved && glow) {
            glowX += (mouseX - glowX) * 0.16;
            glowY += (mouseY - glowY) * 0.16;
            glow.style.transform = `translate3d(${glowX}px, ${glowY}px, 0)`;
        }

        ctx.clearRect(0, 0, width, height);

        const scrollShift = scrollDelta;
        scrollDelta *= 0.85;

        // Emit an occasional subtle server-ping ring from a random node
        if (now - lastRingTime > 2400 && particles.length) {
            const src = particles[Math.floor(Math.random() * particles.length)];
            rings.push({
                x: src.x,
                y: src.y,
                start: now,
                duration: 1050,
                startR: 2,
                maxR: 40,
                startAlpha: 0.28,
                lineWidth: 0.85,
                color: Math.random() > 0.35 ? '56, 189, 248' : '52, 211, 153',
            });
            lastRingTime = now;
        }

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

            ctx.strokeStyle = `rgba(${ring.color}, ${alpha.toFixed(3)})`;
            ctx.lineWidth = ring.lineWidth;
            ctx.beginPath();
            ctx.arc(ring.x, ring.y, r, 0, Math.PI * 2);
            ctx.stroke();
        }

        for (let i = sparks.length - 1; i >= 0; i--) {
            const s = sparks[i];
            s.x += s.vx;
            s.y += s.vy;
            s.vx *= 0.94;
            s.vy *= 0.94;
            s.alpha *= s.decay;
            if (s.alpha < 0.02) {
                sparks.splice(i, 1);
                continue;
            }
            ctx.fillStyle = `rgba(${s.color}, ${s.alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
            ctx.fill();
        }

        for (const p of particles) {
            p.x += p.vx;
            p.y += p.vy - scrollShift * p.depth * 0.35;
            p.phase += 0.015;

            if (p.y < -12) p.y = height + 12;
            if (p.y > height + 12) p.y = -12;
            if (p.x < -12) p.x = width + 12;
            if (p.x > width + 12) p.x = -12;

            let boost = 0;
            if (hasMoved) {
                const dx = p.x - mouseX;
                const dy = p.y - mouseY;
                const dist = Math.hypot(dx, dy);
                if (dist < 120) {
                    boost = (1 - dist / 120) * 0.65;
                    p.x += (dx / (dist || 1)) * 0.35;
                    p.y += (dy / (dist || 1)) * 0.35;
                }
            }

            const pulse = 0.75 + 0.25 * Math.sin(p.phase);
            const a = Math.min(0.92, p.alpha * pulse + boost);
            if (p.depth > 1.2 || boost > 0.18) {
                ctx.fillStyle = `rgba(${p.color}, ${(a * 0.18).toFixed(3)})`;
                ctx.beginPath();
                ctx.arc(p.x, p.y, p.r * 3.0, 0, Math.PI * 2);
                ctx.fill();
            }
            ctx.fillStyle = `rgba(${p.color}, ${a.toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
            ctx.fill();
        }

        // Draw faint ambient topology links + brighter constellation links near the cursor
        ctx.lineWidth = 0.7;
        for (let i = 0; i < particles.length; i++) {
            const a = particles[i];
            const dMouseA = hasMoved ? Math.hypot(a.x - mouseX, a.y - mouseY) : Infinity;
            const nearCursor = dMouseA < 130;

            for (let j = i + 1; j < particles.length; j++) {
                const b = particles[j];
                const dAB = Math.hypot(a.x - b.x, a.y - b.y);
                if (nearCursor && dAB < 115) {
                    const proximity = (1 - dMouseA / 130) * (1 - dAB / 115);
                    const lineAlpha = proximity * 0.42;
                    if (lineAlpha > 0.01) {
                        ctx.strokeStyle = `rgba(56, 189, 248, ${lineAlpha.toFixed(3)})`;
                        ctx.beginPath();
                        ctx.moveTo(a.x, a.y);
                        ctx.lineTo(b.x, b.y);
                        ctx.stroke();
                    }
                } else if (dAB < 92) {
                    const ambientAlpha = (1 - dAB / 92) * 0.075;
                    ctx.strokeStyle = `rgba(125, 211, 252, ${ambientAlpha.toFixed(3)})`;
                    ctx.beginPath();
                    ctx.moveTo(a.x, a.y);
                    ctx.lineTo(b.x, b.y);
                    ctx.stroke();
                }
            }
        }

        requestAnimationFrame(frame);
    };

    requestAnimationFrame(frame);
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
    selectOnboardOs(detected);
    tabs.forEach(tab => {
        if (tab.dataset.os === detected && !tab.querySelector('.onboard-os-tag')) {
            const tag = document.createElement('span');
            tag.className = 'onboard-os-tag';
            tag.textContent = 'Ваша ОС';
            tab.appendChild(tag);
        }
    });
}

// Initialize on DOM ready
document.addEventListener('DOMContentLoaded', () => {
    initScrollReveal();
    initRippleEffects();
    initScrollProgress();
    initCardSpotlights();
    initBackToTop();
    initNavScrollSpy();
    initHeroStatCountUp();
    initAmbientBackground();
    initMobileMenu();
    initOsDetection();
});
