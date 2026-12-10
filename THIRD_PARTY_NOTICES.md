# 第三方组件和资料说明

本项目包含和使用的第三方组件按各自许可证提供。匿名处理保留第三方必要署名，不将第三方代码作为团队原创。

- Flask及Werkzeug：Python Web框架与工具，安装依赖时保留其BSD许可证。
- Ultralytics YOLO：使用8.3.162版分类实现，许可见.vendor/ml/ultralytics-8.3.162.dist-info/licenses/LICENSE（AGPL-3.0）。训练代码、预训练权重及派生模型应结合其许可使用；本项目源码一并提供。
- Ultralytics THOP：许可见.vendor/ml/ultralytics_thop-2.0.14.dist-info/LICENSE。
- PyTorch、torchvision、Pillow、NumPy、SciPy和scikit-learn：由Python环境安装，保留各发行包许可。requirements与environment.json记录依赖范围和实验环境。
- Three.js：本地r128文件与MIT许可见static/vendor。
- ECharts：本地脚本与Apache-2.0许可见static/vendor。
- qrcode：离线副本与许可见.vendor/qrcode-8.2.dist-info/LICENSE。
- cloudflared：临时公网网关客户端位于tools；其来源、版本和摘要见docs/phone-public.md，仅在显式选择公网演示时启动。
- Open-Meteo：天气接口的来源署名与说明保留在系统中，参照服务条款使用。天气请求不上传图片、账号或病害记录。

原始图片为本项目已有的用户提供数据，本轮不声称拥有其版权或已核实公开再分发授权；原始标签及来源线索保留。本交付用于当前项目评审与复现，公开发布数据或二次分发前应确认原数据来源与授权。病害知识资料不等于药物处方；具体参考见docs/data-sources.md及系统病害档案。

自有业务源码未附加臆定的版权主体或团队身份。第三方及派生部分的适用许可不因本文件改变。
