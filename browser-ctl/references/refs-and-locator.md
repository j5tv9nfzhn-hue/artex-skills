# ref 与定位符

## ref 从哪来

每次 `browser_navigate` / `browser_snapshot` / 带 `snapshot_after` 的动作都会重建 ref 表：

```
# 登录
url: https://target.test/login
readyState: complete  links:4 forms:1 inputs:3  scroll 0/1200
meta: csrf-token=ab12…, viewport=width=device-width

- [1] heading "Sign in"
- [2] textbox "email" type=email
- [3] textbox/password "password"
- [4] button "Sign in"
- [5] link "Forgot password" -> /forgot
```

`[N]` 就是 ref。后续动作只认这个序号：

```json
{"name": "browser_type", "arguments": {"ref": "2", "text": "admin@x.test"}}
{"name": "browser_click", "arguments": {"ref": "4"}}
```

写法 `"2"`、`2`、`e2`、`ref.2` 都接受。

## 快照里每行有什么

| 位置 | 内容 | 用途 |
| --- | --- | --- |
| `[N]` | ref 序号 | 唯一入参 |
| 第二段 | role（没有 role 属性时按标签推断：link/button/textbox/combobox/heading/form…） | 判断能做什么动作 |
| `"…"` | 可访问名：`aria-label` / `placeholder` / `title` / `alt` / `name` / 关联 label | 找字段 |
| 裸文本 | `innerText` 或 `value` 前 70 字 | 找按钮文案 |
| `-> …` | `href` | 找链接目标 |
| `form:…` | form 的 `action` | 找提交地址 |
| `#id` | 元素 id | 交叉验证 |
| `type=…` | input 类型（`text` 不显示） | 区分 password/hidden/file |
| `(disabled)` `(checked)` `(不可见)` | 状态 | 决定要不要 JS 绕过 |

密码框的 value **不回显**；隐藏元素默认不进快照（`include_hidden: true` 才收）。

## ref 会失效

以下情况 ref 表被重建，旧序号全部作废：

- 任何导航（含 `browser_navigate_back`、点了跳走的链接）
- SPA 重渲染、DOM 被替换
- 换标签页（ref 表按 `tab_id` 分桶）

报 `找不到元素 ref=N（定位符 …）` 时正确做法是重新 `browser_snapshot`，**不要**反复试同一个 ref。

## 也可以直接给选择器

ref 解析失败时，参数会原样当 DrissionPage 定位符用，支持这些前缀：

| 前缀 | 例子 |
| --- | --- |
| `id:` | `id:submit-btn` |
| `css:` | `css:#main > button.submit` |
| `xpath:` | `xpath://button[@type='submit']`（裸 `//` 开头自动按 xpath） |
| `tag:` | `tag:input` |
| `text:` | `text:Sign in` |
| `contain_text:` | `contain_text:Sign` |

裸写 `#id`、`.cls`、`[name=q]` 会被当 css 处理。

选择器命中多个时默认取**第一个**（DrissionPage `ele(locator, index=1)`），要第 n 个用 `css:…:nth-of-type(n)` 或先 `browser_find` 缩小范围。

## 定位失败排查顺序

1. `browser_snapshot {include_hidden: true}` —— 元素可能本身是隐藏的
2. `browser_evaluate` 直接查 DOM：
   ```json
   {"name":"browser_evaluate","arguments":{"function":"return [...document.querySelectorAll('button')].map(b=>[b.id,b.className,b.innerText.trim().slice(0,30),!!b.disabled]);"}}
   ```
3. 元素在 iframe / shadow DOM 里 —— 用 `get_frame` 语义的选择器（`frame:…`）或 `browser_evaluate` 走 JS
4. 被遮挡点不动 —— `browser_click {"ref":"N","element_is_tricky":true}` 走 JS 点击
