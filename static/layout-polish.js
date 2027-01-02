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

  document.addEventListener('DOMContentLoaded', initUserMenu);
})();
