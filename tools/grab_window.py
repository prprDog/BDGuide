"""开发工具：抓取游戏窗口截图用于采样/调试。

用法：
    python tools/grab_window.py                # 截客户区到 samples/probe_client.png
    python tools/grab_window.py --front        # 先切到前台再截
    python tools/grab_window.py --window       # 截整个窗口（含边框）
    python tools/grab_window.py --info         # 只打印窗口信息
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2guide.recognition import window as W  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--front", action="store_true")
    ap.add_argument("--window", action="store_true")
    ap.add_argument("--info", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "samples" / "probe_client.png"))
    args = ap.parse_args()

    info = W.find_game_window()
    if info is None:
        print("未找到游戏窗口")
        return 1
    print(f"hwnd={info.hwnd:#x} pid={info.pid} title={info.title!r} exe={info.exe_name}")
    print(f"window=({info.win_left},{info.win_top})-({info.win_right},{info.win_bottom}) "
          f"size={info.win_width}x{info.win_height} minimized={info.minimized}")
    print(f"client=({info.client_left},{info.client_top}) size={info.client_width}x{info.client_height}")
    if args.info:
        return 0
    if args.front:
        ok = W.bring_to_front(info.hwnd)
        print("bring_to_front:", ok)
        import time
        time.sleep(0.4)
    img = W.capture_window(info.hwnd) if args.window else W.capture_client(info.hwnd)
    if img is None:
        print("截图失败")
        return 2
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print(f"saved {out} {img.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
