# -*- coding: utf-8 -*-
"""配置读写（沿用 grokRegister-cpa 的方式：APP_DIR 定位 + config.example.json → config.json）。

优先级（低 → 高）：DEFAULTS < config.example.json < config.json < 环境变量
以 _ 开头的键视为注释，加载时丢弃。
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(APP_DIR, "config.json")
EXAMPLE_FILE = os.path.join(APP_DIR, "config.example.json")

DEFAULTS: Dict[str, Any] = {
    "engine": "chrome",
    "chrome_path": "",
    "local_port": 0,
    "unique_profile": True,
    "profile_dir": "",
    "headless": False,
    "offscreen": True,
    # 最小化/隐藏会让 Chrome 停止出帧、截图超时，默认只挪到屏外
    "offscreen_minimize": False,
    "offscreen_hide": False,
    "user_agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"),
    "load_mode": "normal",
    "incognito": False,
    "mute": True,
    "ignore_certificate_errors": True,
    "extensions": [],
    "block_hosts": [],
    "proxy": "",
    "timeout_base": 10,
    "timeout_page_load": 30,
    "timeout_script": 30,
    "retry_times": 3,
    "retry_interval": 2,
    "snapshot_max_nodes": 400,
    "body_limit": 20000,
    "capture_limit": 200,
    "capture_types": ["document", "xhr", "fetch", "websocket"],
    "max_tabs": 10,
    "start_fail_threshold": 3,
    "evidence_dir": "",
    "screenshot_dir": "",
    "storage_state_dir": "",
    "log_level": "info",
}

ENV_MAP = {
    "engine": "ARTEX_BROWSER_ENGINE",
    "proxy": "ARTEX_BROWSER_PROXY",
    "chrome_path": "ARTEX_BROWSER_CHROME_PATH",
    "local_port": "ARTEX_BROWSER_PORT",
    "log_level": "ARTEX_BROWSER_LOG_LEVEL",
}


def _read_json(path: str) -> Optional[dict]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _as_int(value: Any, fallback: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return fallback


def load_config(path: Optional[str] = None) -> Dict[str, Any]:
    """合并出最终配置；任何一层缺失都不报错。"""
    cfg = dict(DEFAULTS)
    explicit = path or os.environ.get("ARTEX_BROWSER_CONFIG", "")
    for candidate in (EXAMPLE_FILE, CONFIG_FILE, explicit):
        if not candidate or not os.path.isfile(candidate):
            continue
        loaded = _read_json(candidate) or {}
        for key, value in loaded.items():
            if key.startswith("_"):
                continue
            cfg[key] = value

    for key, env in ENV_MAP.items():
        raw = os.environ.get(env)
        if raw:
            cfg[key] = _as_int(raw, cfg[key]) if key == "local_port" else raw

    cfg["timeout_base"] = _as_int(cfg.get("timeout_base"), 10)
    cfg["timeout_page_load"] = _as_int(cfg.get("timeout_page_load"), 30)
    cfg["timeout_script"] = _as_int(cfg.get("timeout_script"), 30)
    cfg["local_port"] = _as_int(cfg.get("local_port"), 0)
    cfg["snapshot_max_nodes"] = _as_int(cfg.get("snapshot_max_nodes"), 400)
    cfg["body_limit"] = _as_int(cfg.get("body_limit"), 20000)
    cfg["capture_limit"] = _as_int(cfg.get("capture_limit"), 200)
    cfg["max_tabs"] = _as_int(cfg.get("max_tabs"), 10)
    cfg["start_fail_threshold"] = _as_int(cfg.get("start_fail_threshold"), 3)
    cfg["engine"] = str(cfg.get("engine") or "chrome").strip().lower()
    if cfg["engine"] not in ("chrome", "protocol", "hybrid"):
        cfg["engine"] = "chrome"
    return cfg


def save_config(cfg: Dict[str, Any], path: Optional[str] = None) -> str:
    target = path or CONFIG_FILE
    payload = {k: v for k, v in cfg.items() if not str(k).startswith("_")}
    with open(target, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return target


def resolve_dir(cfg: Dict[str, Any], key: str, fallback_subdir: str) -> str:
    """配置里的目录：绝对路径原样用，空则落技能目录下的子目录。"""
    raw = str(cfg.get(key) or "").strip()
    path = raw if raw else os.path.join(APP_DIR, fallback_subdir)
    os.makedirs(path, exist_ok=True)
    return path


if __name__ == "__main__":
    print(json.dumps(load_config(), ensure_ascii=False, indent=2))
