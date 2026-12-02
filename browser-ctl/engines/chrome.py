# -*- coding: utf-8 -*-
"""chrome 引擎：DrissionPage 驱动本机 Chrome 的动作实现体。

所有方法返回**给 LLM 读的结构**（dict / 紧凑文本），体积受 config 的
snapshot_max_nodes / body_limit 约束，超限部分落盘 evidence/。
方法签名即 MCP 工具入参，mcp_server 只做映射，不重复实现。
"""
from __future__ import annotations

import os
import re
import time
from typing import Dict, List, Optional

import browser_session as bs
import net_capture as nc
import page_snapshot as ps
import session_store as ss
from config import load_config, resolve_dir
from engines.common import clip, is_blocked, normalize_url, write_json, evidence_name

NAME = "chrome"


def _cfg() -> Dict:
    return bs.cfg() or load_config()


def _dirs() -> Dict[str, str]:
    cfg = _cfg()
    return {
        "evidence": resolve_dir(cfg, "evidence_dir", "evidence"),
        "screenshots": resolve_dir(cfg, "screenshot_dir", "screenshots"),
        "states": resolve_dir(cfg, "storage_state_dir", "storage_state"),
    }


def _tab(tab_id: Optional[str] = None):
    tab = bs.ensure_page(tab_id=tab_id)
    _apply_block_hosts(tab)
    return tab


def _apply_block_hosts(tab) -> None:
    hosts = _cfg().get("block_hosts") or []
    if not hosts:
        return
    try:
        tab.set.blocked_urls([f"*://{str(h).strip(' .*')}/*" for h in hosts if str(h).strip()])
    except Exception:  # noqa: BLE001
        pass


def _limit(key: str, fallback: int) -> int:
    try:
        return int(_cfg().get(key, fallback) or fallback)
    except (TypeError, ValueError):
        return fallback


def status() -> Dict:
    info = bs.runtime_info()
    info["dirs"] = _dirs()
    info["captured"] = {t["tab_id"]: nc.count_for(t["tab_id"]) for t in bs.list_tabs()}
    return info


def navigate(url: str, tab_id: str = "", snapshot: bool = True,
             capture: bool = True, wait_idle: bool = True) -> Dict:
    cfg = _cfg()
    target = normalize_url(url)
    if is_blocked(target, cfg.get("block_hosts")):
        raise RuntimeError(f"{target} 命中 block_hosts，已拒绝访问")

    tab = bs.ensure_page(tab_id=tab_id or None)
    _apply_block_hosts(tab)
    ps.forget(tab.tab_id)
    if capture:
        nc.ensure_listening(tab)

    started = time.monotonic()
    tab.get(target)
    if wait_idle:
        try:
            tab.wait.doc_loaded(timeout=_limit("timeout_page_load", 30))
        except Exception:  # noqa: BLE001
            pass

    out = {
        "engine": NAME,
        "url": tab.url,
        "title": tab.title,
        "tab_id": tab.tab_id,
        "elapsed_s": round(time.monotonic() - started, 2),
        "alert": bool(tab.states.has_alert),
    }
    if snapshot:
        snap = ps.take_snapshot(tab, max_nodes=_limit("snapshot_max_nodes", 400))
        out["snapshot"] = snap["text"]
        out["refs"] = snap["count"]
    if capture:
        nc.drain(tab, limit=_limit("capture_limit", 200))
        out["captured"] = nc.captured_count(tab)
    return out


def _resolve(tab, ref):
    if ref is None or str(ref).strip() == "":
        raise ValueError("必须给 ref（来自最近一次 snapshot）或选择器")
    locator = ps.locator_for(tab.tab_id, ref)
    ele = tab.ele(locator, timeout=_limit("timeout_base", 10))
    if not ele:
        hint = ps.describe(tab.tab_id, ref)
        raise RuntimeError(
            f"找不到元素 ref={ref}（定位符 {locator}）"
            + (f"；上次快照里它是 {hint.get('tag')}/{hint.get('name') or hint.get('text')}"
               if hint else "；请先 browser_snapshot 取新 ref（页面可能已跳转或重渲染）"))
    return ele


