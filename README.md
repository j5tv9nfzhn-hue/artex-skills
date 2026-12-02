# ARTEX Skills

ARTEX 平台使用的技能包（agentskills.io 规范的 `SKILL.md` 目录结构）。

本仓库只收录两个技能：`auto-task-dispatch` 与 `browser-ctl`，可直接放入 ARTEX 的 `skills/` 目录使用。

## 技能列表

| 技能 | 说明 |
|---|---|
| [`auto-task-dispatch`](auto-task-dispatch/SKILL.md) | AUTO 智能体收到网站/目标时的任务下发协议：先侦察起草、多轮讨论，用户明确许可后才下发；description 四件套；单点 goal；换路/收手判定；组件版本→CVE 联网对照（NVD/GHSA/修复 commit）为默认步骤 |
| [`browser-ctl`](browser-ctl/SKILL.md) | 浏览器操作与流量留痕（本机 Chrome + DrissionPage 驱动，curl_cffi 协议复放） |

## 目录结构

```
ARTEX-SKILLS/
├── auto-task-dispatch/
│   ├── SKILL.md
│   ├── checklists/     # 下发前质检、换路/收手检查
│   └── templates/      # 任务描述模板、停止卡片
└── browser-ctl/
```

## 使用方式

1. 克隆本仓库。
2. 将需要的技能目录复制到 ARTEX 的 `skills/` 下（保持 `SKILL.md` 结构不变）。
3. 重新加载对应技能即可。

### auto-task-dispatch

- `SKILL.md`：完整协议；
- `templates/task-description.md`：description 复制即用模板；
- `templates/stop-card.md`：下发前 5 行停止卡片；
- `checklists/pre-dispatch.md`、`checklists/stop-and-coverage.md`：质检与收手清单。

> 注：该协议默认要求任务侧加载 `claude-red` 技能包；`claude-red` 不在本仓库内，需另行部署。

## auto-task-dispatch 要点

- 给网站 ≠ 下发任务：先侦察、先起草、先讨论，用户明确许可后才 `spawn_task`。
- description 只含四件套：强制 CLAUDE-RED、允许并鼓励联网检索（含 CVE 对照）、对话仅参考、技术事实/路线/材料/产出。
- 禁止写入：授权说明、资产范围、其他额外约束。
- goal 单点、可验证。
- 默认路线 **P0 组件版本指纹 → CVE 对照（NVD/GHSA/修复 commit）→ 窗口内行为验证**；未对照 CVE 的组件只能记 `untested`。
- 换路/收手靠 Gate 0–4 + Gate 0.5（组件闸）与负证据账本，不靠感觉。

## 免责声明

本仓库内容仅用于**已获授权的安全测试、红队演练、研究与防御**。使用者需自行确保对目标拥有合法授权，并遵守当地法律法规。作者不对任何未授权或非法使用承担责任。
