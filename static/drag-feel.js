/* ==========================================================================
 * FieldGuardian Phase 2 Drag & Gesture Feel Engine (drag-feel.js)
 * Zero dependencies, 100% CSP-safe (style-src 'self' / script-src 'self'),
 * honors prefers-reduced-motion, mouse + touch + keyboard accessible.
 *
 * Modules:
 *   1. makeSortable()     — dnd-kit-style Pointer + Keyboard + FLIP sortable list
 *   2. enhanceDropzone()  — Flicker-free magnetic file dropzone + settle pulse
 *   3. bindCompareSlots() — Pointer drag-to-swap & chip-to-slot drop (#calendar)
 *   4. bindSwipeDrawer()  — Velocity + distance swipe-to-dismiss for drawers
 * ========================================================================== */
(() => {
  'use strict';

  const GRIP_SVG =
    '<svg viewBox="0 0 16 16" aria-hidden="true">' +
    '<circle cx="5.5" cy="3.5" r="1.2" fill="currentColor" stroke="none"/>' +
    '<circle cx="10.5" cy="3.5" r="1.2" fill="currentColor" stroke="none"/>' +
    '<circle cx="5.5" cy="8" r="1.2" fill="currentColor" stroke="none"/>' +
    '<circle cx="10.5" cy="8" r="1.2" fill="currentColor" stroke="none"/>' +
    '<circle cx="5.5" cy="12.5" r="1.2" fill="currentColor" stroke="none"/>' +
    '<circle cx="10.5" cy="12.5" r="1.2" fill="currentColor" stroke="none"/>' +
    '</svg>';

  function prefersReducedMotion() {
    return Boolean(window.fgMotion?.prefersReducedMotion?.());
  }

  function announce(message) {
    let live = document.getElementById('fg-drag-live');
    if (!live) {
      live = document.createElement('div');
      live.id = 'fg-drag-live';
      live.setAttribute('aria-live', 'polite');
      live.setAttribute('role', 'status');
      document.body.appendChild(live);
    }
    live.textContent = '';
    requestAnimationFrame(() => {
      live.textContent = message;
    });
  }

  function flipSiblings(siblings, beforeMap) {
    if (prefersReducedMotion()) return;
    siblings.forEach((el) => {
      const before = beforeMap.get(el);
      if (!before) return;
      const after = el.getBoundingClientRect();
      if (window.fgMotion?.animateFlipSpring) {
        window.fgMotion.animateFlipSpring(el, before, after, {
          stiffness: 420,
          damping: 33,
          duration: 240,
        });
      }
    });
  }

  /* ================= 1. Pointer + Keyboard + FLIP Sortable ================= */
  function makeSortable(container, opts = {}) {
    if (!container || container.dataset.fgSortableBound === '1') return;
    container.dataset.fgSortableBound = '1';
    container.classList.add('fg-sortable-list');

    const itemSelector = opts.itemSelector || '.fg-sortable-item';
    const handleSelector = opts.handleSelector || '.fg-drag-handle';
    const canDrag = typeof opts.canDrag === 'function' ? opts.canDrag : () => true;
    const onReorder = typeof opts.onReorder === 'function' ? opts.onReorder : () => {};

    const getItems = () => [...container.querySelectorAll(`:scope > ${itemSelector}`)];

    // Keyboard reordering on drag handles (ArrowUp / ArrowDown)
    container.addEventListener('keydown', (ev) => {
      if (ev.key !== 'ArrowUp' && ev.key !== 'ArrowDown') return;
      const handle = ev.target.closest?.(handleSelector);
      if (!handle) return;
      const item = handle.closest(itemSelector);
      if (!item || !canDrag(item)) return;

      const items = getItems();
      const fromIdx = items.indexOf(item);
      if (fromIdx < 0) return;
      const delta = ev.key === 'ArrowUp' ? -1 : 1;
      const toIdx = fromIdx + delta;
      if (toIdx < 0 || toIdx >= items.length) return;
      if (!canDrag(items[toIdx])) return;

      ev.preventDefault();
      const beforeMap = new Map(items.map((el) => [el, el.getBoundingClientRect()]));
      const target = items[toIdx];
      if (delta < 0) container.insertBefore(item, target);
      else container.insertBefore(item, target.nextSibling);

      flipSiblings(items, beforeMap);
      onReorder(fromIdx, toIdx);
      const nextHandle = getItems()[toIdx]?.querySelector(handleSelector);
      if (nextHandle) nextHandle.focus();
      announce(`已将第 ${fromIdx + 1} 项调整至第 ${toIdx + 1} 位`);
    });

    // Pointer drag sorting (mouse + touch + pen)
    container.addEventListener('pointerdown', (startEv) => {
      if (startEv.button && startEv.button !== 0) return;
      const handle = startEv.target.closest?.(handleSelector);
      if (!handle) return;
      const item = handle.closest(itemSelector);
      if (!item || !canDrag(item)) return;

      const initialItems = getItems();
      const startIndex = initialItems.indexOf(item);
      if (startIndex < 0) return;

      startEv.preventDefault();
      const pointerId = startEv.pointerId;
      let started = false;
      let curIndex = startIndex;
      let originY = startEv.clientY;
      let currentDy = 0;

      try { handle.setPointerCapture(pointerId); } catch (_) { /* noop */ }

      const onMove = (ev) => {
        if (ev.pointerId !== pointerId) return;
        const rawDy = ev.clientY - originY;
        if (!started) {
          if (Math.abs(rawDy) < 4) return;
          started = true;
          item.classList.add('is-dragging');
        }

        currentDy = ev.clientY - originY;
        item.style.transform = `translate3d(0, ${currentDy.toFixed(1)}px, 0) scale(1.016)`;

        const items = getItems();
        const itemRect = item.getBoundingClientRect();
        const itemCenterY = itemRect.top + itemRect.height / 2;

        // Check swap with previous sibling
        if (curIndex > 0) {
          const prev = items[curIndex - 1];
          if (prev && canDrag(prev)) {
            const pRect = prev.getBoundingClientRect();
            if (itemCenterY < pRect.top + pRect.height * 0.55) {
              const beforeMap = new Map(items.filter((x) => x !== item).map((x) => [x, x.getBoundingClientRect()]));
              const oldTop = item.getBoundingClientRect().top;
              container.insertBefore(item, prev);
              const newTop = item.getBoundingClientRect().top;
              originY += (newTop - oldTop);
              currentDy = ev.clientY - originY;
              item.style.transform = `translate3d(0, ${currentDy.toFixed(1)}px, 0) scale(1.016)`;
              curIndex -= 1;
              flipSiblings(items.filter((x) => x !== item), beforeMap);
              return;
            }
          }
        }

        // Check swap with next sibling
        if (curIndex < items.length - 1) {
          const next = items[curIndex + 1];
          if (next && canDrag(next)) {
            const nRect = next.getBoundingClientRect();
            if (itemCenterY > nRect.top + nRect.height * 0.45) {
              const beforeMap = new Map(items.filter((x) => x !== item).map((x) => [x, x.getBoundingClientRect()]));
              const oldTop = item.getBoundingClientRect().top;
              container.insertBefore(item, next.nextSibling);
              const newTop = item.getBoundingClientRect().top;
              originY += (newTop - oldTop);
              currentDy = ev.clientY - originY;
              item.style.transform = `translate3d(0, ${currentDy.toFixed(1)}px, 0) scale(1.016)`;
              curIndex += 1;
              flipSiblings(items.filter((x) => x !== item), beforeMap);
            }
          }
        }
      };

      const finish = (ev) => {
        if (ev && ev.pointerId !== pointerId) return;
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', finish);
        window.removeEventListener('pointercancel', finish);
        try { handle.releasePointerCapture(pointerId); } catch (_) { /* noop */ }

        if (!started) return;

        const settleDy = currentDy;
        item.classList.remove('is-dragging');
        item.style.transform = '';

        const committed = curIndex !== startIndex;
        if (!prefersReducedMotion() && Math.abs(settleDy) > 1 && typeof item.animate === 'function') {
          const samples = window.fgMotion?.sampleSpringProgress
            ? window.fgMotion.sampleSpringProgress(430, 32, 1, 240, 16)
            : [0, 0.4, 0.8, 0.96, 1];
          const frames = samples.map((p) => {
            const inv = 1 - p;
            const ty = (settleDy * inv).toFixed(2);
            const sc = (1 + 0.016 * inv).toFixed(4);
            return { transform: `translate3d(0, ${ty}px, 0) scale(${sc})` };
          });
          item.animate(frames, { duration: 240, easing: 'linear', fill: 'none' });
        }

        if (committed) {
          onReorder(startIndex, curIndex);
          announce(`已将第 ${startIndex + 1} 项调整至第 ${curIndex + 1} 位`);
        }
      };

      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', finish);
      window.addEventListener('pointercancel', finish);
    });
  }

  /* ================= 2. Magnetic File Dropzone ================= */
  function enhanceDropzone(el, opts = {}) {
    if (!el || el.dataset.fgDropzoneBound === '1') return;
    el.dataset.fgDropzoneBound = '1';
    let depth = 0;

    const onDropFiles = typeof opts.onDropFiles === 'function' ? opts.onDropFiles : null;

    el.addEventListener('dragenter', (ev) => {
      ev.preventDefault();
      depth += 1;
      el.classList.add('fg-drop-active', 'dragging');
    });

    el.addEventListener('dragover', (ev) => {
      ev.preventDefault();
      if (!el.classList.contains('fg-drop-active')) {
        el.classList.add('fg-drop-active', 'dragging');
      }
    });

    el.addEventListener('dragleave', () => {
      depth = Math.max(0, depth - 1);
      if (depth === 0) {
        el.classList.remove('fg-drop-active', 'dragging');
      }
    });

    el.addEventListener('drop', (ev) => {
      ev.preventDefault();
      depth = 0;
      el.classList.remove('fg-drop-active', 'dragging');
      if (!prefersReducedMotion()) {
        el.classList.remove('fg-drop-settled');
        void el.offsetWidth;
        el.classList.add('fg-drop-settled');
        setTimeout(() => el.classList.remove('fg-drop-settled'), 320);
      }
      if (onDropFiles && ev.dataTransfer?.files?.length) {
        onDropFiles(ev.dataTransfer.files);
      }
    });
  }

  /* ================= 3. Disease Compare Drag-Swap & Chip-to-Slot ================= */
  function bindCompareSlots(root, opts = {}) {
    if (!root || root.dataset.fgCompareBound === '1') return;
    root.dataset.fgCompareBound = '1';

    const onSwap = typeof opts.onSwap === 'function' ? opts.onSwap : () => {};
    const onAssign = typeof opts.onAssign === 'function' ? opts.onAssign : () => {};

    function findSlotAtPoint(x, y) {
      const slots = [...root.querySelectorAll('[data-compare-slot]')];
      for (const s of slots) {
        const r = s.getBoundingClientRect();
        if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) {
          return s;
        }
      }
      return null;
    }

    function clearTargets() {
      root.querySelectorAll('.fg-slot-target').forEach((el) => el.classList.remove('fg-slot-target'));
    }

    root.addEventListener('pointerdown', (startEv) => {
      if (startEv.button && startEv.button !== 0) return;
      const chip = startEv.target.closest?.('[data-drag-disease]');
      const slotHandle = startEv.target.closest?.('[data-compare-handle]');
      if (!chip && !slotHandle) return;

      const sourceSlot = slotHandle ? slotHandle.closest('[data-compare-slot]') : null;
      const labelText = chip
        ? (chip.dataset.dragLabel || chip.textContent.trim())
        : (sourceSlot?.dataset.compareLabel || '病害槽位');
      const diseaseId = chip ? chip.dataset.dragDisease : (sourceSlot?.dataset.compareDisease || '');
      if (!diseaseId) return;

      const startX = startEv.clientX;
      const startY = startEv.clientY;
      const pointerId = startEv.pointerId;
      let started = false;
      let ghost = null;
      let activeTarget = null;

      const captureTarget = chip || slotHandle;
      try { captureTarget.setPointerCapture(pointerId); } catch (_) { /* noop */ }

      const onMove = (ev) => {
        if (ev.pointerId !== pointerId) return;
        const dist = Math.hypot(ev.clientX - startX, ev.clientY - startY);
        if (!started) {
          if (dist < 6) return;
          started = true;
          if (chip) chip.classList.add('is-picked');
          if (sourceSlot) sourceSlot.classList.add('fg-slot-dragging');
          ghost = document.createElement('div');
          ghost.className = 'fg-drag-ghost';
          ghost.textContent = labelText;
          document.body.appendChild(ghost);
        }

        if (ghost) {
          ghost.style.transform = `translate3d(${(ev.clientX + 12).toFixed(1)}px, ${(ev.clientY - 18).toFixed(1)}px, 0)`;
        }

        const hit = findSlotAtPoint(ev.clientX, ev.clientY);
        const validHit = hit && hit !== sourceSlot ? hit : null;
        if (validHit !== activeTarget) {
          clearTargets();
          activeTarget = validHit;
          if (activeTarget) activeTarget.classList.add('fg-slot-target');
        }
      };

      const finish = (ev) => {
        if (ev && ev.pointerId !== pointerId) return;
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', finish);
        window.removeEventListener('pointercancel', finish);
        try { captureTarget.releasePointerCapture(pointerId); } catch (_) { /* noop */ }

        if (ghost) ghost.remove();
        if (chip) chip.classList.remove('is-picked');
        if (sourceSlot) sourceSlot.classList.remove('fg-slot-dragging');
        clearTargets();

        if (!started) return;
        if (activeTarget) {
          const targetSide = activeTarget.dataset.compareSlot;
          if (sourceSlot) {
            onSwap();
          } else if (targetSide === 'left' || targetSide === 'right') {
            onAssign(targetSide, diseaseId);
          }
        }
      };

      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', finish);
      window.addEventListener('pointercancel', finish);
    });
  }

  /* ================= 4. Velocity Swipe-to-Dismiss Drawers ================= */
  const INTERACTIVE_SKIP = 'input, textarea, select, [contenteditable="true"], .table-wrap, .da-matrix-scroll, canvas, [data-no-swipe]';

  function bindSwipeDrawer(opts) {
    const {
      getDrawer,
      getBackdrop,
      direction = 'right', // 'right' (dismiss by swiping right) | 'left' (dismiss by swiping left)
      isOpen,
      onClose,
      mobileOnly = false,
    } = opts || {};

    if (typeof getDrawer !== 'function' || typeof onClose !== 'function') return;

    let session = null;

    document.addEventListener('pointerdown', (ev) => {
      // Only touch/pen gestures so desktop text selection is never disturbed
      if (ev.pointerType !== 'touch' && ev.pointerType !== 'pen') return;
      if (mobileOnly && window.innerWidth > 760) return;
      const drawer = getDrawer();
      if (!drawer || !drawer.isConnected) return;
      if (typeof isOpen === 'function' && !isOpen(drawer)) return;
      if (!drawer.contains(ev.target)) return;
      if (ev.target.closest?.(INTERACTIVE_SKIP)) return;

      session = {
        drawer,
        backdrop: typeof getBackdrop === 'function' ? getBackdrop() : null,
        pointerId: ev.pointerId,
        startX: ev.clientX,
        startY: ev.clientY,
        lastX: ev.clientX,
        lastTime: performance.now(),
        vx: 0,
        dx: 0,
        locked: false,
        aborted: false,
        width: Math.max(200, drawer.getBoundingClientRect().width),
      };
    }, { passive: true });

    document.addEventListener('pointermove', (ev) => {
      if (!session || ev.pointerId !== session.pointerId || session.aborted) return;
      const dx = ev.clientX - session.startX;
      const dy = ev.clientY - session.startY;

      if (!session.locked) {
        if (Math.hypot(dx, dy) < 10) return;
        const movingCloseDir = direction === 'right' ? dx > 0 : dx < 0;
        if (!movingCloseDir || Math.abs(dx) < Math.abs(dy) * 1.35) {
          session.aborted = true;
          return;
        }
        session.locked = true;
        session.drawer.classList.add('fg-swiping');
        if (session.backdrop) session.backdrop.classList.add('fg-swiping');
      }

      const now = performance.now();
      const dt = Math.max(1, now - session.lastTime);
      session.vx = (ev.clientX - session.lastX) / dt;
      session.lastX = ev.clientX;
      session.lastTime = now;

      const clampedDx = direction === 'right' ? Math.max(0, dx) : Math.min(0, dx);
      session.dx = clampedDx;
      session.drawer.style.transform = `translate3d(${clampedDx.toFixed(1)}px, 0, 0)`;

      if (session.backdrop) {
        const progress = Math.min(1, Math.abs(clampedDx) / session.width);
        session.backdrop.style.opacity = String(Math.max(0.12, 1 - progress * 0.82).toFixed(3));
      }
    }, { passive: true });

    const endSwipe = (ev) => {
      if (!session || (ev && ev.pointerId !== session.pointerId)) return;
      const s = session;
      session = null;
      if (!s.locked) return;

      s.drawer.classList.remove('fg-swiping');
      if (s.backdrop) s.backdrop.classList.remove('fg-swiping');

      const progress = Math.abs(s.dx) / s.width;
      const closingVelocity = direction === 'right' ? s.vx : -s.vx;
      const shouldClose = progress > 0.28 || closingVelocity > 0.45;

      // Clear inline overrides so CSS transition handles snap-back or close cleanly
      s.drawer.style.transform = '';
      if (s.backdrop) s.backdrop.style.opacity = '';

      if (shouldClose) {
        onClose();
      }
    };

    document.addEventListener('pointerup', endSwipe, { passive: true });
    document.addEventListener('pointercancel', endSwipe, { passive: true });
  }

  /* ================= 5. Global Drawer Swipe Auto-Bindings ================= */
  document.addEventListener('DOMContentLoaded', () => {
    // 1) AI Copilot Drawer (right -> swipe right to close)
    bindSwipeDrawer({
      getDrawer: () => document.getElementById('agent-drawer'),
      getBackdrop: () => document.getElementById('agent-backdrop'),
      direction: 'right',
      isOpen: (d) => d.classList.contains('is-open'),
      onClose: () => {
        if (typeof window.fgAgentOpen === 'function') window.fgAgentOpen(false);
        else document.getElementById('agent-close-btn')?.click();
      },
    });

    // 2) Model Registry Slide-Over Drawer (right -> swipe right to close)
    bindSwipeDrawer({
      getDrawer: () => document.querySelector('#mr-drawer-backdrop .mr-drawer'),
      getBackdrop: () => document.getElementById('mr-drawer-backdrop'),
      direction: 'right',
      isOpen: () => Boolean(document.getElementById('mr-drawer-backdrop')?.classList.contains('is-open')),
      onClose: () => document.getElementById('mr-drawer-close')?.click(),
    });

    // 3) Mobile Sidebar Drawer (left -> swipe left to close on <= 760px)
    bindSwipeDrawer({
      getDrawer: () => document.getElementById('sidebar'),
      getBackdrop: () => document.getElementById('fg-sidebar-scrim'),
      direction: 'left',
      mobileOnly: true,
      isOpen: (d) => d.classList.contains('open'),
      onClose: () => {
        const sb = document.getElementById('sidebar');
        const toggle = document.getElementById('menu-toggle');
        if (sb) sb.classList.remove('open');
        if (toggle) toggle.setAttribute('aria-expanded', 'false');
      },
    });
  });

  window.fgDrag = {
    GRIP_SVG,
    makeSortable,
    enhanceDropzone,
    bindCompareSlots,
    bindSwipeDrawer,
    announce,
  };
})();
