"""开发工具：在游戏窗口客户区坐标处点击 / 按键（仅采样联调用）。

用法：
    python tools/game_click.py 1652 275
    python tools/game_click.py 1652 275 --double
    python tools/game_click.py --front
    python tools/game_click.py --key esc
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2guide.recognition import window as W  # noqa: E402

VK = {"esc": 0x1B, "enter": 0x0D, "space": 0x20, "f": 0x46, "p": 0x50, "tab": 0x09}


def press_key(vk: int, hold: float = 0.05) -> None:
    u = W.u
    u.keybd_event(vk, 0, 0, 0)
    time.sleep(hold)
    u.keybd_event(vk, 0, 2, 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("x", nargs="?", type=int)
    ap.add_argument("y", nargs="?", type=int)
    ap.add_argument("--double", action="store_true")
    ap.add_argument("--front", action="store_true")
    ap.add_argument("--key")
    args = ap.parse_args()

    info = W.find_game_window()
    if info is None:
        print("未找到游戏窗口")
        return 1
    if args.front or args.x is not None or args.key:
        ok = W.bring_to_front(info.hwnd)
        print("bring_to_front:", ok)
        time.sleep(0.3)
    if args.key:
        vk = VK.get(args.key.lower())
        if vk is None:
            print("未知按键:", args.key)
            return 2
        press_key(vk)
        print("key sent:", args.key)
    elif args.x is not None and args.y is not None:
        W.click_client(info.hwnd, args.x, args.y, double=args.double)
        print(f"clicked client ({args.x}, {args.y})")
    else:
        print("nothing to do")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
