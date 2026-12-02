# browser-ctl — ARTEX 浏览器技能（本机 Chrome / DrissionPage + curl_cffi）

替换掉原来那套跑不起来的浏览器链路：

| | 上一代 | 现在 |
| --- | --- | --- |
| MCP | `npx` 起的 npm 包（stdio） | `E:\Python\python.exe mcp_server.py`（stdio，自研） |
| 浏览器内核 | 需要先下载 chromium（**本机没有**，缓存目录 0.02 MB 空壳 → 连接报 `context canceled`） | DrissionPage 驱动**已装的 Chrome 158**，零下载 |
| 配套 CLI | 全局 npm 包（**模块缺失**，`MODULE_NOT_FOUND`） | 无外部 CLI；MCP 工具 + `cmd/probe.py` 自检 |
| 协议复放 | 无 | curl_cffi TLS 指纹降级 + storage_state 复用 |
| 留痕 | 依赖宿主往 MCP 启动参数里注入 `--proxy-server` | 引擎内建 CDP 抓包，另可配 `proxy` 接捕获代理 |

命名（2026-11-30 定稿）：技能目录 `skills\browser-ctl`，MCP 服务器名 `browser-ctl`，工具调用前缀 `mcp__browser-ctl__`。**不依赖任何 Node 包，也不再沿用上一代的名字。**

---

## 核心流程

```
config.example.json → config.json（.gitignore）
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

## 功能

- 导航 / DOM 快照（带 ref）/ 点击 / 输入 / 下拉 / 按键 / 悬停 / 勾选 / 文件上传 / 元素拖拽 / 拖放文件
- JS 求值并序列化、`browser_html` / `browser_page_text` / `browser_find`
- **document-start 注入**（`browser_add_init_js`，即 CDP `Page.addScriptToEvaluateOnNewDocument`）：stub 登录 bootstrap、装 fetch/XHR hook、中和路由守卫
- CDP 网络留痕：清单 + 单条全量，敏感头自动脱敏，超限落 `evidence/`
- 多标签页、后退刷新、窗口尺寸、媒体仿真、console 回读、dialog 处理
- `storage_state` 导出/导入（cookies + localStorage + sessionStorage）
- 协议模式 HTTP：curl_cffi 指纹降级、复用会话、批量复放、回等价 curl
- `browser_status` / `browser_connectivity` 自诊断（不再是干巴巴的 `context canceled`）

共 **42 个工具**：25 个沿用上一代的名字（`browser_navigate` / `browser_click` / `browser_drag` …），17 个新增。全表见 [references/tools.md](references/tools.md)。

## 环境要求

- Windows + 本机 Chrome（或 Edge）；**不需要** Node / npx / npm
- Python 3.9+（本机 `E:\Python\python.exe` = 3.13.17）
- 依赖见 `requirements.txt`：`DrissionPage==4.1.1.4`、`curl_cffi==0.17.0`、`psutil>=5.9.0`

## 安装

```bat
E:\Python\python.exe -m pip install -r requirements.txt
copy config.example.json config.json
E:\Python\python.exe -m pytest tests -q
E:\Python\python.exe cmd\probe.py
```

`cmd/probe.py`（或双击 `start-probe.cmd`）跑 9 步端到端自检：起 Chrome → 导航 → ref 交互 → JS → 留痕 → 截图 → storage_state → 协议请求 → document-start 注入。**全程不触外网**（用本地临时页 + Chrome 自身的 DevTools 端点）。全通过再接进 ARTEX。

## 配置

优先级：`DEFAULTS` < `config.example.json` < `config.json` < 环境变量。`_` 开头的键是注释。

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `engine` | `chrome` | `chrome` / `protocol` / `hybrid`（协议优先，被判受控自动切内核） |
| `chrome_path` | 空 | 留空自动找本机 Chrome/Edge |
| `local_port` | `0` | 0 = 每次挑空闲调试端口 |
| `unique_profile` | `true` | 每次起独立临时 profile，不碰日常 Chrome 用户数据 |
| `headless` | `false` | true 走 `--headless=new` |
| `offscreen` | `true` | 有界面时把窗口挪到屏外 + 压底 + 降 IDLE 优先级 |
| `offscreen_minimize` / `offscreen_hide` | `false` | **别乱开**：最小化或隐藏会让 Chrome 停止出帧，截图直接超时 |
| `user_agent` | Chrome/158 UA | 无界面内核默认 UA 带 `HeadlessChrome`，必须覆写 |
| `proxy` | 空 | `http://127.0.0.1:7897` 之类；接 ARTEX 捕获代理就填它的地址 |
| `block_hosts` | Google 遥测 5 项 | 挡更新/遥测，避免污染留痕 |
| `snapshot_max_nodes` | `400` | 单次快照节点上限 |
| `body_limit` | `20000` | 回传给 LLM 的字符上限，超出落 `evidence/` |
| `capture_limit` | `200` | 每标签页留痕条数上限 |
| `capture_types` | `document,xhr,fetch,websocket` | 清单过滤器；**必须含 document**，空数组=不过滤 |
| `max_tabs` | `10` | 超过拒绝开新标签 |
| `start_fail_threshold` | `3` | 连续启动失败 N 次熔断 |

环境变量覆盖：`ARTEX_BROWSER_CONFIG` / `ARTEX_BROWSER_ENGINE` / `ARTEX_BROWSER_PROXY` / `ARTEX_BROWSER_PORT` / `ARTEX_BROWSER_CHROME_PATH` / `ARTEX_BROWSER_LOG_LEVEL`。

## 运行

接进 ARTEX（已按此写好库中 `mcp_servers` id=2）：

