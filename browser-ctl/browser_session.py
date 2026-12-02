# -*- coding: utf-8 -*-
"""浏览器会话管理（线程本地 browser / page），复刻 grokRegister-cpa 的 browser_session.py 手法。

要点（均来自本机 DrissionPage 4.1.1.4 实测）：
- 驱动**本机已装 Chrome**，不需要下载任何浏览器内核；
- 并发隔离用 set_local_port(空闲端口) + set_user_data_path(独立目录)，
  **不要**同时用 auto_port()：set_user_data_path 会破坏 auto_port 的 address 解析；
- 有界面内核过 Cloudflare 更稳，所以默认 headless=false + 屏外窗口 + IDLE 优先级；
- 启动失败连续 N 次即熔断，避免 agent 反复重试把机器塞满 chrome 进程。
"""
from __future__ import annotations

import gc
import os
import socket
import tempfile
import threading
import time
import uuid
from typing import Callable, Dict, List, Optional, Tuple

import psutil
from DrissionPage import Chromium, ChromiumOptions

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    _enum_cb = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_enum_cb, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL

_tls = threading.local()
_cfg: Dict = {}
_log: Optional[Callable[[str], None]] = None
_start_fail_lock = threading.Lock()
_start_fail_streak = 0

SW_MINIMIZE = 6
SW_HIDE = 0
_FLAG_NOSIZE = 0x0001
_FLAG_NOMOVE = 0x0002
_FLAG_NOACTIVATE = 0x0010
_FLAG_ASYNC = 0x4000
_HWND_BOTTOM = 1


def configure(cfg: Optional[Dict] = None, log_callback: Optional[Callable[[str], None]] = None) -> Dict:
    """注入配置与日志回调（对应 grokRegister-cpa 的 configure()）。"""
    global _cfg, _log
    if cfg is not None:
        _cfg = dict(cfg)
    if log_callback is not None:
        _log = log_callback
    return _cfg


def log(message: str) -> None:
    if _log:
        try:
            _log(message)
        except Exception:  # noqa: BLE001
            pass


def cfg() -> Dict:
    return _cfg or {}


def get_start_fail_streak() -> int:
    with _start_fail_lock:
        return _start_fail_streak


def _note_start_success() -> None:
    global _start_fail_streak
    with _start_fail_lock:
        _start_fail_streak = 0


def _note_start_failure() -> int:
    global _start_fail_streak
    with _start_fail_lock:
        _start_fail_streak += 1
        return _start_fail_streak


def _threshold() -> int:
    try:
        return max(1, int(cfg().get("start_fail_threshold", 3)))
    except (TypeError, ValueError):
        return 3


def active_browser():
    return getattr(_tls, "browser", None)


def active_page():
    return getattr(_tls, "page", None)


def set_browser_session(browser_obj=None, page_obj=None) -> None:
    _tls.browser = browser_obj
    _tls.page = page_obj


class _SessionProxy:
    """模块级懒代理：调用方写 browser.xxx / page.xxx，未启动则抛错。"""

    __slots__ = ("_key",)

    def __init__(self, key: str):
        self._key = key

    def _obj(self):
        return getattr(_tls, self._key, None)

    def __bool__(self) -> bool:
        return self._obj() is not None

    def __getattr__(self, name):
        obj = self._obj()
        if obj is None:
            raise RuntimeError(f"{self._key} 未启动，先调 start_browser()")
        return getattr(obj, name)


browser = _SessionProxy("browser")
page = _SessionProxy("page")


def _free_local_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _profile_dir() -> str:
    """独立 profile：优先配置项，其次临时目录（pid-线程-随机）。"""
    base = str(cfg().get("profile_dir") or "").strip()
    if base:
        path = os.path.join(base, f"p{os.getpid()}t{threading.get_ident()}")
    else:
        path = os.path.join(tempfile.gettempdir(), "artex-browser-chrome",
                            f"{os.getpid()}-{threading.get_ident()}-{uuid.uuid4().hex[:8]}")
    os.makedirs(path, exist_ok=True)
    return path


