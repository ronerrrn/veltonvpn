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

// ── Public site ─────────────────────────────────────────────────────

function initHome() {
    const menu = document.getElementById('navigation');
    if (!menu) return;
    const opener = document.querySelector('header .menu-key');
    const lease = document.getElementById('lease');
    const modal = document.getElementById('serverModal');

    // With no dialog API the menu is a regular :target link, and the
    // manager's Telegram link still works without the request form.
    if (typeof menu.showModal === 'function') {
        opener.addEventListener('click', event => {
            event.preventDefault();
            const sections = menu.querySelectorAll('nav a');
            let current;
            for (const link of sections) {
                link.removeAttribute('aria-current');
                const target = document.getElementById(link.hash.slice(1));
                if (target.getBoundingClientRect().top <= innerHeight / 3) current = link;
            }
            if (current) current.setAttribute('aria-current', 'location');
            menu.showModal();
        });
        const links = menu.querySelectorAll('a[href]');
        menu.addEventListener('keydown', event => {
            if (event.key !== 'Tab') return;
            const first = links[0], last = links[links.length - 1];
            if (event.target === (event.shiftKey ? first : last)) {
                event.preventDefault();
                (event.shiftKey ? last : first).focus();
            }
        });
        menu.addEventListener('click', event => {
            const link = event.target.closest('a');
            if (!link || !menu.open) return;
            if (link.classList.contains('close')) event.preventDefault();
            menu.close();
        });
        menu.addEventListener('close', () => opener.focus({preventScroll: true}));

        lease.hidden = false;
        lease.addEventListener('click', () => modal.showModal());
        modal.addEventListener('click', event => {
            if (event.target.closest('[data-close]')) modal.close();
            if (event.target !== modal) return;
            const rect = modal.getBoundingClientRect();
            if (event.clientX < rect.left || event.clientX > rect.right ||
                event.clientY < rect.top || event.clientY > rect.bottom) modal.close();
        });
        modal.addEventListener('close', () => lease.focus({preventScroll: true}));
        document.getElementById('serverLeaseForm').addEventListener('submit', submitServerRequest);
    }

    initInstallation();
    document.body.classList.add('ready');
}

async function submitServerRequest(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const submit = form.querySelector('[type=submit]');
    if (submit.disabled) return;
    const error = form.querySelector('[role=alert]');
    const fields = new FormData(form);
    const contact = fields.get('contact').trim();
    if (contact.length < 2) {
        error.textContent = 'Укажите имя в Telegram или телефон.';
        form.elements.contact.focus();
        return;
    }

    error.textContent = '';
    submit.disabled = true;
    submit.textContent = 'Отправляем…';
    try {
        const response = await fetch('/api/server-request', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                contact,
                country: fields.get('country'),
                purpose: null,
                comment: fields.get('comment').trim() || null,
            }),
        });
        if (response.status === 429) {
            error.textContent = 'Слишком много заявок. Попробуйте позже или напишите менеджеру.';
            return;
        }
        if (response.status === 422 || response.status === 400) {
            error.textContent = 'Проверьте контакт и данные заявки.';
            return;
        }
        if (!response.ok) throw Error();
        const result = await response.json();
        if (!result.success) throw Error();
        const receipt = document.getElementById('receipt');
        receipt.textContent = `Заявка №${result.request_id} принята. Менеджер свяжется с вами по контакту ${contact}.`;
        form.hidden = true;
        receipt.hidden = false;
        if (receipt.closest('dialog').open) receipt.focus();
    } catch {
        error.textContent = 'Не удалось подтвердить отправку. Проверьте соединение или напишите менеджеру.';
    } finally {
        submit.disabled = false;
        submit.textContent = 'Отправить заявку';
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
    const horizon = document.querySelector('.horizon');
    const tariffs = document.getElementById('tariffs');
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
    let tariffsTop = 0;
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
        if (horizon && tariffs) {
            tariffsTop = tariffs.getBoundingClientRect().top + window.scrollY;
        }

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

        if (horizon && tariffs) {
            const remaining = 'ResizeObserver' in window
                ? tariffsTop - scrollTop
                : tariffs.getBoundingClientRect().top;
            document.body.classList.toggle('shaded', scrollTop > 0.12 * window.innerHeight);
            document.body.classList.toggle('leaving', remaining < 0.4 * window.innerHeight);
            document.body.classList.toggle('reading', remaining <= 74);
        }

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
            if (ringProgress && isVisible && (!horizon || document.body.classList.contains('reading'))) {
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
        if (horizon) ro.observe(horizon);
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

function initInstallation() {
    const setup = document.querySelector('.setup');
    const systems = setup.querySelector('.systems');
    const tabs = Array.from(systems.querySelectorAll('[data-os]'));
    const panes = setup.querySelectorAll('[data-os-pane]');

    function select(tab) {
        systems.style.setProperty('--selection', tabs.indexOf(tab));
        for (const button of tabs) {
            button.classList.toggle('active', button === tab);
            button.setAttribute('aria-pressed', String(button === tab));
        }
        for (const pane of panes) {
            pane.classList.toggle('active', pane.dataset.osPane === tab.dataset.os);
        }
    }

    systems.addEventListener('click', event => {
        const tab = event.target.closest('[data-os]');
        if (tab) select(tab);
    });
    systems.addEventListener('keydown', event => {
        const index = tabs.indexOf(event.target);
        if (index < 0 || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
        event.preventDefault();
        const offset = event.key === 'ArrowRight' ? 1 : -1;
        const tab = tabs[(index + offset + tabs.length) % tabs.length];
        select(tab);
        tab.focus({preventScroll: true});
    });
    const os = detectOs();
    select(tabs.find(tab => tab.dataset.os === os) || tabs[0]);
    setup.classList.add('enhanced');
}

function initViewportAnimations() {
    if (!document.querySelector('.horizon') || !('IntersectionObserver' in window) ||
        prefersReducedMotion() || navigator.connection?.saveData ||
        navigator.deviceMemory <= 2 || navigator.hardwareConcurrency <= 2) return;

    // Nothing starts hidden. Each element gets one entrance, then leaves the observer.
    const observer = new IntersectionObserver((entries, obs) => {
        for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            obs.unobserve(entry.target);
            if (entry.boundingClientRect.top >= 0) entry.target.classList.add('arrived');
        }
    }, { rootMargin: '0px 0px 24px' });

    document.querySelectorAll('main section h2, .period, .facts > div, .rewards > div, .signature')
        .forEach(el => observer.observe(el));
}

function detectOs() {
    const ua = navigator.userAgent || '';
    if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/i.test(ua) && navigator.maxTouchPoints > 1)) {
        return 'ios';
    }
    if (/Android/i.test(ua)) return 'android';
    if (/Windows/i.test(ua)) return 'windows';
    if (/Macintosh|Mac OS X/i.test(ua)) return 'macos';
}

// main.js is deferred. Enable the menu as soon as the markup is parsed,
// even if a later deferred scene script is still downloading.
initHome();
initNavigationAndScroll();
document.addEventListener('DOMContentLoaded', () => {
    initModalBehaviors();
    initScrollReveal();
    initMobileMenu();
    initViewportAnimations();
    initAmbientParticles();
});