| 字段 | 值 |
| --- | --- |
| `name` | `browser-ctl` |
| `transport` | `stdio` |
| `command` | `E:\Python\python.exe` |
| `args` | `["C:\\Users\\Administrator\\Desktop\\ARTEX程序\\skills\\browser-ctl\\mcp_server.py"]` |
| `enabled` | `true` |

手动跑：`start-mcp.cmd`（可加 `--headless` / `--headed` / `--config=path` / `--proxy <url>`）。

## 输出文件

| 目录 | 内容 |
| --- | --- |
| `evidence/` | 超限时落盘的完整响应体 / HTML / JS 结果（含未脱敏原值，**等同凭据**） |
| `screenshots/` | 截图（引擎强制补 `.png`；DrissionPage 默认是 `.jpg`） |
| `storage_state/` | 导出的会话（cookies + storage，**等同凭据**） |
| 临时 `%TEMP%\artex-browser-chrome\*` | Chrome profile，`browser_close` 或进程退出时删除 |

三个输出目录都在 `.gitignore` 里。

## 稳定性

- 启动重试 4 次、退避递增，连续失败达 `start_fail_threshold` 熔断，避免 agent 反复重试堆满 chrome 进程
- 后台守护线程持续把浏览器进程降 IDLE 优先级、窗口压屏外
- `--disable-backgrounding-occluded-windows` 等三个反节流 flag：屏外窗口继续出帧，截图不卡
- 协议引擎按 `chrome142 → chrome → chrome136 → chrome133a → safari18_0 → edge101` 逐级降级（curl_cffi 0.17.0 逐个实测可用），结果里回 `downgraded_from`
- 大响应只回预览 + 文件路径，防上下文爆掉；留痕按标签页分桶，切页不串
- 退出时 `atexit` 关浏览器并删临时 profile

## 常见问题

**报 `浏览器启动失败` / `context canceled`**
先 `python cmd\probe.py`。九成是 Chrome 路径不对（改 `chrome_path`）或 `proxy` 指向了一个没在监听的端口（`connectivity` 会直接说"不可达"）。

**截图超时 `Page.captureScreenshot`**
窗口被最小化或隐藏就不出帧。确认 `offscreen_minimize` / `offscreen_hide` 是 `false`（默认即是）。

**`找不到元素 ref=N`**
每次导航/点击后 ref 表重建，旧 ref 失效。重新 `browser_snapshot` 再操作；确实要自己写选择器时支持 `css:` / `xpath:` / `id:` / `tag:` / `text:` 前缀。

**留痕是空的**
两因：一是 `capture_types` 漏了 `document`（默认已含）；二是抓包按标签页生效且要等下一次调用「抽干」。换标签后先 `browser_capture_start`。

**协议模式没有快照**
`engine=protocol/hybrid` 时不执行 JS，返回值里会写 `note`。需要渲染传 `{"engine":"chrome"}`。

**curl_cffi 报 `Impersonating chrome-131 is not supported`**
指纹名不带连字符版本号。0.17.0 实测可用：`chrome142 / chrome / chrome136 / chrome133a / chrome124 / safari18_0 / safari17_0 / safari15_5 / edge101 / tor145`；`chrome-131`、`firefox_133` 这类写法不存在。降级链写死在 `protocol_http.IMPERSONATE_CHAIN`。

**想复用登录态但 storage 没写进去**
localStorage 只在同源可写。`browser_storage_apply` 会先导航到导出时的 URL 再灌，跨源场景看返回的 `notes`。

## 目录结构

```text
skills/browser-ctl/
├── mcp_server.py          # 主程序：stdio JSON-RPC MCP，42 个工具
├── browser_session.py     # Chrome 启停 / 线程本地 / 屏外守护 / 失败熔断
├── page_snapshot.py       # DOM 快照 + ref 表
├── net_capture.py         # 留痕缓存 + evidence 落盘
├── session_store.py       # storage_state 导出/导入
├── protocol_http.py       # curl_cffi 客户端 + TLS 指纹降级
├── connectivity.py        # 启动前自检 (name, ok, detail)
├── config.py              # DEFAULTS + config.json + 环境变量
├── engines/
│   ├── __init__.py        # 引擎注册表（config.engine 选后端）
│   ├── common.py          # 共用工具：URL 校验 / 脱敏 / 截断 / 定位符归一
│   ├── chrome.py          # chrome 引擎实现体
│   └── protocol.py        # protocol 引擎实现体
├── cmd/probe.py           # 9 步端到端自检（离线）
├── references/            # tools / refs-and-locator / storage-state / network-capture
├── tests/                 # 71 个纯逻辑单测，不触浏览器不触网
├── config.example.json
├── requirements.txt
├── conftest.py
├── start-mcp.cmd
├── start-probe.cmd
└── SKILL.md
```

## 回滚与改名说明

**上一代实现的备份已按要求删除**（原技能目录与 `mcp_servers` 原行都不再保留）。当前库内 `mcp_servers` id=2 的真实值：`name=browser-ctl`、`transport=stdio`、`command=E:\Python\python.exe`、`args=["<本目录>\mcp_server.py"]`、`enabled=true`。

要退回上一代：自行装回那个 npm 包，把 `command` 改回 `npx`、`args` 换成 `["<包名>", "--headless"]` 即可——本技能内不再保留其名称与文件。

改名已同步处理的部分：技能目录换成 `browser-ctl`；`mcp_servers.name` 与 `args` 路径同步更新；`agent_skill_visibility.skill_name`（8 行）与 `skill_usage`（20 行）一并改名，历史不丢；`mcp_tools_cache` 中该服务器的旧缓存已清空，ARTEX 首次连接会重新发现 42 个工具。