def snapshot(tab_id: str = "", max_nodes: int = 0, include_hidden: bool = False) -> Dict:
    tab = _tab(tab_id or None)
    snap = ps.take_snapshot(tab, max_nodes=int(max_nodes or _limit("snapshot_max_nodes", 400)),
                            include_hidden=bool(include_hidden))
    return {"url": tab.url, "title": tab.title, "tab_id": tab.tab_id,
            "refs": snap["count"], "snapshot": snap["text"],
            "dom_chars": len(tab.html or "")}


def click(ref: str, tab_id: str = "", by_js: bool = False, double: bool = False,
          button: str = "left", snapshot_after: bool = True) -> Dict:
    tab = _tab(tab_id or None)
    nc.ensure_listening(tab)
    ele = _resolve(tab, ref)
    before = tab.url
    if double:
        try:
            ele.click.multi(2)
        except Exception:  # noqa: BLE001
            ele.click(by_js=by_js)
            ele.click(by_js=by_js)
    elif button == "right":
        ele.click.right()
    elif button == "middle":
        ele.click.middle()
    else:
        ele.click(by_js=bool(by_js))
    try:
        tab.wait.doc_loaded(timeout=1.5)
    except Exception:  # noqa: BLE001
        pass
    out = {"clicked": str(ref), "url_before": before, "url_after": tab.url,
           "navigated": before != tab.url, "alert": bool(tab.states.has_alert)}
    if snapshot_after:
        snap = ps.take_snapshot(tab, max_nodes=_limit("snapshot_max_nodes", 400))
        out["snapshot"] = snap["text"]
    return out


KEY_ALIASES = {"ESC": "ESCAPE", "DEL": "DELETE", "PGUP": "PAGE_UP", "PGDN": "PAGE_DOWN",
               "RETURN": "ENTER", "SPACEBAR": "SPACE", "INS": "INSERT"}
_KEYS_CACHE: Dict = {}


def _keys():
    """Keys 在 4.1.x **不在顶层导出**（顶层只有 Chromium/ChromiumOptions/*Page），
    实际位置是 DrissionPage._functions.keys；两种位置各试一次并缓存。"""
    if "module" not in _KEYS_CACHE:
        try:
            from DrissionPage import Keys as module  # noqa: F401
        except ImportError:
            from DrissionPage._functions.keys import Keys as module
        _KEYS_CACHE["module"] = module
    return _KEYS_CACHE["module"]


def _key_token(name: str):
    keys = _keys()
    upper = str(name or "").strip().upper()
    if not upper:
        raise ValueError("key 不能为空")
    if len(upper) == 1:
        return upper
    for candidate in (upper, KEY_ALIASES.get(upper, "")):
        if candidate and hasattr(keys, candidate):
            return getattr(keys, candidate)
    known = [n for n in dir(keys) if n.isupper()][:16]
    raise ValueError(f"未知按键 {name!r}；可用常量如 {', '.join(known)}，或单个字符")


def fill(ref: str, value: str = "", tab_id: str = "", clear: bool = True,
         submit: bool = False, by_js: bool = False, snapshot_after: bool = True) -> Dict:
    tab = _tab(tab_id or None)
    nc.ensure_listening(tab)
    ele = _resolve(tab, ref)
    ele.input("" if value is None else str(value), clear=bool(clear), by_js=bool(by_js))
    submitted = "input-newline"
    if submit:
        try:
            ele.input("\n", clear=False)
        except Exception:  # noqa: BLE001
            try:
                tab.actions.type(_keys().ENTER)
                submitted = "actions-type-enter"
            except Exception:  # noqa: BLE001
                tab.run_js("var f=arguments[0]; if(f && f.form) f.form.submit();", ele)
                submitted = "form-submit"
    out = {"filled": str(ref), "length": len("" if value is None else str(value)),
           "url": tab.url}
    if submit:
        out["submitted_via"] = submitted
    if snapshot_after:
        snap = ps.take_snapshot(tab, max_nodes=_limit("snapshot_max_nodes", 400))
        out["snapshot"] = snap["text"]
    return out


