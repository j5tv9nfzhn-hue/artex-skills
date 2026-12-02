# -*- coding: utf-8 -*-
"""ARTEX 浏览器 MCP 服务器（stdio）。

主程序，对应 grokRegister-cpa 里 grok_register_ttk.py 的位置：
薄壳 start-mcp.cmd 用 `python.exe mcp_server.py` 拉起来，参数原样透传。

协议：MCP stdio = **换行分隔的 JSON-RPC 2.0**（不是 LSP 的 Content-Length 帧）。
ARTEX 侧已实测支持 2025-06-18 与 2024-11-05，工具名会被拼成 `mcp__browser-ctl__<name>`，
所以这里的工具名与上一代浏览器 MCP 已缓存的 25 个**保持一致**，agent 已学的调用名不失效。

纪律：stdout 只走协议帧，日志一律 stderr（否则 ARTEX 的 JSON 解码会炸）。
"""
from __future__ import annotations

import atexit
import json
import os
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import browser_session as bs  # noqa: E402
import connectivity  # noqa: E402
import engines  # noqa: E402
from config import load_config  # noqa: E402
from engines import chrome as E  # noqa: E402
from engines import protocol as P  # noqa: E402

SERVER_NAME = "browser-ctl"
SERVER_VERSION = "2.0.0"
PREFERRED_PROTOCOL = "2025-06-18"
SUPPORTED_PROTOCOLS = {"2025-06-18", "2024-11-05"}
BLOCKED_MARKERS = ("cf-chl", "just a moment", "enable javascript", "attention required",
                   "checking your browser", "verifyyourown", "captcha")


def log(message: str) -> None:
    sys.stderr.write(f"[artex-browser-mcp] {message}\n")
    sys.stderr.flush()


# ---------------------------------------------------------------- 参数取值

def _s(args: Dict, key: str, default: str = "") -> str:
    value = args.get(key, default)
    return default if value is None else str(value)


def _b(args: Dict, key: str, default: bool) -> bool:
    value = args.get(key, default)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "on")
    return bool(value) if value is not None else default


def _i(args: Dict, key: str, default: int = 0) -> int:
    try:
        return int(args.get(key, default) or default)
    except (TypeError, ValueError):
        return default


def _f(args: Dict, key: str, default: float = 0.0) -> float:
    try:
        return float(args.get(key, default) or default)
    except (TypeError, ValueError):
        return default


def _l(args: Dict, key: str) -> List:
    value = args.get(key)
    if value is None or value == "":
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return [part.strip() for part in value.split(",") if part.strip()]
        return parsed if isinstance(parsed, list) else [parsed]
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _d(args: Dict, key: str) -> Dict:
    value = args.get(key)
    if not value:
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            pairs = {}
            for line in value.splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    pairs[k.strip()] = v.strip()
            value = pairs
    if isinstance(value, list):
        from engines.common import parse_kv_pairs

        return parse_kv_pairs(value)
    return dict(value) if isinstance(value, dict) else {}


# ---------------------------------------------------------------- 引擎派发

def _looks_blocked(status: int, body: str) -> bool:
    if status in (403, 429, 503) and status != 200:
        return True
    head = (body or "")[:4000].lower()
    return any(marker in head for marker in BLOCKED_MARKERS)


def _navigate(args: Dict) -> Dict:
    cfg = bs.cfg() or load_config()
    engine = engines.resolve(cfg.get("engine", "chrome"))
    url = _s(args, "url")

    if engine in ("protocol", "hybrid"):
        forced = _s(args, "engine")
        want_browser = forced.lower() in ("chrome", "browser")
        if not want_browser:
            try:
                got = P.http_request("GET", url=url, headers=_d(args, "headers") or None,
                                     state_path=_s(args, "state_path"),
                                     use_state=_b(args, "use_state", True),
                                     impersonate=_s(args, "impersonate"))
            except Exception as exc:  # noqa: BLE001
                if engine == "protocol":
                    raise
                got = {"status": 0, "body": str(exc), "engine": "protocol"}
            if got.get("status") and not _looks_blocked(got["status"], got.get("body", "")) \
                    and not want_browser:
                if _b(args, "snapshot", True):
                    got["note"] = "协议模式：未执行 JS，故无 DOM 快照；要渲染请用 engine=chrome 或 browser_open_browser"
                return got
            if engine == "protocol":
                got["note"] = "疑似 JS/盾拦截，但 engine=protocol 不会自动开浏览器；改 hybrid 或 chrome"
                return got
            got["fallback_reason"] = f"协议模式被判为受控（status={got.get('status')}）→ 切 chrome 内核"

    out = E.navigate(url=url, tab_id=_s(args, "tab_id"),
                     snapshot=_b(args, "snapshot", True),
                     capture=_b(args, "capture", True),
                     wait_idle=_b(args, "wait_idle", True))
    if engine == "hybrid":
        out["engine"] = "hybrid→chrome"
    return out


