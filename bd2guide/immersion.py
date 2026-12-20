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
# 客户端 1837×1037 下：由 2D 网格内部十字角标中心对称求得列边界 x = 472.5 + 95*k，
# 行边界 y = 375.5 + 95*m（k=0..4 列边界，m=0..3 行边界）
GRID_2D = {
    "x0": 472.5 * _SX,
    "y0": 375.5 * _SY,
    "dx": 95.0 * _SX,
    "dy": 95.0 * _SY,
}

# --------------------------------------------------------------------------- #
# 3D 透视视角：4×3 格子的 5×4 个角点（通用，实测各关一致）
# _P3D[m][k]：m = 行边界 0..3（自左上向右下，行 1..3），k = 列边界 0..4（自后向前，列 1..4）
# 由 6 个内部十字格点（实测各关完全一致）拟合单应矩阵后外推全部 20 个格点得到。
# --------------------------------------------------------------------------- #
_P3D_CLIENT = [
    [(510.3, 618.7), (607.9, 582.1), (701.8, 546.8), (792.2, 512.8), (879.4, 480.0)],
    [(571.4, 669.4), (670.0, 630.9), (764.9, 593.9), (856.1, 558.2), (944.0, 523.9)],
    [(635.4, 722.6), (735.1, 682.1), (830.9, 643.2), (923.0, 605.8), (1011.6, 569.8)],
    [(702.6, 778.4), (803.4, 735.7), (900.1, 694.8), (993.0, 655.5), (1082.3, 617.7)],
]
_P3D = [[(x * _SX, y * _SY) for x, y in row] for row in _P3D_CLIENT]
_LATTICE_CACHE: dict[str, list[list[tuple[float, float]]]] = {}


def default_lattice(view: str) -> list[list[tuple[float, float]]]:
    """默认格点表（4 行 m × 5 列 k，参考坐标）：lattice[m][k]。"""
    view = "2d" if view == "2d" else "3d"
    cached = _LATTICE_CACHE.get(view)
    if cached is not None:
        return cached
    if view == "2d":
        lat = [[(GRID_2D["x0"] + k * GRID_2D["dx"], GRID_2D["y0"] + m * GRID_2D["dy"])
                for k in range(GRID_COLS + 1)] for m in range(GRID_ROWS + 1)]
    else:
        lat = [[(float(x), float(y)) for (x, y) in row] for row in _P3D]
    _LATTICE_CACHE[view] = lat
    return lat

# --------------------------------------------------------------------------- #
# 行动顺序提示列表（沉浸模式左侧蒙版）
# --------------------------------------------------------------------------- #
# 不再覆盖游戏左侧竖列（头像 / 顺序箭头 / HP 等可交互区域），而是放在竖列正下方的
# 左侧空白区：紧凑的「① 头像 名字 操作图标 技能名」行，不挡任何游戏 UI 控件。
ROSTER_LIST = {
    "x0": 10.0,
    "x1": 388.0,
    "y0": 566.0,
    "row_h": 42.0,
    "row_gap": 5.0,
}


def roster_list_row_rect(slot_index: int) -> tuple[float, float, float, float]:
    """行动顺序提示列表第 slot_index（0 基）行的矩形 (x0, y0, x1, y1)（参考坐标）。"""
    y0 = ROSTER_LIST["y0"] + slot_index * (ROSTER_LIST["row_h"] + ROSTER_LIST["row_gap"])
    return ROSTER_LIST["x0"], y0, ROSTER_LIST["x1"], y0 + ROSTER_LIST["row_h"]


def roster_list_header_rect() -> tuple[float, float, float, float]:
    """列表标题 “行动顺序” 的矩形（参考坐标）。"""
    x0, y0, x1, _y1 = roster_list_row_rect(0)
    return x0 + 4.0, y0 - 20.0, x1, y0 - 3.0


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


def cell_quad(view: str, row: int, col: int, *, shrink: float = 1.0,
              lattice: Optional[list] = None) -> list[tuple[float, float]]:
    """返回我方格子 (row 1..3, col 1..4) 的四边形顶点（参考坐标，顺序：左上、右上、右下、左下）。

    view: "2d" 或 "3d"；shrink<1 时向中心收缩（让蒙版落在角标内侧）。
    lattice: 运行时精修/跟踪得到的 4×5 格点表（参考坐标）；为 None 时使用内置标定。
    """
    if lattice is not None:
        lat = lattice
    else:
        lat = default_lattice(view)
    m0, m1 = row - 1, row
    k0, k1 = col - 1, col
    quad = [tuple(lat[m0][k0]), tuple(lat[m0][k1]), tuple(lat[m1][k1]), tuple(lat[m1][k0])]
    return _shrink_quad(quad, shrink) if shrink != 1.0 else quad


def cell_center(view: str, row: int, col: int, *, lattice: Optional[list] = None) -> tuple[float, float]:
    quad = cell_quad(view, row, col, lattice=lattice)
    return (sum(p[0] for p in quad) / 4.0, sum(p[1] for p in quad) / 4.0)


def quad_scale(quad) -> float:
    """按四边形边长计算透视缩放系数（相对 2D 标准格大小，限制在 0.55~1.15）。"""
    top_w = ((quad[1][0] - quad[0][0]) ** 2 + (quad[1][1] - quad[0][1]) ** 2) ** 0.5
    left_h = ((quad[3][0] - quad[0][0]) ** 2 + (quad[3][1] - quad[0][1]) ** 2) ** 0.5
    return float(max(0.55, min(1.15, min(top_w / GRID_2D["dx"], left_h / GRID_2D["dy"]))))


