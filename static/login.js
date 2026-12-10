'use strict';
const password = document.querySelector('#password');
const toggle = document.querySelector('#password-toggle');
toggle.addEventListener('click', () => {
  const visible = password.type === 'password';
  password.type = visible ? 'text' : 'password';
  toggle.textContent = visible ? '隐藏' : '显示';
  toggle.setAttribute('aria-label', visible ? '隐藏密码' : '显示密码');
  toggle.setAttribute('aria-pressed', String(visible));
});
document.querySelector('#login-form').addEventListener('submit', () => {
  const submit = document.querySelector('#login-submit');
  submit.disabled = true;
  submit.querySelector('span').textContent = '正在登录…';
});
window.addEventListener('pageshow', () => {
  document.querySelector('#login-submit').disabled = false;
  document.querySelector('#login-submit span').textContent = '登录工作台';
});
