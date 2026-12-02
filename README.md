# ARTEX Skills

ARTEX 平台使用的技能包，遵循 agentskills.io 的 `SKILL.md` 目录规范。

本仓库收录两个互补的技能：

| 层次 | 技能 | 一句话 |
|---|---|---|
| 决策层 | [`auto-task-dispatch`](auto-task-dispatch/SKILL.md) | 收到网站/目标时先侦察、先讨论、明确许可后再下发；用路径图、Gate 与负证据账本把 AI 渗透的偏移与空转关进流程 |
| 执行层 | [`browser-ctl`](browser-ctl/SKILL.md) | 用本机真实 Chrome + curl_cffi 协议复放完成导航、交互、过盾、抓包与登录态复用，零浏览器内核下载 |

## 为什么是这两个

AI 自动化渗透最常见的两类失败：

1. **决策失败**：一拿到目标就直接下发，planner 在运行时现猜范围与方法，导致意图冗余、重复立项、把对话当事实、无限试 payload。
2. **执行失败**：浏览器链路依赖下载内核、Node 包或特定宿主编排，起不来、抓不到包，或者无头指纹过不了人机挑战。

`auto-task-dispatch` 治第 1 类，`browser-ctl` 治第 2 类。前者负责“打不打、打哪里、何时停”，后者负责“怎么稳定地打、怎么留证”。

## 技能一：auto-task-dispatch（决策层）

### 解决的问题

- 给网站 ≠ 下发任务；已授权 ≠ 立即下发。
- description 只写四类内容：强制 CLAUDE-RED、允许并鼓励联网检索（含 CVE 对照）、对话仅参考、技术事实/路线/材料/产出。
- 禁止写入：授权说明、资产范围、其他额外约束。
- goal 单点、可验证。

### 核心流程

```
收到目标
├─ 未明确许可 → 准备模式：只读侦察 → briefing / task-draft → 汇报 → 等确认
└─ 明确许可   → 下发模式：定 goal → 四件套 description → spawn_task → 监控与纠偏
```

### 关键机制

| 机制 | 作用 |
|---|---|
| 路径图 | 把“到目标的路径”拆成可证伪的假设，而不是路线清单 |
| Gate 0–4 + Gate 0.5 | 目标闸 / 组件 CVE 闸 / 负证据闸 / 预算闸 / 风险闸 / 覆盖闸 |
| P0 组件版本 → CVE 对照 | 组件 + 版本 → 受影响区间 → 利用条件；未对照只能记 `untested` |
| 负证据账本 | 没有可复现的结构性拒绝，只能写 `untested`，不能写 `closed/safe` |
| 运行期 hint | 用 `add_task_hint` 纠偏，不直接改任务，保持 goal 一致 |
| 预算与收手 | 单路线 20–30 分钟无新事实换路；出现锁号/DoS/PII/写操作立即硬停 |

### 文件

- `SKILL.md`：完整协议（决策树、description 模板、质检清单、Gate、失败模式）。
- `templates/task-description.md`：description 复制即用模板。
- `templates/stop-card.md`：下发前 5 行停止卡片。
- `checklists/pre-dispatch.md`：下发前质检。
- `checklists/stop-and-coverage.md`：换路/收手检查。

> 该协议默认要求任务侧加载 `claude-red` 技能包；`claude-red` 不在本仓库内，需另行部署。

## 技能二：browser-ctl（执行层）

### 解决的问题

- 不再依赖 `npx` / npm 包 / 下载 chromium：直接驱动本机已安装的 Chrome（或 Edge）。
- 真实浏览器渲染与指纹，适合 SPA、Cloudflare 盾、JS 登录流程。
- 纯 API 场景走 curl_cffi 协议模式，复用登录态批量复放，不再为每条请求开浏览器。
- 内建 CDP 网络留痕与证据落盘，敏感头自动脱敏。

### 三引擎

| 引擎 | 使用场景 | 特点 |
|---|---|---|
| `chrome` | JS 渲染、SPA、Cloudflare、需要真实交互 | DrissionPage 驱动本机 Chrome，有 DOM 快照与 ref |
| `protocol` | 纯 API 探测、越权矩阵、参数枚举 | curl_cffi TLS 指纹降级 + storage_state 复用，不执行 JS |
| `hybrid` | 不确定目标是否受控 | 先协议，命中 403/429/503 或 CF 标记自动切 chrome，返回 `fallback_reason` |

### 标准循环

```
browser_status / browser_connectivity   ← 出问题先自检
browser_navigate                         ← 自动回 DOM 快照（带 ref）+ 开始留痕
browser_click / browser_type / ...       ← 用 ref 交互
browser_network_requests                 ← 看页面真实接口
browser_network_request {index}          ← 取单条全量（超限落 evidence/）
browser_storage_export                   ← 登录成功后导出会话
browser_http_request / browser_http_batch← 带会话批量复放
browser_close                            ← 关浏览器并删除临时 profile
```

### 运行要求

- Windows + 本机 Chrome / Edge（零下载）
- Python 3.9+（`python` 或 `py -3`）
- `pip install -r browser-ctl/requirements.txt`

### 文件

- `SKILL.md`：怎么用（边界、标准循环、引擎选择、常见坑）。
- `README.md`：实现、配置、安装、运行、稳定性与排障。
- `references/`：工具全表、ref 与定位符、storage_state、network capture。
- `cmd/probe.py`：9 步离线端到端自检。

## 安装与路径约定

1. 克隆仓库：

   ```bash
   git clone https://github.com/j5tv9nfzhn-hue/artex-skills.git
   ```

2. 将技能目录放入 ARTEX 的 `skills/` 下：

   ```text
   <ARTEX_ROOT>/skills/auto-task-dispatch/
   <ARTEX_ROOT>/skills/browser-ctl/
   ```

3. 在 ARTEX 的 `mcp_servers` 中注册 `browser-ctl`：

   | 字段 | 值 |
   |---|---|
   | `name` | `browser-ctl` |
   | `transport` | `stdio` |
   | `command` | `python`（或 `py`） |
   | `args` | `["<ARTEX_ROOT>/skills/browser-ctl/mcp_server.py"]` |
   | `enabled` | `true` |

4. 重新加载技能与 MCP 服务器。

> 仓库内所有文档使用 `<ARTEX_ROOT>` 占位，不绑定具体机器盘符或用户目录。

## 目录结构

```text
ARTEX-SKILLS/
├── auto-task-dispatch/
│   ├── SKILL.md
│   ├── checklists/
│   │   ├── pre-dispatch.md
│   │   └── stop-and-coverage.md
│   └── templates/
│       ├── task-description.md
│       └── stop-card.md
├── browser-ctl/
│   ├── SKILL.md
│   ├── README.md
│   ├── mcp_server.py
│   ├── engines/
│   ├── references/
│   ├── tests/
│   ├── cmd/probe.py
│   ├── config.example.json
│   ├── requirements.txt
│   └── start-*.cmd
├── docs/
│   ├── auto-task-dispatch-demo.md
│   └── browser-ctl-demo.md
└── README.md
```

## 文档索引

- [auto-task-dispatch 详细说明与演练](docs/auto-task-dispatch-demo.md)
- [browser-ctl 详细说明与示例](docs/browser-ctl-demo.md)

## 免责声明

本仓库内容仅用于**已获授权的安全测试、红队演练、研究与防御**。使用者需自行确保对目标拥有合法授权，并遵守当地法律法规。作者不对任何未授权或非法使用承担责任。
