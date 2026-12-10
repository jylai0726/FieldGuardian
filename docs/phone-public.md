# 手机跨网络演示

在项目根目录运行 `start-public-phone.ps1`。启动器依次开启本机管理工作台、专用手机网关、Cloudflare 临时隧道。看到 Public phone gateway connected 后，刷新工作台，进入“上传与航拍导入 → 手机模拟连接”，选择临时公网方式生成二维码。

手机可以使用流量或其他 Wi-Fi。扫码后可调用手机相机文件入口、选择相册，或在支持的 HTTPS 浏览器中允许相机权限后实时取景。每次连接30分钟有效，最多50张照片，每张20MB。桌面端自动更新保存数量，可主动撤销链接。成功照片从手机待上传队列移除，失败项保留以重试。

`http://127.0.0.1:5000` 为管理页面，仅监听回环地址。手机网关监听5001端口，路由白名单仅包括手机页面、三个静态资源和带随机凭证的照片/状态接口。公网根路径、登录页、管理API以及其他资源均返回404。管理会话不用于手机授权，手机凭证以哈希存储；页面不发送来源地址，避免链接中的凭证泄露。数据库和原图仍在本机，公网传输经过 Cloudflare 隧道。

`stop-system.ps1` 向本次启动器发送停止请求，由启动器只关闭自己创建的进程。也可以在启动终端按 Ctrl+C。停止后临时公网入口和地址状态文件被清除。重新启动通常获得新域名，必须重新生成二维码；旧二维码不能迁移到新域名。

如果5000或5001端口已占用，启动器会退出并提示先关闭已有农田卫士窗口，不会自动结束未知进程。日志在 `runtime/`；不将照片传入日志。临时隧道依赖当前网络和第三方服务可达性，连接失败时可以运行 `start.ps1` 使用同一Wi-Fi模式。仅运行 `python app.py` 可开启本机管理界面，但不会启动手机网关。

## 依赖与验证

`tools/cloudflared.exe` 来自 Cloudflare 官方2026.11.2发布，下载时已核对官方SHA256：`555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113`。

参考官方资料：

- https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/
- https://github.com/cloudflare/cloudflared/releases/tag/2026.11.2
- https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia

后端测试覆盖公网域名校验、凭证失效撤销、管理路由隔离、上传和二维码实际解码。浏览器验收使用相机文件入口与画布测试视频流验证截图流程；这不能替代真实手机系统的相机权限与拍照验收。
