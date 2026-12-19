"""Windows 外部窗口工具：查找游戏窗口、客户区截图、窗口位置/前台切换。

纯外部：只用 Win32 窗口 API（枚举窗口 / PrintWindow / BitBlt / CopyFromScreen），
不读写游戏进程内存、不注入。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time
from dataclasses import dataclass
from typing import Optional

from PIL import Image

u = ctypes.windll.user32
gdi = ctypes.windll.gdi32
k32 = ctypes.windll.kernel32

PW_RENDERFULLCONTENT = 0x00000002
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
BI_RGB = 0
DIB_RGB_COLORS = 0

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


_dpi_aware_set = False


def set_dpi_aware() -> None:
    """让本进程拿到物理像素坐标（避免系统缩放导致坐标不一致）。只需设置一次。"""
    global _dpi_aware_set
    if _dpi_aware_set:
        return
    _dpi_aware_set = True
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_AWARE_V2
    except Exception:
        try:
            u.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    title: str
    exe_name: str
    # 窗口外框（物理像素，屏幕坐标）
    win_left: int
    win_top: int
    win_right: int
    win_bottom: int
    # 客户区（物理像素）
    client_left: int
    client_top: int
    client_width: int
    client_height: int
    minimized: bool = False

    @property
    def win_width(self) -> int:
        return self.win_right - self.win_left

    @property
    def win_height(self) -> int:
        return self.win_bottom - self.win_top

    def client_offset(self) -> tuple[int, int]:
        """客户区左上角相对窗口外框左上角的偏移。"""
        return self.client_left - self.win_left, self.client_top - self.win_top


def _process_exe_name(pid: int) -> str:
    try:
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wt.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value.rsplit("\\", 1)[-1]
        finally:
            k32.CloseHandle(h)
    except Exception:
        pass
    return ""


def describe_window(hwnd: int, *, exe_name: Optional[str] = None) -> Optional[WindowInfo]:
    """读取窗口信息。

    exe_name 传入已知的进程可执行文件名时会跳过 OpenProcess 查询（高频轮询用，开销极小）；
    不传则实时查询进程名（枚举/首次查找用）。
    """
    if not u.IsWindow(hwnd):
        return None
    pid = wt.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    n = u.GetWindowTextLengthW(hwnd)
    if n > 0:
        tbuf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, tbuf, n + 1)
        title = tbuf.value
    else:
        title = ""

    wr = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(wr))
    cr = wt.RECT()
    u.GetClientRect(hwnd, ctypes.byref(cr))
    pt = wt.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(pt))

    return WindowInfo(
        hwnd=int(hwnd),
        pid=int(pid.value),
        title=title,
        exe_name=exe_name if exe_name is not None else _process_exe_name(pid.value),
        win_left=wr.left, win_top=wr.top, win_right=wr.right, win_bottom=wr.bottom,
        client_left=pt.x, client_top=pt.y,
        client_width=cr.right - cr.left, client_height=cr.bottom - cr.top,
        minimized=bool(u.IsIconic(hwnd)),
    )


def _enum_windows() -> list[int]:
    handles: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def _cb(hwnd, _lparam):
        handles.append(int(hwnd))
        return True

    u.EnumWindows(_cb, 0)
    return handles


def is_game_window(info: WindowInfo) -> bool:
    """按进程可执行文件名识别官方 PC 客户端窗口（BrownDust II.exe）。"""
    exe = (info.exe_name or "").lower()
    if exe not in ("browndust ii.exe", "browndust2.exe"):
        return False
    if info.minimized:
        return True  # 最小化时客户区尺寸可能为 0，仍要识别出来才能做隐藏联动
    return info.client_width >= 400 and info.client_height >= 300


_game_window_cache: Optional[WindowInfo] = None
_game_cache_last_enum = 0.0
_GAME_ENUM_MIN_INTERVAL = 0.4  # 找不到游戏窗口时，全量枚举的最小间隔（秒）


def find_game_window(force_refresh: bool = False) -> Optional[WindowInfo]:
    """找到棕色尘埃2 官方 PC 客户端主窗口；找不到返回 None。

    高频调用（吸附跟随 / 识别轮询）：命中缓存句柄时只读窗口几何（不枚举所有窗口、
    不逐个 OpenProcess 查进程名）；句柄失效或找不到时才做全量枚举，且失败时限流重试。
    """
    global _game_window_cache, _game_cache_last_enum
    set_dpi_aware()
    cached = _game_window_cache
    if not force_refresh and cached is not None:
        if u.IsWindow(cached.hwnd) and u.IsWindowVisible(cached.hwnd):
            info = describe_window(cached.hwnd, exe_name=cached.exe_name)
            if info is not None and info.pid == cached.pid and is_game_window(info):
                _game_window_cache = info
                return info
        _game_window_cache = None

    now = time.time()
    if not force_refresh and _game_cache_last_enum and \
            (now - _game_cache_last_enum) < _GAME_ENUM_MIN_INTERVAL:
        return None
    _game_cache_last_enum = now

    best: Optional[WindowInfo] = None
    for hwnd in _enum_windows():
        if not u.IsWindowVisible(hwnd):
            continue
        info = describe_window(hwnd)
        if info is None or not is_game_window(info):
            continue
        if best is None or info.client_width * info.client_height > best.client_width * best.client_height:
            best = info
    _game_window_cache = best
    return best


# --------------------------------------------------------------------------- #
# 截图
# --------------------------------------------------------------------------- #

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


def _dib_to_image(memdc: int, bmp: int, width: int, height: int) -> Image.Image:
    bi = _BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width
    bi.bmiHeader.biHeight = -height  # top-down
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = BI_RGB
    buf = ctypes.create_string_buffer(width * height * 4)
    gdi.GetDIBits(memdc, bmp, 0, height, buf, ctypes.byref(bi), DIB_RGB_COLORS)
    return Image.frombuffer("RGB", (width, height), buf, "raw", "BGRX", 0, 1).copy()


def capture_window(hwnd: int, *, method: str = "auto") -> Optional[Image.Image]:
    """截取整个窗口（含边框/标题栏），返回 PIL Image。

    method:
      - printwindow: PrintWindow(PW_RENDERFULLCONTENT)（可在被遮挡时工作）
      - bitblt: 从窗口 DC BitBlt（需要窗口可见，被遮挡时会截到遮挡内容）
      - screen: CopyFromScreen 截取窗口所在屏幕区域（要求窗口在前台且无遮挡）
      - auto: 先 printwindow，全黑则退回 screen
    """
    set_dpi_aware()
    info = describe_window(hwnd)
    if info is None or info.win_width <= 0 or info.win_height <= 0:
        return None
    w, h = info.win_width, info.win_height

    if method in ("printwindow", "auto"):
        img = _capture_with(hwnd, w, h, use_printwindow=True)
        if img is not None and method == "printwindow":
            return img
        if img is not None and not _is_black(img):
            return img
        if method == "printwindow":
            return None
    if method == "bitblt":
        return _capture_with(hwnd, w, h, use_printwindow=False)

    # screen
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(bbox=(info.win_left, info.win_top, info.win_right, info.win_bottom),
                             all_screens=True)
        return img.convert("RGB")
    except Exception:
        return None


def _capture_with(hwnd: int, w: int, h: int, *, use_printwindow: bool) -> Optional[Image.Image]:
    hdc = u.GetWindowDC(hwnd)
    if not hdc:
        return None
    memdc = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    old = gdi.SelectObject(memdc, bmp)
    try:
        if use_printwindow:
            ok = u.PrintWindow(hwnd, memdc, PW_RENDERFULLCONTENT)
            if not ok:
                use_printwindow = False
        if not use_printwindow:
            gdi.BitBlt(memdc, 0, 0, w, h, hdc, 0, 0, SRCCOPY | CAPTUREBLT)
        return _dib_to_image(memdc, bmp, w, h)
    finally:
        gdi.SelectObject(memdc, old)
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(memdc)
        u.ReleaseDC(hwnd, hdc)


def _is_black(img: Image.Image) -> bool:
    """粗判全黑（避免 PrintWindow 在部分显卡上输出黑图却被当作成功）。"""
    try:
        extrema = img.convert("L").getextrema()
        return extrema[1] < 4
    except Exception:
        return False


def capture_client(hwnd: int, *, method: str = "auto") -> Optional[Image.Image]:
    """截取游戏客户区（不含窗口边框），返回 PIL Image。"""
    img = capture_window(hwnd, method=method)
    if img is None:
        return None
    info = describe_window(hwnd)
    if info is None:
        return None
    ox, oy = info.client_offset()
    box = (ox, oy, ox + info.client_width, oy + info.client_height)
    return img.crop(box)


# --------------------------------------------------------------------------- #
# 前台 / 输入（仅用于开发期实机采样与联调，指南程序正常运行时不需要）
# --------------------------------------------------------------------------- #

def bring_to_front(hwnd: int) -> bool:
    set_dpi_aware()
    try:
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, 9)  # SW_RESTORE
        else:
            u.ShowWindow(hwnd, 5)  # SW_SHOW
        fg = u.GetForegroundWindow()
        cur_tid = k32.GetCurrentThreadId()
        fg_tid = u.GetWindowThreadProcessId(fg, None) if fg else 0
        tgt_tid = u.GetWindowThreadProcessId(hwnd, None)
        if fg_tid and fg_tid != cur_tid:
            u.AttachThreadInput(cur_tid, fg_tid, True)
        if tgt_tid and tgt_tid != cur_tid:
            u.AttachThreadInput(cur_tid, tgt_tid, True)
        u.BringWindowToTop(hwnd)
        ok = u.SetForegroundWindow(hwnd)
        if fg_tid and fg_tid != cur_tid:
            u.AttachThreadInput(cur_tid, fg_tid, False)
        if tgt_tid and tgt_tid != cur_tid:
            u.AttachThreadInput(cur_tid, tgt_tid, False)
        return bool(ok) and u.GetForegroundWindow() == hwnd
    except Exception:
        return False


def click_client(hwnd: int, x: int, y: int, *, double: bool = False) -> bool:
    """在窗口客户区的 (x, y) 处点击（真实鼠标事件，需要窗口在前台）。"""
    import time
    info = describe_window(hwnd)
    if info is None:
        return False
    sx, sy = info.client_left + int(x), info.client_top + int(y)
    u.SetCursorPos(sx, sy)
    u.mouse_event(0x0001, 0, 0, 0, 0)  # MOUSEEVENTF_MOVE（触发游戏收到指针移动）
    time.sleep(0.08)
    u.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    time.sleep(0.05)
    u.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
    if double:
        time.sleep(0.08)
        u.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.04)
        u.mouse_event(0x0004, 0, 0, 0, 0)
    return True


def move_cursor_client(hwnd: int, x: int, y: int) -> bool:
    info = describe_window(hwnd)
    if info is None:
        return False
    u.SetCursorPos(info.client_left + int(x), info.client_top + int(y))
    return True
