"""沉浸模式（把攻略提示蒙版直接画在游戏画面上）的纯逻辑与标定数据。

包含：
1. 战斗规划画面「2D 俯视网格 / 3D 透视视角」的判别（detect_battle_view）。
2. 我方 4×3 站位的格子几何（参考坐标系 1920×1080）：
   - 2D 视角：固定 UI 网格（任意关卡一致）
   - 3D 视角：通用透视格点（实测 9 个关卡机位/格点位置完全一致，通用一套即可）
3. 左侧竖列角色头像/行动顺序列的槽位几何。
4. 角色头像匹配的轻量工具（可选）。

标定来源：2026-12-20 实机截图（客户端 1837×1037，换算到 1920×1080 参考坐标）。
"""
from __future__ import annotations

from typing import Optional

import numpy as np

REF_W, REF_H = 1920.0, 1080.0
# 标定时使用的客户区尺寸
_CAL_W, _CAL_H = 1837.0, 1037.0
_SX = REF_W / _CAL_W
_SY = REF_H / _CAL_H

GRID_COLS, GRID_ROWS = 4, 3

# --------------------------------------------------------------------------- #
# 2D 俯视视角：固定网格（格子边界线在参考坐标下的位置）
# --------------------------------------------------------------------------- #
# 客户端 1837×1037 下：列边界 x = 473 + 95*k (k=0..4)，行边界 y = 379 + 94.5*m (m=0..3)
GRID_2D = {
    "x0": 473.0 * _SX,
    "y0": 379.0 * _SY,
    "dx": 95.0 * _SX,
    "dy": 94.5 * _SY,
}

# --------------------------------------------------------------------------- #
# 3D 透视视角：4×3 格子的 5×4 个角点（通用，实测各关一致）
# _P3D[m][k]：m = 行边界 0..3（自左上向右下，行 1..3），k = 列边界 0..4（自后向前，列 1..4）
# --------------------------------------------------------------------------- #
_P3D_CLIENT = [
    [(510, 619), (606, 584), (700, 547), (791, 512), (878, 473)],
    [(573, 671), (670, 631), (765, 594), (856, 558), (945, 523)],
    [(636, 722), (735, 682), (831, 643), (923, 606), (1011, 571)],
    [(706, 770), (804, 736), (900, 694), (994, 655), (1082, 618)],
]
_P3D = [[(x * _SX, y * _SY) for x, y in row] for row in _P3D_CLIENT]

# --------------------------------------------------------------------------- #
# 左侧竖列（角色头像 / 行动顺序列）槽位几何（参考坐标）
# --------------------------------------------------------------------------- #
# 客户端 1837×1037 下：头像区域 x 88..176，第 1 行顶 y=112，行距 84.5，头像高 72
ROSTER = {
    "avatar_x0": 88.0 * _SX,
    "avatar_x1": 176.0 * _SX,
    "row_y0": 112.0 * _SY,
    "row_step": 84.5 * _SY,
    "avatar_h": 72.0 * _SY,
    "panel_x0": 190.0 * _SX,   # 头像右侧的提示条
    "panel_x1": 604.0 * _SX,
}


def roster_row_rect(slot_index: int) -> tuple[float, float, float, float]:
    """左侧竖列第 slot_index（0 基）行的头像矩形 (x0, y0, x1, y1)（参考坐标）。"""
    y0 = ROSTER["row_y0"] + ROSTER["row_step"] * slot_index
    return ROSTER["avatar_x0"], y0, ROSTER["avatar_x1"], y0 + ROSTER["avatar_h"]


def roster_panel_rect(slot_index: int) -> tuple[float, float, float, float]:
    """左侧竖列第 slot_index（0 基）行的提示蒙版条矩形 (x0, y0, x1, y1)（参考坐标）。"""
    y0 = ROSTER["row_y0"] + ROSTER["row_step"] * slot_index
    pad = 5.0 * _SY
    return ROSTER["panel_x0"], y0 - pad, ROSTER["panel_x1"], y0 + ROSTER["avatar_h"] + pad


# --------------------------------------------------------------------------- #
# 视角判别
# --------------------------------------------------------------------------- #

