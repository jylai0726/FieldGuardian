/* ==========================================================================
 * FieldGuardian Phase 1 Motion Core (motion-core.js)
 * Zero external dependencies, 100% CSP-safe (style-src 'self' / script-src 'self'),
 * idle at rest (0 background RAF loops), honors prefers-reduced-motion.
 *
 * Includes:
 *   1. Bézier Easing solver (gre/bezier-easing Newton-Raphson + binary subdivision)
 *   2. Motion-style WAAPI spring physics & FLIP Liquid Lens tab/sidebar indicator
 *   3. NumberFlow-style vertical digit roller (clean plain-text settle on finish)
 *   4. Animate UI-style stateful async button feedback (loading / ✓ success / shake)
 *   5. 0.8s Hold-to-Confirm destructive action controller (mouse, touch & keyboard)
 *   6. Smooth route progress bar, native <dialog> exit & mobile sidebar scrim
 * ========================================================================== */
(() => {
  'use strict';

  const reducedMotionQuery = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)')
    : null;

  function prefersReducedMotion() {
    return Boolean(reducedMotionQuery && reducedMotionQuery.matches);
  }

  /* ================= 1. Bézier Easing (gre/bezier-easing) ================= */
  const NEWTON_ITERATIONS = 4;
  const NEWTON_MIN_SLOPE = 0.001;
  const SUBDIVISION_PRECISION = 1e-7;
  const SUBDIVISION_MAX_ITERATIONS = 10;
  const K_SPLINE_TABLE_SIZE = 11;
  const K_SAMPLE_STEP_SIZE = 1.0 / (K_SPLINE_TABLE_SIZE - 1.0);

  const A = (a1, a2) => 1.0 - 3.0 * a2 + 3.0 * a1;
  const B = (a1, a2) => 3.0 * a2 - 6.0 * a1;
  const C = (a1) => 3.0 * a1;
  const calcBezier = (t, a1, a2) => ((A(a1, a2) * t + B(a1, a2)) * t + C(a1)) * t;
  const getSlope = (t, a1, a2) => 3.0 * A(a1, a2) * t * t + 2.0 * B(a1, a2) * t + C(a1);

  function bezier(mX1, mY1, mX2, mY2) {
    if (mX1 === mY1 && mX2 === mY2) return (x) => Math.max(0, Math.min(1, x));
    const sampleValues = new Float32Array(K_SPLINE_TABLE_SIZE);
    for (let i = 0; i < K_SPLINE_TABLE_SIZE; i += 1) {
      sampleValues[i] = calcBezier(i * K_SAMPLE_STEP_SIZE, mX1, mX2);
    }

    function binarySubdivide(aX, aA, aB) {
      let currentX;
      let currentT;
      let i = 0;
      let a = aA;
      let b = aB;
      do {
        currentT = a + (b - a) / 2.0;
        currentX = calcBezier(currentT, mX1, mX2) - aX;
        if (currentX > 0.0) b = currentT;
        else a = currentT;
      } while (Math.abs(currentX) > SUBDIVISION_PRECISION && ++i < SUBDIVISION_MAX_ITERATIONS);
      return currentT;
    }

    function newtonRaphson(aX, guessT) {
      let t = guessT;
      for (let i = 0; i < NEWTON_ITERATIONS; i += 1) {
        const slope = getSlope(t, mX1, mX2);
        if (slope === 0.0) return t;
        const currentX = calcBezier(t, mX1, mX2) - aX;
        t -= currentX / slope;
      }
      return t;
    }

    function getTForX(aX) {
      let intervalStart = 0.0;
      let currentSample = 1;
      const lastSample = K_SPLINE_TABLE_SIZE - 1;
      while (currentSample !== lastSample && sampleValues[currentSample] <= aX) {
        intervalStart += K_SAMPLE_STEP_SIZE;
        currentSample += 1;
      }
      currentSample -= 1;
      const dist = (aX - sampleValues[currentSample]) /
        Math.max(1e-7, sampleValues[currentSample + 1] - sampleValues[currentSample]);
      const guessForT = intervalStart + dist * K_SAMPLE_STEP_SIZE;
      const initialSlope = getSlope(guessForT, mX1, mX2);
      if (initialSlope >= NEWTON_MIN_SLOPE) return newtonRaphson(aX, guessForT);
      if (initialSlope === 0.0) return guessForT;
      return binarySubdivide(aX, intervalStart, intervalStart + K_SAMPLE_STEP_SIZE);
    }

    return (x) => {
      if (x <= 0) return 0;
      if (x >= 1) return 1;
      return calcBezier(getTForX(x), mY1, mY2);
    };
  }

  const curves = {
    out: bezier(0.22, 1, 0.36, 1),
    in: bezier(0.4, 0, 1, 1),
    inOut: bezier(0.4, 0, 0.2, 1),
    springSoft: bezier(0.22, 1.14, 0.36, 1),
  };

  /* ================= 2. Motion-Style Damped Spring Keyframes ================= */
  function sampleSpringProgress(stiffness = 380, damping = 30, mass = 1, durationMs = 280, steps = 24) {
    const omega0 = Math.sqrt(stiffness / mass);
    const zeta = damping / (2 * Math.sqrt(stiffness * mass));
    const totalSec = durationMs / 1000;
    const values = [];
    for (let i = 0; i <= steps; i += 1) {
      const t = (i / steps) * totalSec;
      let y;
      if (zeta < 1) {
        const wd = omega0 * Math.sqrt(1 - zeta * zeta);
        y = 1 - Math.exp(-zeta * omega0 * t) * (Math.cos(wd * t) + (zeta * omega0 / wd) * Math.sin(wd * t));
      } else {
        y = 1 - Math.exp(-omega0 * t) * (1 + omega0 * t);
      }
      values.push(i === steps ? 1 : y);
    }
    return values;
  }

  function animateFlipSpring(el, fromRect, toRect, opts = {}) {
    if (!el || !fromRect || !toRect) return null;
    if (prefersReducedMotion() || typeof el.animate !== 'function') return null;
    const dx = fromRect.left - toRect.left;
    const dy = fromRect.top - toRect.top;
    const sx = toRect.width > 0 ? fromRect.width / toRect.width : 1;
    const sy = toRect.height > 0 ? fromRect.height / toRect.height : 1;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5 && Math.abs(sx - 1) < 0.01 && Math.abs(sy - 1) < 0.01) {
      return null;
    }
    const duration = opts.duration || 260;
    const samples = sampleSpringProgress(opts.stiffness || 420, opts.damping || 32, opts.mass || 1, duration, 18);
    const frames = samples.map((p) => {
      const inv = 1 - p;
      const tx = (dx * inv).toFixed(2);
      const ty = (dy * inv).toFixed(2);
      const csx = (1 + (sx - 1) * inv).toFixed(4);
      const csy = (1 + (sy - 1) * inv).toFixed(4);
      return { transform: `translate3d(${tx}px, ${ty}px, 0) scale(${csx}, ${csy})` };
    });
    return el.animate(frames, { duration, easing: 'linear', fill: 'none' });
  }

  /* ================= 3. Liquid Lens Sliding Tabs & Sidebar ================= */
  const lensRectCache = new Map();
  const TAB_CONTAINERS = [
    { sel: '.panel-tabs', key: 'upload-tabs', active: 'button.active' },
    { sel: '.v2-tabs', key: 'v2-tabs', active: 'button.active, .btn.active' },
    { sel: '.fg-routes-subnav', key: 'routes-subnav', active: 'button.active, .btn.active' },
    { sel: '.fg-cockpit-zone-seg', key: 'cockpit-zones', active: '.lg-zone-chip.is-active' },
    { sel: '.da-tabs', key: 'da-tabs', active: 'button.active' },
    { sel: '.ml-scope-seg', key: 'ml-scope', active: 'button.active' },
    { sel: '.ml-tabs', key: 'ml-tabs', active: 'button.active, .btn.active' },
    { sel: '.segmented', key: 'photo-view', active: 'button.active' },
    { sel: '.auth-tabs', key: 'auth-tabs', active: 'button.is-active' },
    { sel: '.mr-drawer-tabs', key: 'mr-tabs', active: 'button.active' },
    { sel: '#navigation', key: 'sidebar-nav', active: 'a.active' },
  ];

  function measureRelativeRect(container, target) {
    const cRect = container.getBoundingClientRect();
    const tRect = target.getBoundingClientRect();
    return {
      left: tRect.left - cRect.left + container.scrollLeft,
      top: tRect.top - cRect.top + container.scrollTop,
      width: tRect.width,
      height: tRect.height,
    };
  }

  function syncSingleTabLens(container, cacheKey, activeSelector, opts = {}) {
    if (!container || !container.isConnected) return;
    const active = container.querySelector(activeSelector);
    if (!active) return;

    container.classList.add('fg-lens-host');
    let lens = container.querySelector(':scope > .fg-tab-lens');
    if (!lens) {
      lens = document.createElement('span');
      lens.className = 'fg-tab-lens';
      lens.setAttribute('aria-hidden', 'true');
      container.prepend(lens);
    }

    const toRect = measureRelativeRect(container, active);
    if (toRect.width <= 0 || toRect.height <= 0) return;

    const prevRect = lensRectCache.get(cacheKey);
    lens.getAnimations().forEach((a) => a.cancel());
    lens.style.width = `${toRect.width.toFixed(1)}px`;
    lens.style.height = `${toRect.height.toFixed(1)}px`;
    lens.style.transform = `translate3d(${toRect.left.toFixed(1)}px, ${toRect.top.toFixed(1)}px, 0)`;
    lens.classList.add('is-ready');
    container.classList.add('fg-lens-ready');

    if (!opts.instant && prevRect && !prefersReducedMotion() && typeof lens.animate === 'function') {
      const dx = prevRect.left - toRect.left;
      const dy = prevRect.top - toRect.top;
      const sx = toRect.width > 0 ? prevRect.width / toRect.width : 1;
      const sy = toRect.height > 0 ? prevRect.height / toRect.height : 1;
      if (Math.abs(dx) > 1 || Math.abs(dy) > 1 || Math.abs(sx - 1) > 0.02) {
        const duration = cacheKey === 'sidebar-nav' ? 240 : 250;
        const samples = sampleSpringProgress(430, 34, 1, duration, 18);
        const frames = samples.map((p) => {
          const inv = 1 - p;
          const x = (toRect.left + dx * inv).toFixed(2);
          const y = (toRect.top + dy * inv).toFixed(2);
          const csx = (1 + (sx - 1) * inv).toFixed(4);
          const csy = (1 + (sy - 1) * inv).toFixed(4);
          return { transform: `translate3d(${x}px, ${y}px, 0) scale(${csx}, ${csy})` };
        });
        lens.animate(frames, { duration, easing: 'linear', fill: 'none' });
      }
    }

    lensRectCache.set(cacheKey, toRect);
  }

  function syncAllTabLenses(root = document, opts = {}) {
    for (const cfg of TAB_CONTAINERS) {
      const nodes = root === document
        ? document.querySelectorAll(cfg.sel)
        : (root.matches?.(cfg.sel) ? [root] : root.querySelectorAll(cfg.sel));
      nodes.forEach((el, idx) => {
        const key = idx === 0 ? cfg.key : `${cfg.key}-${idx}`;
        syncSingleTabLens(el, key, cfg.active, opts);
      });
    }
  }

  /* ================= 4. NumberFlow-Style Vertical Digit Roller ================= */
  const numberCache = new Map();

  function parseNumericValue(text) {
    const m = String(text || '').replace(/,/g, '').match(/-?\d+(?:\.\d+)?/);
    return m ? Number(m[0]) : NaN;
  }

  function buildDigitSequence(fromChar, toChar, direction) {
    const fromD = /\d/.test(fromChar) ? Number(fromChar) : null;
    const toD = Number(toChar);
    if (fromD === null || fromD === toD) return [String(toD)];
    const seq = [String(fromD)];
    let cur = fromD;
    const step = direction >= 0 ? 1 : -1;
    // Cap travel to 4 intermediate steps so transitions stay subtle and crisp
    let rawSteps = direction >= 0 ? (toD - fromD + 10) % 10 : (fromD - toD + 10) % 10;
    if (rawSteps <= 4) {
      for (let i = 0; i < rawSteps; i += 1) {
        cur = (cur + step + 10) % 10;
        seq.push(String(cur));
      }
    } else {
      const mid1 = (fromD + step + 10) % 10;
      const mid2 = (toD - step + 10) % 10;
      if (mid1 !== fromD && mid1 !== toD) seq.push(String(mid1));
      if (mid2 !== mid1 && mid2 !== toD) seq.push(String(mid2));
      seq.push(String(toD));
    }
    return seq;
  }

  function rollNumber(el, nextText, opts = {}) {
    if (!el || !el.isConnected) return;
    const targetStr = String(nextText ?? '');
    const key = opts.key || el.dataset.fgNumKey || el.id || '';
    const prevStr = opts.from != null
      ? String(opts.from)
      : (key && numberCache.has(key) ? numberCache.get(key) : (el.dataset.fgNumVal || ''));

    if (key) numberCache.set(key, targetStr);
    el.dataset.fgNumVal = targetStr;

    // Skip animation on first paint unless explicitly requested, or if reduced motion or unchanged
    if (prefersReducedMotion() || !prevStr || prevStr === targetStr || typeof el.animate !== 'function') {
      el.textContent = targetStr;
      return;
    }

    const prevNum = parseNumericValue(prevStr);
    const nextNum = parseNumericValue(targetStr);
    const direction = Number.isFinite(prevNum) && Number.isFinite(nextNum)
      ? (nextNum >= prevNum ? 1 : -1)
      : 1;

    // Optional restrained semantic tint flash
    if (opts.flash && Number.isFinite(prevNum) && Number.isFinite(nextNum) && prevNum !== nextNum) {
      const upGood = opts.invertFlash ? nextNum < prevNum : nextNum > prevNum;
      el.classList.remove('fg-num-up', 'fg-num-down');
      void el.offsetWidth;
      el.classList.add(upGood ? 'fg-num-up' : 'fg-num-down');
    }

    // Align previous string from right so unit digits match cleanly
    const prevChars = [...prevStr];
    const nextChars = [...targetStr];
    const diffLen = nextChars.length - prevChars.length;

    const wrap = document.createElement('span');
    wrap.className = 'fg-nf-wrap';
    const anims = [];
    const duration = opts.duration || 380;
    let digitOrder = 0;

    nextChars.forEach((ch, idx) => {
      const prevIdx = idx - diffLen;
      const oldCh = prevIdx >= 0 && prevIdx < prevChars.length ? prevChars[prevIdx] : '';

      if (!/\d/.test(ch) || ch === oldCh) {
        wrap.appendChild(document.createTextNode(ch));
        return;
      }

      const seq = buildDigitSequence(oldCh, ch, direction);
      if (seq.length <= 1) {
        wrap.appendChild(document.createTextNode(ch));
        return;
      }

      const col = document.createElement('span');
      col.className = 'fg-nf-col';
      const tape = document.createElement('span');
      tape.className = 'fg-nf-tape';

      const goingUp = direction >= 0;
      const ordered = goingUp ? seq : [...seq].reverse();
      ordered.forEach((d) => {
        const sp = document.createElement('span');
        sp.className = 'fg-nf-digit';
        sp.textContent = d;
        tape.appendChild(sp);
      });
      col.appendChild(tape);
      wrap.appendChild(col);

      const total = ordered.length;
      const startPct = goingUp ? 0 : -((total - 1) * 100 / total);
      const endPct = goingUp ? -((total - 1) * 100 / total) : 0;
      const delay = Math.min(70, digitOrder * 18);
      digitOrder += 1;

      const anim = tape.animate(
        [
          { transform: `translate3d(0, ${startPct.toFixed(3)}%, 0)` },
          { transform: `translate3d(0, ${endPct.toFixed(3)}%, 0)` },
        ],
        {
          duration,
          delay,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          fill: 'forwards',
        },
      );
      anims.push(anim);
    });

    if (!anims.length) {
      el.textContent = targetStr;
      return;
    }

    const token = String((Number(el.dataset.fgRollSeq || 0) + 1));
    el.dataset.fgRollSeq = token;
    el.textContent = '';
    el.appendChild(wrap);

    Promise.all(anims.map((a) => a.finished.catch(() => {}))).then(() => {
      if (el.isConnected && el.dataset.fgRollSeq === token) {
        el.textContent = targetStr;
      }
    });
  }

  function rollNumberFromValue(el, fromVal, toVal, formatter, opts = {}) {
    const start = Number(fromVal);
    const end = Number(toVal);
    const format = typeof formatter === 'function' ? formatter : (v) => String(v);
    if (!Number.isFinite(end)) {
      if (el) el.textContent = format(toVal);
      return;
    }
    const fromText = Number.isFinite(start) ? format(start) : '';
    const toText = format(end);
    rollNumber(el, toText, { ...opts, from: fromText });
  }

  function buildZeroStartText(targetStr) {
    const slashIdx = targetStr.indexOf('/');
    if (slashIdx > 0) {
      const left = targetStr.slice(0, slashIdx).replace(/\d/g, '0');
      return left + targetStr.slice(slashIdx);
    }
    return targetStr.replace(/\d/g, '0');
  }

  function animateSvgRing(circleEl, targetOffset, duration = 520, opts = {}) {
    if (!circleEl || !circleEl.isConnected) return;
    const key = circleEl.dataset.fgRingKey || '';
    const hasPrev = key && numberCache.has(`ring:${key}`);
    const prev = hasPrev
      ? Number(numberCache.get(`ring:${key}`))
      : (opts.enterFrom != null ? Number(opts.enterFrom) : NaN);
    if (key) numberCache.set(`ring:${key}`, String(targetOffset));

    if (prefersReducedMotion() || !Number.isFinite(prev) || Math.abs(prev - targetOffset) < 0.5) {
      circleEl.setAttribute('stroke-dashoffset', String(targetOffset));
      return;
    }
    const t0 = performance.now();
    const step = (now) => {
      if (!circleEl.isConnected) return;
      const p = Math.min(1, (now - t0) / duration);
      const eased = curves.out(p);
      const cur = prev + (targetOffset - prev) * eased;
      circleEl.setAttribute('stroke-dashoffset', cur.toFixed(2));
      if (p < 1) window.requestAnimationFrame(step);
    };
    window.requestAnimationFrame(step);
  }

  function scanAndRollNumbers(root = document) {
    const nodes = root.querySelectorAll('[data-fg-num-key]');
    nodes.forEach((el) => {
      const key = el.dataset.fgNumKey;
      const val = el.dataset.fgNumTarget ?? el.textContent.trim();
      const flash = el.dataset.fgNumFlash === '1';
      const invertFlash = el.dataset.fgNumInvert === '1';
      const rollEnter = el.dataset.fgRollEnter === '1';
      if (key) {
        const hadPrev = numberCache.has(key);
        const numericVal = parseNumericValue(val);
        if (!hadPrev && rollEnter && Number.isFinite(numericVal) && numericVal > 0) {
          const fromZero = buildZeroStartText(val);
          if (fromZero !== val) {
            rollNumber(el, val, { key, from: fromZero, duration: 500, flash: false });
            return;
          }
        }
        rollNumber(el, val, { key, flash, invertFlash });
      }
    });
    root.querySelectorAll('[data-fg-ring-key][data-fg-ring-target]').forEach((ringEl) => {
      const target = Number(ringEl.dataset.fgRingTarget);
      if (Number.isFinite(target)) {
        const dashTotal = Number(ringEl.getAttribute('stroke-dasharray')) || 263.89;
        animateSvgRing(ringEl, target, 540, { enterFrom: dashTotal });
      }
    });
  }

  /* ================= 5. Stateful Async Button Feedback ================= */
  const CHECK_SVG =
    '<svg class="fg-check-svg" viewBox="0 0 24 24" aria-hidden="true">' +
    '<path class="fg-check-path" d="m5 12.5 4.2 4.2L19 7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' +
    '</svg>';

  const buttonTimers = new WeakMap();
  const buttonOriginals = new WeakMap();

  function setButtonState(btn, state, label = '') {
    if (!btn || !btn.isConnected) return;
    const prevTimer = buttonTimers.get(btn);
    if (prevTimer) {
      clearTimeout(prevTimer);
      buttonTimers.delete(btn);
    }

    if (!buttonOriginals.has(btn)) {
      buttonOriginals.set(btn, { html: btn.innerHTML, width: btn.getBoundingClientRect().width });
    }
    const orig = buttonOriginals.get(btn);

    btn.classList.remove('fg-btn-loading', 'fg-btn-success', 'fg-btn-error');

    if (state === 'idle') {
      btn.innerHTML = orig.html;
      btn.style.minWidth = '';
      btn.disabled = false;
      buttonOriginals.delete(btn);
      return;
    }

    if (orig.width > 0) {
      btn.style.minWidth = `${Math.ceil(orig.width)}px`;
    }

    if (state === 'loading') {
      btn.disabled = true;
      btn.classList.add('fg-btn-loading');
      btn.innerHTML = `<span class="fg-btn-spinner" aria-hidden="true"></span><span>${label || '处理中…'}</span>`;
      return;
    }

    if (state === 'success') {
      btn.disabled = false;
      btn.classList.add('fg-btn-success');
      btn.innerHTML = `${CHECK_SVG}<span>${label || '已完成'}</span>`;
      const timer = setTimeout(() => {
        if (btn.isConnected) setButtonState(btn, 'idle');
      }, 950);
      buttonTimers.set(btn, timer);
      return;
    }

    if (state === 'error') {
      btn.disabled = false;
      btn.innerHTML = orig.html;
      btn.style.minWidth = '';
      void btn.offsetWidth;
      btn.classList.add('fg-btn-error');
      const timer = setTimeout(() => {
        btn.classList.remove('fg-btn-error');
        buttonOriginals.delete(btn);
      }, 420);
      buttonTimers.set(btn, timer);
    }
  }

  /* ================= 6. 0.8s Hold-to-Confirm Destructive Actions ================= */
  const HOLD_DEFAULT_MS = 800;
  let activeHold = null;

  function ensureHoldFill(btn) {
    let fill = btn.querySelector(':scope > .fg-hold-fill');
    if (!fill) {
      fill = document.createElement('span');
      fill.className = 'fg-hold-fill';
      fill.setAttribute('aria-hidden', 'true');
      btn.prepend(fill);
    }
    return fill;
  }

  function cancelHold(showHint = false) {
    if (!activeHold) return;
    const { btn, fill, timer, anim, startedAt, duration } = activeHold;
    clearTimeout(timer);
    activeHold = null;

    const elapsed = performance.now() - startedAt;
    if (anim) {
      const currentProgress = Math.min(1, elapsed / duration);
      anim.cancel();
      if (!prefersReducedMotion() && fill && fill.isConnected && typeof fill.animate === 'function') {
        fill.animate(
          [
            { transform: `scaleX(${currentProgress.toFixed(3)})` },
            { transform: 'scaleX(0)' },
          ],
          { duration: 170, easing: 'cubic-bezier(0.22, 1, 0.36, 1)', fill: 'forwards' },
        );
      } else if (fill) {
        fill.style.transform = 'scaleX(0)';
      }
    }

    if (btn && btn.isConnected) {
      btn.removeAttribute('data-hold-state');
      if (showHint && elapsed < duration - 40) {
        btn.setAttribute('data-hold-state', 'hint');
        btn.dataset.holdSuppressClick = '1';
        setTimeout(() => {
          if (btn.isConnected) {
            btn.removeAttribute('data-hold-state');
            delete btn.dataset.holdSuppressClick;
          }
        }, 380);
        if (typeof window.toast === 'function') {
          const hint = btn.dataset.holdHint || '高危操作：请长按 0.8 秒确认执行';
          window.toast(hint);
        }
      }
    }
  }

  function startHold(btn) {
    if (!btn || btn.disabled) return;
    cancelHold(false);
    const duration = Math.max(300, Number(btn.dataset.holdConfirm) || HOLD_DEFAULT_MS);
    const fill = ensureHoldFill(btn);
    btn.setAttribute('data-hold-state', 'holding');

    let anim = null;
    if (typeof fill.animate === 'function') {
      fill.getAnimations().forEach((a) => a.cancel());
      anim = fill.animate(
        [{ transform: 'scaleX(0)' }, { transform: 'scaleX(1)' }],
        { duration: prefersReducedMotion() ? 20 : duration, easing: 'linear', fill: 'forwards' },
      );
    }

    const timer = setTimeout(() => {
      const current = activeHold;
      activeHold = null;
      if (!btn.isConnected || btn.disabled) return;
      btn.setAttribute('data-hold-state', 'done');
      btn.dataset.holdArmed = '1';

      if (navigator.vibrate) {
        try { navigator.vibrate(18); } catch (_) { /* noop */ }
      }

      btn.dispatchEvent(new CustomEvent('fg:hold-confirmed', { bubbles: true }));
      // Trigger native click so existing click delegation runs seamlessly
      btn.click();

      setTimeout(() => {
        if (btn.isConnected) {
          btn.removeAttribute('data-hold-state');
          if (current?.fill && typeof current.fill.animate === 'function') {
            current.fill.animate(
              [{ transform: 'scaleX(1)', opacity: 1 }, { transform: 'scaleX(1)', opacity: 0 }],
              { duration: 220, easing: 'ease-out', fill: 'none' },
            );
            current.fill.style.transform = 'scaleX(0)';
          }
        }
      }, 220);
    }, duration);

    activeHold = { btn, fill, timer, anim, startedAt: performance.now(), duration };
  }

  document.addEventListener('pointerdown', (ev) => {
    if (ev.button && ev.button !== 0) return;
    const btn = ev.target.closest?.('[data-hold-confirm]');
    if (!btn || btn.disabled) return;
    startHold(btn);
  }, { passive: true });

  document.addEventListener('pointerup', () => {
    if (activeHold) cancelHold(true);
  }, { passive: true });

  document.addEventListener('pointercancel', () => cancelHold(false), { passive: true });
  document.addEventListener('pointerleave', (ev) => {
    if (activeHold && ev.target === activeHold.btn) cancelHold(false);
  }, true);
  window.addEventListener('blur', () => cancelHold(false), { passive: true });

  // Keyboard accessibility: hold Space or Enter for 0.8s
  document.addEventListener('keydown', (ev) => {
    if (ev.repeat || (ev.key !== 'Enter' && ev.key !== ' ')) return;
    const btn = ev.target.closest?.('[data-hold-confirm]');
    if (!btn || btn.disabled) return;
    ev.preventDefault();
    startHold(btn);
  });

  document.addEventListener('keyup', (ev) => {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    if (activeHold) cancelHold(true);
  });

  // Intercept accidental short clicks on hold-confirm buttons in capture phase
  document.addEventListener('click', (ev) => {
    const btn = ev.target.closest?.('[data-hold-confirm]');
    if (!btn || btn.disabled) return;
    if (btn.dataset.holdArmed === '1') {
      delete btn.dataset.holdArmed;
      return;
    }
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (btn.dataset.holdSuppressClick !== '1') {
      btn.setAttribute('data-hold-state', 'hint');
      setTimeout(() => {
        if (btn.isConnected) btn.removeAttribute('data-hold-state');
      }, 360);
      if (typeof window.toast === 'function') {
        window.toast(btn.dataset.holdHint || '高危操作：请长按 0.8 秒确认执行');
      }
    }
  }, true);

  /* ================= 7. Route Progress Bar, Native Dialog & Mobile Scrim ================= */
  let routeProgressTimer = null;

  function ensureRouteProgressBar() {
    let bar = document.getElementById('fg-route-progress');
    if (!bar) {
      bar = document.createElement('div');
      bar.id = 'fg-route-progress';
      bar.setAttribute('aria-hidden', 'true');
      document.body.appendChild(bar);
    }
    return bar;
  }

  function startRouteProgress() {
    clearTimeout(routeProgressTimer);
    const bar = ensureRouteProgressBar();
    bar.classList.remove('is-finishing');
    // Delay 130ms so fast local API fetches never flash a bar
    routeProgressTimer = setTimeout(() => {
      bar.classList.add('is-loading');
    }, 130);
  }

  function endRouteProgress() {
    clearTimeout(routeProgressTimer);
    const bar = document.getElementById('fg-route-progress');
    if (!bar) return;
    if (bar.classList.contains('is-loading')) {
      bar.classList.remove('is-loading');
      bar.classList.add('is-finishing');
      setTimeout(() => bar.classList.remove('is-finishing'), 280);
    }
  }

  function triggerPageEnter(mainEl) {
    if (!mainEl || prefersReducedMotion()) return;
    const direct = [...mainEl.children].filter((el) => el.nodeType === 1 && !el.classList.contains('loading'));
    const bands = direct.length === 1 && direct[0].children.length >= 2
      ? [...direct[0].children].filter((el) => el.nodeType === 1)
      : direct;

    if (bands.length >= 2 && typeof bands[0].animate === 'function') {
      bands.slice(0, 6).forEach((el, idx) => {
        el.animate(
          [
            { opacity: 0, transform: 'translate3d(0, 10px, 0)' },
            { opacity: 1, transform: 'translate3d(0, 0, 0)' },
          ],
          {
            duration: 270,
            delay: idx * 40,
            easing: 'cubic-bezier(0.16, 1, 0.3, 1)',
            fill: 'backwards',
          },
        );
      });
      return;
    }

    mainEl.classList.remove('fg-page-enter');
    void mainEl.offsetWidth;
    mainEl.classList.add('fg-page-enter');
  }

  function closeDialogAnimated(dialogEl) {
    if (!dialogEl || !dialogEl.open) return;
    if (prefersReducedMotion()) {
      dialogEl.close();
      return;
    }
    if (dialogEl.classList.contains('is-closing')) return;
    dialogEl.classList.add('is-closing');
    setTimeout(() => {
      dialogEl.classList.remove('is-closing');
      if (dialogEl.open) dialogEl.close();
    }, 135);
  }

  function setupMobileSidebarScrim() {
    const sidebar = document.getElementById('sidebar');
    const toggle = document.getElementById('menu-toggle');
    if (!sidebar || !toggle) return;

    let scrim = document.getElementById('fg-sidebar-scrim');
    if (!scrim) {
      scrim = document.createElement('div');
      scrim.id = 'fg-sidebar-scrim';
      scrim.setAttribute('aria-hidden', 'true');
      document.body.appendChild(scrim);
    }

    const syncScrim = () => {
      const open = sidebar.classList.contains('open');
      scrim.classList.toggle('is-open', open);
    };

    scrim.addEventListener('click', () => {
      sidebar.classList.remove('open');
      toggle.setAttribute('aria-expanded', 'false');
      syncScrim();
    });

    const mo = new MutationObserver(syncScrim);
    mo.observe(sidebar, { attributes: true, attributeFilter: ['class'] });
    syncScrim();
  }

  /* ================= 8. Staggered List Entrance (Capped) ================= */
  function staggerEnter(elements, maxItems = 6, stepMs = 32) {
    if (prefersReducedMotion() || !elements) return;
    const list = [...elements].slice(0, maxItems);
    list.forEach((el, idx) => {
      if (!el || typeof el.animate !== 'function') return;
      el.animate(
        [
          { opacity: 0, transform: 'translate3d(0, 7px, 0)' },
          { opacity: 1, transform: 'translate3d(0, 0, 0)' },
        ],
        {
          duration: 210,
          delay: idx * stepMs,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          fill: 'backwards',
        },
      );
    });
  }

  /* ================= 9. Smooth <details> Disclosure ================= */
  function bindSmoothDetails(root = document) {
    if (prefersReducedMotion()) return;
    root.querySelectorAll('details:not([data-fg-details-bound])').forEach((det) => {
      det.dataset.fgDetailsBound = '1';
      const summary = det.querySelector(':scope > summary');
      if (!summary) return;
      det.addEventListener('toggle', () => {
        if (!det.open) return;
        const body = summary.nextElementSibling;
        if (body && typeof body.animate === 'function') {
          body.animate(
            [
              { opacity: 0, transform: 'translate3d(0, -4px, 0)' },
              { opacity: 1, transform: 'translate3d(0, 0, 0)' },
            ],
            { duration: 180, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
          );
        }
      });
    });
  }

  /* ================= 10. Auto Lifecycle Hooks ================= */
  let resizeLensTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeLensTimer);
    resizeLensTimer = setTimeout(() => syncAllTabLenses(document), 100);
  }, { passive: true });

  document.addEventListener('DOMContentLoaded', () => {
    setupMobileSidebarScrim();
    requestAnimationFrame(() => {
      syncAllTabLenses(document);
      bindSmoothDetails(document);
    });
  });

  window.fgMotion = {
    prefersReducedMotion,
    bezier,
    curves,
    sampleSpringProgress,
    animateFlipSpring,
    syncTabLens: syncSingleTabLens,
    syncAllTabLenses,
    rollNumber,
    rollNumberFromValue,
    scanAndRollNumbers,
    animateSvgRing,
    setButtonState,
    startRouteProgress,
    endRouteProgress,
    triggerPageEnter,
    closeDialogAnimated,
    staggerEnter,
    bindSmoothDetails,
  };
})();
