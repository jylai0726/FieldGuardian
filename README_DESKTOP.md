# 农田卫士 · 独立桌面端（方案 A：pywebview + frame_source）

本目录为**完全独立的桌面端系统**，不修改原网页端源码目录，100% 复用 v2 全闭环业务能力（Three.js 3D 流程、ECharts 统计分析、多区传感器与气象感知、ML 适飞评估、插件模型注册表、Agent 路由、DI 病情分级、智能配药与 24h 复检闭环），并深度整合外接摄像头实时无人机图传。

## 核心特性

1. **原生桌面窗口（Edge WebView2）**
   - 无浏览器地址栏，启动即显示深色玻璃启动页，后台异步就绪后无缝进入工作台。
   - **自动分配空闲端口**（默认从 `15000` 起自动检测），即使网页端 `5000` 端口正在运行也不会冲突。
   - **安全退出零残留**：关闭桌面窗口时自动停止摄像头采集并释放 USB 硬件、关闭后台分析队列与本地 HTTP 服务，不留孤儿进程。
2. **外接摄像头实时无人机图传（`frame_source` 双线程解耦）**
   - 基于 `farmguard/frame_source/`（`ThreadedSource(drop_old=True)`）采集线程（25–30 FPS）+ 异步 AI 推理线程解耦，画面流畅不卡顿。
   - 支持 USB 外接摄像头（自动扫描 `#0/#1/#2`）、`rtsp://`/`rtmp://` 无人机图传流、本地 `.mp4` 视频文件及图像文件夹，并支持桌面端**原生系统文件/文件夹选择框**。
   - 支持**一键抓拍入库**与**每 5 秒自动巡拍**，直接进入 Agent 选模 → DI 分级 → 智能配药 → 24h 闭环。
3. **局域网手机扫码上传保留**
   - 桌面端启动时若本机 `5001` 端口空闲，会自动随窗拉起局域网手机上传网关，退出桌面端时同步关闭。
4. **桌面原生交互**
   - 支持原生桌面全屏（点击顶栏全屏图标或按 `F11`）。
   - 左侧栏底部新增「数据目录」「浏览器打开」快捷按钮，支持 CSV/PNG 导出直接下载。

## 快速启动

### 1. 安装依赖（首次）
```powershell
pip install -r requirements-desktop.txt
```

### 2. 一键启动桌面端
- **方式一（推荐）**：直接双击根目录 **`启动桌面端.bat`**（自动隐藏黑色控制台窗口，弹出原生桌面窗口）。
- **方式二（命令行）**：
  ```powershell
  python desktop_app.py
  ```
- 默认本地演示账号：`404`，密码：`123456`。

### 3. 常用命令参数
```powershell
python desktop_app.py --check             # 自检依赖、模型权重与 frame_source
python desktop_app.py --port 15080        # 指定本地端口
python desktop_app.py --maximized         # 启动时最大化窗口
python desktop_app.py --no-phone-gateway  # 仅本机运行，不拉起 5001 手机网关
python desktop_app.py --debug             # 开启 WebView2 DevTools 调试
```

### 4. 可选：打包为绿色便携 `.exe`
```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_desktop_exe.ps1
```
构建产物位于 `dist\农田卫士桌面端\农田卫士桌面端.exe`。