def press(key: str, ref: str = "", tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    token = _key_token(key)
    if ref:
        _resolve(tab, ref).focus()
    tab.actions.type(token)
    return {"pressed": str(key).strip().upper(), "url": tab.url, "title": tab.title}


def select_option(ref: str, values: List[str], tab_id: str = "", by: str = "value") -> Dict:
    tab = _tab(tab_id or None)
    ele = _resolve(tab, ref)
    picked = []
    for value in values or []:
        try:
            if by == "text":
                ele.select.by_text(str(value))
            elif by == "index":
                ele.select.by_index(int(value))
            else:
                ele.select.by_value(str(value))
            picked.append(str(value))
        except Exception as exc:  # noqa: BLE001
            return {"ref": str(ref), "picked": picked, "error": f"{value} 选择失败: {exc}",
                    "options": _option_texts(ele)}
    return {"ref": str(ref), "picked": picked, "options": _option_texts(ele)}


def _option_texts(ele) -> List[str]:
    try:
        return [str(o.text).strip()[:40] for o in (ele.select.options or [])][:20]
    except Exception:  # noqa: BLE001
        return []


def set_checked(ref: str, on: bool = True, tab_id: str = "", by_js: bool = False) -> Dict:
    tab = _tab(tab_id or None)
    ele = _resolve(tab, ref)
    ele.check(uncheck=not on, by_js=bool(by_js))
    return {"ref": str(ref), "checked": bool(on), "confirm": bool(ele.states.is_checked)}


def hover(ref: str, tab_id: str = "", snapshot_after: bool = True) -> Dict:
    tab = _tab(tab_id or None)
    ele = _resolve(tab, ref)
    ele.hover()
    out = {"hovered": str(ref), "url": tab.url}
    if snapshot_after:
        snap = ps.take_snapshot(tab, max_nodes=_limit("snapshot_max_nodes", 400))
        out["snapshot"] = snap["text"]
    return out


def upload(paths: List[str], ref: str = "", tab_id: str = "") -> Dict:
    """DrissionPage 方式：先声明待上传文件，再点触发上传的元素。"""
    tab = _tab(tab_id or None)
    clean = [p for p in paths or [] if p and os.path.exists(p)]
    missing = [p for p in paths or [] if p and not os.path.exists(p)]
    if not clean:
        raise ValueError(f"没有可上传的文件（不存在：{missing}）")
    tab.set.upload_files(clean)
    if ref:
        _resolve(tab, ref).click()
    try:
        tab.wait.upload_paths_inputted(timeout=10)
    except Exception:  # noqa: BLE001
        pass
    return {"uploaded": clean, "missing": missing,
            "pending": list(getattr(tab, "upload_list", []) or [])}


def evaluate(script: str, tab_id: str = "", args: Optional[List] = None,
             as_expr: bool = False) -> Dict:
    tab = _tab(tab_id or None)
    text = str(script or "").strip()
    if not text:
        raise ValueError("script 不能为空")
    limit = _limit("body_limit", 20000)
    try:
        value = tab.run_js(text, *(args or []), as_expr=bool(as_expr))
    except Exception as exc:  # noqa: BLE001
        value = tab.run_async_js(text, *(args or []))
        if value is None:
            raise RuntimeError(f"JS 执行失败：{exc}") from exc
    preview, truncated = clip(value, limit)
    out = {"type": type(value).__name__, "value": preview, "truncated": truncated}
    if truncated:
        out["evidence_file"] = write_json(_dirs()["evidence"],
                                          evidence_name("js", tab.url),
                                          {"url": tab.url, "script": text, "value": value})
    return out


def find(text: str = "", regex: str = "", tab_id: str = "", flags: str = "i") -> Dict:
    """在最新快照文本里按文本/正则过滤（等价上一代技能的 find 命令）。"""
    tab = _tab(tab_id or None)
    snap = ps.take_snapshot(tab, max_nodes=_limit("snapshot_max_nodes", 400))
    lines = snap["text"].splitlines()
    hits = []
    if regex:
        pattern = re.compile(regex, re.IGNORECASE if "i" in flags.lower() else 0)
        hits = [ln for ln in lines if pattern.search(ln)]
    elif text:
        needle = text.lower()
        hits = [ln for ln in lines if needle in ln.lower()]
    else:
        raise ValueError("text 与 regex 至少给一个")
    return {"matched": len(hits), "lines": hits[:60], "total_refs": snap["count"]}


def wait_for(kind: str, value: str = "", timeout: float = 10, tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    kind = str(kind or "load").lower()
    try:
        to = float(timeout)
    except (TypeError, ValueError):
        to = 10.0
    if kind in ("load", "doc", "loaded"):
        tab.wait.doc_loaded(timeout=to)
    elif kind in ("url",):
        tab.wait.url_change(value, timeout=to)
    elif kind in ("title",):
        tab.wait.title_change(value, timeout=to)
    elif kind in ("ele", "element", "appear"):
        tab.wait.ele_displayed(ps.locator_for(tab.tab_id, value), timeout=to)
    elif kind in ("hidden", "disappear"):
        tab.wait.ele_hidden(ps.locator_for(tab.tab_id, value), timeout=to)
    elif kind in ("alert",):
        tab.wait.alert_closed(timeout=to)
    elif kind in ("downloads",):
        tab.wait.downloads_done(timeout=to)
    elif kind in ("sleep", "time"):
        time.sleep(min(to, 60))
    else:
        raise ValueError(f"未知 kind={kind}（load/url/title/ele/hidden/alert/downloads/sleep）")
    return {"waited": kind, "value": value, "url": tab.url, "title": tab.title}


def screenshot(name: str = "", ref: str = "", full_page: bool = False,
               as_base64: bool = False, tab_id: str = "") -> Dict:
    """注意：DrissionPage 的 name 不带扩展名时默认存 .jpg，这里强制补 .png。"""
    tab = _tab(tab_id or None)
    stem = os.path.splitext(str(name or ""))[0] or time.strftime("shot_%Y%m%d-%H%M%S")
    filename = stem + ".png"
    if ref:
        ele = _resolve(tab, ref)
        path = ele.get_screenshot(path=_dirs()["screenshots"], name=filename,
                                 as_base64=bool(as_base64) or None)
    else:
        path = tab.get_screenshot(path=_dirs()["screenshots"], name=filename,
                                  full_page=bool(full_page),
                                  as_base64=bool(as_base64) or None)
    out = {"screenshot": path}
    if not as_base64 and isinstance(path, str):
        out["exists"] = os.path.isfile(path)
        out["bytes"] = os.path.getsize(path) if out["exists"] else 0
    return out


def tabs(action: str = "list", tab_id: str = "", url: str = "") -> Dict:
    browser_obj = bs.active_browser()
    if browser_obj is None:
        return {"action": action, "tabs": [], "note": "浏览器未启动"}
    act = str(action or "list").lower()
    if act == "list":
        return {"action": "list", "tabs": bs.list_tabs(), "count": len(browser_obj.tab_ids)}
    if act == "new":
        max_tabs = _limit("max_tabs", 10)
        if len(browser_obj.tab_ids) >= max_tabs:
            raise RuntimeError(f"已达 max_tabs={max_tabs}，先关掉不用的标签")
        tab = browser_obj.new_tab(url if url else None)
        return {"action": "new", "tab_id": tab.tab_id, "url": tab.url, "tabs": bs.list_tabs()}
    if act in ("select", "activate"):
        tab = browser_obj.get_tab(tab_id)
        browser_obj.activate_tab(tab_id or tab.tab_id)
        return {"action": "select", "tab_id": tab.tab_id, "url": tab.url, "title": tab.title}
    if act == "close":
        target = tab_id or browser_obj.latest_tab.tab_id
        try:
            browser_obj.get_tab(target).close()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"关闭标签失败: {exc}") from exc
        ps.forget(target)
        return {"action": "close", "closed": target, "tabs": bs.list_tabs()}
    raise ValueError("action 取 list/new/select/close")


def back(tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    tab.back()
    snap = ps.take_snapshot(tab, max_nodes=_limit("snapshot_max_nodes", 400))
    return {"url": tab.url, "title": tab.title, "snapshot": snap["text"]}


def refresh(tab_id: str = "", snapshot: bool = True) -> Dict:
    tab = _tab(tab_id or None)
    tab.refresh()
    out = {"url": tab.url, "title": tab.title}
    if snapshot:
        snap = ps.take_snapshot(tab, max_nodes=_limit("snapshot_max_nodes", 400))
        out["snapshot"] = snap["text"]
    return out


def html(tab_id: str = "", selector: str = "", as_text: bool = False) -> Dict:
    tab = _tab(tab_id or None)
    limit = _limit("body_limit", 20000)
    if selector:
        ele = _resolve(tab, selector)
        body = ele.inner_html if not as_text else (ele.text or "")
    elif as_text:
        body = tab.run_js("return document.body.innerText;") or ""
    else:
        body = tab.html or ""
    preview, truncated = clip(body, limit)
    out = {"url": tab.url, "chars": len(body), "content": preview, "truncated": truncated}
    if truncated:
        out["evidence_file"] = write_json(_dirs()["evidence"], evidence_name("html", tab.url),
                                          {"url": tab.url, "html": body})
    return out


def set_headers(headers: Dict, tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    clean = {str(k): str(v) for k, v in (headers or {}).items()}
    tab.set.headers(clean)
    return {"set": sorted(clean), "url": tab.url}


def cookies(tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    items = ss.export_state(tab)["cookies"]
    for item in items:
        if len(str(item.get("value", ""))) > 24:
            item["value"] = str(item["value"])[:8] + "…" + str(item["value"])[-6:] + "（已缩略）"
    return {"count": len(items), "cookies": items[:80]}


def storage_export(name: str = "", tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    saved = ss.save_state(tab, _dirs()["states"], name=name)
    state = saved["state"]
    return {"path": saved["path"], "cookies": len(state["cookies"]),
            "localStorage": len(state["localStorage"]),
            "origin": state["origin"], "storage_error": state["storage_error"]}


def storage_apply(path: str = "", name: str = "", tab_id: str = "") -> Dict:
    states = _dirs()["states"]
    target = path or ss.latest_state(states, name)
    if not target or not os.path.isfile(target):
        raise RuntimeError(f"找不到 storage_state 文件：{target or '(按 name 未匹配到)'}")
    tab = _tab(tab_id or None)
    applied = ss.apply_state(tab, ss.load_state(target))
    applied["source"] = target
    return applied


def requests_list(limit: int = 0, host: str = "", keyword: str = "", status: int = 0,
                  types: Optional[List[str]] = None, tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    nc.ensure_listening(tab)
    rows = nc.rows(tab, limit=int(limit or _limit("capture_limit", 200)), host=host,
                   keyword=keyword, status=status or None,
                   types=types or _cfg().get("capture_types"))
    lines = [f"# 留痕 {len(rows)} 条（详情用 browser_network_request index=N）",
             "序号  状态  方法   类型        URL"]
    for row in rows:
        lines.append(f"{row['n']:>3}  {row['status'] or '---'}  {row['method']:<6} "
                     f"{row['type'][:10]:<10} {row['url'][:110]}")
    return {"count": len(rows), "table": "\n".join(lines),
            "captured_total": nc.captured_count(tab)}


def request_detail(index: int, tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    return nc.detail(tab, int(index), body_limit=_limit("body_limit", 20000),
                     evidence_dir=_dirs()["evidence"])


def capture_start(targets: str = "", res_type: str = "", method: str = "", tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    fresh = nc.ensure_listening(tab, targets=targets, res_type=res_type or None,
                                method=method or None)
    return {"listening": True, "restarted": fresh, "targets": targets, "tab_id": tab.tab_id}


def capture_clear(tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    return {"cleared": nc.clear(tab)}


def close() -> Dict:
    """收尾：关浏览器并删临时 profile（不留 cookie 在磁盘上）。"""
    info = bs.runtime_info()
    bs.stop_browser(del_data=True)
    return {"stopped": True, "was": info}


def restart() -> Dict:
    bs.restart_browser()
    return bs.runtime_info()


def page_text(tab_id: str = "") -> Dict:
    tab = _tab(tab_id or None)
    body = tab.run_js("return document.body.innerText;") or ""
    preview, truncated = clip(body, _limit("body_limit", 20000))
    return {"url": tab.url, "chars": len(body), "text": preview, "truncated": truncated}


_INIT_JS: Dict[str, List[str]] = {}


def add_init_js(script: str = "", tab_id: str = "", remove: bool = False) -> Dict:
    """document-start 注入：在页面任何脚本之前跑，等价旧 preload.js 的注入时机。

    用于 stub 登录/权限 bootstrap、装 fetch/XHR hook、观察 SPA 路由。
    Chrome 侧按标签页记 script_id，remove=true 可撤。
    """
    tab = _tab(tab_id or None)
    key = str(tab.tab_id)
    if remove:
        ids = _INIT_JS.pop(key, [])
        done = 0
        for sid in ids:
            try:
                tab.remove_init_js(sid)
                done += 1
            except Exception:  # noqa: BLE001
                continue
        return {"removed": done, "tab_id": key}

    text = str(script or "").strip()
    if not text:
        raise ValueError("script 不能为空（或传 remove=true 撤销）")
    try:
        sid = tab.add_init_js(text)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"注入失败: {type(exc).__name__}: {exc}") from exc
    _INIT_JS.setdefault(key, []).append(str(sid))
    return {"injected": True, "script_id": str(sid), "tab_id": key,
            "chars": len(text),
            "note": "对**后续每次导航**生效；当前页要生效请 browser_refresh"}


def drag(source: str, target: str, tab_id: str = "") -> Dict:
    """元素 → 元素拖拽（等价旧 browser_drag）。"""
    tab = _tab(tab_id or None)
    src = _resolve(tab, source)
    dst = _resolve(tab, target)
    how = "ele.drag_to"
    err = ""
    try:
        src.drag_to(dst)
    except Exception as exc:  # noqa: BLE001
        # 退化成真实鼠标轨迹：按住 → 移动 → 释放
        how = "actions hold/move/release"
        err = f"{type(exc).__name__}: {exc}"
        actions = tab.actions
        actions.hold(src)
        actions.move_to(dst, duration=0.5)
        actions.release(dst)
    out = {"dragged": f"{source} -> {target}", "via": how, "url": tab.url, "title": tab.title}
    if err:
        out["note"] = f"drag_to 失败，已退化鼠标轨迹：{err}"
    return out


def drop_on(target: str, paths=None, text: str = "", tab_id: str = "") -> Dict:
    """向元素拖入文件/文本（DrissionPage actions.drag_in，走 CDP 原生 drop）。"""
    tab = _tab(tab_id or None)
    dst = _resolve(tab, target)
    given = [str(p) for p in (paths or []) if str(p or "").strip()]
    files = [p for p in given if os.path.exists(p)]
    missing = [p for p in given if not os.path.exists(p)]
    body = str(text or "")
    if not files and not body:
        raise ValueError("paths 与 text 至少给一个（paths 必须是本机已存在的绝对路径）")
    try:
        tab.actions.drag_in(dst, files=files or None, text=body or None)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"拖放失败: {type(exc).__name__}: {exc}") from exc
    return {"dropped_on": str(target), "files": files, "missing": missing,
            "text_len": len(body), "url": tab.url}
