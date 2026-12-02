# auto-task-dispatch 详细说明与演练

本文用一个**虚构目标** `chat.example.test`（在线多模型对话站）演示：从收到网站、准备阶段侦察、用户许可、下发任务，到规划者首轮立项、执行者取证、事实回流、运行期纠偏与收手的完整流程。

> 文中目标、域名、版本、字段均为示例，不对应任何真实资产。

---

## 1. 一句话原则

- **给网站 ≠ 下发任务。**
- **已授权 ≠ 立即下发。**
- 只有用户明确说“下发 / 派发 / 开始 / 起任务”，才进入下发模式。

---

## 2. 准备模式（未获许可）

只做只读、低影响的侦察，产出 briefing 与 task-draft，并向用户汇报：

1. 目标与资产清单（域名 / IP / 端口 / 证书 / 技术栈）
2. 已实测事实（`observed`）与待验证推测（`inferred`）
3. 候选攻击面与优先级 P1–Pn（新协议默认含 P0 组件 CVE 对照）
4. 低概率方向（避免后续重复投入）
5. 参考材料路径
6. 待确认问题

示例产物：

```text
recon/
├── config_public.json
├── chat_models.json
├── crt.json
└── frontend_chunks/
chat.example.test-briefing.md
chat.example.test-task-draft.md
```

**禁止**：`spawn_task`、批量扫描、爆破、漏洞利用、写/删、购买、真实资金操作。

---

## 3. 用户许可后：定 goal 与参数

用户原话示例：

> “可以，按这个草稿下发吧。”

下发参数示例：

| 参数 | 值 | 说明 |
|---|---|---|
| `description` | 见下方模板 | 只含四件套 |
| `goal` | `获取上游模型供应商 API Key 明文与调用地址` | 单点、可验证 |
| `seed_first_intent` | `false` | 复杂目标先规划 |
| `plan_heartbeat_seconds` | `300` | 需要快反馈 |
| `parent_ref` | 父任务 id（如有） | 建立父子关联 |
| `timeout_seconds` | 不设或按需 | 不设则不限时 |

### description 示例（四件套）

```markdown
对 chat.example.test（Web 主站 + API 网关 + 子域模型网关）获取上游模型供应商 API Key 明文与调用地址

【强制执行要求】
1) 全局强制使用 CLAUDE RED SKILLS：每一轮规划与执行前先加载 claude-red 技能索引，按攻击面 Read 对应子技能（web/offensive-auth-bypass、api/offensive-api-security、web/offensive-ssrf、auth/offensive-jwt、cloud/offensive-cloud 等），严格按其步骤执行，不得跳过。
2) 允许并鼓励联网检索：学术论文、NVD API、GitHub Advisory（GHSA）、厂商通告、修复 commit/patch、npm/PyPI 版本元数据；用「组件 + 版本 → 受影响区间 → 利用条件」确认已知漏洞。注意：仅凭 banner / 版本字符串不判定受影响，须版本区间与行为双证。
3) 以下对话/附件/落盘材料仅作提示参考，以实测为准，避免臆测与偏移。
4) 直连异常时可选系统代理（海外 IP）。

【技术事实（已实测，供参考）】
- 主站 Next.js（App Router）+ OpenAI 兼容网关 /v1/*，管理面板 /panel。
- 子域 api.chat.example.test、img.chat.example.test。
- 注册开放、邮箱验证关闭；/api/status 回显版本与渠道数。
- 管理端字段从前端还原：base_url、api_key、channel 列表。

【参考路线（优先次序，非强制）】
P0 组件版本指纹 → CVE 对照：枚举框架/中间件/依赖版本，检索 NVD / GHSA / 修复 commit，确认受影响区间并做窗口内行为验证；仅凭 banner 不许判定受影响，须版本区间 + 行为双证。
P1 管理端配置读取：注册普通账号 → 测 /api/admin/* 是否仅校验登录、IDOR、mass-assignment → 读 key/base_url。
P2 网关鉴权：默认口令 / 默认 JWT secret / 会话伪造。
P3 SSRF：渠道测试、图片抓取、知识库外链抓取。
P4 供应链：one-api / new-api 等组件的源码、默认配置与历史 CVE。

【参考：低概率方向（避免重复投入）】
前端硬编码 key、.env/.git/sourcemap、纯端口扫描、纯提示注入索要 key。

【参考材料（本机）】
uploads/、recon/、*-briefing.md

【产出要求】
取得上游供应商 API Key 明文与调用地址（base_url/endpoint），按 CLAUDE-RED reporting 规范留证据与复现。
```