def detect_battle_view(frame_bgr) -> str:
    """判断当前战斗规划画面是 2D 俯视网格还是 3D 透视视角。

    2D 视角整个战场是低饱和的灰色网格 UI；3D 视角是彩色场景。
    取左下角一块不会被角色/UI 遮挡的区域（x 2%~24%, y 45%~82%）统计饱和度：
    2D 视角低饱和中等亮度像素占比 0.8~0.9，3D 视角全部关卡均 ≤0.02。
    """
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return "3d"
    try:
        h, w = frame_bgr.shape[:2]
        x1, x2 = int(w * 0.02), int(w * 0.24)
        y1, y2 = int(h * 0.45), int(h * 0.82)
        if x2 <= x1 or y2 <= y1:
            return "3d"
        region = frame_bgr[y1:y2, x1:x2]
        hsv = _BGR2HSV(region)
        s = hsv[..., 1]
        v = hsv[..., 2]
        ratio = float(((s < 41) & (v > 64) & (v < 191)).mean())
        return "2d" if ratio >= 0.45 else "3d"
    except Exception:
        return "3d"


def _BGR2HSV(region):
    import cv2
    return cv2.cvtColor(region, cv2.COLOR_BGR2HSV)


# --------------------------------------------------------------------------- #
# 格子几何
# --------------------------------------------------------------------------- #

def _shrink_quad(quad: list[tuple[float, float]], factor: float) -> list[tuple[float, float]]:
    cx = sum(p[0] for p in quad) / len(quad)
    cy = sum(p[1] for p in quad) / len(quad)
    return [(cx + (x - cx) * factor, cy + (y - cy) * factor) for x, y in quad]


def cell_quad(view: str, row: int, col: int, *, shrink: float = 1.0) -> list[tuple[float, float]]:
    """返回我方格子 (row 1..3, col 1..4) 的四边形顶点（参考坐标，顺序：左上、右上、右下、左下）。

    view: "2d" 或 "3d"；shrink<1 时向中心收缩（让蒙版落在角标内侧）。
    """
    view = "2d" if view == "2d" else "3d"
    if view == "2d":
        x0 = GRID_2D["x0"] + (col - 1) * GRID_2D["dx"]
        x1 = x0 + GRID_2D["dx"]
        y0 = GRID_2D["y0"] + (row - 1) * GRID_2D["dy"]
        y1 = y0 + GRID_2D["dy"]
        quad = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    else:
        m0, m1 = row - 1, row
        k0, k1 = col - 1, col
        quad = [_P3D[m0][k0], _P3D[m0][k1], _P3D[m1][k1], _P3D[m1][k0]]
    return _shrink_quad(quad, shrink) if shrink != 1.0 else quad


def cell_center(view: str, row: int, col: int) -> tuple[float, float]:
    quad = cell_quad(view, row, col)
    return (sum(p[0] for p in quad) / 4.0, sum(p[1] for p in quad) / 4.0)


def cell_scale(view: str, row: int, col: int) -> float:
    """格子相对大小系数（用于透视下缩放蒙版里的头像/文字）。2D 为 1.0。"""
    if view == "2d":
        return 1.0
    quad = cell_quad(view, row, col)
    top_w = ((quad[1][0] - quad[0][0]) ** 2 + (quad[1][1] - quad[0][1]) ** 2) ** 0.5
    left_h = ((quad[3][0] - quad[0][0]) ** 2 + (quad[3][1] - quad[0][1]) ** 2) ** 0.5
    ref_w = GRID_2D["dx"]
    ref_h = GRID_2D["dy"]
    return float(max(0.55, min(1.15, min(top_w / ref_w, left_h / ref_h))))


# --------------------------------------------------------------------------- #
# 可选：左侧竖列头像与攻略行动顺序的粗匹配（当前版本仅作为信息保留，不参与绘制）
# --------------------------------------------------------------------------- #

def roster_slot_avatar_crop(frame_bgr, slot_index: int, ref_w: float = REF_W, ref_h: float = REF_H):
    """按槽位几何从截图里裁出头像区域（返回 BGR 裁剪；框外返回 None）。"""
    if frame_bgr is None:
        return None
    h, w = frame_bgr.shape[:2]
    x0, y0, x1, y1 = roster_row_rect(slot_index)
    sx, sy = w / float(ref_w), h / float(ref_h)
    ax0, ay0, ax1, ay1 = int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)
    ax0, ay0 = max(0, ax0), max(0, ay0)
    ax1, ay1 = min(w, ax1), min(h, ay1)
    if ax1 - ax0 < 8 or ay1 - ay0 < 8:
        return None
    return frame_bgr[ay0:ay1, ax0:ax1]