def _proxies() -> Dict[str, str]:
    proxy = str(cfg().get("proxy") or os.environ.get("ARTEX_BROWSER_PROXY") or "").strip()
    return {"http": proxy, "https": proxy} if proxy else {}


def create_browser_options(unique_profile: bool = True) -> ChromiumOptions:
    """构造 ChromiumOptions（headless / 屏外 / UA / 代理 / 扩展 全在这里）。"""
    options = ChromiumOptions()
    options.set_timeouts(base=int(cfg().get("timeout_base", 10) or 10),
                         page_load=int(cfg().get("timeout_page_load", 30) or 30),
                         script=int(cfg().get("timeout_script", 30) or 30))
    try:
        options.retry_times = int(cfg().get("retry_times", 3) or 3)
        options.retry_interval = float(cfg().get("retry_interval", 2) or 2)
    except Exception:  # noqa: BLE001
        pass

    proxy = str(_proxies().get("https") or "").strip()
    if proxy:
        options.set_proxy(proxy)

    chrome_path = str(cfg().get("chrome_path") or "").strip()
    if chrome_path and os.path.isfile(chrome_path):
        options.set_browser_path(chrome_path)

    ua = str(cfg().get("user_agent") or "").strip()
    if ua:
        options.set_user_agent(ua)

    load_mode = str(cfg().get("load_mode") or "normal").strip()
    if load_mode and load_mode != "normal":
        try:
            options.set_load_mode(load_mode)
        except Exception:  # noqa: BLE001
            pass

    if cfg().get("mute"):
        options.mute(True)
    if cfg().get("incognito"):
        options.incognito(True)
    if cfg().get("ignore_certificate_errors", True):
        options.ignore_certificate_errors(True)
    for ext in cfg().get("extensions") or []:
        if ext and os.path.exists(ext):
            options.add_extension(ext)

    if unique_profile:
        port = int(cfg().get("local_port") or 0) or _free_local_port()
        profile = _profile_dir()
        options.set_local_port(port)
        options.set_user_data_path(profile)
        options.set_download_path(os.path.join(profile, "downloads"))
        _tls.profile_dir = profile
        _tls.debug_port = port
    if bool(cfg().get("headless")):
        try:
            options.headless(True)
        except Exception:  # noqa: BLE001
            options.set_argument("--headless=new")
        options.set_argument("--disable-gpu")
        options.set_argument("--window-size=1280,900")
        options.set_argument("--no-sandbox")
        options.set_argument("--disable-dev-shm-usage")
        options.set_argument("--disable-blink-features=AutomationControlled")
    elif cfg().get("offscreen", True):
        # 有界面内核过 CF，但启动即屏外 + 最小化，尽量不闪窗。
        # 关键：窗口只是移出屏幕/压到底，仍要保持渲染，否则截图会卡死，
        # 所以必须关掉 Chrome 对不可见窗口的后台节流。
        options.set_argument("--window-position=-32000,-32000")
        options.set_argument("--window-size=1280,900")
        options.set_argument("--disable-blink-features=AutomationControlled")
        options.set_argument("--disable-backgrounding-occluded-windows")
        options.set_argument("--disable-renderer-backgrounding")
        options.set_argument("--disable-background-timer-throttling")
    options.set_argument("--no-first-run")
    options.set_argument("--no-default-browser-check")
    return options


def _process_tree(root_pid: int) -> set:
    if root_pid <= 0:
        return set()
    try:
        root = psutil.Process(root_pid)
        return {root_pid, *(c.pid for c in root.children(recursive=True))}
    except (psutil.Error, OSError):
        return {root_pid}


def _set_idle_priority(pids: set) -> int:
    changed = 0
    for pid in pids:
        try:
            psutil.Process(pid).nice(psutil.IDLE_PRIORITY_CLASS)
            changed += 1
        except (psutil.Error, OSError):
            pass
    return changed


