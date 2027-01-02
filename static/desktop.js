'use strict';
(() => {
  let initialized = false;

  function notify(msg, isError) {
    if (typeof window.toast === 'function') {
      window.toast(msg, Boolean(isError));
    }
  }

  function enhanceCameraPicker(api) {
    const form = document.getElementById('cam-config-form');
    if (!form || form.dataset.desktopPickerReady === '1') return;
    const input = form.querySelector('input[name="custom_source"]');
    if (!input || !input.parentElement) return;
    form.dataset.desktopPickerReady = '1';

    const row = document.createElement('div');
    row.className = 'desktop-picker-row';

    const pickVideo = document.createElement('button');
    pickVideo.type = 'button';
    pickVideo.className = 'desktop-mini-btn';
    pickVideo.textContent = '选择本地视频/图片';
    pickVideo.addEventListener('click', async () => {
      try {
        const res = await api.pick_media_source('video');
        if (res && res.ok && res.path) {
          input.value = res.path;
          notify('已选择本地视频/图片源，点击「启动实时图传」即可播放');
        }
      } catch (err) {
        notify('打开文件选择框失败：' + (err?.message || err), true);
      }
    });

    const pickFolder = document.createElement('button');
    pickFolder.type = 'button';
    pickFolder.className = 'desktop-mini-btn';
    pickFolder.textContent = '选择图像文件夹';
    pickFolder.addEventListener('click', async () => {
      try {
        const res = await api.pick_media_source('folder');
        if (res && res.ok && res.path) {
          input.value = res.path;
          notify('已选择图像文件夹源，点击「启动实时图传」即可巡检');
        }
      } catch (err) {
        notify('打开文件夹选择框失败：' + (err?.message || err), true);
      }
    });

    row.append(pickVideo, pickFolder);
    input.parentElement.appendChild(row);
  }

  async function initDesktopBridge() {
    if (initialized) return;
    const api = window.pywebview && window.pywebview.api;
    if (!api) return;
    initialized = true;
    document.documentElement.dataset.desktopClient = '1';

    let info = {};
    try {
      info = (await api.get_desktop_info()) || {};
    } catch (_) {
      info = {};
    }

    // 1. Login page badge polish
    const localBadge = document.querySelector('.local-mode');
    if (localBadge) {
      localBadge.innerHTML = '<span></span>独立桌面客户端 · WebView2';
    }

    // 2. Main workspace sidebar status + quick actions
    const sidebarBottom = document.querySelector('.sidebar-bottom');
    if (sidebarBottom) {
      const strong = sidebarBottom.querySelector('strong');
      const small = sidebarBottom.querySelector('small');
      if (strong) {
        strong.textContent = info.port ? `桌面端运行中 · :${info.port}` : '桌面端运行中';
      }
      if (small) {
        const gwText = info.phone_gateway_running ? ` · 手机网关 :${info.phone_gateway_port}` : '';
        small.textContent = `关闭窗口自动释放硬件${gwText}`;
      }
      if (!sidebarBottom.parentElement.querySelector('.desktop-shell-actions')) {
        const actions = document.createElement('div');
        actions.className = 'desktop-shell-actions';

        const openDirBtn = document.createElement('button');
        openDirBtn.type = 'button';
        openDirBtn.className = 'desktop-mini-btn';
        openDirBtn.textContent = '数据目录';
        openDirBtn.title = info.data_dir || '打开本地数据与抓拍目录';
        openDirBtn.addEventListener('click', async () => {
          const r = await api.open_data_folder();
          if (r && r.ok) notify('已打开本地数据目录');
        });

        const browserBtn = document.createElement('button');
        browserBtn.type = 'button';
        browserBtn.className = 'desktop-mini-btn';
        browserBtn.textContent = '浏览器打开';
        browserBtn.title = '在系统浏览器中同步打开当前页面';
        browserBtn.addEventListener('click', async () => {
          const r = await api.open_in_browser(window.location.pathname + window.location.hash);
          if (r && r.ok) notify('已在系统浏览器中打开');
        });

        actions.append(openDirBtn, browserBtn);
        sidebarBottom.after(actions);
      }
    }

    // 3. Upgrade topbar fullscreen toggle & F11 to native OS window fullscreen
    const fsBtn = document.getElementById('fullscreen-toggle');
    if (fsBtn && typeof api.toggle_fullscreen === 'function') {
      const syncDesktopFsLabel = (active) => {
        fsBtn.setAttribute('aria-pressed', String(active));
        fsBtn.title = active ? '退出桌面全屏（F11）' : '进入桌面全屏（F11）';
        const span = fsBtn.querySelector('span');
        if (span) span.textContent = active ? '退出桌面全屏' : '进入桌面全屏';
      };
      syncDesktopFsLabel(false);
      fsBtn.addEventListener('click', async (event) => {
        event.preventDefault();
        event.stopImmediatePropagation();
        const res = await api.toggle_fullscreen();
        if (res && res.ok) {
          syncDesktopFsLabel(Boolean(res.fullscreen));
        }
      }, true);
    }

    document.addEventListener('keydown', async (event) => {
      if (event.key === 'F11' && typeof api.toggle_fullscreen === 'function') {
        event.preventDefault();
        await api.toggle_fullscreen();
      } else if (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === 'c') {
        const snap = document.getElementById('cam-snap-btn');
        if (snap && !snap.disabled) {
          event.preventDefault();
          snap.click();
        }
      } else if (event.ctrlKey && event.key === ',') {
        event.preventDefault();
        window.location.hash = '#governance';
      }
    });

    // 4. Native drag-and-drop overlay for local photos onto the workspace
    let dropMask = document.getElementById('desktop-drop-mask');
    if (!dropMask) {
      dropMask = document.createElement('div');
      dropMask.id = 'desktop-drop-mask';
      dropMask.className = 'desktop-drop-mask';
      dropMask.innerHTML = '<div class="desktop-drop-card"><strong>松开鼠标即可导入农田照片</strong><span>自动填入当前上传队列或切换至「上传与图传」工作台</span></div>';
      document.body.appendChild(dropMask);
    }
    let dragDepth = 0;
    window.addEventListener('dragenter', (ev) => {
      if (!ev.dataTransfer || !Array.from(ev.dataTransfer.types || []).includes('Files')) return;
      ev.preventDefault();
      dragDepth += 1;
      dropMask.classList.add('is-active');
    });
    window.addEventListener('dragover', (ev) => {
      if (!ev.dataTransfer || !Array.from(ev.dataTransfer.types || []).includes('Files')) return;
      ev.preventDefault();
    });
    window.addEventListener('dragleave', () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) dropMask.classList.remove('is-active');
    });
    window.addEventListener('drop', (ev) => {
      dragDepth = 0;
      dropMask.classList.remove('is-active');
      const files = ev.dataTransfer && ev.dataTransfer.files;
      if (!files || !files.length) return;
      ev.preventDefault();
      const targetInput = document.querySelector('#main input[type="file"]');
      if (targetInput && typeof DataTransfer !== 'undefined') {
        const dt = new DataTransfer();
        Array.from(files).forEach(f => dt.items.add(f));
        targetInput.files = dt.files;
        targetInput.dispatchEvent(new Event('change', { bubbles: true }));
        notify(`已拖入 ${files.length} 个文件到当前上传表单`);
      } else {
        window.location.hash = '#upload';
        notify('已切换至「上传与实时图传」页，请再次松开文件或选择上传');
      }
    });

    // 5. Observe #main so native video/folder picker attaches whenever Live Camera tab mounts
    const mainEl = document.getElementById('main');
    if (mainEl) {
      enhanceCameraPicker(api);
      const observer = new MutationObserver(() => enhanceCameraPicker(api));
      observer.observe(mainEl, { childList: true, subtree: true });
    }

    // 5. Stop polling cleanly on unload
    window.addEventListener('beforeunload', () => {
      if (typeof window.stopLiveCameraPolling === 'function') {
        window.stopLiveCameraPolling();
      }
    });
  }

  window.addEventListener('pywebviewready', initDesktopBridge);
  if (window.pywebview && window.pywebview.api) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', initDesktopBridge);
    } else {
      initDesktopBridge();
    }
  }
})();
