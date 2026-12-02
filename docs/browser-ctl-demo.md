# browser-ctl 详细说明与示例

本文说明 `browser-ctl` 的架构、安装、三引擎与常用调用，并用虚构目标 `target.test` 给出可复制的示例。

> 示例域名为保留测试域，不对应任何真实资产。

---

## 1. 设计目标

| 旧版问题 | browser-ctl 的做法 |
|---|---|
| 需要下载 chromium，本机缓存空壳 → `context canceled` | DrissionPage 驱动**本机已装 Chrome/Edge**，零下载 |
| 依赖 `npx` / 全局 npm 包，模块缺失 → `MODULE_NOT_FOUND` | 自研 `mcp_server.py`（stdio JSON-RPC），**不依赖 Node** |
| 抓包依赖宿主注入 `--proxy-server` | 引擎内建 CDP 网络留痕，另可配捕获代理 |
| 无协议复放，每条请求都开浏览器 | curl_cffi TLS 指纹降级 + storage_state 复用 |

---

## 2. 架构

```text
config.example.json → config.json（已 .gitignore）
        ↓
mcp_server.py（stdio JSON-RPC）
        ├── engines/chrome.py    ← DrissionPage 动作实现体
        ├── engines/protocol.py  ← curl_cffi 协议复放
        ├── browser_session.py   ← Chrome 启停 / 线程本地 / 屏外守护 / 失败熔断
        ├── page_snapshot.py     ← DOM 快照 + ref 表
        ├── net_capture.py       ← 留痕缓存 + evidence 落盘
        ├── session_store.py     ← storage_state 导出/导入
        ├── protocol_http.py     ← 降级链与请求体
        └── connectivity.py      ← 启动前自检
```

---

## 3. 安装与自检

```bash
cd browser-ctl
python -m pip install -r requirements.txt
cp config.example.json config.json      # Windows: copy config.example.json config.json
python -m pytest tests -q               # 71 个纯逻辑单测，不触浏览器不触网
python cmd/probe.py                     # 9 步端到端自检，离线
```

`probe.py` 会依次验证：起 Chrome → 导航 → ref 交互 → JS → 留痕 → 截图 → storage_state → 协议请求 → document-start 注入。

### 注册到 ARTEX

| 字段 | 值 |
|---|---|
| `name` | `browser-ctl` |
| `transport` | `stdio` |
| `command` | `python`（或 `py`） |
| `args` | `["<ARTEX_ROOT>/skills/browser-ctl/mcp_server.py"]` |
| `enabled` | `true` |

工具调用前缀为 `mcp__browser-ctl__`。

---

## 4. 三引擎

| 引擎 | 使用场景 | 说明 |
|---|---|---|
| `chrome` | JS 渲染、SPA、Cloudflare、真实交互 | 有 DOM 快照与 ref 表 |
| `protocol` | 纯 API 探测、越权矩阵、参数枚举 | curl_cffi，**不执行 JS，无快照** |
| `hybrid` | 不确定是否受控 | 先协议，命中 403/429/503 或 CF 标记自动切 chrome，返回 `fallback_reason` |

单次调用可覆盖：`{"engine": "protocol"}` / `{"engine": "chrome"}`。

TLS 指纹降级链（`protocol_http.IMPERSONATE_CHAIN`）：

```text
chrome142 → chrome → chrome136 → chrome133a → safari18_0 → edge101
```

结果里会回 `downgraded_from`。

---

## 5. 标准循环示例

### 5.1 导航与交互

```json
{"name": "browser_navigate", "arguments": {"url": "https://target.test/login"}}
```

返回带 `[N]` 序号的 DOM 快照。随后：

```json
{"name": "browser_type", "arguments": {"ref": "3", "text": "user@example.test"}}
{"name": "browser_type", "arguments": {"ref": "4", "text": "P@ssw0rd", "submit": false}}
{"name": "browser_click", "arguments": {"ref": "6"}}
```

被遮挡/自绘控件点不动时：

```json
{"name": "browser_click", "arguments": {"ref": "6", "element_is_tricky": true}}
```