def _open_browser(args: Dict) -> Dict:
    browser_obj, page_obj = bs.start_browser()
    info = bs.runtime_info()
    info["checks"] = connectivity.format_check_results(
        connectivity.run_connectivity_checks(bs.cfg() or load_config()))
    if _s(args, "url"):
        info["navigate"] = E.navigate(_s(args, "url"), snapshot=_b(args, "snapshot", True))
    return info


DISPATCH = {
    "browser_status": lambda a: {"chrome": E.status(), "protocol": P.status(),
                                 "config_keys": sorted((bs.cfg() or {}).keys()),
                                 "engine": (bs.cfg() or {}).get("engine", "chrome")},
    "browser_connectivity": lambda a: {"text": connectivity.format_check_results(
        connectivity.run_connectivity_checks(bs.cfg() or load_config()))},
    "browser_open_browser": _open_browser,
    "browser_navigate": _navigate,
    "browser_snapshot": lambda a: E.snapshot(tab_id=_s(a, "tab_id"),
                                             max_nodes=_i(a, "max_nodes"),
                                             include_hidden=_b(a, "include_hidden", False)),
    "browser_click": lambda a: E.click(_s(a, "ref"), tab_id=_s(a, "tab_id"),
                                       by_js=_b(a, "element_is_tricky", False),
                                       double=_b(a, "double_click", False),
                                       button=_s(a, "button", "left"),
                                       snapshot_after=_b(a, "snapshot_after", True)),
    "browser_type": lambda a: E.fill(_s(a, "ref"), _s(a, "text"), tab_id=_s(a, "tab_id"),
                                     clear=_b(a, "clear", True), submit=_b(a, "submit", False),
                                     snapshot_after=_b(a, "snapshot_after", True)),
    "browser_fill_form": lambda a: {"filled": [
        E.fill(_s(item, "ref") or _s(item, "element"), _s(item, "value"),
               tab_id=_s(a, "tab_id"), submit=_b(item, "submit", False),
               snapshot_after=False)
        for item in _l(a, "fields") if isinstance(item, dict)]},
    "browser_select_option": lambda a: E.select_option(_s(a, "ref"), _l(a, "values"),
                                                       tab_id=_s(a, "tab_id"),
                                                       by=_s(a, "by", "value")),
    "browser_press_key": lambda a: E.press(_s(a, "key"), ref=_s(a, "ref"), tab_id=_s(a, "tab_id")),
    "browser_hover": lambda a: E.hover(_s(a, "ref"), tab_id=_s(a, "tab_id"),
                                       snapshot_after=_b(a, "snapshot_after", True)),
    "browser_check": lambda a: E.set_checked(_s(a, "ref"), on=_b(a, "checked", True),
                                             tab_id=_s(a, "tab_id")),
    "browser_file_upload": lambda a: E.upload(_l(a, "paths"), ref=_s(a, "ref"),
                                              tab_id=_s(a, "tab_id")),
    "browser_drop": lambda a: _drop(a),
    "browser_drag": lambda a: _drag(a),
    "browser_evaluate": lambda a: E.evaluate(_s(a, "function"), tab_id=_s(a, "tab_id"),
                                             args=_l(a, "args"), as_expr=_b(a, "as_expr", False)),
    "browser_run_code_unsafe": lambda a: E.evaluate(_s(a, "code"), tab_id=_s(a, "tab_id"),
                                                    args=_l(a, "args")),
    "browser_find": lambda a: E.find(text=_s(a, "text"), regex=_s(a, "regex"),
                                     tab_id=_s(a, "tab_id"), flags=_s(a, "flags", "i")),
    "browser_wait_for": lambda a: E.wait_for(_s(a, "time") and "sleep" or _s(a, "kind", "load"),
                                             value=_s(a, "text") or _s(a, "value"),
                                             timeout=_f(a, "time") or _f(a, "timeout") or 10,
                                             tab_id=_s(a, "tab_id")),
    "browser_take_screenshot": lambda a: E.screenshot(name=_s(a, "filename"), ref=_s(a, "ref"),
                                                      full_page=_b(a, "full_page", False),
                                                      as_base64=_b(a, "base64", False),
                                                      tab_id=_s(a, "tab_id")),
    "browser_tabs": lambda a: E.tabs(action=_s(a, "action", "list"), tab_id=_s(a, "tab_id"),
                                     url=_s(a, "url")),
    "browser_navigate_back": lambda a: E.back(tab_id=_s(a, "tab_id")),
    "browser_refresh": lambda a: E.refresh(tab_id=_s(a, "tab_id"), snapshot=_b(a, "snapshot", True)),
    "browser_html": lambda a: E.html(tab_id=_s(a, "tab_id"), selector=_s(a, "selector"),
                                     as_text=_b(a, "as_text", False)),
    "browser_page_text": lambda a: E.page_text(tab_id=_s(a, "tab_id")),
    "browser_add_init_js": lambda a: E.add_init_js(script=_s(a, "script"), tab_id=_s(a, "tab_id"),
                                                   remove=_b(a, "remove", False)),
    "browser_set_headers": lambda a: E.set_headers(_d(a, "headers"), tab_id=_s(a, "tab_id")),
    "browser_cookies": lambda a: E.cookies(tab_id=_s(a, "tab_id")),
    "browser_handle_dialog": lambda a: _dialog(a),
    "browser_resize": lambda a: _resize(a),
    "browser_emulate_media": lambda a: _emulate_media(a),
    "browser_console_messages": lambda a: _console(a),
    "browser_storage_export": lambda a: E.storage_export(name=_s(a, "name"), tab_id=_s(a, "tab_id")),
    "browser_storage_apply": lambda a: E.storage_apply(path=_s(a, "path"), name=_s(a, "name"),
                                                       tab_id=_s(a, "tab_id")),
    "browser_network_requests": lambda a: E.requests_list(limit=_i(a, "limit"),
                                                          host=_s(a, "host"),
                                                          keyword=_s(a, "filter") or _s(a, "keyword"),
                                                          status=_i(a, "status"),
                                                          types=_l(a, "types"),
                                                          tab_id=_s(a, "tab_id")),
    "browser_network_request": lambda a: E.request_detail(_i(a, "index", 1), tab_id=_s(a, "tab_id")),
    "browser_capture_start": lambda a: E.capture_start(targets=_s(a, "targets"),
                                                        res_type=_s(a, "resource_type"),
                                                        method=_s(a, "method"),
                                                        tab_id=_s(a, "tab_id")),
    "browser_capture_clear": lambda a: E.capture_clear(tab_id=_s(a, "tab_id")),
    "browser_http_request": lambda a: P.http_request(
        method=_s(a, "method", "GET"), url=_s(a, "url"), headers=_d(a, "headers"),
        params=_d(a, "params"), data=a.get("data"), payload=a.get("json") or a.get("payload"),
        cookies=_d(a, "cookies"), state_path=_s(a, "state_path"),
        use_state=_b(a, "use_state", True), timeout=_f(a, "timeout"),
        impersonate=_s(a, "impersonate"), allow_redirects=_b(a, "follow_redirects", True),
        as_curl_only=_b(a, "as_curl_only", False)),
    "browser_http_batch": lambda a: P.batch(_l(a, "requests"), stop_on_error=_b(a, "stop_on_error", False)),
    "browser_close": lambda a: E.close(),
    "browser_restart": lambda a: E.restart(),
}


