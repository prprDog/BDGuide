"""开发工具：截取指南程序窗口（按标题查找）到 PNG，方便检查界面。

用法：python tools/grab_app.py [--out samples/guide_ui.png] [--title "BD2 战术指南"]
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2guide.recognition import window as W  # noqa: E402


def find_window_by_title(title: str) -> list[int]:
    u = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def _cb(h, _l):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, buf, n + 1)
                if buf.value == title:
                    found.append(int(h))
        return True

    u.EnumWindows(_cb, 0)
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "samples" / "guide_ui.png"))
    ap.add_argument("--title", default="BD2 战术指南")
    ap.add_argument("--wait", type=float, default=0.0)
    args = ap.parse_args()
    if args.wait:
        time.sleep(args.wait)
    hs = find_window_by_title(args.title)
    if not hs:
        print("未找到窗口:", args.title)
        return 1
    h = hs[0]
    info = W.describe_window(h)
    print(info)
    img = W.capture_window(h)
    if img is None:
        print("截图失败")
        return 2
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print("saved", out, img.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
