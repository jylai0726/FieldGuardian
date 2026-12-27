# 农田卫士 (FieldGuardian) 企业级系统架构、数据库 ER 与闭环时序设计文档

> 本文档对应统一单仓 `D:\FieldGuardian`（v2.4 企业级毕业设计版），所有图表可直接用于毕业论文系统设计章节与答辩 PPT。

---

## 一、企业级四层系统架构图（Web + Desktop 统一单仓）

```mermaid
flowchart TD
    subgraph ClientLayer["1. 多端交互与采集层 (Client & Edge)"]
        WebUI["Web 浏览器工作台<br/>严格 CSP / ECharts / Three.js 新旧对比"]
        DesktopUI["原生桌面客户端 (pywebview Edge WebView2)<br/>单实例互斥锁 · 系统托盘 · 原生文件选择 · 诊断导出"]
        PhoneUI["移动端扫码上传 H5<br/>限时 Token · 局域网/临时公网入口"]
        CamEdge["外接 USB 摄像头 / RTSP 无人机图传<br/>frame_source ThreadedSource(drop_old=True)"]
    end

    subgraph GatewayLayer["2. 生产服务与安全治理层 (Waitress WSGI & Governance)"]
        Waitress["Waitress 3.x 多线程 WSGI (threads=12)<br/>优雅生命周期 shutdown_app()"]
        Obs["可观测性中间件<br/>X-Request-ID · 轮转 JSON 日志 · /api/health/live & ready"]
        Security["安全与权限门禁<br/>CSRF + 同源校验 + RBAC 四角色矩阵 + 持久化防爆破"]
        OpenAPI["离线 OpenAPI 3.0.3 规范与调试台 (/api/docs)"]
    end

    subgraph DomainLayer["3. 核心智慧植保闭环业务层 (Domain Services)"]
        EnvFlight["多区环境传感 + 天气 API + ML 适飞分级<br/>(硬安全护栏 + RandomForest + 间隔调度)"]
        CamSvc["双线程实时图传与抓拍服务<br/>MJPEG 并发限流 + 异步 2Hz AI 推理"]
        RegRouter["插件式模型注册中心 + 双引擎路由<br/>(.onnx / 可信 .pt + 本地 5 步 Agent + 可插拔 LLM)"]
        Explain["AI 推理、严重度 DI 与可解释层<br/>YOLOv8n-cls + 病斑分割 + PyTorch Grad-CAM + ECE 校准"]
        ClosedLoop["历史防效智能配药 + A4 PDF 处方单<br/>具身配药适配 + 二次适喷校验 + 24h 自动复检闭环"]
        AuditBak["不可篡改操作审计 + SQLite 在线热备份"]
    end

    subgraph DataLayer["4. 持久化存储与模型仓库层 (Storage & Weights)"]
        SQLite["SQLite WAL 数据库<br/>版本化迁移 schema_migrations (V001-V005)"]
        Uploads["原图归档仓库 & 热备份快照 (SHA-256 校验)"]
        Models["模型发布与插件库<br/>models/release (YOLOv8) · models/flight · models/registry"]
    end

    WebUI --> Waitress
    DesktopUI --> Waitress
    PhoneUI --> Waitress
    CamEdge --> CamSvc
    Waitress --> Obs --> Security
    Security --> OpenAPI
    Security --> EnvFlight & CamSvc & RegRouter & Explain & ClosedLoop & AuditBak
    EnvFlight & CamSvc & RegRouter & Explain & ClosedLoop & AuditBak --> SQLite & Uploads & Models
```

---

## 二、统一单仓双端部署拓扑图（方案 A）

```mermaid
flowchart LR
    Repo["统一代码仓库 D:\FieldGuardian<br/>单一 farmguard/ + static/ + templates/"]
    Repo -->|"Web 模式: app.py / 一键启动.bat"| WebProc["Waitress WSGI (:5000)<br/>+ 手机网关 (:5001)"]
    Repo -->|"桌面模式: desktop_app.py / 启动桌面端.bat"| DeskProc["SingleInstanceGuard 互斥锁<br/>+ pystray 系统托盘<br/>+ Waitress WSGI (:15000+ 空闲端口)<br/>+ Edge WebView2 原生窗口"]
    DeskProc -->|"窗口退出/托盘退出"| Cleanup["shutdown_app()<br/>立即释放 USB 摄像头 + 停止调度线程 + 回收端口"]
```

---

## 三、核心数据库实体关系图（ER Diagram）