def _drop(args: Dict) -> Dict:
    """向目标元素拖放文件/文本（对应旧 browser_drop 语义）。"""
    target = _s(args, "target") or _s(args, "element") or _s(args, "ref")
    if not target:
        raise ValueError("target 不能为空（元素→元素拖拽请用 browser_drag）")
    raw = _s(args, "data")
    text = _s(args, "text") or raw
    if raw and "/" in raw.split("=", 1)[0] and "=" in raw:
        text = raw.split("=", 1)[1]          # 兼容 "text/plain=hello"
    return E.drop_on(target, paths=_l(args, "paths"), text=text, tab_id=_s(args, "tab_id"))


def _drag(args: Dict) -> Dict:
    """元素→元素拖拽。"""
    source = _s(args, "source") or _s(args, "ref")
    target = _s(args, "target") or _s(args, "element")
    if not source or not target:
        raise ValueError("source 与 target 都要给（拖文件/文本用 browser_drop）")
    return E.drag(source, target, tab_id=_s(args, "tab_id"))


def _dialog(args: Dict) -> Dict:
    tab = E._tab(_s(args, "tab_id") or None)
    accept = _s(args, "action", "accept").lower() != "dismiss"
    prompt_text = _s(args, "prompt_text")
    tab.handle_alert(accept=accept, send=prompt_text or None, timeout=_f(args, "timeout") or 5)
    return {"dialog": "accepted" if accept else "dismissed", "has_alert": bool(tab.states.has_alert)}


