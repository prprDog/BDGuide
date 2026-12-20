"""开发工具：离线渲染沉浸模式蒙版并叠加到实机截图上，输出预览图到 samples/。

用法：python tools/imm_preview.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PIL import Image  # noqa: E402

from bd2guide import immersion as imm_core, roledex, store  # noqa: E402
from bd2guide.model import action_label  # noqa: E402
from bd2guide.ui import art  # noqa: E402
from bd2guide.ui.immersion import ImmersionOverlay  # noqa: E402


def build_costume_payload(dex, title: str, level):
    """角色服装页简略标签 payload（与主窗口 _build_costume_imm_payload 一致）。"""
    if dex is None:
        return None
    res = roledex.resolve_costume(dex, title, level=level)
    if res is None:
        return None
    role, costume, lv = res
    payload = imm_core.build_costume_labels(role, costume, lv)
    if payload is None:
        return None
    payload["avatar_pm"] = art.rounded_avatar(art.ICONS.pixmap(role.avatar_url), 40, 9, role.name)
    return payload


def build_payload(guide, stage_idx: int, turn: int, view: str):
    stage = guide.stage(stage_idx)
    rnd = stage.round_for_turn(turn)
    if stage is None or rnd is None:
        return None

    def icon_pm(url: str):
        return art.ICONS.pixmap(url) if url else None

    cells = []
    for c in rnd.cells:
        if c.kind == "empty":
            continue
        cells.append({
            "row": c.row, "col": c.col, "order": c.order, "name": c.name,
            "action_type": c.action_type, "action": action_label(c.action_type),
            "skill": c.skill,
            "avatar_pm": art.rounded_avatar(icon_pm(c.avatar_url), 40, 9, c.name,
                                            dim=(c.action_type == "dead")),
        })
    order_items = []
    for o in rnd.order:
        order_items.append({
            "order": o.order, "name": o.name, "action_type": o.action_type,
            "action": action_label(o.action_type), "skill": o.skill, "kind": o.kind,
            "avatar_pm": art.rounded_avatar(icon_pm(o.avatar_url), 48, 10, o.name,
                                            dim=(o.action_type == "dead")),
            "action_pm": art.action_pixmap(o.action_type, 24, o.skill_icon_url, o.repel_url),
        })
    return {"stage": stage.index, "turn": rnd.turn, "view": view, "cells": cells,
            "order": order_items, "grid_ready": True, "notice": ""}


def main() -> int:
    app = QApplication(sys.argv)
    guide = store.load_guide()
    if guide is None:
        print("缺少攻略缓存，请先运行 python tools/fetch_guide.py")
        return 1
    samples = ROOT / "samples"
    jobs = [
        ("imm_preview_2d_s1.png", "imm_plan_2d.png", 1, 1, "2d"),
        ("imm_preview_3d_s1.png", "imm3d_s1.png", 1, 1, "3d"),
        ("imm_preview_2d_s2.png", "imm_stage2_2d.png", 2, 1, "2d"),
        ("imm_preview_3d_s5.png", "imm3d_s5.png", 5, 1, "3d"),
        ("imm_preview_3d_s9.png", "imm3d_s9.png", 9, 3, "3d"),
    ]
    for out_name, bg_name, stage_idx, turn, view in jobs:
        bg_path = samples / bg_name
        if not bg_path.exists():
            print("跳过（缺少背景截图）:", bg_name)
            continue
        payload = build_payload(guide, stage_idx, turn, view)
        overlay = ImmersionOverlay()
        overlay.set_payload(payload)
        bg = Image.open(bg_path).convert("RGBA")
        overlay.resize(bg.width, bg.height)
        canvas = QImage(bg.width, bg.height, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.transparent)
        overlay.render(canvas)
        overlay.set_payload(None)
        tmp = samples / "_imm_layer_tmp.png"
        canvas.save(str(tmp))
        layer = Image.open(tmp).convert("RGBA")
        out = Image.alpha_composite(bg, layer).convert("RGB")
        out.save(samples / out_name)
        print("saved", samples / out_name)
    # 角色服装展示页：简略服饰信息标签预览
    dex = roledex.load_dex()
    costume_jobs = [
        ("imm_preview_costume_mingyue.png", "char_10_costume4.png", "明月", None),
        ("imm_preview_costume_redemption.png", "char_03_costume.png", "救赎之手", 5),
        ("imm_preview_costume_summer.png", "char_09_costume3.png", "暑假", 5),
    ]
    for out_name, bg_name, title, level in costume_jobs:
        bg_path = samples / bg_name
        if not bg_path.exists():
            print("跳过（缺少背景截图）:", bg_name)
            continue
        payload = build_costume_payload(dex, title, level)
        if payload is None:
            print("跳过（未匹配服装/无图鉴数据）:", title)
            continue
        overlay = ImmersionOverlay()
        overlay.set_payload(payload)
        bg = Image.open(bg_path).convert("RGBA")
        overlay.resize(bg.width, bg.height)
        canvas = QImage(bg.width, bg.height, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.transparent)
        overlay.render(canvas)
        overlay.set_payload(None)
        tmp = samples / "_imm_layer_tmp.png"
        canvas.save(str(tmp))
        layer = Image.open(tmp).convert("RGBA")
        out = Image.alpha_composite(bg, layer).convert("RGB")
        out.save(samples / out_name)
        print("saved", samples / out_name)
    tmp = samples / "_imm_layer_tmp.png"
    if tmp.exists():
        tmp.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
