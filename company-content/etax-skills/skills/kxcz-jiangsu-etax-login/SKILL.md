---
name: kxcz-jiangsu-etax-login
display_name: 江苏电子税务局登录
description: 在独立办税浏览器中检查江苏电子税务局登录状态、展示二维码，由用户本人扫码登录并核对当前企业。
---

# 江苏电子税务局登录

仅用于江苏。运行副本 `tools/etax/kxcz-jiangsu-etax-login/scripts/etax-login.mjs`，需要 Node 22+。工作区数据默认 `.kxcz/etax/`，CDP 默认端口 9333（环境变量 `ETAX_CDP_PORT` 可显式覆盖）；与其他浏览器会话隔离。

1. 运行 `node <脚本> probe` 检查专用浏览器。未启动时，按输出的 Windows 命令打开 Edge，保持独立 `--user-data-dir`，调试端口只监听本机。
2. 用户选择在线办税后运行 `open`、`status`；未登录则 `login --qr outputs/江苏办税/login-qr.png`。展示本机二维码给本人扫码并选择“企业业务”。不得索取短信验证码或代做身份认证。
3. `wait --timeout 180` 等待本人完成。随后 `status` 核对当前企业名称与完整税号；仅进了首页不能算主体核对成功。
4. 当前企业与目标不符时转 `kxcz-jiangsu-etax-switch`；没有权限时停止具体办税，仍可处理本地资料。

二维码、登录态、截图只留在本次工作区，不能放入技能包、Git 或安装包。网页变化时交付具体错误和手动登录入口，不反复点击或绕过验证。`js` 为诊断接口，不用于提交、付款或自动验证码操作。