def _resize(args: Dict) -> Dict:
    tab = E._tab(_s(args, "tab_id") or None)
    tab.set.window.size(_i(args, "width", 1280), _i(args, "height", 900))
    return {"resized": [_i(args, "width", 1280), _i(args, "height", 900)], "url": tab.url}


def _emulate_media(args: Dict) -> Dict:
    tab = E._tab(_s(args, "tab_id") or None)
    media = _s(args, "media", "no-preference")
    features = _l(args, "features") or _d(args, "features")
    try:
        if isinstance(features, list) and features:
            tab.run_cdp("Emulation.setEmulatedMedia", media=media,
                        features=[{"name": str(f)} for f in features])
        else:
            tab.run_cdp("Emulation.setEmulatedMedia", media=media)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"媒体仿真不可用（CDP 未接受）: {exc}") from exc
    return {"media": media, "features": features}


def _console(args: Dict) -> Dict:
    tab = E._tab(_s(args, "tab_id") or None)
    level = _s(args, "level", "")
    limit = _i(args, "limit", 50) or 50
    try:
        messages = list(tab.console.messages or [])
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"读取 console 失败（先 browser_console_messages 之前需已 start）: {exc}") from exc
    rows = []
    for item in messages:
        if not isinstance(item, dict):
            rows.append({"text": str(item)[:200]})
            continue
        if level and str(item.get("level", "")).lower() != level.lower():
            continue
        rows.append({k: str(v)[:200] for k, v in item.items() if k in ("level", "text", "url")})
    if _b(args, "clear", False):
        tab.console.clear()
    return {"count": len(rows), "messages": rows[-limit:]}


# ---------------------------------------------------------------- 工具清单

def _schema(properties: Dict, required: List[str]) -> Dict:
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


def _p(kind: str, desc: str, **extra) -> Dict:
    out = {"type": kind, "description": desc}
    out.update(extra)
    return out