```mermaid
erDiagram
    users ||--o{ auth_sessions : "owns"
    users ||--o{ phone_pairings : "creates"
    crops ||--o{ fields : "planted_in"
    crops ||--o{ tasks : "tagged_with"
    sensor_zones ||--o{ sensor_readings : "records"
    sensor_zones ||--o{ flight_assessments : "evaluated_by"
    sensor_readings ||--o{ flight_assessments : "basis_for"
    flight_assessments ||--o{ flight_dispatches : "triggers"
    sensor_zones ||--o{ tasks : "monitors"
    tasks ||--o{ photos : "contains"
    tasks ||--o{ route_decisions : "routed_by"
    registered_models ||--o{ route_decisions : "selected_in"
    photos ||--o{ predictions : "analyzed_into"
    photos ||--o{ reviews : "reviewed_by"
    reviews ||--o| notifications : "generates"
    tasks ||--o{ severity_reports : "aggregates_DI"
    severity_reports ||--o{ prescriptions : "prescribes"
    pesticide_catalog ||--o{ prescriptions : "formulated_with"
    prescriptions ||--o{ dispense_orders : "dispensed_by"
    dispense_orders ||--o{ spray_missions : "sprayed_by"
    spray_missions ||--o{ followup_schedules : "schedules_24h"
    followup_schedules ||--o{ efficacy_evaluations : "closes_loop"

    users {
        text username PK
        text password_hash
        text role
        text display_name
        int enabled
    }
    audit_logs {
        int id PK
        text actor
        text actor_role
        text action
        text resource_type
        text status
        text request_id
        text created_at
    }
    schema_migrations {
        int version PK
        text name
        text checksum
        text applied_at
    }
    backup_records {
        int id PK
        text filename
        int size_bytes
        text sha256
        text created_by
    }
    sensor_zones {
        text id PK
        text name
        text crop
        real area_mu
        real latitude
        real longitude
        text soil_type
        real soil_ph
    }
    registered_models {
        text model_id PK
        text name
        text task_type
        text runtime
        text weights_sha256
        int enabled
    }
    prescriptions {
        int id PK
        int severity_report_id FK
        int pesticide_id FK
        real concentrate_ml
        real water_liters
        text approval_status
    }
```

---

## 四、智慧植保端到端闭环时序图

```mermaid
sequenceDiagram
    participant Sensor as 气象API与8维传感器
    participant FlightML as 适飞评估引擎(硬护栏+RF)
    participant Camera as 无人机/外接摄像头(frame_source)
    participant Router as 注册表与双引擎Agent路由
    participant AI as YOLOv8 + Grad-CAM + DI分级
    participant Expert as 植保专家(RBAC)
    participant Loop as 配药/喷洒与24h复检闭环

    Sensor->>FlightML: 同步实时天气 + 土壤微气候快照
    FlightML-->>Camera: 输出 A/B/C/D 适飞分级与间隔校验派发
    Camera->>Router: 25-30 FPS 实时图传 + 抓拍高清原图入库
    Router->>Expert: 输出 5 步推理轨迹 (本地基线 / 可插拔 LLM)
    Expert->>AI: 审核/改选模型并触发推理与 Grad-CAM 热力图
    AI->>Expert: 聚合区域综合病情指数 (DI) 与 0-4 级严重度
    Expert->>Loop: 生成并签发智能配药处方 -> 导出标准 A4 PDF
    Loop->>Loop: 自动配药机混匀 -> 二次适喷校验 -> 无人喷洒
    Loop->>FlightML: 喷洒完成自动建 T+24h 复检单 (高优复飞)
    Loop->>Loop: 同模型复检 DI 对比 -> 计算减退率并反哺药剂历史防效
```

---

## 五、RBAC 四角色权限控制矩阵

| 能力域 / 接口类别 | 系统管理员 (`admin`) | 植保专家 (`agronomist`) | 飞手/运维员 (`operator`) | 只读访客 (`viewer`) |
| :--- | :---: | :---: | :---: | :---: |
| 驾驶舱、统计洞察、3D 新旧对比、OpenAPI 查看 | ✅ | ✅ | ✅ | ✅ |
| 导出标准 A4 PDF 植保处方单 | ✅ | ✅ | ✅ | ✅ |
| 传感同步、适飞派发、外接摄像头图传与抓拍、任务上传 | ✅ | ✅ | ✅ | ❌ (`403`) |
| 自动配药推进、无人喷洒执行、24h 复检触发 | ✅ | ✅ | ✅ | ❌ (`403`) |
| 病害人工复核、模型路由审核、病情调级、处方签发与药效评估 | ✅ | ✅ | ❌ (`403`) | ❌ (`403`) |
| 操作审计日志查询与 CSV 导出 | ✅ | ✅ | ❌ (`403`) | ❌ (`403`) |
| 用户与角色管理、插件注册/启停、删除照片/区域、SQLite 热备份 | ✅ | ❌ (`403`) | ❌ (`403`) | ❌ (`403`) |