def _hide_windows(pids: set) -> int:
    """把窗口挪到屏外并压到底，但**保持尺寸与可渲染状态**。

    两个实测出来的坑（grokRegister-cpa 不截图，所以它没暴露）：
    - SetWindowPos 不带 SWP_NOSIZE 时会把窗口缩成传入的 1×1，Chrome 出不了帧，
      Page.captureScreenshot 直接 30s 超时；
    - SW_MINIMIZE / SW_HIDE 同样让 Chrome 停止绘制。
    所以默认只挪位置不动显示状态；要彻底隐身再显式开 offscreen_minimize / offscreen_hide。
    """
    if os.name != "nt" or not pids:
        return 0
    handles: List[int] = []

    def _collect(hwnd, _lparam):
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) in pids:
            handles.append(int(hwnd))
        return True

    _user32.EnumWindows(_enum_cb(_collect), 0)
    move_flags = _FLAG_NOSIZE | _FLAG_NOACTIVATE | _FLAG_ASYNC
    bottom_flags = _FLAG_NOSIZE | _FLAG_NOMOVE | _FLAG_NOACTIVATE | _FLAG_ASYNC
    moved = 0
    for hwnd in handles:
        try:
            if cfg().get("offscreen_minimize", False):
                _user32.ShowWindow(hwnd, SW_MINIMIZE)
            _user32.SetWindowPos(hwnd, wintypes.HWND(_HWND_BOTTOM), -32000, -32000, 0, 0,
                                 move_flags)
            _user32.SetWindowPos(hwnd, wintypes.HWND(_HWND_BOTTOM), 0, 0, 0, 0, bottom_flags)
            if cfg().get("offscreen_hide", False):
                _user32.ShowWindow(hwnd, SW_HIDE)
            moved += 1
        except Exception:  # noqa: BLE001
            pass
    return moved


def _stop_guard() -> None:
    stop_event = getattr(_tls, "guard_stop", None)
    if stop_event is not None:
        stop_event.set()
    _tls.guard_stop = None
    _tls.guard_thread = None


def _start_guard(browser_obj) -> None:
    """后台守护：持续把浏览器进程降优先级并压到屏外（对应 _start_background_guard）。"""
    _stop_guard()
    if os.name != "nt":
        return
    try:
        root_pid = int(getattr(browser_obj, "process_id", 0) or 0)
    except Exception:  # noqa: BLE001
        root_pid = 0
    if root_pid <= 0:
        log("[debug] 取不到浏览器 PID，未设置窗口/优先级")
        return

    stop_event = threading.Event()
    _tls.guard_stop = stop_event
    known: set = set()

    def _apply():
        pids = _process_tree(root_pid)
        changed = _set_idle_priority(pids - known)
        known.update(pids)
        return changed, _hide_windows(pids)

    try:
        changed, moved = _apply()
        log(f"[debug] 浏览器已降优先级并屏外（进程={changed}，窗口={moved}）")
    except Exception as exc:  # noqa: BLE001
        log(f"[debug] 设置窗口/优先级失败: {exc}")

    def _guard():
        while not stop_event.wait(2.0):
            try:
                if not psutil.Process(root_pid).is_running():
                    break
            except (psutil.Error, OSError):
                break
            try:
                _apply()
            except Exception:  # noqa: BLE001
                pass

    thread = threading.Thread(target=_guard, name=f"artex-browser-bg-{root_pid}", daemon=True)
    _tls.guard_thread = thread
    thread.start()