def cell_scale(view: str, row: int, col: int, *, lattice: Optional[list] = None) -> float:
    """格子相对大小系数（用于透视下缩放蒙版里的头像/文字）。2D 为 ~1.0。"""
    quad = cell_quad(view, row, col, lattice=lattice)
    return quad_scale(quad)


# --------------------------------------------------------------------------- #
# 运行时精修 / 跟踪：根据初始位置在游戏截图里找地面白色角标，反求实际格点
# --------------------------------------------------------------------------- #

def _white_mask(frame_bgr, thr: int = 150, sat: int = 60):
    f = frame_bgr.astype(np.int16)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    return ((mn > thr) & ((mx - mn) < sat)).astype(np.float32)


# 只使用 6 个「内部十字交点」作为跟踪基准点：4 个格子的 L 角标围绕交点对称分布，
# 白色像素质心就等于真实交点（无外边界单角标的内缩偏差）；拿到其中 ≥4 个即可用单应矩阵
# 外推全部 20 个格点（与内置标定的推导方式一致）。
_INNER_JUNCTIONS = [(k, m) for m in (1, 2) for k in (1, 2, 3)]


def observe_inner_junctions(frame_bgr, view: str, prior=None, search_r: float = 15.0):
    """以先验内部交点为初始位置，在附近搜索白色角标像素的高斯加权质心。

    返回 [(k, m, px, py)] 观测列表（仅包含找到足够白色像素且质心在搜索范围内的点）。
    """
    H, W = frame_bgr.shape[:2]
    sx, sy = W / REF_W, H / REF_H
    lat0 = prior if prior is not None else default_lattice(view)
    wm = _white_mask(frame_bgr)
    R = search_r * max(sx, sy)
    out: list[tuple[int, int, float, float]] = []
    for k, m in _INNER_JUNCTIONS:
        px = float(lat0[m][k][0]) * sx
        py = float(lat0[m][k][1]) * sy
        x0, x1 = int(max(0, px - R)), int(min(W, px + R + 1))
        y0, y1 = int(max(0, py - R)), int(min(H, py + R + 1))
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        sub = wm[y0:y1, x0:x1]
        if float(sub.sum()) < 8.0:
            continue
        yy, xx = np.nonzero(sub)
        dx = xx + x0 - px
        dy = yy + y0 - py
        d2 = dx * dx + dy * dy
        w = np.exp(-d2 / (2.0 * (0.55 * R) ** 2))
        wsum = float(w.sum())
        if wsum <= 0:
            continue
        cx = float((dx * w).sum() / wsum)
        cy = float((dy * w).sum() / wsum)
        if cx * cx + cy * cy > (0.8 * R) ** 2:
            continue
        out.append((k, m, px + cx, py + cy))
    return out


def refine_lattice(frame_bgr, view: str, prior=None, search_r: float = 15.0):
    """根据初始格点位置，在当前截图里跟踪内部十字角标并拟合单应修正。

    返回 (refined_lattice_ref, info)：
      - 成功：refined_lattice 为 4×5 格点表（参考坐标），info 含 inliers/err/disp；
      - 失败或修正不可信：refined_lattice 为 None（调用方应继续使用上次/初始标定）。
    约束：至少 4 个内点、重投影中位误差 ≤ 2.0px、与初始位置平均偏移 ≤ 8 参考像素。
    """
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return None, {"reason": "no_frame"}
    try:
        import cv2
        H, W = frame_bgr.shape[:2]
        sx, sy = W / REF_W, H / REF_H
        lat0 = prior if prior is not None else default_lattice(view)
        obs_list = observe_inner_junctions(frame_bgr, view, lat0, search_r)
        if len(obs_list) < 4:
            return None, {"n": len(obs_list), "reason": "too_few"}
        canon = np.array([[float(k), float(m)] for k, m, _px, _py in obs_list], np.float32)
        obs = np.array([[px, py] for _k, _m, px, py in obs_list], np.float32)
        # 先验残差较大的观测直接剔除（场景白斑/其它 UI 干扰），再用单应矩阵拟合
        Hm, mask = cv2.findHomography(canon, obs, cv2.RANSAC, 2.5)
        if Hm is None or mask is None:
            return None, {"n": len(obs_list), "reason": "homography_failed"}
        mask_flat = mask.ravel().astype(bool)
        inl = int(mask_flat.sum())
        if inl < 4:
            return None, {"n": len(obs_list), "inliers": inl, "reason": "few_inliers"}
        Hm2, _ = cv2.findHomography(canon[mask_flat], obs[mask_flat], 0)
        if Hm2 is not None:
            Hm = Hm2
        lat = []
        for m in range(GRID_ROWS + 1):
            row = []
            for k in range(GRID_COLS + 1):
                p = Hm @ np.array([float(k), float(m), 1.0])
                row.append([float(p[0] / p[2] / sx), float(p[1] / p[2] / sy)])
            lat.append(row)
        disp = float(np.mean([
            np.hypot(lat[m][k][0] - lat0[m][k][0], lat[m][k][1] - lat0[m][k][1])
            for m in range(GRID_ROWS + 1) for k in range(GRID_COLS + 1)
        ]))
        proj = (Hm @ np.vstack([canon[mask_flat].T, np.ones(inl)])).T
        proj = proj[:, :2] / proj[:, 2:3]
        med_err = float(np.median(np.linalg.norm(proj - obs[mask_flat], axis=1)))
        info = {"n": len(obs_list), "inliers": inl,
                "med_err_px": round(med_err, 2), "mean_disp_ref": round(disp, 2)}
        if med_err > 2.0 or disp > 6.5:
            info["reason"] = "rejected"
            return None, info
        return lat, info
    except Exception as exc:  # noqa: BLE001
        return None, {"reason": f"error: {exc}"}



