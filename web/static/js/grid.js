(function () {
  const canvas = document.createElement('canvas');
  canvas.id = 'elastic-grid-canvas';
  
  // Сразу задаем стили, чтобы не зависеть от внешних CSS-файлов
  Object.assign(canvas.style, {
    position: 'fixed',
    top: '0',
    left: '0',
    width: '100vw',
    height: '100vh',
    zIndex: '0',
    pointerEvents: 'none'
  });
  document.body.prepend(canvas);

  const ctx = canvas.getContext('2d', { alpha: true });

  // Тонкие настройки физики и внешнего вида
  const CONFIG = {
    spacing: 60,                   // Размер ячейки в пикселях
    mouseRadius: 210,              // Радиус реакции на курсор
    pullStrength: 0.22,            // Сила притяжения к курсору (поставь минус для отталкивания)
    elasticity: 0.075,             // Жесткость пружины (возврат на место)
    damping: 0.85,                 // Затухание колебаний (трение)
    baseColor: 'rgba(255, 255, 255, 0.06)', // Базовый цвет сетки
    glowColor: '140, 175, 255',    // RGB-цвет подсветки вокруг мыши (бело-голубой неон)
    showDots: true                 // Рисовать ли светящиеся точки на перекрестиях у курсора
  };

  let width = 0;
  let height = 0;
  let cols = 0;
  let rows = 0;
  let points = [];
  let isAnimating = false;

  const mouse = {
    x: -9999,
    y: -9999,
    targetX: -9999,
    targetY: -9999
  };

  class Point {
    constructor(x, y) {
      this.baseX = x;
      this.baseY = y;
      this.x = x;
      this.y = y;
      this.vx = 0;
      this.vy = 0;
    }

    update(mx, my, rSq) {
      const dx = mx - this.x;
      const dy = my - this.y;
      const distSq = dx * dx + dy * dy;

      // Притяжение к курсору через векторы (без тяжелых sin/cos)
      if (distSq < rSq && distSq > 1) {
        const dist = Math.sqrt(distSq);
        const force = (1 - dist / CONFIG.mouseRadius) * CONFIG.pullStrength;
        this.vx += dx * force;
        this.vy += dy * force;
      }

      // Возврат домой по закону Гука
      const homeDx = this.baseX - this.x;
      const homeDy = this.baseY - this.y;
      this.vx = (this.vx + homeDx * CONFIG.elasticity) * CONFIG.damping;
      this.vy = (this.vy + homeDy * CONFIG.elasticity) * CONFIG.damping;

      this.x += this.vx;
      this.y += this.vy;

      // Возвращает true, если точка еще в движении или смещена
      return (
        Math.abs(this.vx) > 0.01 ||
        Math.abs(this.vy) > 0.01 ||
        Math.abs(homeDx) > 0.05 ||
        Math.abs(homeDy) > 0.05
      );
    }
  }

  function initGrid() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2); // Ограничиваем 2x для экономии ресурсов
    width = window.innerWidth;
    height = window.innerHeight;

    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    cols = Math.ceil(width / CONFIG.spacing) + 3;
    rows = Math.ceil(height / CONFIG.spacing) + 3;
    points = [];

    for (let r = 0; r < rows; r++) {
      const row = [];
      for (let c = 0; c < cols; c++) {
        row.push(new Point((c - 1) * CONFIG.spacing, (r - 1) * CONFIG.spacing));
      }
      points.push(row);
    }

    wakeUp();
  }

  // Выносим построение геометрии сетки в одну быструю функцию
  function traceGridPath() {
    ctx.beginPath();

    // Горизонтальные линии
    for (let r = 0; r < rows; r++) {
      const row = points[r];
      ctx.moveTo(row[0].x, row[0].y);
      for (let c = 1; c < cols; c++) {
        const prev = row[c - 1];
        const pt = row[c];
        ctx.quadraticCurveTo(prev.x, prev.y, (prev.x + pt.x) * 0.5, (prev.y + pt.y) * 0.5);
      }
    }

    // Вертикальные линии
    for (let c = 0; c < cols; c++) {
      ctx.moveTo(points[0][c].x, points[0][c].y);
      for (let r = 1; r < rows; r++) {
        const prev = points[r - 1][c];
        const pt = points[r][c];
        ctx.quadraticCurveTo(prev.x, prev.y, (prev.x + pt.x) * 0.5, (prev.y + pt.y) * 0.5);
      }
    }
  }

  function render() {
    // Плавное следование координат за реальным курсором
    mouse.x += (mouse.targetX - mouse.x) * 0.2;
    mouse.y += (mouse.targetY - mouse.y) * 0.2;

    const rSq = CONFIG.mouseRadius * CONFIG.mouseRadius;
    let hasMovement =
      Math.abs(mouse.targetX - mouse.x) > 0.1 ||
      Math.abs(mouse.targetY - mouse.y) > 0.1;

    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        if (points[r][c].update(mouse.x, mouse.y, rSq)) {
          hasMovement = true;
        }
      }
    }

    ctx.clearRect(0, 0, width, height);
    ctx.lineWidth = 1;

    // 1. Отрисовка основной базовой сетки за один вызов
    traceGridPath();
    ctx.strokeStyle = CONFIG.baseColor;
    ctx.stroke();

    // 2. Отрисовка эффекта фонарика (Spotlight) и узелков в зоне курсора
    if (mouse.x > -1000 && mouse.y > -1000) {
      const grad = ctx.createRadialGradient(
        mouse.x, mouse.y, 0,
        mouse.x, mouse.y, CONFIG.mouseRadius * 1.15
      );
      grad.addColorStop(0, `rgba(${CONFIG.glowColor}, 0.26)`);
      grad.addColorStop(1, `rgba(${CONFIG.glowColor}, 0)`);

      ctx.strokeStyle = grad;
      ctx.stroke();

      // Светящиеся перекрестия рядом с мышью
      if (CONFIG.showDots) {
        for (let r = 0; r < rows; r++) {
          for (let c = 0; c < cols; c++) {
            const pt = points[r][c];
            const dx = mouse.x - pt.x;
            const dy = mouse.y - pt.y;
            const dSq = dx * dx + dy * dy;

            if (dSq < rSq) {
              const alpha = (1 - Math.sqrt(dSq) / CONFIG.mouseRadius) * 0.55;
              ctx.fillStyle = `rgba(${CONFIG.glowColor}, ${alpha.toFixed(2)})`;
              ctx.fillRect(pt.x - 1.25, pt.y - 1.25, 2.5, 2.5);
            }
          }
        }
      }
    }

    // Если все точки вернулись на место и мышь замерла — останавливаем цикл
    if (hasMovement) {
      requestAnimationFrame(render);
    } else {
      isAnimating = false;
    }
  }

  function wakeUp() {
    if (!isAnimating) {
      isAnimating = true;
      requestAnimationFrame(render);
    }
  }

  // События окна и мыши
  window.addEventListener('resize', initGrid);

  window.addEventListener('mousemove', (e) => {
    mouse.targetX = e.clientX;
    mouse.targetY = e.clientY;
    wakeUp();
  }, { passive: true });

  window.addEventListener('mouseleave', () => {
    mouse.targetX = -9999;
    mouse.targetY = -9999;
    wakeUp();
  }, { passive: true });

  // Поддержка касаний для смартфонов / Telegram Mini App
  window.addEventListener('touchmove', (e) => {
    if (e.touches.length > 0) {
      mouse.targetX = e.touches[0].clientX;
      mouse.targetY = e.touches[0].clientY;
      wakeUp();
    }
  }, { passive: true });

  window.addEventListener('touchend', () => {
    mouse.targetX = -9999;
    mouse.targetY = -9999;
    wakeUp();
  }, { passive: true });

  initGrid();
})();