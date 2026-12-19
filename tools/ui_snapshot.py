"""开发工具：离线渲染指南窗体的若干状态到 PNG，方便检查界面。

用法：python tools/ui_snapshot.py [--outdir samples/ui]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from bd2guide import icons as icon_files, roledex, store  # noqa: E402
from bd2guide.recognition import window as W  # noqa: E402
from bd2guide.ui.main_window import GuideWindow  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=str(ROOT / "samples" / "ui"))
    ap.add_argument("--width", type=int, default=420)
    args = ap.parse_args()
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    W.set_dpi_aware()
    app = QApplication(sys.argv)
    guide = store.load_guide()
    if guide is None:
        print("没有攻略缓存，请先运行 python tools/fetch_guide.py")
        return 1
    win = GuideWindow(guide)
    # 停掉后台线程与吸附定时器，避免干扰离线截图
    if win._tracker_thread is not None:
        win._tracker_thread.stop()
        win._tracker_thread.wait(2000)
    win._dock_timer.stop()
    if win._refresh_thread is not None and win._refresh_thread.isRunning():
        win._refresh_thread.wait(3000)
    if win._dex_thread is not None and win._dex_thread.isRunning():
        win._dex_thread.wait(8000)
    if win.dex is None:
        win.dex = roledex.load_dex()
    if win._icon_thread is not None and win._icon_thread.isRunning():
        win._icon_thread.wait(4000)
    win.docked = False
    win.resize(args.width, win.HEIGHT)
    win.show()
    app.processEvents()

    def snap(name: str) -> None:
        app.processEvents()
        win.repaint()
        app.processEvents()
        pix = win.grab()
        path = outdir / f"{name}.png"
        pix.save(str(path))
        print("saved", path, pix.width(), pix.height())

    def show_state(stage: int, turn, manual: bool = False) -> None:
        win.display_stage = stage
        win.display_turn = turn
        win.manual = manual
        win.manual_bar.setVisible(manual)
        win._sync_controls()
        win._update_status()

    def set_mode(icon: bool) -> None:
        win.icon_mode = icon
        win._update_mode_btn()
        win.board.set_icon_mode(icon)
        win._refresh_card()

    def set_tracker(phase: str, stage, turn) -> None:
        win.state.phase = phase
        win.state.stage = stage
        win.state.turn = turn
        win.state.last_turn = turn
        win._update_status()

    # ---------------- 图例模式（默认） ----------------
    set_mode(True)

    show_state(1, 1)
    set_tracker("planning", 1, 1)
    snap("icon_stage1_turn1")

    show_state(2, 3)
    set_tracker("planning", 2, 3)
    snap("icon_stage2_turn3_bursts")

    # 完整长图：检查本回合要点 + 图例说明
    win.resize(args.width, 1250)
    app.processEvents()
    show_state(2, 3)
    set_tracker("planning", 2, 3)
    snap("icon_stage2_turn3_tall")
    show_state(5, 1)
    set_tracker("planning", 5, 1)
    snap("icon_stage5_turn1_tall")
    win.resize(args.width, win.HEIGHT)
    app.processEvents()

    show_state(5, 1)
    set_tracker("planning", 5, 1)
    snap("icon_stage5_turn1_burst_sp")

    show_state(5, None)
    set_tracker("stage_list", 5, None)
    snap("icon_stage5_overview")

    show_state(9, 3)
    set_tracker("planning", 9, 3)
    snap("icon_stage9_turn3")

    show_state(5, 1, manual=True)
    set_tracker("planning", 5, 1)
    snap("icon_manual_mode")

    win.manual = False
    win.manual_bar.setVisible(False)
    win.display_stage = 5
    win.display_turn = None
    set_tracker("planning", None, 2)
    snap("unknown_stage_status")

    # ---------------- 窄宽度 330（贴左侧收窄时） ----------------
    win.resize(330, win.HEIGHT)
    app.processEvents()
    show_state(5, 1)
    set_tracker("planning", 5, 1)
    snap("icon_stage5_turn1_w330")

    # ---------------- 文字模式 ----------------
    win.resize(args.width, win.HEIGHT)
    app.processEvents()
    set_mode(False)
    show_state(2, 3)
    set_tracker("planning", 2, 3)
    snap("text_stage2_turn3_bursts")

    show_state(5, 1)
    set_tracker("planning", 5, 1)
    snap("text_stage5_turn1_burst_sp")

    # ---------------- 角色 / 服装攻略视图 ----------------
    def show_costume(role_name: str, costume_name: str, level=None,
                     manual: bool = False, note: str = "") -> None:
        role = win.dex.by_name(role_name) if win.dex is not None else None
        costume = role.costume(costume_name) if role is not None else None
        if role is not None and costume is not None:
            for u in (role.avatar_url, costume.skill_icon_url):
                if u and not icon_files.icon_path(u).exists():
                    icon_files.download_icon(u)
        win._set_view("costume")
        win.manual = manual
        win.manual_bar.setVisible(manual)
        win.display_role = role_name
        win.display_costume = costume_name
        win._costume_level = level
        win._tier_label = None
        win._costume_note = note
        win.state.phase = "role_screen"
        win.state.costume_title = costume_name
        win.state.costume_level = level
        win._rebuild_role_combo()
        win._rebuild_costume_buttons()
        win._refresh_costume_card(force=True)
        win._update_status()

    show_costume("厄尔比斯", "救赎之手", 5)
    snap("costume_erbis_jiushu_5")

    show_costume("达非", "暑假", 5)
    snap("costume_dafei_shujia_5")

    show_costume("斐杰", "叛夜", None)
    snap("costume_feijie_panye")

    win.resize(args.width, 1250)
    app.processEvents()
    show_costume("斐杰", "叛夜", None)
    win._tier_label = "+5"
    win._refresh_costume_card()
    snap("costume_feijie_panye_tall_plus5")
    win.resize(args.width, win.HEIGHT)
    app.processEvents()

    show_costume("达非", "明月", None, manual=True)
    snap("costume_manual_mode")

    show_costume(
        "达非", "暑假", 5,
        note="检测到角色界面，但未能匹配服装（顶部文字：未知文字）。可在上方手动选择角色与服装。",
    )
    snap("costume_unresolved_note")

    win.resize(330, win.HEIGHT)
    app.processEvents()
    show_costume("达非", "暑假", 5)
    snap("costume_dafei_shujia_w330")
    win.resize(args.width, win.HEIGHT)
    app.processEvents()

    # 离线截图不要污染正式运行时的窗口状态文件
    win._save_ui_state = lambda: None
    win.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
