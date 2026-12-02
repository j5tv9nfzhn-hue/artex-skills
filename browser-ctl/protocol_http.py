# -*- coding: utf-8 -*-
"""协议优先的 HTTP 客户端（curl_cffi + TLS 指纹降级）。

对齐 grokRegister-cpa 的做法：**能不发浏览器就不发浏览器**——
浏览器只在需要过 JS / Cloudflare 时用，跑通后把会话导出，批量动作全部走这里。
impersonate 降级链已在本机 curl_cffi **0.17.0** 逐个实测可用：
    chrome142 / chrome / chrome136 / chrome133a / chrome124 / safari18_0 / safari17_0 /
    safari15_5 / edge101 / tor145 → 均 200；
    chrome-131 / chrome131a / firefox_133 / firefox_135 → 抛 ImpersonateError（该写法不存在）。
"""
from __future__ import annotations

import json as _json
import time
from typing import Dict, List, Optional

from engines.common import clip, evidence_name, redact, write_json

IMPERSONATE_CHAIN: List[str] = ["chrome142", "chrome", "chrome136", "chrome133a", "safari18_0", "edge101"]


def _session(impersonate: str, cfg: Dict):
    from curl_cffi import requests as cr

    kwargs: Dict = {"impersonate": impersonate}
    if cfg.get("proxy"):
        kwargs["proxy"] = str(cfg["proxy"])
    if cfg.get("ignore_certificate_errors", True):
        kwargs["verify"] = False
    return cr.Session(**kwargs)


class ProtocolClient:
    """一次调用 = 一个 Session（保留 Set-Cookie 与跳转链）。"""

    def __init__(self, cfg: Optional[Dict] = None):
        self.cfg = dict(cfg or {})
        self.last_impersonate = ""

    def apply_state(self, session, state: Dict) -> int:
        """把浏览器导出的 storage_state 灌进 session.cookies。"""
        count = 0
        for cookie in state.get("cookies") or []:
            name = str(cookie.get("name") or "")
            if not name:
                continue
            try:
                session.cookies.set(name=name,
                                    value=str(cookie.get("value") or ""),
                                    domain=cookie.get("domain"),
                                    path=cookie.get("path") or "/")
                count += 1
            except Exception:  # noqa: BLE001
                continue
        return count

    def request(self, method: str, url: str, headers: Optional[Dict] = None,
                params: Optional[Dict] = None, data=None, payload=None,
                cookies: Optional[Dict] = None, state: Optional[Dict] = None,
                timeout: Optional[float] = None, impersonate: Optional[str] = None,
                allow_redirects: bool = True,
                evidence_dir: str = "") -> Dict:
        from curl_cffi import requests as cr
        from curl_cffi.requests import RequestsError

        method = str(method or "GET").upper()
        limit = int(self.cfg.get("body_limit", 20000) or 20000)
        candidates = [impersonate] if impersonate else list(IMPERSONATE_CHAIN)
        errors: List[str] = []
        tried: List[str] = []

        last = None
        for cand in candidates:
            try:
                session = _session(cand, self.cfg)
                injected = self.apply_state(session, state) if state else 0
                if cookies:
                    for k, v in cookies.items():
                        session.cookies.set(str(k), str(v))
                started = time.monotonic()
                resp = session.request(
                    method, url,
                    headers=headers or None,
                    params=params or None,
                    data=data,
                    json=payload,
                    timeout=float(timeout or self.cfg.get("timeout_page_load", 30) or 30),
                    allow_redirects=allow_redirects,
                )
                elapsed = round(time.monotonic() - started, 3)
                body = resp.text or ""
                out = {
                    "engine": "protocol",
                    "impersonate": cand,
                    "state_cookies": injected if state else 0,
                    "method": method,
                    "url": str(resp.url),
                    "status": resp.status_code,
                    "reason": str(resp.reason or ""),
                    "http_version": getattr(resp, "http_version", ""),
                    "elapsed_s": elapsed,
                    "redirects": [str(r.status_code) + " " + str(r.url) for r in (resp.history or [])],
                    "req_headers_sent": dict(getattr(resp, "req_headers", None) or headers or {}),
                    "headers": {k: redact(k, v) for k, v in dict(resp.headers).items()},
                    "cookies_after": {str(k): "***" for k in dict(session.cookies)},
                    "body_len": len(body),
                }
                out["body"], out["truncated"] = clip(body, limit)
                if out["truncated"] and evidence_dir:
                    out["evidence_file"] = write_json(
                        evidence_dir, evidence_name("http", str(resp.url)),
                        {"meta": {k: v for k, v in out.items() if k != "body"}, "body": body})
                self.last_impersonate = cand
                last = out
                break
            except RequestsError as exc:
                errors.append(f"{cand}: {exc}")
                tried.append(cand)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{cand}: {type(exc).__name__}: {exc}")
                tried.append(cand)

        if last is None:
            raise RuntimeError(f"协议请求失败（试过 {', '.join(tried) or candidates}）：{errors[-1] if errors else '未知'}")
        if len(tried) > 1:
            last["downgraded_from"] = tried
        return last


def as_curl(method: str, url: str, headers: Optional[Dict] = None,
            data=None, cookies: Optional[Dict] = None) -> str:
    """回一条等价 curl 命令，方便 agent 把结论交接给 shell（不泄露 Cookie 原值）。"""
    parts = [f"curl -i -X {str(method or 'GET').upper()} '{url}'"]
    for key, value in (headers or {}).items():
        parts.append(f"-H '{key}: {redact(str(key), value)}'")
    for key, value in (cookies or {}).items():
        parts.append(f"-b '{key}=***'")
    if data:
        body = data if isinstance(data, str) else _json.dumps(data, ensure_ascii=False)
        parts.append(f"--data '{clip(body, 300)[0]}'")
    return " \\\n  ".join(parts)