TOOLS: List[Dict] = [
    {"name": "browser_status", "description": "看引擎/会话/目录/降级链当前状态，出问题时先调它。",
     "inputSchema": _schema({}, [])},
    {"name": "browser_connectivity", "description": "启动前自检（Chrome 路径/依赖/端口/代理/目录可写）。",
     "inputSchema": _schema({}, [])},
    {"name": "browser_open_browser", "description": "显式起一个 Chrome 实例（本机已装内核，无需下载）。可选直接导航。",
     "inputSchema": _schema({"url": _p("string", "启动后立即打开的 URL"),
                             "snapshot": _p("boolean", "导航后是否回快照", default=True),
                             "tab_id": _p("string", "复用指定标签页")}, [])},
    {"name": "browser_navigate", "description": "导航到 URL，返回标题 + DOM 快照（带 ref，后续动作按 ref 点）。",
     "inputSchema": _schema({"url": _p("string", "目标 URL（可省协议，自动补 https://）"),
                             "snapshot": _p("boolean", "是否返回 DOM 快照", default=True),
                             "capture": _p("boolean", "是否同时开网络留痕", default=True),
                             "wait_idle": _p("boolean", "是否等文档加载完成", default=True),
                             "tab_id": _p("string", "在指定标签页里导航"),
                             "engine": _p("string", "单次覆盖：chrome / protocol", enum=["chrome", "protocol"]),
                             "headers": _p("object", "协议模式的请求头"),
                             "impersonate": _p("string", "协议模式 TLS 指纹"),
                             "state_path": _p("string", "协议模式复用哪个 storage_state"),
                             "use_state": _p("boolean", "自动挑该主机最近的 storage_state", default=True)},
                            ["url"])},
    {"name": "browser_snapshot", "description": "重取 DOM 快照与 ref 表（页面变了、ref 失效时用）。",
     "inputSchema": _schema({"tab_id": _p("string", "标签页 id"),
                             "max_nodes": _p("integer", "节点上限，默认取 config"),
                             "include_hidden": _p("boolean", "是否包含隐藏元素", default=False)}, [])},
    {"name": "browser_click", "description": "点击 ref。遮挡/难定位时加 element_is_tricky=true 走 JS 点击。",
     "inputSchema": _schema({"ref": _p("string", "快照里的序号或选择器"),
                             "element_is_tricky": _p("boolean", "用 JS 点击（绕过遮挡）", default=False),
                             "double_click": _p("boolean", "双击", default=False),
                             "button": _p("string", "left/right/middle", enum=["left", "right", "middle"]),
                             "snapshot_after": _p("boolean", "点完是否回快照", default=True),
                             "tab_id": _p("string", "标签页 id")}, ["ref"])},
    {"name": "browser_type", "description": "向 ref 输入文本；submit=true 输入后回车。",
     "inputSchema": _schema({"ref": _p("string", "元素 ref"),
                             "text": _p("string", "要输入的文本"),
                             "clear": _p("boolean", "先清空原值", default=True),
                             "submit": _p("boolean", "输入后回车提交", default=False),
                             "slowly": _p("boolean", "逐字输入（有些前端才触发校验）", default=False),
                             "snapshot_after": _p("boolean", "输入后回快照", default=True),
                             "tab_id": _p("string", "标签页 id")}, ["ref"])},
    {"name": "browser_fill_form", "description": "一次填多个字段。",
     "inputSchema": _schema({"fields": {"type": "array", "description": "[{ref,value,submit}]",
                                        "items": {"type": "object",
                                                  "properties": {"ref": {"type": "string"},
                                                                 "value": {"type": "string"},
                                                                 "submit": {"type": "boolean"}},
                                                  "required": ["ref"]}},
                             "tab_id": _p("string", "标签页 id")}, ["fields"])},
    {"name": "browser_select_option", "description": "下拉选择，values 可多个（多选框）。",
     "inputSchema": _schema({"ref": _p("string", "select 的 ref"),
                             "values": {"type": "array", "items": {"type": "string"},
                                        "description": "值/文本/序号列表"},
                             "by": _p("string", "按 value/text/index 匹配", enum=["value", "text", "index"]),
                             "tab_id": _p("string", "标签页 id")}, ["ref", "values"])},
    {"name": "browser_press_key", "description": "发一个按键（ENTER/TAB/ESC/…或单字符）。",
     "inputSchema": _schema({"key": _p("string", "按键名"),
                             "ref": _p("string", "先聚焦该元素再发键"),
                             "tab_id": _p("string", "标签页 id")}, ["key"])},
    {"name": "browser_hover", "description": "悬停触发下拉/悬浮层。",
     "inputSchema": _schema({"ref": _p("string", "元素 ref"),
                             "snapshot_after": _p("boolean", "悬停后回快照", default=True),
                             "tab_id": _p("string", "标签页 id")}, ["ref"])},
    {"name": "browser_check", "description": "勾选/取消勾选框并回读确认状态。",
     "inputSchema": _schema({"ref": _p("string", "checkbox/radio 的 ref"),
                             "checked": _p("boolean", "true 勾，false 取消", default=True),
                             "tab_id": _p("string", "标签页 id")}, ["ref"])},
    {"name": "browser_file_upload", "description": "上传本地文件：先声明路径再点触发元素（DrissionPage 方式）。",
     "inputSchema": _schema({"paths": {"type": "array", "items": {"type": "string"},
                                       "description": "本机文件绝对路径"},
                             "ref": _p("string", "点击哪个元素触发文件框（可留空）"),
                             "tab_id": _p("string", "标签页 id")}, ["paths"])},
    {"name": "browser_drop", "description": "向目标元素拖放本机文件（paths）或文本（text/data）。元素→元素拖拽请用 browser_drag。",
     "inputSchema": _schema({"target": _p("string", "接收拖放的元素（ref 或选择器）"),
                             "ref": _p("string", "同 target，兼容旧参数名"),
                             "paths": {"type": "array", "items": {"type": "string"},
                                       "description": "本机文件绝对路径"},
                             "text": _p("string", "拖入的文本"),
                             "data": _p("string", "文本，或 text/plain=… 这种 MIME 写法"),
                             "tab_id": _p("string", "标签页 id")}, ["target"])},
    {"name": "browser_drag", "description": "元素→元素拖拽（排序、拖拽上传区、富文本重排）。",
     "inputSchema": _schema({"source": _p("string", "被拖元素"),
                             "ref": _p("string", "同 source，兼容旧参数名"),
                             "target": _p("string", "落点元素"),
                             "tab_id": _p("string", "标签页 id")}, ["target"])},
    {"name": "browser_evaluate", "description": "跑 JS 并回序列化结果（超限落 evidence/）。",
     "inputSchema": _schema({"function": _p("string", "JS 体，需 return"),
                             "args": {"type": "array", "description": "传给 JS 的参数", "items": {}},
                             "as_expr": _p("boolean", "按表达式执行", default=False),
                             "element": _p("string", "兼容旧参数名，等价 ref"),
                             "tab_id": _p("string", "标签页 id")}, ["function"])},
    {"name": "browser_run_code_unsafe", "description": "执行任意 JS 片段（等价 evaluate，工具名沿用历史命名）。",
     "inputSchema": _schema({"code": _p("string", "JS 代码"), "tab_id": _p("string", "标签页 id")}, ["code"])},
    {"name": "browser_find", "description": "在当前快照文本里按文本/正则过滤，快速定位 ref。",
     "inputSchema": _schema({"text": _p("string", "子串"), "regex": _p("string", "正则"),
                             "flags": _p("string", "正则 flag，如 i"),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_wait_for", "description": "等待：load/url/title/ele/hidden/alert/downloads/sleep。",
     "inputSchema": _schema({"kind": _p("string", "等待类型"), "text": _p("string", "匹配的文本/URL/标题/ref"),
                             "value": _p("string", "同 text"),
                             "time": _p("number", "sleep 秒数或超时"), "timeout": _p("number", "超时秒"),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_take_screenshot", "description": "截图落盘（默认 .png），返回文件路径与字节数。",
     "inputSchema": _schema({"filename": _p("string", "文件名（不带扩展名会补 .png）"),
                             "ref": _p("string", "只截某个元素"),
                             "full_page": _p("boolean", "整页", default=False),
                             "base64": _p("boolean", "返回 base64 而非文件", default=False),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_tabs", "description": "标签页管理：list/new/select/close。",
     "inputSchema": _schema({"action": _p("string", "list/new/select/close",
                                          enum=["list", "new", "select", "close"]),
                             "tab_id": _p("string", "目标标签页"),
                             "index": _p("integer", "兼容旧参数：序号"),
                             "url": _p("string", "new 时打开的地址")}, ["action"])},
    {"name": "browser_navigate_back", "description": "后退并回快照。",
     "inputSchema": _schema({"tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_refresh", "description": "刷新当前页。",
     "inputSchema": _schema({"snapshot": _p("boolean", "是否回快照", default=True),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_html", "description": "取 HTML 或纯文本（超 body_limit 落 evidence/）。",
     "inputSchema": _schema({"selector": _p("string", "只取某元素"),
                             "as_text": _p("boolean", "取 innerText 而非 HTML", default=False),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_page_text", "description": "整页 innerText（读内容比快照省事）。",
     "inputSchema": _schema({"tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_add_init_js", "description": "document-start 注入 JS（页面任何脚本之前跑）：stub 登录/权限 bootstrap、装 fetch/XHR hook、观察 SPA 路由。remove=true 撤销。",
     "inputSchema": _schema({"script": _p("string", "要注入的 JS"),
                             "remove": _p("boolean", "撤掉本标签页已注入的脚本", default=False),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_set_headers", "description": "给后续请求附加自定义头（测 WAF/越权常用）。",
     "inputSchema": _schema({"headers": _p("object", "键值对"), "tab_id": _p("string", "标签页 id")},
                            ["headers"])},
    {"name": "browser_cookies", "description": "列出当前 cookie（长值缩略，不整段进上下文）。",
     "inputSchema": _schema({"tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_handle_dialog", "description": "处理 alert/confirm/prompt。",
     "inputSchema": _schema({"action": _p("string", "accept/dismiss", enum=["accept", "dismiss"]),
                             "prompt_text": _p("string", "prompt 要填的内容"),
                             "timeout": _p("number", "等待秒"),
                             "tab_id": _p("string", "标签页 id")}, ["action"])},
    {"name": "browser_resize", "description": "改窗口尺寸（触发响应式断点/懒加载）。",
     "inputSchema": _schema({"width": _p("integer", "宽"), "height": _p("integer", "高"),
                             "tab_id": _p("string", "标签页 id")}, ["width", "height"])},
    {"name": "browser_emulate_media", "description": "CSS 媒体/特性仿真（prefers-color-scheme 等）。",
     "inputSchema": _schema({"media": _p("string", "screen/print/no-preference"),
                             "features": {"type": "array", "items": {"type": "string"},
                                          "description": "如 prefers-reduced-motion"},
                             "colorScheme": _p("string", "兼容旧参数名"),
                             "reducedMotion": _p("string", "兼容旧参数名"),
                             "tab_id": _p("string", "标签页 id")}, ["media"])},
    {"name": "browser_console_messages", "description": "回读 console（找前端报错/泄露的调试信息）。",
     "inputSchema": _schema({"level": _p("string", "按级别过滤 error/warning/log"),
                             "all": _p("boolean", "返回全部", default=False),
                             "clear": _p("boolean", "取完清空", default=False),
                             "filename": _p("string", "另存文件名"),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_storage_export", "description": "导出 cookies+localStorage 成 storage_state（给协议复商用）。",
     "inputSchema": _schema({"name": _p("string", "文件名主干，默认用主机名"),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_storage_apply", "description": "把 storage_state 灌回浏览器（复用登录态）。",
     "inputSchema": _schema({"path": _p("string", "storage_state 文件路径"),
                             "name": _p("string", "按主机名找最近导出"),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_network_requests", "description": "本标签页的请求清单（可按主机/关键字/状态/类型过滤）。",
     "inputSchema": _schema({"limit": _p("integer", "条数上限"),
                             "host": _p("string", "主机名过滤"),
                             "filter": _p("string", "URL/POST 关键字"),
                             "keyword": _p("string", "同 filter"),
                             "status": _p("integer", "状态码"),
                             "static": _p("boolean", "是否含静态资源", default=False),
                             "types": {"type": "array", "items": {"type": "string"},
                                       "description": "xhr/fetch/document/..."},
                             "filename": _p("string", "另存文件名"),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_network_request", "description": "取单条请求全量详情（含头与体，超限落盘）。",
     "inputSchema": _schema({"index": _p("integer", "清单里的序号"),
                             "filename": _p("string", "另存文件名"),
                             "tab_id": _p("string", "标签页 id")}, ["index"])},
    {"name": "browser_capture_start", "description": "重设抓包目标（关键字/正则/资源类型/方法）。",
     "inputSchema": _schema({"targets": _p("string", "URL 匹配串"),
                             "resource_type": _p("string", "xhr/document/script..."),
                             "method": _p("string", "限定方法"),
                             "clear": _p("boolean", "顺带清空历史", default=False),
                             "tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_capture_clear", "description": "清空当前标签页的留痕缓存。",
     "inputSchema": _schema({"tab_id": _p("string", "标签页 id")}, [])},
    {"name": "browser_http_request", "description": "协议模式 HTTP：复用浏览器会话、TLS 指纹降级，附等价 curl。",
     "inputSchema": _schema({"method": _p("string", "GET/POST/…", default="GET"),
                             "url": _p("string", "目标 URL"),
                             "headers": _p("object", "请求头"),
                             "params": _p("object", "query 参数"),
                             "data": _p("string", "原始 body"),
                             "json": _p("object", "JSON body"),
                             "cookies": _p("object", "手工 cookie 键值"),
                             "state_path": _p("string", "指定 storage_state 文件"),
                             "use_state": _p("boolean", "自动挑该主机最近导出", default=True),
                             "impersonate": _p("string", "chrome/edge101/safari17_0/safari15_5"),
                             "timeout": _p("number", "超时秒"),
                             "follow_redirects": _p("boolean", "跟随跳转", default=True),
                             "as_curl_only": _p("boolean", "只生成 curl 不发请求", default=False)},
                            ["url"])},
    {"name": "browser_http_batch", "description": "批量复放请求（越权矩阵/参数枚举一次跑完）。",
     "inputSchema": _schema({"requests": {"type": "array", "description": "browser_http_request 的参数对象数组",
                                          "items": {"type": "object"}},
                             "stop_on_error": _p("boolean", "出错即停", default=False)}, ["requests"])},
    {"name": "browser_close", "description": "关浏览器并删除临时 profile（凭据不落盘）。",
     "inputSchema": _schema({}, [])},
    {"name": "browser_restart", "description": "重启浏览器内核（卡住/换指纹时用）。",
     "inputSchema": _schema({}, [])},
]


# ---------------------------------------------------------------- 渲染与调用

def _render(name: str, result: Any) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        parts = []
        for key in ("note", "fallback_reason", "error", "snapshot", "table", "text",
                    "content", "page_text", "curl"):
            value = result.get(key)
            if isinstance(value, str) and value:
                parts.append(value)
        rest = {k: v for k, v in result.items()
                if k not in ("snapshot", "table", "text", "content", "curl", "note",
                             "fallback_reason", "error")}
        if rest:
            parts.append(json.dumps(rest, ensure_ascii=False, indent=1, default=str))
        return "\n\n".join(parts) if parts else json.dumps(result, ensure_ascii=False, default=str)
    return json.dumps(result, ensure_ascii=False, indent=1, default=str)


def call_tool(name: str, args: Dict) -> Dict:
    fn = DISPATCH.get(name)
    if fn is None:
        raise RuntimeError(f"未知工具 {name}")
    result = fn(args or {})
    return {
        "content": [{"type": "text", "text": _render(name, result)}],
        "structuredContent": result if isinstance(result, (dict, list)) else {"value": result},
        "isError": False,
    }


# ---------------------------------------------------------------- JSON-RPC

def _reply(rid, result=None, error=None) -> Optional[dict]:
    if rid is None:
        return None
    if error is not None:
        return {"jsonrpc": "2.0", "id": rid, "error": error}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def handle(request: dict) -> Optional[dict]:
    method = str(request.get("method") or "")
    rid = request.get("id")
    params = request.get("params") or {}

    if method == "initialize":
        info = params.get("clientInfo") or {}
        wanted = str(params.get("protocolVersion") or PREFERRED_PROTOCOL)
        version = wanted if wanted in SUPPORTED_PROTOCOLS else PREFERRED_PROTOCOL
        log(f"initialize from {info.get('name', '?')} {info.get('version', '')} → {version}")
        return _reply(rid, {"protocolVersion": version,
                            "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                            "instructions": ("浏览器能力走本机 Chrome（DrissionPage），协议能力走 curl_cffi；"
                                             "先 browser_snapshot 拿 ref，再按 ref 操作；"
                                             "大响应会落 evidence/，返回值只给预览。")})

    if method in ("notifications/initialized", "initialized", "notifications/cancelled"):
        return None

    if method == "ping":
        return _reply(rid, {})

    if method == "tools/list":
        return _reply(rid, {"tools": TOOLS})

    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            args = {}
        try:
            return _reply(rid, call_tool(name, args))
        except Exception as exc:  # noqa: BLE001
            log(f"tools/call {name} 失败: {type(exc).__name__}: {exc}")
            return _reply(rid, {"content": [{"type": "text",
                                             "text": f"{type(exc).__name__}: {exc}"}],
                                "isError": True})

    if method.startswith("resources/") or method.startswith("prompts/"):
        return _reply(rid, {"resources": [], "prompts": []} if method.endswith("/list") else {})

    if rid is not None:
        return {"jsonrpc": "2.0", "id": rid,
                "error": {"code": -32601, "message": f"method not found: {method}"}}
    return None


def _shutdown() -> None:
    try:
        bs.stop_browser(del_data=True)
    except Exception:  # noqa: BLE001
        pass


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # stdio 协议对编码敏感：Windows 上 Python 默认按 GBK(cp936) 写 stdout，
    # 中文描述/结果会被写坏，ARTEX 侧 JSON 解码直接失败。这里强制 UTF-8。
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    cfg = load_config()
    for arg in argv:
        if arg.startswith("--config="):
            cfg = load_config(arg.split("=", 1)[1])
        elif arg == "--headless":
            cfg["headless"] = True
        elif arg == "--headed":
            cfg["headless"] = False
        elif arg == "--proxy" and "--proxy" in argv:
            cfg["proxy"] = argv[argv.index("--proxy") + 1]
    bs.configure(cfg, log_callback=log)
    atexit.register(_shutdown)

    log(f"引擎={cfg.get('engine')} headless={cfg.get('headless')} "
        f"proxy={cfg.get('proxy') or '直连'}（浏览器惰性启动，第一次导航时才拉起）")

    stdin = sys.stdin
    stdout = sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                     "error": {"code": -32700, "message": "parse error"}}) + "\n")
            stdout.flush()
            continue
        try:
            response = handle(request)
        except Exception as exc:  # noqa: BLE001
            log(f"处理异常: {type(exc).__name__}: {exc}")
            response = {"jsonrpc": "2.0", "id": request.get("id"),
                        "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False, default=str) + "\n")
            stdout.flush()
    log("stdin 结束，退出前清理浏览器")
    _shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
