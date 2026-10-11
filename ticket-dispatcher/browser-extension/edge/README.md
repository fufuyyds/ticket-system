# 票务账号 · Edge 扩展

使用 Edge 的 InPrivate 窗口打开管理页面选中的 B站账号。
扩展本身不访问票务后台，网页将加密启动资料传入扩展，
扩展解密后设置 B站 Cookie，再打开 B站网页。

## 首次安装

1. 下载并解压安装包。
2. 在 Edge 地址栏输入 `edge://extensions`，开启「开发人员模式」。
3. 点击「加载解压缩的扩展」，选择包含 `manifest.json` 的
   `ticket-bilibili-edge` 文件夹。
4. 进入扩展「详细信息」，勾选「允许在 InPrivate 中使用」。
5. 刷新账号管理页面，点击账号右侧的打开图标。

加载后请保留解压目录，移动或删除目录会使扩展无法正常加载。
扩展 ID 固定为 `jeapdpachkhagaifdmclndknicogiggm`。
更新时替换该目录中的文件，在扩展管理页点击「重新加载」，再刷新管理页面。
本包用于直接加载，尚未发布到 Microsoft Edge 商店。

## 账号切换

同一 Edge 配置一次使用一个账号。再次点击同一个账号会聚焦已有窗口。
切换到其他账号会关闭扩展创建的旧 InPrivate 窗口，再创建全新的私密会话。
切换前请保存旧窗口中尚未完成的操作。

请先关闭其他 InPrivate 窗口：这些窗口会共享同一个私密会话，扩展不会修改
它们的登录资料，也不会主动关闭它们。普通 Edge 窗口的 Cookie 不受影响。
如 B站要求验证或登录资料已经过期，请重新登录或在 B站页面完成验证。

## 发布与验证

在项目根目录执行：

```bash
.venv/bin/python scripts/build_edge_extension.py
cd browser-extension/edge
npm test
```

真实 Chromium 测试从项目根目录执行：

```bash
node browser-extension/tests/integration.mjs
```

可通过 `EDGE_TEST_BROWSER` 指定 Chrome/Edge 可执行文件，
`EDGE_TEST_PYTHON` 指定包含项目依赖的 Python。测试需空闲的本机 3000 端口，
使用临时浏览器配置和虚构 Cookie，阻止 B站请求，测试结束自动清理。
集成测试使用新版本 Chromium 的扩展调试接口；用户直接加载扩展不需要开启调试接口。

产物位于 `browser-extension/dist/`，API 通过
`/browser-extension/download` 提供下载。
管理端源码更新后仍按原有原子发布流程构建和发布。

只授权三个已部署的网站的管理路径，以及本机 3000 端口的开发页面。
仅申请 B站 Cookie 和扩展会话存储权限，不读取所有网站的 Cookie。
私钥和待处理握手只保存在扩展内存会话中，浏览器重启后清除；
账号 Cookie 不写入扩展存储、日志、剪贴板或启动链接。
启动资料以 RSA-OAEP/SHA-256 和 AES-256-GCM 加密，仅本次握手的扩展能解密。
握手绑定网页来源和标签页，60 秒后失效，启动请求只能使用一次。
