'use strict';
const password = document.querySelector('#password');
const toggle = document.querySelector('#password-toggle');
const loginForm = document.querySelector('#login-form');
const loginSubmit = document.querySelector('#login-submit');
const registerForm = document.querySelector('#register-form');
const registerSubmit = document.querySelector('#register-submit');
const usernameInput = document.querySelector('#username');

if (toggle && password) {
  toggle.addEventListener('click', () => {
    const visible = password.type === 'password';
    password.type = visible ? 'text' : 'password';
    toggle.textContent = visible ? '隐藏' : '显示';
    toggle.setAttribute('aria-label', visible ? '隐藏密码' : '显示密码');
    toggle.setAttribute('aria-pressed', String(visible));
  });
}

// Login / Register tab switching
const tabButtons = [...document.querySelectorAll('[data-auth-tab]')];
const panelLogin = document.querySelector('#panel-login');
const panelRegister = document.querySelector('#panel-register');

function switchAuthTab(tabName) {
  const isReg = tabName === 'register';
  tabButtons.forEach((btn) => {
    const active = btn.dataset.authTab === tabName;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-selected', String(active));
  });
  if (panelLogin) panelLogin.classList.toggle('is-hidden', isReg);
  if (panelRegister) panelRegister.classList.toggle('is-hidden', !isReg);
  const shownPanel = isReg ? panelRegister : panelLogin;
  window.fgMotion?.triggerPageEnter(shownPanel);
  requestAnimationFrame(() => window.fgMotion?.syncAllTabLenses(document));
  const focusEl = isReg ? document.querySelector('#reg-username') : usernameInput;
  if (focusEl) focusEl.focus();
}

tabButtons.forEach((btn) => {
  btn.addEventListener('click', () => switchAuthTab(btn.dataset.authTab));
});

// Live role permission description on register tab
const regRoleSelect = document.querySelector('#reg-role');
const regRoleDesc = document.querySelector('#reg-role-desc');
function syncRoleDescription() {
  if (!regRoleSelect || !regRoleDesc) return;
  const opt = regRoleSelect.options[regRoleSelect.selectedIndex];
  regRoleDesc.textContent = opt ? (opt.dataset.desc || '') : '';
}
if (regRoleSelect) {
  regRoleSelect.addEventListener('change', syncRoleDescription);
  syncRoleDescription();
}

// One-click demo account switcher & instant sign-in
document.querySelectorAll('[data-demo-user]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const uname = btn.dataset.demoUser || '';
    const pass = btn.dataset.demoPass || '123456';
    switchAuthTab('login');
    document.querySelectorAll('[data-demo-user]').forEach((b) => b.classList.remove('is-selected'));
    btn.classList.add('is-selected');
    if (usernameInput) usernameInput.value = uname;
    if (password) password.value = pass;
    if (loginForm) {
      if (loginSubmit) {
        loginSubmit.disabled = true;
        const span = loginSubmit.querySelector('span');
        if (span) span.textContent = `正在切换至 ${uname}…`;
      }
      loginForm.submit();
    }
  });
});

if (loginForm && loginSubmit) {
  loginForm.addEventListener('submit', () => {
    loginSubmit.disabled = true;
    const span = loginSubmit.querySelector('span');
    if (span) span.textContent = '正在登录…';
  });
}

if (registerForm && registerSubmit) {
  registerForm.addEventListener('submit', (ev) => {
    const p1 = document.querySelector('#reg-password')?.value || '';
    const p2 = document.querySelector('#reg-confirm')?.value || '';
    if (p1 !== p2) {
      ev.preventDefault();
      let errEl = registerForm.parentElement?.querySelector('.login-error');
      if (!errEl) {
        errEl = document.createElement('div');
        errEl.className = 'login-error';
        errEl.setAttribute('role', 'alert');
        registerForm.before(errEl);
      }
      errEl.textContent = '两次输入的密码不一致，请重新确认。';
      return;
    }
    registerSubmit.disabled = true;
    const span = registerSubmit.querySelector('span');
    if (span) span.textContent = '正在注册并进入工作台…';
  });
}

window.addEventListener('pageshow', () => {
  if (loginSubmit) {
    loginSubmit.disabled = false;
    const span = loginSubmit.querySelector('span');
    if (span) span.textContent = '登录工作台';
  }
  if (registerSubmit) {
    registerSubmit.disabled = false;
    const span = registerSubmit.querySelector('span');
    if (span) span.textContent = '注册并进入工作台';
  }
});