def start_browser(attempts: int = 4) -> Tuple[object, object]:
    """启动（或复用）浏览器，返回 (browser, page)；连续失败达阈值直接抛错。"""
    streak = get_start_fail_streak()
    if streak >= _threshold():
        raise RuntimeError(
            f"浏览器已连续启动失败 {streak} 次，熔断中；先跑 cmd/probe.py 或查 connectivity 结果")

    last_exc: Optional[BaseException] = None
    for attempt in range(1, attempts + 1):
        browser_obj = None
        try:
            browser_obj = Chromium(create_browser_options(unique_profile=True))
            tabs = browser_obj.get_tabs()
            page_obj = tabs[-1] if tabs else browser_obj.new_tab()
            set_browser_session(browser_obj, page_obj)
            if not bool(cfg().get("headless")) and cfg().get("offscreen", True):
                _start_guard(browser_obj)
            _note_start_success()
            _tls.started_at = time.time()
            _tls.start_attempt = attempt
            log(f"[debug] 浏览器就绪（第 {attempt} 次尝试，端口={getattr(_tls, 'debug_port', '?')}）")
            return browser_obj, page_obj
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            failed_streak = _note_start_failure()
            _stop_guard()
            log(f"[debug] 启动失败(第{attempt}/{attempts}次, 连续{failed_streak}): {exc}")
            try:
                cur = active_browser() or browser_obj
                if cur is not None:
                    cur.quit(del_data=True)
            except Exception:  # noqa: BLE001
                pass
            set_browser_session(None, None)
            if failed_streak >= _threshold():
                break
            time.sleep(min(1.5 * attempt, 4))
    raise RuntimeError(f"浏览器启动失败（已试 {attempts} 次）：{last_exc}")


def stop_browser(del_data: bool = True) -> None:
    _stop_guard()
    current = active_browser()
    set_browser_session(None, None)
    if current is None:
        return
    try:
        current.quit(del_data=del_data)
    except Exception:  # noqa: BLE001
        pass


def restart_browser() -> Tuple[object, object]:
    stop_browser()
    return start_browser()


def cleanup_runtime_memory(reason: str = "定期清理") -> int:
    stop_browser()
    log(f"[*] {reason}: 已关闭浏览器，回收 Python 对象")
    return gc.collect()


def ensure_page(tab_id: Optional[str] = None, url: Optional[str] = None):
    """取标签页：指定 tab_id 则取之，否则复用最新页；都没有就启动浏览器。"""
    browser_obj = active_browser()
    if browser_obj is None:
        browser_obj, page_obj = start_browser()
    else:
        page_obj = None

    if tab_id:
        try:
            return browser_obj.get_tab(tab_id)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"找不到 tab_id={tab_id}: {exc}") from exc

    if url:
        if len(browser_obj.tab_ids) >= int(cfg().get("max_tabs", 10) or 10):
            raise RuntimeError(f"标签数已达 max_tabs={cfg().get('max_tabs', 10)}，先 browser_tabs close")
        return browser_obj.new_tab(url)

    try:
        page_obj = browser_obj.latest_tab
    except Exception:  # noqa: BLE001
        page_obj = None
    if page_obj is None or not page_obj.states.is_alive:
        page_obj = browser_obj.new_tab()
    set_browser_session(browser_obj, page_obj)
    return page_obj


def list_tabs() -> List[Dict[str, str]]:
    browser_obj = active_browser()
    if browser_obj is None:
        return []
    out: List[Dict[str, str]] = []
    for tab_id in browser_obj.tab_ids:
        try:
            tab = browser_obj.get_tab(tab_id)
            out.append({"tab_id": tab_id, "url": tab.url or "", "title": tab.title or ""})
        except Exception:  # noqa: BLE001
            out.append({"tab_id": tab_id, "url": "", "title": "(不可访问)"})
    return out


def runtime_info() -> Dict:
    browser_obj = active_browser()
    return {
        "running": browser_obj is not None,
        "address": getattr(browser_obj, "address", "") if browser_obj else "",
        "process_id": getattr(browser_obj, "process_id", 0) if browser_obj else 0,
        "tabs": len(browser_obj.tab_ids) if browser_obj else 0,
        "profile_dir": getattr(_tls, "profile_dir", ""),
        "debug_port": getattr(_tls, "debug_port", 0),
        "start_fail_streak": get_start_fail_streak(),
        "engine": cfg().get("engine", "chrome"),
        "headless": bool(cfg().get("headless")),
        "proxy": str(cfg().get("proxy") or ""),
    }
