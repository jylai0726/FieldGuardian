# 农田卫士 · 桌面端与统一工程指南（v4.0 企业与毕设答辩版）

`D:\FieldGuardian` 为**网页端 + 桌面端统一单仓**，集成全部 v2/v3/v4 企业级功能：ONNX Runtime 加速推理、温度校准、OOD 分布外拒识、PyTorch Grad-CAM、主动学习导出、融合河南实测气象的适飞 v3.0 集成模型、RBAC 四角色权限与审计、PDF 处方报告、外接摄像头实时图传及原生 Windows 桌面客户端（Edge WebView2 + `frame_source`）。

## 桌面端核心特性

1. **原生桌面窗口（Edge WebView2 + 自动降级兜底）**
   - 单实例互斥锁：重复双击自动唤醒已有主窗口；启动前检测 Edge WebView2 运行时，缺失时友好提示并支持一键降级为系统浏览器运行（`--browser-fallback`）。
   - **窗口几何记忆与系统托盘**：自动记忆窗口尺寸与位置，支持最小化到系统托盘后台驻留及原生 Windows Toast 通知（高危病害自动抓拍告警）。
   - **后台异步模型预热**：本地 Waitress 服务启动后在后台预热 ONNX 模型会话，消除首次推理冷启动卡顿。
   - **安全退出零残留**：关闭窗口自动停止录像、释放 USB 摄像头、停止后台队列并回收全部本地端口。
2. **外接摄像头与无人机 RTSP 实时图传（`frame_source` 双线程解耦）**
   - **零落盘内存推理 + 滑动窗口防抖**：异步推理线程直接消费内存帧，不写临时文件；无客户端观看时自动跳过 JPEG 编码降低 CPU 占用。
   - **真实设备名与断线自动重连**：自动读取 Windows 摄像头真实设备名；USB 松动或 RTSP 丢包自动执行指数退避重连（最多 5 次）。
   - **本地 MP4 录像与高危自动抓拍**：支持带 AI 病斑叠加层的本地 MP4 巡检录像，以及检出 ≥3 级重度病害自动抓拍入库并触发桌面通知。
3. **快捷原生交互**
   - 快捷键：`F11` 全屏切换、`Ctrl+Shift+C` 一键抓拍、`Ctrl+,` 快速进入「企业治理与桌面设置」。
   - 支持直接将本地农田照片拖入桌面窗口导入上传。

## 项目目录总览

```text
D:\FieldGuardian\
├── desktop_app.py              # 原生桌面端入口（pywebview + 系统托盘）
├── app.py / phone_gateway.py   # 网页端 / 局域网手机扫码上传入口（Waitress WSGI）
├── 启动桌面端.bat / 一键启动.bat  # Windows 一键启动脚本
├── farmguard/                  # 核心业务与 AI 引擎（ONNX、Grad-CAM、适飞 v3.0、RBAC、相机、PDF）
├── models/                     # 已发布视觉权重 (.pt)、ONNX 加速权重 (.onnx) 与适飞集成模型 (.joblib)
├── scripts/                    # 训练、ONNX 导出、基准压测、E2E 与轻量打包脚本
├── installer/FieldGuardian.iss # Inno Setup 6 安装包脚本
├── docs/                       # 毕业设计架构图、ER 图、实测评测报告与高清图表
├── tests/                      # 14 个自动化单元测试与集成测试模块
└── project_materials/          # 统一汇总的答辩 PPT、功能演示视频、设计方案、实拍图与动效原稿（不入 Git）
```

## 快速启动与常用命令

```powershell
# 1. 启动桌面端（或直接双击根目录 启动桌面端.bat）
python desktop_app.py

# 2. 环境自检 / 自动化冒烟测试
python desktop_app.py --check
python desktop_app.py --smoke-test

# 3. 常用参数
python desktop_app.py --port 15080 --maximized
python desktop_app.py --no-phone-gateway
python desktop_app.py --browser-fallback

# 4. 可选：构建 ONNX-Lite 轻量化桌面发行包（~180-250MB，不含 PyTorch）
powershell -ExecutionPolicy Bypass -File scripts/build_desktop_lite.ps1 -CompileInstaller
```

默认本地管理员账号：`404`，密码：`123456`。
