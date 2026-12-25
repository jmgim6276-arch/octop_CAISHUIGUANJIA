# 财税管家 1.0.6 独立新入口版本检查

**当前关闭。** 两份文件的后缀是 `.conf.example`，只供新账号服务的专用 HTTPS 域名验收。请把目录置于任何自动加载的配置目录之外。仅在完成新入口验收后启用。

旧客户端调用新入口的登录、注册或模型凭证接口时，前置检查返回 HTTP 426，错误码为 `COMPANY_CLIENT_UPGRADE_REQUIRED`。客户端可能只展示本地翻译，发放通知中也要提供新版安装包和短信注册说明。已发出的老安装包即使显示 1.0.6，如果缺少版本头，也会被拒绝。

## 哪些请求会到达应用

| 范围 | 不带版本头或低于 1.0.6 |
|---|---|
| 公司账号的注册、登录、会话检查、密码、成员、模型目录和短期凭证 | 拒绝。包含 `/api/company-auth/` 下将来新增的路径，以下特例除外 |
| `/api/company-content/` 的内容发现、明细、历史和内容包下载，`/api/company-members` 与 `/api/company-models/client` | 拒绝。内容包和客户端安装程序是两类下载 |
| `/api/auth/register`、`company-password-reset` 与 `company-invitation` 等客户别名 | 拒绝。短信接口适用下述邀请例外 |
| `/api/company-program/` 的程序发现、版本复核、下载和回执 | 交由应用处理，设备仍要通过授权检查 |
| 仅 POST `/api/company-auth/model-usage` 和 `/api/company-content/receipt` | 交由应用核对原始回执或设备会话。不会把旧账自动转入新库 |
| 仅 POST `/api/company-auth/invitation/installer` | 支持原生表单下载，仍检查邀请令牌和平台 |
| `/company-invite`、`/api/setup/status`、GET `/api/auth/registration` | 页面和公开验证码配置正常加载 |
| 仅 POST `/api/company-auth/invitation/preview`、`/api/auth/phone-code` 和 `/api/company-auth/invitation/register` | 仅当未带版本、`Sec-Fetch-Site` 为 `same-origin`、HTTPS Origin 与 Host 完全匹配时交给应用。显式旧版本仍被拒绝 |
| 运营登录 `/api/auth/login`、账号、Key 池、内容后台与程序发布管理 | 不检查桌面版本。新入口必须以 `authority` 模式运行，运营登录继续执行 `require_operator` |

版本格式为无前导零的三段正式版号，按数值段比较。1.0.6、1.0.10、1.1.0、2.0.0 通过，1.0.5、1.0.6-rc1 和缺失值不能通过桌面检查。表格中“交由应用处理”只表示跳过本项版本筛选，不能替代身份验证。

网页版调用链来自 `CompanyInvite/index.tsx`、`Activation.tsx`、`InstallerDownload.tsx` 及 `api/modules/companyMembership.ts`。激活邀请会读取注册配置、领取短信验证码并直接申请加入受邀团队。受邀激活与个人试用注册分开，普通的 `/api/auth/register` 与 `/api/company-auth/register` 均没有网页例外。邀请网页发短信与普通注册共用 `/api/auth/phone-code`，因此仍需保留应用侧的图形验证、手机号限制、限流和短信校验。旧浏览器或代理缺少同源字段时请用新版客户端完成邀请。

## 在隔离环境运行

用 Python 3.10+，仅依赖标准库。第一条只读这两份配置并用 Python 正则逐条检查其映射、异常路径与 JSON 合同。第二条还会运行本机的 Nginx 二进制，真实验证配置与 HTTP。两条命令均在本目录执行。

```text
python -I -B -X utf8 check.py
python -I -B -X utf8 check.py --nginx
```

Nginx 不在 PATH 时可指定 `--nginx /usr/sbin/nginx`。请在隔离主机以普通用户运行，选择与部署环境一致的二进制。脚本使用全新的临时前缀及配置，先执行 `-t`，然后只监听 `127.0.0.1` 的临时端口，放行请求统一返回 204，不代理到外部服务。只结束本脚本启动的临时进程。204 只说明版本筛选通过，不能证明业务接口已通过授权。

本轮已通过 253 个离线用例。当前工作机没有可用的 Nginx，Docker 引擎也未运行，未执行真实 Nginx 检查。请在启用前确认两行结果均为 253/253，并保留脱敏记录。

## 配置位置与上线条件

1. 只对新的专用域名应用，先核对最终安装包中 `CompanyClient.request` 和 `ContentDownload._request` 发出的全部公司请求已添加 `X-KXCZ-App-Version`。仅对 latest、changes 添加版本号的早期构建会在登录或下载时被拒绝。检查 CDN 和反向代理会保留版本、Host、Origin 与 Sec-Fetch-Site，禁止代理替所有请求补上版本。
2. 把 `http-maps.conf.example` 在现有 `http {}` 中显式包含一次。把 `server-gate.conf.example` 仅包含在新入口专用 `server {}` 内，置于任何 rewrite 或 return 前。示意路径需换成隔离环境实际路径。请勿把它并入旧域名或桌面本机 Web 服务。

```nginx
# 现有 http {} 内
include /opt/kxcz/version-gate/http-maps.conf.example;

# 仅新入口现有 server {} 内，保留已有 TLS、代理和鉴权配置
include /opt/kxcz/version-gate/server-gate.conf.example;
```

3. 新入口应有明确的 `server_name`，拒绝未知 Host。沿用 `merge_slashes on`，保持 API 标准路径，禁止其他入口改写到敏感路径或客户端直连上游。检查专用主机内的 419 状态、命名 location、错误页继承与安全响应头没有冲突，禁止拦截上游错误。版本模板通过保留的内部 419 转到 JSON 426，该响应禁止缓存。其他已有错误页如依赖上层继承，须在同级显式保留规则。
4. 在隔离入口验证旧版与缺失头返回 426、新版向应用转发、运营管理员能登录、普通客户不能使用运营登录、邀请的预览与网页激活可用。用完整目标配置再做 `nginx -t`。客户账号、授权、试点、签名、回执和用量结算仍由应用负责。
5. 旧服务保留原账本的受控回执收尾路径，停发新凭证，等待在途调用和短期凭证到期并核对未结算记录。旧设备可能没有新库的有效许可证，程序下载仍可能返回 401 或 403，应另外提供已验证的独立安装包。不要把旧回执直接转发到新账号库，不要因路径豁免提前销毁旧账本。
6. 需要回退筛选时先移除新入口的 server include，再移除闲置的 http include，单独验证完整配置。回退版本检查不恢复旧登录、旧 Key 或旧授权。每次提高最低版本时同步修改映射、响应和验收矩阵。

**边界**　版本头及浏览器同源字段均可由程序自行声明，仅用于识别普通旧客户端并提示升级。模板不能证明客户端来源，不能撤销已经发出的临时凭证，也无法阻止客户端离线打开旧本地资料。强制隔离依赖新旧服务、账号和会话分离、服务端权限验证、旧服务封存及新版数据目录独立。
