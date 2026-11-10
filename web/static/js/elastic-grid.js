/**
 * VelTon VPN — Interactive Elastic / Cloth Grid Mesh Background
 * Monochrome edition with Hooke's spring physics, quadratic Bezier curves,
 * HiDPI support, and zero-CPU Idle Sleep Mode.
 */

(function () {
    'use strict';

    const CONFIG = {
        gridSpacing: 62,                         // Базовый шаг сетки (60–65px)
        influenceRadius: 195,                    // Радиус притяжения и подсветки (180–210px)
        pullStrength: 0.34,                      // Максимальная сила притяжения к курсору
        springStiffness: 0.08,                   // Коэффициент жесткости пружины (закон Гука)
        damping: 0.85,                           // Затухание / трение для желеобразного эффекта
        cursorLerp: 0.16,                        // Коэффициент интерполяции (lerp) курсора
        idleTimeoutMs: 1200,                     // Таймаут замирания курсора (мс) перед возвратом в покой
        sleepEpsilon: 0.015,                     // Порог остановки rAF (точность покоя)
        maxDpr: 2,                               // Ограничение HiDPI/Retina до 2x
        baseLineColor: 'rgba(255, 255, 255, 0.06)', // Базовый цвет тонких линий сетки
        glowInnerColor: 'rgba(255, 255, 255, 0.48)', // Неоновый белый акцент в центре курсора
        glowMidColor: 'rgba(210, 225, 255, 0.16)',   // Мягкий холодный полутон
        glowOuterColor: 'rgba(255, 255, 255, 0)',    // Прозрачный край градиента
        dotColorRGB: '255, 255, 255',            // Цвет светящихся точек на узлах
        dotMaxRadius: 2.2                        // Максимальный радиус точки на узле (px)
    };

    class ElasticGridMesh {
        constructor() {
            // Уважаем системную настройку уменьшения движения и класс отключения анимаций из main.css
            const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            if (prefersReducedMotion || document.body.classList.contains('disable-animations')) {
                return;
            }

            this.canvas = document.getElementById('elasticGridCanvas');
            if (!this.canvas) {
                this.canvas = document.createElement('canvas');
                this.canvas.id = 'elasticGridCanvas';
                this.canvas.className = 'elastic-grid-canvas';
                this.canvas.setAttribute('aria-hidden', 'true');
                document.body.prepend(this.canvas);
            }

            this.ctx = this.canvas.getContext('2d', { alpha: true });

            this.width = 0;
            this.height = 0;
            this.dpr = 1;
            this.cols = 0;
            this.rows = 0;
            this.points = [];

            // Состояние курсора с интерполяцией (lerp)
            this.pointer = {
                targetX: -9999,
                targetY: -9999,
                x: -9999,
                y: -9999,
                intensity: 0,       // Текущая яркость/сила (0..1)
                targetIntensity: 0, // Целевая яркость/сила (0..1)
                initialized: false
            };

            this.isRunning = false;
            this.rafId = null;
            this.idleTimer = null;
            this.resizeTimer = null;

            this.animate = this.animate.bind(this);
            this.init();
        }

        init() {
            this.setupCanvas();
            this.buildGrid();
            this.renderFrame(); // Первичная отрисовка статичной сетки (0% нагрузки после кадра)
            this.bindEvents();
        }

        setupCanvas() {
            this.dpr = Math.min(window.devicePixelRatio || 1, CONFIG.maxDpr);
            this.width = window.innerWidth;
            this.height = window.innerHeight;

            this.canvas.width = Math.floor(this.width * this.dpr);
            this.canvas.height = Math.floor(this.height * this.dpr);
            this.canvas.style.width = `${this.width}px`;
            this.canvas.style.height = `${this.height}px`;

            this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
        }

        buildGrid() {
            const spacing = CONFIG.gridSpacing;
            // Добавляем по 1 узлу запаса за краями экрана, чтобы края не отрывались при деформации
            this.cols = Math.ceil(this.width / spacing) + 3;
            this.rows = Math.ceil(this.height / spacing) + 3;

            const offsetX = -spacing;
            const offsetY = -spacing;

            this.points = new Array(this.rows);

            for (let r = 0; r < this.rows; r++) {
                const row = new Array(this.cols);
                const oy = offsetY + r * spacing;
                for (let c = 0; c < this.cols; c++) {
                    const ox = offsetX + c * spacing;
                    row[c] = {
                        ox,          // Координата покоя X
                        oy,          // Координата покоя Y
                        x: ox,       // Текущая координата X
                        y: oy,       // Текущая координата Y
                        vx: 0,       // Скорость Vx
                        vy: 0,       // Скорость Vy
                        distRatio: 0 // Коэффициент близости к курсору (0..1) для отрисовки узлов
                    };
                }
                this.points[r] = row;
            }
        }

        bindEvents() {
            // События мыши
            window.addEventListener('mousemove', (e) => {
                this.onPointerMove(e.clientX, e.clientY);
            }, { passive: true });

            document.addEventListener('mouseleave', () => {
                this.onPointerLeave();
            }, { passive: true });

            window.addEventListener('mouseout', (e) => {
                if (!e.relatedTarget && !e.toElement) {
                    this.onPointerLeave();
                }
            }, { passive: true });

            // Поддержка мобильных устройств (touchmove / touchend)
            window.addEventListener('touchstart', (e) => {
                if (e.touches && e.touches.length > 0) {
                    this.onPointerMove(e.touches[0].clientX, e.touches[0].clientY);
                }
            }, { passive: true });

            window.addEventListener('touchmove', (e) => {
                if (e.touches && e.touches.length > 0) {
                    this.onPointerMove(e.touches[0].clientX, e.touches[0].clientY);
                }
            }, { passive: true });

            window.addEventListener('touchend', () => {
                this.onPointerLeave();
            }, { passive: true });

            window.addEventListener('touchcancel', () => {
                this.onPointerLeave();
            }, { passive: true });

            // Авторесайз при изменении размеров окна
            window.addEventListener('resize', () => {
                clearTimeout(this.resizeTimer);
                this.resizeTimer = setTimeout(() => {
                    this.setupCanvas();
                    this.buildGrid();
                    this.renderFrame();
                }, 100);
            }, { passive: true });
        }

        onPointerMove(clientX, clientY) {
            if (!this.pointer.initialized) {
                this.pointer.x = clientX;
                this.pointer.y = clientY;
                this.pointer.initialized = true;
            }

            this.pointer.targetX = clientX;
            this.pointer.targetY = clientY;
            this.pointer.targetIntensity = 1;

            // Сброс таймера простоя: если курсор замер, через idleTimeoutMs возвращаем точки в покой
            clearTimeout(this.idleTimer);
            this.idleTimer = setTimeout(() => {
                this.pointer.targetIntensity = 0;
                this.wakeUp();
            }, CONFIG.idleTimeoutMs);

            this.wakeUp();
        }

        onPointerLeave() {
            clearTimeout(this.idleTimer);
            this.pointer.targetIntensity = 0;
            this.wakeUp();
        }

        wakeUp() {
            if (!this.isRunning) {
                this.isRunning = true;
                this.rafId = requestAnimationFrame(this.animate);
            }
        }

        sleep() {
            this.isRunning = false;
            if (this.rafId) {
                cancelAnimationFrame(this.rafId);
                this.rafId = null;
            }
            this.pointer.initialized = false;
        }

        updatePhysics() {
            // 1. Линейная интерполяция (lerp) координат курсора и интенсивности поля
            this.pointer.x += (this.pointer.targetX - this.pointer.x) * CONFIG.cursorLerp;
            this.pointer.y += (this.pointer.targetY - this.pointer.y) * CONFIG.cursorLerp;
            this.pointer.intensity += (this.pointer.targetIntensity - this.pointer.intensity) * 0.1;

            const px = this.pointer.x;
            const py = this.pointer.y;
            const intensity = this.pointer.intensity;
            const radius = CONFIG.influenceRadius;
            const radiusSq = radius * radius;
            const stiffness = CONFIG.springStiffness;
            const damping = CONFIG.damping;
            const pullStrength = CONFIG.pullStrength;

            let maxMotion = Math.abs(this.pointer.targetIntensity - intensity);

            // 2. Обновление физики каждой узловой точки
            for (let r = 0; r < this.rows; r++) {
                const row = this.points[r];
                for (let c = 0; c < this.cols; c++) {
                    const p = row[c];

                    // Закон Гука: возвращающая сила пружины к координатам покоя (ox, oy)
                    let fx = (p.ox - p.x) * stiffness;
                    let fy = (p.oy - p.y) * stiffness;

                    p.distRatio = 0;

                    // Притяжение к курсору в радиусе действия
                    if (intensity > 0.001) {
                        const dx = px - p.ox;
                        const dy = py - p.oy;
                        const distSq = dx * dx + dy * dy;

                        if (distSq < radiusSq) {
                            const dist = Math.sqrt(distSq);
                            // Плавный спад силы от центра к краю радиуса (smoothstep-подобный профиль)
                            const falloff = 1 - dist / radius;
                            const smoothFalloff = falloff * falloff * (3 - 2 * falloff);
                            const force = smoothFalloff * pullStrength * intensity;

                            fx += (px - p.x) * force * stiffness * 4.2;
                            fy += (py - p.y) * force * stiffness * 4.2;
                            p.distRatio = smoothFalloff * intensity;
                        }
                    }

                    // Интегрирование скорости с трением/затуханием
                    p.vx = (p.vx + fx) * damping;
                    p.vy = (p.vy + fy) * damping;

                    p.x += p.vx;
                    p.y += p.vy;

                    // Отслеживаем максимальное смещение и скорость для Idle Sleep Mode
                    const speed = Math.abs(p.vx) + Math.abs(p.vy);
                    const disp = Math.abs(p.ox - p.x) + Math.abs(p.oy - p.y);
                    if (speed > maxMotion) maxMotion = speed;
                    if (this.pointer.targetIntensity === 0 && disp > maxMotion) {
                        maxMotion = disp;
                    }
                }
            }

            // Если курсор неактивен и все точки вернулись в состояние покоя — засыпаем
            if (this.pointer.targetIntensity === 0 && maxMotion < CONFIG.sleepEpsilon) {
                for (let r = 0; r < this.rows; r++) {
                    const row = this.points[r];
                    for (let c = 0; c < this.cols; c++) {
                        const p = row[c];
                        p.x = p.ox;
                        p.y = p.oy;
                        p.vx = 0;
                        p.vy = 0;
                        p.distRatio = 0;
                    }
                }
                this.pointer.intensity = 0;
                return false; // Сигнал остановки цикла
            }

            return true; // Продолжать анимацию
        }

        traceSmoothGrid(ctx) {
            ctx.beginPath();

            // Горизонтальные линии через квадратичные кривые Безье
            for (let r = 0; r < this.rows; r++) {
                const row = this.points[r];
                ctx.moveTo(row[0].x, row[0].y);

                for (let c = 0; c < this.cols - 1; c++) {
                    const p0 = row[c];
                    const p1 = row[c + 1];
                    const midX = (p0.x + p1.x) * 0.5;
                    const midY = (p0.y + p1.y) * 0.5;
                    ctx.quadraticCurveTo(p0.x, p0.y, midX, midY);
                }

                const last = row[this.cols - 1];
                ctx.lineTo(last.x, last.y);
            }

            // Вертикальные линии через квадратичные кривые Безье
            for (let c = 0; c < this.cols; c++) {
                ctx.moveTo(this.points[0][c].x, this.points[0][c].y);

                for (let r = 0; r < this.rows - 1; r++) {
                    const p0 = this.points[r][c];
                    const p1 = this.points[r + 1][c];
                    const midX = (p0.x + p1.x) * 0.5;
                    const midY = (p0.y + p1.y) * 0.5;
                    ctx.quadraticCurveTo(p0.x, p0.y, midX, midY);
                }

                const last = this.points[this.rows - 1][c];
                ctx.lineTo(last.x, last.y);
            }
        }

        renderFrame() {
            const ctx = this.ctx;
            ctx.clearRect(0, 0, this.width, this.height);

            // Строим единый сглаженный путь сетки
            this.traceSmoothGrid(ctx);

            // 1. Отрисовка базовой полупрозрачной сетки (1px)
            ctx.lineWidth = 1;
            ctx.strokeStyle = CONFIG.baseLineColor;
            ctx.stroke();

            // 2. Подсветка линий радиальным градиентом и отрисовка светящихся узлов
            if (this.pointer.intensity > 0.01) {
                const px = this.pointer.x;
                const py = this.pointer.y;
                const radius = CONFIG.influenceRadius;

                const grad = ctx.createRadialGradient(px, py, 0, px, py, radius);
                grad.addColorStop(0, CONFIG.glowInnerColor);
                grad.addColorStop(0.45, CONFIG.glowMidColor);
                grad.addColorStop(1, CONFIG.glowOuterColor);

                ctx.save();
                ctx.globalAlpha = this.pointer.intensity;
                ctx.lineWidth = 1.15;
                ctx.strokeStyle = grad;
                ctx.stroke();
                ctx.restore();

                // 3. Светящиеся точки на узлах сетки в радиусе курсора
                for (let r = 0; r < this.rows; r++) {
                    const row = this.points[r];
                    for (let c = 0; c < this.cols; c++) {
                        const p = row[c];
                        if (p.distRatio > 0.04) {
                            const alpha = Math.min(1, p.distRatio * 0.85);
                            const dotRadius = 0.8 + p.distRatio * (CONFIG.dotMaxRadius - 0.8);

                            ctx.beginPath();
                            ctx.arc(p.x, p.y, dotRadius, 0, Math.PI * 2);
                            ctx.fillStyle = `rgba(${CONFIG.dotColorRGB}, ${alpha.toFixed(3)})`;
                            ctx.fill();
                        }
                    }
                }
            }
        }

        animate() {
            const shouldContinue = this.updatePhysics();
            this.renderFrame();

            if (shouldContinue) {
                this.rafId = requestAnimationFrame(this.animate);
            } else {
                this.sleep();
            }
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        window.veltonElasticGrid = new ElasticGridMesh();
    });
})();