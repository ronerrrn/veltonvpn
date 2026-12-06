/**
 * VelTon VPN — Frontend JavaScript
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
        toast.style.transition = 'opacity 0.2s ease, transform 0.2s ease';
        setTimeout(() => toast.remove(), 220);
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

// ── Lookup Skeleton Helper ──────────────────────────────────────────

function showLookupSkeleton(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add('active');
}

window.addEventListener('pageshow', () => {
    document.querySelectorAll('.sub-lookup-skeleton.active').forEach(el => {
        el.classList.remove('active');
    });
});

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
            showToast('Заявка отправлена. Менеджер скоро свяжется с вами.');

            const container = document.getElementById('serverModalContent');
            if (container) {
                const safeContact = escapeHtml(payload.contact);
                const safeManagerUrl = escapeHtml(data.manager_url || 'https://t.me/sidneyvpn');
                const safeRequestId = escapeHtml(data.request_id);
                container.innerHTML = `
                    <div style="text-align: center; padding: 20px 8px;">
                        <div style="display: inline-block; padding: 6px 12px; background: var(--accent-white); color: var(--accent-black); font-family: var(--font-mono); font-size: 0.78rem; font-weight: 800; letter-spacing: 0.08em; margin-bottom: 16px;">
                            ЗАЯВКА ПРИНЯТА
                        </div>
                        <h3 style="font-size: 1.35rem; font-weight: 700; color: var(--text-primary); margin-bottom: 10px;">
                            Заявка #${safeRequestId} принята
                        </h3>
                        <p style="color: var(--text-secondary); font-size: 0.95rem; line-height: 1.6; margin-bottom: 24px;">
                            Мы зарезервируем конфигурацию сервера под ваши параметры.
                            Менеджер напишет вам по контакту: <b>${safeContact}</b>.
                        </p>

                        <div style="background: var(--bg-secondary); border: 1px solid var(--border-subtle); padding: 18px; margin-bottom: 24px; text-align: left;">
                            <div style="font-size: 0.85rem; color: var(--text-muted); margin-bottom: 6px;">
                                Хотите ускорить подключение или уточнить локацию?
                            </div>
                            <div style="font-weight: 600; color: var(--text-primary); margin-bottom: 12px;">
                                Напишите менеджеру напрямую:
                            </div>
                            <a href="${safeManagerUrl}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-block">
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
            showToast('Ошибка: ' + (data.detail || 'Не удалось отправить заявку'));
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.textContent = originalText;
            }
        }
    } catch (err) {
        showToast('Ошибка сети: ' + err.message);
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = originalText;
        }
    }
}

// ── Interactive Live Demo Engine ────────────────────────────────────

const DEMO_NODES = {
    nl: { code: 'NL', gateway: 'ams01.veltonvpn.win:443', ping: 26, load: 18, signal: 98 },
    de: { code: 'DE', gateway: 'fra02.veltonvpn.win:443', ping: 31, load: 22, signal: 97 },
    fi: { code: 'FI', gateway: 'hel01.veltonvpn.win:443', ping: 19, load: 14, signal: 99 },
    us: { code: 'US', gateway: 'nyc01.veltonvpn.win:443', ping: 92, load: 27, signal: 94 },
};

const DEMO_PROTOS = {
    vless: { label: 'VLESS Reality', cipher: 'XTLS Vision · TLS 1.3', pingDelta: 0 },
    vmess: { label: 'VMess', cipher: 'AEAD Chacha20 · WebSocket', pingDelta: 4 },
    ss: { label: 'Shadowsocks', cipher: '2022-BLAKE3-AES-256', pingDelta: 2 },
};

const demoState = {
    node: 'nl',
    proto: 'vless',
    connected: true,
    timer: null,
};

function renderDemoTelemetry(pingJitter = 0) {
    const telemetry = document.getElementById('demoTelemetry');
    if (!telemetry) return;

    const node = DEMO_NODES[demoState.node] || DEMO_NODES.nl;
    const proto = DEMO_PROTOS[demoState.proto] || DEMO_PROTOS.vless;

    const routeTag = document.getElementById('demoRouteTag');
    const statusLabel = document.getElementById('demoStatusLabel');
    const powerBtn = document.getElementById('demoPowerBtn');
    const pingVal = document.getElementById('demoPingVal');
    const loadVal = document.getElementById('demoLoadVal');
    const cipherVal = document.getElementById('demoCipherVal');
    const gatewayVal = document.getElementById('demoGatewayVal');
    const signalPct = document.getElementById('demoSignalPct');
    const throughputFill = document.getElementById('demoThroughputFill');
    const uriText = document.getElementById('demoUriText');

    if (routeTag) routeTag.textContent = `${node.code} · ${proto.label}`;

    if (demoState.connected) {
        telemetry.classList.remove('is-off');
        if (statusLabel) statusLabel.textContent = 'Туннель активен';
        if (powerBtn) {
            powerBtn.textContent = 'Отключить туннель';
            powerBtn.setAttribute('aria-pressed', 'true');
        }
        const computedPing = Math.max(12, node.ping + proto.pingDelta + pingJitter);
        if (pingVal) pingVal.textContent = `${computedPing} ms`;
        if (loadVal) loadVal.textContent = `${node.load}% / 10 Gbps`;
        if (cipherVal) cipherVal.textContent = proto.cipher;
        if (gatewayVal) gatewayVal.textContent = node.gateway;
        if (signalPct) signalPct.textContent = `${node.signal}% · Прямой пиринг`;
        if (throughputFill) throughputFill.style.width = `${node.signal}%`;
    } else {
        telemetry.classList.add('is-off');
        if (statusLabel) statusLabel.textContent = 'Туннель отключён';
        if (powerBtn) {
            powerBtn.textContent = 'Подключить туннель';
            powerBtn.setAttribute('aria-pressed', 'false');
        }
        if (pingVal) pingVal.textContent = 'Нет соединения';
        if (loadVal) loadVal.textContent = '0% / 10 Gbps';
        if (cipherVal) cipherVal.textContent = 'Ожидание подключения';
        if (gatewayVal) gatewayVal.textContent = node.gateway;
        if (signalPct) signalPct.textContent = '0% · Канал остановлен';
        if (throughputFill) throughputFill.style.width = '0%';
    }

    if (uriText) {
        uriText.textContent = `https://veltonvpn.win/sub/demo-${demoState.node}-${demoState.proto}`;
    }
}

function triggerDemoRefresh(pingJitter = 0) {
    const telemetry = document.getElementById('demoTelemetry');
    if (!telemetry) return;

    if (demoState.timer) {
        clearTimeout(demoState.timer);
        demoState.timer = null;
    }

    if (prefersReducedMotion()) {
        telemetry.classList.remove('is-loading');
        renderDemoTelemetry(pingJitter);
        return;
    }

    telemetry.classList.add('is-loading');
    demoState.timer = setTimeout(() => {
        telemetry.classList.remove('is-loading');
        renderDemoTelemetry(pingJitter);
        demoState.timer = null;
    }, 240);
}

function selectDemoNode(nodeKey) {
    if (!DEMO_NODES[nodeKey]) return;
    demoState.node = nodeKey;
    document.querySelectorAll('.demo-node-btn[data-demo-node]').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.demoNode === nodeKey);
    });
    triggerDemoRefresh();
}

function selectDemoProto(protoKey) {
    if (!DEMO_PROTOS[protoKey]) return;
    demoState.proto = protoKey;
    document.querySelectorAll('.demo-proto-btn[data-demo-proto]').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.demoProto === protoKey);
    });
    triggerDemoRefresh();
}

function toggleDemoConnection() {
    demoState.connected = !demoState.connected;
    triggerDemoRefresh();
}

function runDemoLatencyTest() {
    if (!demoState.connected) {
        demoState.connected = true;
    }
    const jitter = Math.floor(Math.random() * 7) - 3;
    triggerDemoRefresh(jitter);
}

function copyDemoUri() {
    const el = document.getElementById('demoUriText');
    if (!el) return;
    copyToClipboard(el.textContent.trim(), 'Демо-ссылка скопирована');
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
    const header = document.querySelector('.header');
    const navLinksWrap = document.querySelector('.nav-links');
    const allNavLinks = navLinksWrap ? Array.from(navLinksWrap.querySelectorAll('.nav-link')) : [];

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
        }, 110);
    });
}

// ── FAQ Accordion ───────────────────────────────────────────────────

function toggleFaq(triggerBtn) {
    const item = triggerBtn.closest('.faq-item');
    if (!item) return;
    item.classList.toggle('open');
    triggerBtn.setAttribute('aria-expanded', item.classList.contains('open') ? 'true' : 'false');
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
    renderDemoTelemetry();
});
