# 工具全表

全部通过 MCP 服务器 `browser-ctl` 暴露，实际调用名为 `mcp__browser-ctl__<工具名>`。
标 ★ 的是与上一代浏览器 MCP 同名保留的（agent 历史提示词里的调用名不用改）。实际前缀为 `mcp__browser-ctl__`。

## 诊断

| 工具 | 关键参数 | 说明 |
| --- | --- | --- |
| `browser_status` | — | 引擎、实例地址、PID、标签数、profile、抓包计数、失败连击数 |
| `browser_connectivity` | — | 7 项启动前自检，逐条给可读结论 |
| `browser_open_browser` | `url` `snapshot` | 显式拉起 Chrome（默认惰性：首次导航才起） |
| `browser_restart` | — | 重启内核 |
| `browser_close` | — | 关浏览器并删临时 profile |

## 导航与读取

| 工具 | 关键参数 | 说明 |
| --- | --- | --- |
| `browser_navigate` ★ | `url`* `snapshot` `capture` `wait_idle` `tab_id` `engine` `headers` `impersonate` `state_path` `use_state` | 返回 `url`/`title`/`tab_id`/`refs`/`snapshot`/`captured` |
| `browser_navigate_back` ★ | `tab_id` | 后退 + 新快照 |
| `browser_refresh` | `snapshot` `tab_id` | 刷新 |
| `browser_snapshot` ★ | `tab_id` `max_nodes` `include_hidden` | 重取 ref 表 |
| `browser_find` ★ | `text` / `regex` `flags` | 在快照文本里定位，返回命中行 |
| `browser_html` | `selector` `as_text` | HTML / innerText，超 `body_limit` 落 evidence |
| `browser_page_text` | `tab_id` | 整页正文 |
| `browser_wait_for` ★ | `kind` `text`/`value` `time`/`timeout` | `load`/`url`/`title`/`ele`/`hidden`/`alert`/`downloads`/`sleep` |

## 交互

| 工具 | 关键参数 | 说明 |
| --- | --- | --- |
| `browser_click` ★ | `ref`* `element_is_tricky`(JS 点击) `double_click` `button` `snapshot_after` | 返回 `navigated` 与 `alert` |
| `browser_type` ★ | `ref`* `text` `clear` `submit` `snapshot_after` | `submit` 三级兜底，回 `submitted_via` |
| `browser_fill_form` ★ | `fields`* | `[{ref,value,submit}]` 批量填 |
| `browser_select_option` ★ | `ref`* `values`* `by` | `value`/`text`/`index`；失败会回可选值列表 |
| `browser_press_key` ★ | `key`* `ref` | 名称或单字符，`ESC`→`ESCAPE` 等别名自动补 |
| `browser_hover` ★ | `ref`* `snapshot_after` | 触发悬浮层 |
| `browser_check` | `ref`* `checked` | 勾/取消并**回读** `confirm` |
| `browser_file_upload` ★ | `paths`* `ref` | 先声明路径再点触发元素（DrissionPage 方式） |
| `browser_drop` ★ | `target`* `paths` `text`/`data` | 向元素拖放本机文件或文本（`actions.drag_in`） |
| `browser_drag` ★ | `source` `target`* | 元素→元素拖拽；`drag_to` 失败自动退化鼠标轨迹并回 `via` |
| `browser_evaluate` ★ | `function`* `args` `as_expr` | 序列化返回值，超限落 evidence |
| `browser_run_code_unsafe` ★ | `code`* | 同 evaluate，名字沿用旧工具 |
| `browser_handle_dialog` ★ | `action`* `prompt_text` `timeout` | accept/dismiss |
| `browser_resize` ★ | `width`* `height`* | 改窗口尺寸 |
| `browser_emulate_media` ★ | `media`* `features` | CDP `Emulation.setEmulatedMedia` |
| `browser_tabs` ★ | `action`* `tab_id` `url` | `list`/`new`/`select`/`close`，受 `max_tabs` 限 |

## 留痕与会话

| 工具 | 关键参数 | 说明 |
| --- | --- | --- |
| `browser_network_requests` ★ | `limit` `host` `filter`/`keyword` `status` `types` | 紧凑清单（不含全量头，省 token） |
| `browser_network_request` ★ | `index`* | 单条全量：请求头/POST/响应头/体；超限落 evidence 并回路径 |
| `browser_capture_start` | `targets` `resource_type` `method` `clear` | 重设抓包条件 |
| `browser_capture_clear` | — | 清当前标签页缓存 |
| `browser_console_messages` ★ | `level` `clear` | 前端报错、泄露的调试信息 |
| `browser_cookies` | — | 长值缩略后的 cookie 列表 |
| `browser_set_headers` | `headers`* | 附加自定义头（WAF/越权测试） |
| `browser_add_init_js` | `script` / `remove` | **document-start 注入**（CDP `Page.addScriptToEvaluateOnNewDocument`）：stub bootstrap、装 fetch/XHR hook、中和路由守卫 |
| `browser_storage_export` | `name` | 导出 cookies+local/sessionStorage，回文件路径 |
| `browser_storage_apply` | `path` / `name` | 灌回会话（先导航同源再写 storage） |

## 协议引擎

| 工具 | 关键参数 | 说明 |
| --- | --- | --- |
| `browser_http_request` | `url`* `method` `headers` `params` `data` `json` `cookies` `state_path` `use_state` `impersonate` `timeout` `follow_redirects` `as_curl_only` | curl_cffi，指纹自动降级；回 `status`/`headers`/`body`/`redirects`/`curl` |
| `browser_http_batch` | `requests`* `stop_on_error` | 批量复放，一次跑完越权矩阵/参数枚举 |

`*` = 必填。所有布尔参数都能吃 `"true"/"1"/"yes"/"on"`；数组能吃 JSON 字符串或逗号分隔；对象能吃 JSON 字符串、`"K: V"` 多行、或 `[{name,value}]`。