### goal

```text
获取上游模型供应商 API Key 明文与调用地址
```

**不写**方法、范围、约束、验收标准。

---

## 4. 下发后的第一轮规划（planner）

planner 不直接打目标，它做：

1. 加载 `claude-red` 索引，预选子技能池；
2. 把 description 拆成可证伪的路径图；
3. 先过 Gate 0.5（组件 CVE 闸），再排业务面；
4. 吐出第一批 intent。

首轮 intent 示例：

| # | intent | 目的 | 关联技能 |
|---|---|---|---|
| A1 | 识别 Next.js / 网关版本，检索 NVD/GHSA/修复 commit，确认受影响区间并做窗口内验证 | 组件 CVE 对照（P0） | recon + auth-bypass |
| A2 | 枚举公开面与注册流程（`/api/status`、`/api/config`、sign-up） | 找鉴权模型与入口 | api-security |
| A3 | 管理端鉴权 / 越权 / mass-assignment | 直达 key 配置 | idor + auth |
| A4 | 上游代理 / SSRF 面（渠道测试、图片抓取） | 拿 base_url / 内网 | ssrf |
| A5 | 供应链：组件源码、默认口令、默认 secret、历史 CVE | 低成本高命中 | 供应链 |

---

## 5. 执行者（worker）怎么取证

每个 intent 都按“最小决定性实验”跑，并区分事实与推测。

### A1 示例：组件版本 → CVE

1. 指纹：响应头、`buildId`、`/_next/static/chunks`、`package.json` 泄露；
2. 联网：NVD API / GHSA 检索；
3. 适用性：版本区间 + 行为双证；
4. 命中才 `report_finding`，附 curl 与响应片段；
5. 不命中写 `record_fact`，标明 `closed`（有结构性拒绝）或 `untested`（未测）。

> 关键：没有联网授权，CVE 编号、影响区间、修复 commit 与利用形状都无从得知；未对照 CVE 的组件只能记 `untested`。

### A3 示例：管理端越权

1. 未登录基线：`/api/admin/config` → 401/403；
2. 注册普通账号，确认会话有效；
3. 测 mass-assignment：`PATCH /api/user/self` 带 `role` / `permissions`；
4. 测 IDOR：改 userId 读他人渠道；
5. 命中后验证能否读 `api_key` / `base_url`（2 跳内到目标）。

---

## 6. 事实回流与运行期纠偏

worker 写回事实后，planner 下一轮据此砍路 / 加路：

- CVE 不适用 → Gate 1 关闭，转业务面；
- 发现组件版本 → 追加对应历史 CVE / 默认配置测试；
- 某接口需 admin → 标记为“依赖某会话”的后续 intent，不重复立项。

运行期用 `add_task_hint` 纠偏，不直接改任务：

```text
【规划纠偏】CVE-XXXX 已验证不适用，停止在框架版本上花预算，转管理端配置读取。
【避免重复】/api/playground 已确认不代抓 URL，别再测 SSRF。
【主攻方向】优先用已注册会话测 mass-assignment 提权到 admin。
```

---

## 7. 收手与产出

目标达成后：最小 PoC → 立即停，不扩大。

收手输出三件事：

1. **覆盖范围**：哪些路径成功、哪些关闭；
2. **未测清单**：哪些组件/接口没测；
3. **负证据账本**：

| 路线/假设 | 决定性测试 | 响应/证据 | 结论 | 剩余缺口 |
|---|---|---|---|---|
| Next.js 鉴权绕过 | 中间件头 + 受保护路由 | 403 / 已修补 | closed | 无 |
| 管理端越权 | 普通账号 + role 写入 | 写入被忽略 | closed | 无 |
| 渠道测试 SSRF | 受控回调 | 无回连 | untested | 需 admin |

硬规则：

- 没有可复现的结构性拒绝，只能写 `untested`；
- `frontier=0` 不等于收手，要看未测清单；
- 出现锁号、DoS、真实用户数据、写操作、资金 → 立即硬停。

---

## 8. 下发前自检

1. 用户明确说“下发”了吗？
2. goal 是否只有一个点？
3. description 有没有混进授权 / 范围 / 额外约束？
4. 四件套齐了吗？
5. 事实和推测分开了吗？
6. 低概率方向写了吗？
7. P0 组件 CVE 对照写进路线了吗？
8. 下发后怎么监控与纠偏？
9. 停止条件、预算、负证据账本写了吗？
10. 识别出的组件版本都对照过 NVD / GHSA 了吗？