### 5.2 看页面真实接口

```json
{"name": "browser_network_requests", "arguments": {"keyword": "/api/", "status": 200}}
{"name": "browser_network_request", "arguments": {"index": 12}}
```

单条全量响应超限会自动落 `evidence/`，返回预览 + 文件路径。

### 5.3 登录态导出 + 批量复放

```json
{"name": "browser_storage_export", "arguments": {"name": "target"}}
```

```json
{"name": "browser_http_batch", "arguments": {"requests": [
  {"method": "GET", "url": "https://target.test/api/user/self"},
  {"method": "GET", "url": "https://target.test/api/admin/users"},
  {"method": "GET", "url": "https://target.test/api/admin/users?role=superadmin"},
  {"method": "POST", "url": "https://target.test/api/internal/export", "json": {"scope": "all"}}
]}}
```

每条结果附等价 `curl`，可直接交接给 Bash 侧工具。

### 5.4 组件 CVE 的行为验证

```json
{"name": "browser_navigate", "arguments": {"url": "https://target.test/panel"}}
{"name": "browser_set_headers", "arguments": {"headers": {"x-middleware-subrequest": "middleware"}}}
{"name": "browser_navigate", "arguments": {"url": "https://target.test/panel"}}
```

先拿基线（未带头的 403/重定向），再带候选头复测；只有行为命中才写 `observed`。

### 5.5 截图 / 控制台 / HTML

```json
{"name": "browser_take_screenshot", "arguments": {"name": "panel"}}
{"name": "browser_console_messages", "arguments": {}}
{"name": "browser_html", "arguments": {"as_text": true}}
```

---

## 6. 留痕与证据

- CDP 留痕按标签页分桶；切 tab / 导航后需要重新 `browser_capture_start`。
- 敏感头自动脱敏；原值用 `browser_network_request index=N`，全量体落 `evidence/`。
- `capture_types` 默认含 `document`；空数组表示不过滤。
- 大响应只回预览 + 路径，避免上下文爆掉。

输出目录（均在 `.gitignore` 内）：

| 目录 | 内容 |
|---|---|
| `evidence/` | 超限响应体 / HTML / JS 结果（含未脱敏原值，等同凭据） |
| `screenshots/` | 截图 |
| `storage_state/` | 导出的会话（等同凭据） |

---

## 7. 稳定性设计

- 启动重试 4 次、退避递增，连续失败达 `start_fail_threshold=3` 熔断；
- 屏外窗口 + `--disable-backgrounding-occluded-windows` 等反节流 flag，截图不卡；
- `unique_profile=true` 每次独立临时 profile，不碰日常 Chrome 数据；
- `browser_close` / 进程退出时 `atexit` 关闭并删除临时 profile；
- `browser_status` / `browser_connectivity` 自检，不再是 `context canceled`。

---

## 8. 常见坑

| 现象 | 处置 |
|---|---|
| `找不到元素 ref=N` | 页面已跳转/重渲染，重新 `browser_snapshot` |
| 截图超时 `Page.captureScreenshot` | 窗口被最小化/隐藏，确认 `offscreen_minimize` / `offscreen_hide` 为 `false` |
| `浏览器已连续启动失败 N 次，熔断中` | 先 `browser_connectivity`，查 chrome/deps/proxy |
| 协议模式没有快照 | `protocol/hybrid` 不执行 JS，需要渲染传 `{"engine":"chrome"}` |
| 留痕为 0 | 抓包按标签页；换 tab 后先 `browser_capture_start` |
| 上传文件没反应 | `browser_file_upload {paths:[...], ref:"<按钮>"}`，先声明路径再点触发元素 |
| storage 没写进去 | localStorage 仅同源可写，看返回 `notes` |

---

## 9. 快速参考

- 工具全表：`browser-ctl/references/tools.md`
- ref 与定位符：`browser-ctl/references/refs-and-locator.md`
- 会话复用：`browser-ctl/references/storage-state.md`
- 留痕与证据：`browser-ctl/references/network-capture.md`
