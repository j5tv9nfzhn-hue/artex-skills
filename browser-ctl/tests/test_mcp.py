# -*- coding: utf-8 -*-
"""MCP 协议层单测：握手、工具清单一致性、参数容错、错误不外溢。"""
import pytest

import mcp_server as m


# ------------------------------------------------------------------ 握手

def test_initialize_prefers_client_version():
    reply = m.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2024-11-05",
                                 "clientInfo": {"name": "artex", "version": "x"},
                                 "capabilities": {}}})
    assert reply["result"]["protocolVersion"] == "2024-11-05"
    assert reply["result"]["serverInfo"]["name"] == "browser-ctl"
    assert "tools" in reply["result"]["capabilities"]


def test_initialize_falls_back_for_unknown_version():
    reply = m.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize",
                      "params": {"protocolVersion": "1999-01-01"}})
    assert reply["result"]["protocolVersion"] == m.PREFERRED_PROTOCOL


def test_initialized_notification_has_no_reply():
    assert m.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_ping_and_unknown_method():
    assert m.handle({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"] == {}
    err = m.handle({"jsonrpc": "2.0", "id": 4, "method": "completion/complete"})
    assert err["error"]["code"] == -32601
    assert m.handle({"jsonrpc": "2.0", "method": "some/notification"}) is None


def test_resources_and_prompts_do_not_break_clients():
    """ARTEX 可能探一下 resources/prompts；返回空集合而不是让连接挂掉。"""
    for method in ("resources/list", "prompts/list"):
        reply = m.handle({"jsonrpc": "2.0", "id": 30, "method": method})
        assert "error" not in reply, method


# ------------------------------------------------------------------ 工具清单

def test_tool_names_are_unique_and_prefixed():
    names = [t["name"] for t in m.TOOLS]
    assert len(names) == len(set(names)), "工具有重名"
    assert all(n.startswith("browser_") for n in names)


def test_tools_and_dispatch_stay_in_sync():
    listed = {t["name"] for t in m.TOOLS}
    handled = set(m.DISPATCH)
    assert listed == handled, f"清单缺 {handled - listed} / 派发缺 {listed - handled}"


def test_every_tool_has_a_valid_schema():
    for tool in m.TOOLS:
        assert tool.get("description"), tool["name"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert isinstance(schema["properties"], dict)
        assert set(schema["required"]) <= set(schema["properties"]), tool["name"]
        for prop in schema["properties"].values():
            assert "description" in prop, f"{tool['name']} 有参数缺描述（LLM 靠这个填参）"


def test_legacy_tool_names_are_preserved():
    """上一代浏览器 MCP 的 25 个工具名要全部保留，否则 agent 已学的调用名与库内缓存全失效。"""
    listed = {t["name"] for t in m.TOOLS}
    legacy = {"browser_click", "browser_close", "browser_console_messages", "browser_drag",
              "browser_drop", "browser_emulate_media", "browser_evaluate", "browser_file_upload",
              "browser_fill_form", "browser_find", "browser_handle_dialog", "browser_hover",
              "browser_navigate", "browser_navigate_back", "browser_network_request",
              "browser_network_requests", "browser_press_key", "browser_resize",
              "browser_run_code_unsafe", "browser_select_option", "browser_snapshot",
              "browser_tabs", "browser_take_screenshot", "browser_type", "browser_wait_for"}
    assert len(legacy) == 25
    missing = sorted(legacy - listed)
    assert not missing, f"旧工具名缺失：{missing}"


def test_drag_and_drop_are_separate_tools():
    by_name = {t["name"]: t for t in m.TOOLS}
    assert "source" in by_name["browser_drag"]["inputSchema"]["properties"]
    assert "paths" in by_name["browser_drop"]["inputSchema"]["properties"]
    assert "data" in by_name["browser_drop"]["inputSchema"]["properties"]
    # 语义分流：缺 target 的 drop、缺 source 的 drag 都应报错，而不是乱猜
    for name, args in (("browser_drop", {"paths": ["/tmp/x"]}),
                       ("browser_drag", {"target": "css:#a"})):
        reply = m.handle({"jsonrpc": "2.0", "id": 20, "method": "tools/call",
                          "params": {"name": name, "arguments": args}})
        assert reply["result"]["isError"] is True, name
        assert "browser_d" in reply["result"]["content"][0]["text"]


def test_init_js_tool_requires_script_unless_removing():
    reply = m.handle({"jsonrpc": "2.0", "id": 21, "method": "tools/call",
                      "params": {"name": "browser_add_init_js", "arguments": {}}})
    assert reply["result"]["isError"] is True
    assert "script" in reply["result"]["content"][0]["text"]


def test_tools_list_response_shape():
    reply = m.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
    assert reply["result"]["tools"] == m.TOOLS


# ------------------------------------------------------------------ 参数容错

@pytest.mark.parametrize("raw,expect", [("true", True), ("1", True), ("off", False),
                                        ("", False), (None, False), (1, True)])
def test_bool_is_tolerant(raw, expect):
    assert m._b({"x": raw}, "x", False) is expect


def test_list_accepts_json_comma_and_bare():
    assert m._l({"a": '["x","y"]'}, "a") == ["x", "y"]
    assert m._l({"a": "x, y"}, "a") == ["x", "y"]
    assert m._l({"a": ["z"]}, "a") == ["z"]
    assert m._l({"a": "single"}, "a") == ["single"]
    assert m._l({}, "a") == []


def test_dict_accepts_json_lines_and_pairs():
    assert m._d({"h": {"A": "1"}}, "h") == {"A": "1"}
    assert m._d({"h": '{"A": "1"}'}, "h") == {"A": "1"}
    assert m._d({"h": "A: 1\nB: 2"}, "h") == {"A": "1", "B": "2"}
    assert m._d({"h": [{"name": "A", "value": "1"}]}, "h") == {"A": "1"}
    assert m._d({}, "h") == {}


def test_int_and_float_fall_back_on_junk():
    assert m._i({"x": "12"}, "x", 1) == 12
    assert m._i({"x": "abc"}, "x", 7) == 7
    assert m._f({"x": "1.5"}, "x", 2.0) == 1.5
    assert m._f({}, "x", 3.0) == 3.0


# ------------------------------------------------------------------ 调用行为

def test_js_block_markers_detected():
    assert m._looks_blocked(403, "<html>ok</html>")
    assert m._looks_blocked(200, "<title>Just a moment...</title>")
    assert m._looks_blocked(200, '<div id="cf-chl-widget">')
    assert not m._looks_blocked(200, "<h1>正常页面</h1>")
    assert not m._looks_blocked(404, "no such api")


def test_tools_call_status_does_not_need_browser():
    reply = m.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                      "params": {"name": "browser_status", "arguments": {}}})
    assert reply["result"]["isError"] is False
    assert "engine" in reply["result"]["content"][0]["text"]


def test_tools_call_error_is_returned_not_raised():
    reply = m.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                      "params": {"name": "browser_navigate", "arguments": {"url": ""}}})
    assert reply["result"]["isError"] is True
    assert "url 不能为空" in reply["result"]["content"][0]["text"]


def test_unknown_tool_is_error_result():
    reply = m.handle({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                      "params": {"name": "browser_teleport", "arguments": {}}})
    assert reply["result"]["isError"] is True
    assert "未知工具" in reply["result"]["content"][0]["text"]


def test_tools_call_tolerates_non_dict_arguments():
    reply = m.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                      "params": {"name": "browser_status", "arguments": []}})
    assert reply["result"]["isError"] is False


def test_call_tool_wraps_result_as_content():
    out = m.call_tool("browser_status", {})
    assert out["isError"] is False
    assert out["content"][0]["type"] == "text"
    assert isinstance(out["structuredContent"], dict)


def test_curl_helper_redacts_credentials():
    from protocol_http import as_curl

    text = as_curl("POST", "https://a.test/api", {"Authorization": "Bearer topsecretvalue1",
                                                  "X-Test": "1"}, {"q": "1"})
    assert "topsecretvalue1" not in text
    assert "-X POST" in text and "a.test/api" in text
