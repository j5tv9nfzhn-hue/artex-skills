# -*- coding: utf-8 -*-
"""网络留痕：封装 tab.listen，边跑边把包抽干缓存，再按序号回查。

DrissionPage 的 listen 只在 wait() 时给包、没有历史查询接口，所以这里维护
每标签页的缓存队列（对应 grokRegister-cpa 的 pending 队列思路：
超过上限或响应体过大就落盘 evidence/，返回值只给预览 + 文件路径）。
"""
from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional

from engines.common import evidence_name, host_of, redact, write_json

_LOCK = threading.Lock()
_CACHE: Dict[str, List[dict]] = {}
_STARTED: Dict[str, tuple] = {}


def ensure_listening(tab, targets: str = "", res_type: Optional[str] = None,
                     method: Optional[str] = None) -> bool:
    """开抓；同参数重复调用直接复用（避免 restart 丢历史）。"""
    key = str(tab.tab_id)
    wanted = (str(targets or ""), str(res_type or ""), str(method or ""))
    with _LOCK:
        if _STARTED.get(key) == wanted:
            return False
    tab.listen.start(targets=targets or None, res_type=res_type, method=method)
    with _LOCK:
        _STARTED[key] = wanted
        _CACHE.setdefault(key, [])
    return True


def _packet_to_row(pk, index: int) -> dict:
    req = getattr(pk, "request", None)
    res = getattr(pk, "response", None)
    try:
        req_headers = {k: redact(k, v) for k, v in dict(req.headers or {}).items()}
    except Exception:  # noqa: BLE001
        req_headers = {}
    try:
        res_headers = {k: redact(k, v) for k, v in dict(res.headers or {}).items()}
    except Exception:  # noqa: BLE001
        res_headers = {}
    try:
        post = req.postData
        post = "" if post is None else str(post)
    except Exception:  # noqa: BLE001
        post = ""
    try:
        body = res.body
        body = "" if body is None else str(body)
    except Exception:  # noqa: BLE001
        body = ""
    try:
        status = int(res.status) if res is not None and res.status is not None else 0
    except (TypeError, ValueError, AttributeError):
        status = 0
    return {
        "n": index,
        "ts": time.strftime("%H:%M:%S"),
        "method": str(getattr(pk, "method", "") or ""),
        "url": str(getattr(pk, "url", "") or ""),
        "host": host_of(getattr(pk, "url", "") or ""),
        "type": str(getattr(pk, "resourceType", "") or ""),
        "status": status,
        "failed": bool(getattr(pk, "is_failed", False)),
        "fail_info": str(getattr(pk, "fail_info", "") or "")[:160],
        "req_headers": req_headers,
        "post_len": len(post),
        "post_preview": post[:400],
        "resp_headers": res_headers,
        "body_len": len(body),
        "body_preview": body[:400],
    }


def drain(tab, limit: int = 200) -> int:
    """把当前已到达的包抽干进缓存，返回新增条数。"""
    key = str(tab.tab_id)
    new_rows: List[dict] = []
    while len(new_rows) < max(1, limit):
        try:
            pk = tab.listen.wait(count=1, timeout=0.05, raise_err=False)
        except Exception:  # noqa: BLE001
            break
        # DrissionPage 4.1.x：wait() 超时返回 False（不是 None），非包对象一律终止抽干
        if pk is None or pk is False or not hasattr(pk, "request"):
            break
        with _LOCK:
            index = len(_CACHE.get(key, [])) + len(new_rows) + 1
        new_rows.append(_packet_to_row(pk, index))
    if new_rows:
        with _LOCK:
            _CACHE.setdefault(key, []).extend(new_rows)
    return len(new_rows)


def rows(tab, limit: int = 200, host: str = "", keyword: str = "",
         status: Optional[int] = None, types: Optional[List[str]] = None) -> List[dict]:
    drain(tab)
    key = str(tab.tab_id)
    with _LOCK:
        items = list(_CACHE.get(key, []))
    out = []
    for row in items:
        if host and host.lower() not in row["host"].lower():
            continue
        if keyword and keyword.lower() not in row["url"].lower() \
                and keyword.lower() not in row["post_preview"].lower():
            continue
        if status is not None and row["status"] != int(status):
            continue
        if types and row["type"].lower() not in [str(t).lower() for t in types]:
            continue
        out.append({k: v for k, v in row.items()
                    if k not in ("req_headers", "resp_headers", "body_preview", "post_preview")})
    return out[-int(limit or 200):]


def detail(tab, index: int, body_limit: int = 20000,
           evidence_dir: str = "", save_full: bool = True) -> dict:
    """取单条请求全量详情；响应体超限时落盘。"""
    drain(tab)
    key = str(tab.tab_id)
    with _LOCK:
        items = list(_CACHE.get(key, []))
    try:
        pos = int(index) - 1
    except (TypeError, ValueError) as exc:
        raise ValueError(f"index 需为序号，收到 {index!r}") from exc
    if pos < 0 or pos >= len(items):
        raise IndexError(f"没有第 {index} 条留痕（当前 {len(items)} 条，先 browser_navigate 触发请求）")
    row = dict(items[pos])
    path = ""
    if save_full and evidence_dir and (row.get("body_len", 0) > body_limit or row.get("post_len", 0) > body_limit):
        path = write_json(evidence_dir, evidence_name("net", row.get("url", "")), row)
        row["evidence_file"] = path
        row["body_preview"] = row["body_preview"][:body_limit]
    return row


def clear(tab) -> int:
    key = str(tab.tab_id)
    with _LOCK:
        removed = len(_CACHE.get(key, []))
        _CACHE[key] = []
    try:
        tab.listen.clear()
    except Exception:  # noqa: BLE001
        pass
    return removed


def stop(tab) -> None:
    key = str(tab.tab_id)
    try:
        tab.listen.stop()
    except Exception:  # noqa: BLE001
        pass
    with _LOCK:
        _STARTED.pop(key, None)


def captured_count(tab) -> int:
    with _LOCK:
        return len(_CACHE.get(str(tab.tab_id), []))


def count_for(tab_id) -> int:
    with _LOCK:
        return len(_CACHE.get(str(tab_id), []))
