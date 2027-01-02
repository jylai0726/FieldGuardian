# 农田卫士 · Windows 桌面端与统一工程指南（v4.10.0 旗舰版）

`FieldGuardian` 为**网页端 + 原生 Windows 桌面端 + 统一 `fg` 命令行**单仓工程（ODPlatform 三层架构），集成 Linear × Apple HIG 极简旗舰工作台、物理动效引擎与拖拽手势、多用户四角色权限协同、ONNX Runtime 加速推理、温度校准与 OOD 拒识、适飞 v3.0 集成模型、双引擎 AI 农艺副驾驶（20 工具 / 21 MCP）、90 FPS 外接摄像头三线程解耦图传及原生 Edge WebView2 桌面客户端。

## 桌面端核心特性

1. **原生桌面窗口（Edge WebView2 + 旗舰工作台同步）**
   - **极简旗舰外壳**：左侧通栏可折叠侧边栏（`228px ↔ 64px`，快捷键 `[`）、52px 粘性顶栏、浅色暖灰白 / 深色炭黑双主题一键切换、首屏数字滚动与区块错峰入场动效。
   - **单实例互斥与托盘驻留**：重复双击自动唤醒已有主窗口；启动前检测 Edge WebView2 运行时，缺失时支持一键降级为系统浏览器运行（`--browser-fallback`）；自动记忆窗口几何尺寸，支持最小化至系统托盘与高危病害自动抓拍通知。
   - **后台异步模型预热与零残留退出**：本地 Waitress 服务启动后后台预热 ONNX 会话；关闭窗口自动停止录像、释放摄像头与全部本地端口。
2. **90 FPS 外接摄像头与无人机 RTSP 实时图传（三线程解耦）**
   - Windows 默认启用 `MSMF + MJPG` 单帧缓冲，将原始采集、按需 MJPEG 编码与异步零拷贝内存推理拆分为三线程解耦链路，无客户端观看时跳过编码降低 CPU 占用。
   - 支持本地 MP4 巡检录像（带 AI 病斑叠加层）及检出 ≥3 级重度病害自动抓拍入库。
3. **快捷原生交互与手势**
   - 快捷键：`[` 折叠/展开侧栏、`Ctrl+J` AI 农艺副驾驶、`Ctrl+K` 全局命令面板、`Alt+P` 16:9 汇报指挥大屏、`F11` 全屏切换、`Ctrl+Shift+C` 一键抓拍。
   - 支持直接将田间照片拖入磁吸上传区并拖拽排序队列、病害图鉴双槽拖拽对比、移动端抽屉边缘轻扫关闭、高危删除长按 0.8s 确认。

## 项目目录总览（ODPlatform 三层包布局）

```text
FieldGuardian/
├── pyproject.toml / uv.lock      # PEP 621 项目声明与精确锁定依赖（Python 3.12）
├── src/fieldguardian/
│   ├── common/                   # 基础层（错误/日志/路径守卫/运行追踪/注册表）
│   ├── reset/                    # 安全清理与可恢复回收区
│   ├── data/                     # VOC / YOLO / COCO / LabelMe 多格式统一转换
│   ├── app/                      # 核心业务（Web / Desktop / ONNX / Flight ML / Agent / MCP / 90FPS Camera）
│   └── cli/                      # 唯一 Click 命令行入口 fg
├── static/ & templates/          # 极简旗舰工作台（flagship-ui.css / motion-core / drag-feel / 47 张病害图鉴）
├── models/                       # ONNX 加速权重、适飞 HGB+MLP v3.0 与病斑检测插件
├── scripts/                      # 桌面端打包（build_desktop_lite.ps1）、评测基准与 E2E 校验
├── installer/FieldGuardian.iss   # Inno Setup 6 Windows 安装程序脚本
└── tests/                        # 27 个测试文件 / 190 项自动化测试
```

## 快速启动与打包命令

```powershell
# 1. 源码模式启动桌面端或 Web 工作台
uv sync --locked
uv run fg desktop
uv run fg serve --open-browser --with-phone-gateway

# 2. 环境自检与离线校验
uv run fg check --mode source
uv run fg --version

# 3. 桌面端常用参数
uv run fg desktop --port 15080 --maximized
uv run fg desktop --no-phone-gateway
uv run fg desktop --browser-fallback

# 4. 一键构建纯 ONNX-Lite 绿色便携包 + Windows Inno Setup 6 安装包（输出至 dist/）
powershell -ExecutionPolicy Bypass -File scripts/build_desktop_lite.ps1 -CompileInstaller
```

内置四角色演示账号（登录页支持一键切换与自助注册，统一密码 `123456`）：管理员 `404` / 植保技术师 `tech` / 飞手运维员 `pilot` / 只读访客 `viewer`。
