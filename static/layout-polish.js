/* ==========================================================================
 * FieldGuardian Phase 3 Layout Polish Controller (layout-polish.js)
 * Handles:
 *   1. Topbar User Account Popover Menu (click, Escape, outside-click, aria)
 *   2. Analytics mobile collapsible filter drawer toggle
 *   3. Cockpit contextual AI prompt chips -> global AI Copilot drawer
 * ========================================================================== */
(() => {
  'use strict';

  function initUserMenu() {
    const trigger = document.getElementById('fg-user-menu-btn');
    const popover = document.getElementById('fg-user-popover');
    if (!trigger || !popover) return;

    const setOpen = (open) => {
      const next = Boolean(open);
      popover.classList.toggle('is-open', next);
      trigger.setAttribute('aria-expanded', String(next));
      if (next) {
        const firstBtn = popover.querySelector('button');
        if (firstBtn) setTimeout(() => firstBtn.focus(), 30);
      }
    };

    trigger.addEventListener('click', (ev) => {
      ev.stopPropagation();
      setOpen(!popover.classList.contains('is-open'));
    });

    popover.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button');
      if (btn && btn.id !== 'theme-toggle') {
        setOpen(false);
      }
    });

    document.addEventListener('click', (ev) => {
      if (!popover.classList.contains('is-open')) return;
      if (!popover.contains(ev.target) && !trigger.contains(ev.target)) {
        setOpen(false);
      }
    });

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && popover.classList.contains('is-open')) {
        setOpen(false);
        trigger.focus();
      }
    });
  }

  // Delegated handlers for Phase 3 contextual chips & mobile analytics filter toggle
  document.addEventListener('click', (ev) => {
    const filterToggle = ev.target.closest('#ml-mobile-filter-btn');
    if (filterToggle) {
      const form = document.getElementById('ml-filter-form');
      if (form) {
        const collapsed = form.classList.toggle('is-mobile-collapsed');
        filterToggle.setAttribute('aria-expanded', String(!collapsed));
      }
      return;
    }

    const chip = ev.target.closest('[data-cockpit-ai-prompt]');
    if (chip) {
      const q = chip.dataset.cockpitAiPrompt || '';
      if (q && window.fgAgent && typeof window.fgAgent.ask === 'function') {
        window.fgAgent.ask(q);
      } else if (typeof window.fgAgentOpen === 'function') {
        window.fgAgentOpen(true);
      }
    }
  });

  const SIDEBAR_KEY = 'fg_sidebar_collapsed';

  function initCollapsibleSidebar() {
    const btn = document.getElementById('sidebar-collapse-btn');
    const navEl = document.getElementById('navigation');
    if (!btn) return;

    const applyCollapsed = (collapsed, persist = false) => {
      const next = Boolean(collapsed);
      document.body.classList.toggle('fg-sidebar-collapsed', next);
      btn.setAttribute('aria-pressed', String(next));
      btn.title = next ? '展开侧边栏 ([)' : '收起侧边栏 ([)';
      if (persist) {
        try { localStorage.setItem(SIDEBAR_KEY, next ? '1' : '0'); } catch (_) {}
      }
      // Attach tooltips to icon-only nav links when collapsed
      if (navEl) {
        navEl.querySelectorAll('a').forEach((a) => {
          const text = a.querySelector('span')?.textContent?.trim() || '';
          if (next && text) a.title = text;
          else a.removeAttribute('title');
        });
      }
      // Snap sliding lens cleanly without stale expanded->collapsed overshoot, then resize charts
      requestAnimationFrame(() => {
        window.fgMotion?.syncAllTabLenses(navEl || document, { instant: true });
      });
      setTimeout(() => {
        window.fgMotion?.syncAllTabLenses(document, { instant: true });
        window.dispatchEvent(new Event('resize'));
      }, 260);
    };

    try {
      if (localStorage.getItem(SIDEBAR_KEY) === '1' && window.innerWidth > 760) {
        applyCollapsed(true, false);
      }
    } catch (_) {}

    btn.addEventListener('click', () => {
      applyCollapsed(!document.body.classList.contains('fg-sidebar-collapsed'), true);
    });

    document.addEventListener('keydown', (ev) => {
      if (ev.key !== '[' || ev.ctrlKey || ev.metaKey || ev.altKey) return;
      const tag = (ev.target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || ev.target?.isContentEditable) return;
      if (window.innerWidth <= 760) return;
      applyCollapsed(!document.body.classList.contains('fg-sidebar-collapsed'), true);
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initUserMenu();
    initCollapsibleSidebar();
  });
})();
