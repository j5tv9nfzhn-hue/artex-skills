# -*- coding: utf-8 -*-
"""留痕缓存单测：用鸭子类型的假包/假标签页，不起浏览器。

覆盖上一代实现踩过的坑：DrissionPage 的 listen.wait() 超时返回 **False**（不是 None），
抽干循环必须挡住非包对象，否则会在 .request 上炸 AttributeError。
"""
import pytest

import net_capture as nc


class FakeReq:
    headers = {"Cookie": "session=abcdefghijklmnop", "Accept": "*/*"}

    @property
    def postData(self):  # noqa: N802 - DrissionPage 就是这个驼峰名
        return "q=1&sort=desc"


class FakeResp:
    status = "200"
    headers = {"Set-Cookie": "sid=zyxwvutsrqponmlk", "Content-Type": "application/json"}

    @property
    def body(self):
        return '{"ok":true}' * 10


class FakePacket:
    method = "POST"
    url = "https://a.test/api/search"
    resourceType = "XHR"  # noqa: N815
    is_failed = False
    fail_info = ""
    request = FakeReq()
    response = FakeResp()


class FakeListener:
    def __init__(self, seq):
        self._seq = list(seq)
        self.started = None

    def wait(self, count=1, timeout=None, fit_count=True, raise_err=None):
        return self._seq.pop(0) if self._seq else False

    def start(self, targets=None, is_regex=None, method=None, res_type=None):
        self.started = (targets, method, res_type)

    def stop(self):
        pass

    def clear(self):
        pass


class FakeTab:
    def __init__(self, seq, tab_id="CAP1"):
        self.tab_id = tab_id
        self.listen = FakeListener(seq)


def test_row_coerces_status_and_redacts_secrets():
    row = nc._packet_to_row(FakePacket(), 7)
    assert row["n"] == 7
    assert row["status"] == 200 and isinstance(row["status"], int)
    assert row["method"] == "POST" and row["host"] == "a.test"
    assert "abcdefghijklmnop" not in row["req_headers"]["Cookie"]
    assert "zyxwvutsrqponmlk" not in row["resp_headers"]["Set-Cookie"]
    assert row["post_len"] == len("q=1&sort=desc")
    assert row["body_len"] == len('{"ok":true}' * 10)


def test_row_survives_missing_response():
    class Bare:
        method = "GET"
        url = "https://a.test/x"
        resourceType = "Document"
        is_failed = True
        fail_info = "net::ERR_ABORTED"
        request = None
        response = None

    row = nc._packet_to_row(Bare(), 1)
    assert row["status"] == 0 and row["failed"] is True
    assert row["req_headers"] == {} and row["body_len"] == 0
    assert "ERR_ABORTED" in row["fail_info"]


def test_drain_stops_on_false_not_only_none():
    tab = FakeTab([FakePacket(), False, FakePacket()])
    assert nc.drain(tab, limit=10) == 1, "False 之后的包不该被当成功"
    assert nc.count_for(tab.tab_id) == 1


def test_drain_stops_on_non_packet():
    tab = FakeTab([True, FakePacket()])
    assert nc.drain(tab) == 0
    nc.clear(tab)


def test_rows_filters_and_detail_roundtrip():
    tab = FakeTab([FakePacket(), FakePacket()])
    nc.ensure_listening(tab, targets="a.test", res_type="xhr")
    assert tab.listen.started == ("a.test", None, "xhr")
    out = nc.rows(tab, limit=10, keyword="search")
    assert len(out) == 2
    assert "req_headers" not in out[0], "清单不该带全量头（省 token）"
    assert nc.rows(tab, host="other.test") == []
    one = nc.detail(tab, 1)
    assert one["url"].endswith("/api/search") and "body_preview" in one
    with pytest.raises(IndexError):
        nc.detail(tab, 99)
    with pytest.raises(ValueError):
        nc.detail(tab, "abc")
    nc.clear(tab)
    assert nc.count_for(tab.tab_id) == 0
