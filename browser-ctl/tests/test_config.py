# -*- coding: utf-8 -*-
"""配置层单测：不触浏览器、不触网。"""
import os

import config


def test_defaults_cover_every_tool_limit_key():
    cfg = config.load_config(os.devnull)
    for key in ("engine", "headless", "offscreen", "snapshot_max_nodes", "body_limit",
                "capture_limit", "max_tabs", "start_fail_threshold", "block_hosts"):
        assert key in cfg, key


def test_comment_keys_are_dropped():
    cfg = config.load_config()
    assert not any(str(k).startswith("_comment") for k in cfg), "注释键不应进入运行时配置"


def test_int_coercion_survives_string_and_junk():
    original = config.load_config
    path = os.path.join(os.path.dirname(config.__file__), "_t_numeric.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"local_port": "9455", "body_limit": "abc", "engine": "BOGUS"}')
    try:
        cfg = original(path)
        assert cfg["local_port"] == 9455
        assert cfg["body_limit"] == 20000  # 脏值回落默认
        assert cfg["engine"] == "chrome"    # 非法引擎回落
    finally:
        os.remove(path)


def test_env_overrides_file(monkeypatch):
    monkeypatch.setenv("ARTEX_BROWSER_ENGINE", "hybrid")
    monkeypatch.setenv("ARTEX_BROWSER_PORT", "9911")
    cfg = config.load_config(os.devnull)
    assert cfg["engine"] == "hybrid"
    assert cfg["local_port"] == 9911


def test_resolve_dir_creates_and_honours_absolute(tmp_path, monkeypatch):
    target = str(tmp_path / "evidence")
    assert config.resolve_dir({"evidence_dir": target}, "evidence_dir", "evidence") == target
    assert os.path.isdir(target)
    # 留空时落 APP_DIR 子目录：把 APP_DIR 指到 tmp，别在技能目录里造垃圾
    monkeypatch.setattr(config, "APP_DIR", str(tmp_path))
    fallback = config.resolve_dir({}, "evidence_dir", "evidence_fallback")
    assert fallback == str(tmp_path / "evidence_fallback")
    assert os.path.isdir(fallback)


def test_capture_types_include_document_by_default():
    """回归护栏：默认过滤器一旦漏掉 document，刚导航完查留痕就是空的。"""
    cfg = config.load_config(os.devnull)
    assert "document" in cfg["capture_types"], cfg["capture_types"]
    assert {"xhr", "fetch"} <= set(cfg["capture_types"])
    assert config.DEFAULTS["capture_types"] == cfg["capture_types"]
