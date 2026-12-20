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
    if f.ndim == 2:
        return (f > thr).astype(np.float32)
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


def refine_lattice(frame_bgr, view: str, prior=None, search_r: float = 15.0,
                   max_disp: float = 6.5, min_inliers: int = 5):
    """根据先验格点位置，在当前截图里跟踪内部十字角标并拟合单应修正。

    返回 (refined_lattice_ref, info)：
      - 成功：refined_lattice 为 4×5 格点表（参考坐标），info 含 inliers/err/disp；
      - 失败或修正不可信：refined_lattice 为 None（调用方应继续使用上次/初始标定）。

    参数：
      - prior：先验格点表；None 时用内置标定（相机初始位置）
      - search_r：在每个内部交点附近搜索白色角标像素的半径（参考坐标像素）
      - max_disp：与先验的平均偏移上限；先验是内置初始标定时用 6.5（只做小修正），
        先验是“上一帧跟踪结果”时放宽到 70~90（允许镜头被拖动后格子在画面里大幅移动）
      - min_inliers：至少 5 个内部交点（6 个中）；只用 4 个点时单应矩阵必然零残差，不可信
    """
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return None, {"reason": "no_frame"}
    try:
        import cv2
        H, W = frame_bgr.shape[:2]
        sx, sy = W / REF_W, H / REF_H
        lat0 = prior if prior is not None else default_lattice(view)
        obs_list = observe_inner_junctions(frame_bgr, view, lat0, search_r)
        need = max(4, int(min_inliers))
        if len(obs_list) < need:
            return None, {"n": len(obs_list), "reason": "too_few"}
        canon = np.array([[float(k), float(m)] for k, m, _px, _py in obs_list], np.float32)
        obs = np.array([[px, py] for _k, _m, px, py in obs_list], np.float32)
        # 先验残差较大的观测直接剔除（场景白斑/其它 UI 干扰），再用单应矩阵拟合
        Hm, mask = cv2.findHomography(canon, obs, cv2.RANSAC, 2.5)
        if Hm is None or mask is None:
            return None, {"n": len(obs_list), "reason": "homography_failed"}
        mask_flat = mask.ravel().astype(bool)
        inl = int(mask_flat.sum())
        if inl < need:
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
        if med_err > 2.0 or disp > max_disp:
            info["reason"] = "rejected"
            return None, info
        return lat, info
    except Exception as exc:  # noqa: BLE001
        return None, {"reason": f"error: {exc}"}


# --------------------------------------------------------------------------- #
# 帧间模板跟踪：内部十字角标图案模板匹配 + 单应拟合
#
# 为什么不用「以先验为中心搜索白色像素质心」直接做逐帧跟踪？
# 内部交点周围是 4 个 L 形角标（总尺寸比小搜索窗大），先验一旦有偏移，
# 搜索窗会截断角标的一侧，像素质心被窗口裁剪切向先验中心 → 产生系统偏置，
# 逐帧累积后会锁定在错误位置/拟合出畸变格点。
# 改为：从上一帧成功跟踪的格点位置裁出 6 个内部交点的角标图案作为模板，
# 在当前帧的先验位置附近做归一化相关匹配（峰值位置与先验位置无关），
# 再做位移一致性筛选 + RANSAC 单应 + 几何合理性校验。
# --------------------------------------------------------------------------- #

TEMPLATE_HALF_REF = 15.0      # 单个交点模板半径（参考坐标像素）
TEMPLATE_SEARCH_REF = 25.0    # 模板匹配搜索半径（参考像素；< 最近交点间距一半，防跳到相邻格角标）
TEMPLATE_SCORE_MIN = 0.35     # 匹配最低归一化相关分数
TEMPLATE_UPDATE_SCORE = 0.55  # 达到该分数的交点才用新帧图像刷新模板（防遮挡/特效污染）
ANCHOR_HALF_REF = 13.5        # 内置白色角标模板半宽（与 track_templates.py 一致）
_LATTICE_EDGE_RATIO = (0.60, 1.65)


def extract_junction_templates(gray, lat, half_ref: float = TEMPLATE_HALF_REF) -> dict:
    """按当前格点表从灰度帧裁出 6 个内部交点周围的角标图案模板。"""
    H, W = gray.shape[:2]
    sx, sy = W / REF_W, H / REF_H
    half = int(round(half_ref * max(sx, sy)))
    half = max(8, min(half, 48))
    out: dict = {}
    for k, m in _INNER_JUNCTIONS:
        px = int(round(float(lat[m][k][0]) * sx))
        py = int(round(float(lat[m][k][1]) * sy))
        if px - half < 0 or py - half < 0 or px + half + 1 > W or py + half + 1 > H:
            continue
        out[(k, m)] = gray[py - half:py + half + 1, px - half:px + half + 1].copy()
    return out


def _lattice_plausible(lat, prior) -> bool:
    """输出格点几何合理性：行列单调（左下/右下方向）且相邻边长度相对先验未突变。"""
    try:
        for m in range(GRID_ROWS + 1):
            for k in range(1, GRID_COLS + 1):
                if lat[m][k][0] - lat[m][k - 1][0] < 18.0:
                    return False
                ln = ((lat[m][k][0] - lat[m][k - 1][0]) ** 2
                      + (lat[m][k][1] - lat[m][k - 1][1]) ** 2) ** 0.5
                lo = ((prior[m][k][0] - prior[m][k - 1][0]) ** 2
                      + (prior[m][k][1] - prior[m][k - 1][1]) ** 2) ** 0.5
                if lo <= 0 or not (_LATTICE_EDGE_RATIO[0] <= ln / lo <= _LATTICE_EDGE_RATIO[1]):
                    return False
        for k in range(GRID_COLS + 1):
            for m in range(1, GRID_ROWS + 1):
                if lat[m][k][1] - lat[m - 1][k][1] < 12.0:
                    return False
                ln = ((lat[m][k][0] - lat[m - 1][k][0]) ** 2
                      + (lat[m][k][1] - lat[m - 1][k][1]) ** 2) ** 0.5
                lo = ((prior[m][k][0] - prior[m - 1][k][0]) ** 2
                      + (prior[m][k][1] - prior[m - 1][k][1]) ** 2) ** 0.5
                if lo <= 0 or not (_LATTICE_EDGE_RATIO[0] <= ln / lo <= _LATTICE_EDGE_RATIO[1]):
                    return False
        for m in range(GRID_ROWS + 1):
            for k in range(GRID_COLS + 1):
                if not (-REF_W < lat[m][k][0] < 2 * REF_W and -REF_H < lat[m][k][1] < 2 * REF_H):
                    return False
    except Exception:
        return False
    return True


def refine_lattice_template(gray, view: str, prior, templates: dict, *,
                            search_ref: float = TEMPLATE_SEARCH_REF,
                            score_min: float = TEMPLATE_SCORE_MIN,
                            spread_ref: float = 14.0, max_disp: float = 25.0,
                            mask: bool = False, method: str = "template"):
    """用角标图案模板在当前帧匹配 6 个内部交点并拟合单应。

    - mask=False：模板是上一帧的灰度图块（帧间跟踪，含背景纹理，区分度高）；
    - mask=True：模板是内置白色角标 mask 图案，在白色像素 mask 图里匹配
      （锚点/初始捕获/重捕获，不依赖背景纹理）。
    返回 (refined_lattice_ref, info)；info["method"] = method，其中 scores 为
    每个交点的匹配分数（供调用方决定是否刷新模板）。
    """
    if gray is None or getattr(gray, "size", 0) == 0 or not templates:
        return None, {"method": method, "reason": "no_input"}
    try:
        import cv2
        H, W = gray.shape[:2]
        sx, sy = W / REF_W, H / REF_H
        image = _white_mask(gray) if mask else gray
        search = max(12, int(round(search_ref * max(sx, sy))))
        obs: list[tuple[int, int, float, float]] = []
        scores: dict = {}
        for k, m in _INNER_JUNCTIONS:
            tpl = templates.get((k, m))
            if tpl is None:
                continue
            th, tw = tpl.shape[:2]
            px = float(prior[m][k][0]) * sx
            py = float(prior[m][k][1]) * sy
            x0 = int(round(px - tw // 2 - search))
            y0 = int(round(py - th // 2 - search))
            x1 = x0 + tw + 2 * search
            y1 = y0 + th + 2 * search
            pad_l, pad_t = max(0, -x0), max(0, -y0)
            pad_r, pad_b = max(0, x1 - W), max(0, y1 - H)
            xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
            if xb - xa < tw or yb - ya < th:
                continue
            area = image[ya:yb, xa:xb]
            if pad_l or pad_t or pad_r or pad_b:
                area = cv2.copyMakeBorder(area, pad_t, pad_b, pad_l, pad_r,
                                          cv2.BORDER_CONSTANT, value=0)
            if mask:
                area = area.astype(np.float32)
                tpl = tpl.astype(np.float32)
            res = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc = cv2.minMaxLoc(res)
            sc = float(mx)
            scores[(k, m)] = round(sc, 2)
            if sc >= score_min:
                cx = (xa - pad_l) + loc[0] + tw // 2
                cy = (ya - pad_t) + loc[1] + th // 2
                obs.append((k, m, float(cx), float(cy)))
        if len(obs) < 5:
            return None, {"method": method, "reason": "few_matches", "scores": scores}
        # 位移一致性：相邻帧 / 默认机位的 6 个交点位移场平滑（只允许透视造成的几像素差异）
        du = np.array([(cx / sx - prior[m][k][0], cy / sy - prior[m][k][1])
                       for k, m, cx, cy in obs], np.float32)
        med = np.median(du, axis=0)
        keep = [o for o, d in zip(obs, du)
                if float(np.hypot(d[0] - med[0], d[1] - med[1])) <= spread_ref]
        if len(keep) < 5:
            return None, {"method": method, "reason": "inconsistent", "scores": scores}
        canon = np.array([[float(k), float(m)] for k, m, _cx, _cy in keep], np.float32)
        pts = np.array([[cx, cy] for _k, _m, cx, cy in keep], np.float32)
        Hm, hmask = cv2.findHomography(canon, pts, cv2.RANSAC, 2.0)
        if Hm is None or hmask is None:
            return None, {"method": method, "reason": "homography_failed", "scores": scores}
        mask_flat = hmask.ravel().astype(bool)
        inl = int(mask_flat.sum())
        if inl < 5:
            return None, {"method": method, "reason": "few_inliers",
                          "inliers": inl, "scores": scores}
        Hm2, _ = cv2.findHomography(canon[mask_flat], pts[mask_flat], 0)
        if Hm2 is not None:
            Hm = Hm2
        lat = []
        for m in range(GRID_ROWS + 1):
            row = []
            for k in range(GRID_COLS + 1):
                p = Hm @ np.array([float(k), float(m), 1.0])
                row.append([float(p[0] / p[2] / sx), float(p[1] / p[2] / sy)])
            lat.append(row)
        proj = (Hm @ np.vstack([canon[mask_flat].T, np.ones(inl)])).T
        proj = proj[:, :2] / proj[:, 2:3]
        med_err = float(np.median(np.linalg.norm(proj - pts[mask_flat], axis=1)))
        disps = [float(np.hypot(lat[m][k][0] - prior[m][k][0],
                                lat[m][k][1] - prior[m][k][1]))
                 for m in range(GRID_ROWS + 1) for k in range(GRID_COLS + 1)]
        mean_disp = float(np.mean(disps))
        max_disp_v = float(np.max(disps))
        info = {"method": method, "n": len(obs), "inliers": inl,
                "med_err_px": round(med_err, 2), "mean_disp_ref": round(mean_disp, 2),
                "max_disp_ref": round(max_disp_v, 2), "scores": scores}
        if med_err > 2.0 or mean_disp > max_disp or max_disp_v > max_disp * 1.7:
            info["reason"] = "rejected"
            return None, info
        if not _lattice_plausible(lat, prior):
            info["reason"] = "implausible"
            return None, info
        return lat, info
    except Exception as exc:  # noqa: BLE001
        return None, {"method": method, "reason": f"error: {exc}"}


# --------------------------------------------------------------------------- #
# 相位相关（自实现，确定性亚像素位移；避免 cv2.phaseCorrelate 随图像尺寸出现的 0.5px 偏置）
# --------------------------------------------------------------------------- #

_PHASE_WINDOWS: dict[tuple[int, int], object] = {}


def _hanning_window(w: int, h: int):
    import cv2
    key = (int(w), int(h))
    win = _PHASE_WINDOWS.get(key)
    if win is None:
        win = cv2.createHanningWindow((key[0], key[1]), cv2.CV_32F)
        if len(_PHASE_WINDOWS) >= 8:
            _PHASE_WINDOWS.clear()
        _PHASE_WINDOWS[key] = win
    return win


def phase_correlate(a, b):
    """确定性相位相关：返回 ((dx, dy), response)。

    - a/b：同形状二维灰度图（float32 优先）；dx/dy 为 b 相对 a 的平移（像素，
      正 dy = 内容向下，正 dx = 内容向右，与模板匹配方向一致），抛物线亚像素插值；
    - response：归一化互相关峰高度（0~1），用于可信度阈值；
    - 用 cv2.dft/idft 自己算互功率谱（conj(A)*B 后单位化），复现同一输入零位移时
      精确得到 (0.0, 0.0)，不再依赖 cv2.phaseCorrelate 那个随尺寸变化轴向的 0.5px 偏置。
    """
    try:
        import cv2
        A0 = np.asarray(a, dtype=np.float32)
        B0 = np.asarray(b, dtype=np.float32)
        if A0.ndim != 2 or A0.shape != B0.shape or A0.shape[0] < 4 or A0.shape[1] < 4:
            return (0.0, 0.0), 0.0
        h, w = A0.shape
        win = _hanning_window(w, h)
        fa = cv2.dft(np.ascontiguousarray(A0 * win), flags=cv2.DFT_COMPLEX_OUTPUT)
        fb = cv2.dft(np.ascontiguousarray(B0 * win), flags=cv2.DFT_COMPLEX_OUTPUT)
        ar, ai = fa[..., 0], fa[..., 1]
        br, bi = fb[..., 0], fb[..., 1]
        cr = ar * br + ai * bi       # conj(A) * B 实部
        ci = ar * bi - ai * br       # conj(A) * B 虚部
        mag = np.maximum(np.sqrt(cr * cr + ci * ci), 1e-9)
        cr = (cr / mag).astype(np.float32)
        ci = (ci / mag).astype(np.float32)
        corr = cv2.idft(np.ascontiguousarray(np.dstack([cr, ci])),
                        flags=cv2.DFT_SCALE | cv2.DFT_REAL_OUTPUT)
        if corr.ndim == 3:
            corr = corr[..., 0]
        idx = int(np.argmax(corr))
        py, px = divmod(idx, w)
        peak = float(corr[py, px])
        lval = float(corr[py, (px - 1) % w])
        rval = float(corr[py, (px + 1) % w])
        uval = float(corr[(py - 1) % h, px])
        dval = float(corr[(py + 1) % h, px])
        denx = lval - 2.0 * peak + rval
        deny = uval - 2.0 * peak + dval
        sx = 0.5 * (lval - rval) / denx if abs(denx) > 1e-12 else 0.0
        sy = 0.5 * (uval - dval) / deny if abs(deny) > 1e-12 else 0.0
        sx = max(-0.5, min(0.5, float(sx)))
        sy = max(-0.5, min(0.5, float(sy)))
        dx = float(px) + sx
        dy = float(py) + sy
        if dx > w / 2.0:
            dx -= w
        if dy > h / 2.0:
            dy -= h
        return (dx, dy), float(max(0.0, min(1.0, peak)))
    except Exception:
        return (0.0, 0.0), 0.0


def _roi_gray_small(gray):
    """战场区域（避开固定 UI）灰度缩小一半，用于相位相关粗估整帧平移。"""
    try:
        import cv2
        H, W = gray.shape[:2]
        x1, x2 = int(W * 0.17), int(W * 0.86)
        y1, y2 = int(H * 0.10), int(H * 0.88)
        if x2 - x1 < 32 or y2 - y1 < 32:
            return None
        roi = gray[y1:y2, x1:x2].astype(np.float32)
        return cv2.resize(roi, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# 共享的格子跟踪状态（识别线程 / 快速角标跟踪线程 / 界面 共享）
# --------------------------------------------------------------------------- #

class GridTrackState:
    """按视角保存当前跟踪到的格点表（参考坐标）。

    - lattice(view) 为 None 表示还没成功定位过 → 界面用内置标定；
    - track(frame, view) 逐帧定位，按可靠性依次尝试：
      0) 内置白色角标模板锚点：首次捕获（默认标定 ±18px 内）与周期校验（镜头复位/纠漂）；
      1) 帧间相位相关预测整帧平移（Hanning 窗 + 扣 0.5px y 偏置）→ 以预测位置为中心
         用内置白色角标模板（2D/3D 交点角标）/ 上一帧角标图案模板做窄范围匹配 + 单应精修；
         搜索半径 14px 且模板跟踪默认搜索/位移上限 25px（< 最近交点间距一半），
         避免角标周期性导致匹配到相邻格角标（整行错位）；
      2) 相位不可用时的近静止小位移直接模板匹配（搜索/位移上限 25px）；
      3) 帧间失败时累积相位预测残差（miss_disp）并以内置白色模板在预测位置重捕获；
         连续失败 _FAIL_HIDE_TICKS 帧 → lost（界面隐藏格子蒙版，退出按钮仍保留），
         恢复/重新锁定成功后自动重新显示；
      4) 无内置模板数据时退回旧的白色质心捕获/精修（单元测试 / 降级路径）。
      失败返回 None 且保持上次可信格点不动（不会把错误观测写进去）；
    - 低频绝对纠漂：镜头静止时约每 0.8s 用内置白色角标模板在当前格点 ±22px 内匹配
      6 个交点、重拟合单应并校验；与当前位置偏差 >1.2px 才采纳（避免抖动/累计漂移）；
    - set_refined 总是把最新观测写回（作为下一帧先验，吸收缓慢漂移），
      但只有格点与上次通知界面的位置相差超过 _NOTIFY_EPS 才递增 version，
      避免镜头静止时每帧亚像素抖动导致蒙版层无谓重绘；
    - clear 会清空格点/模板/计数并递增 version。
    """

    _NOTIFY_EPS = 0.2             # 参考像素；最大格点位移超过该值才通知界面重绘
    _CAPTURE_MAX_DISP = 8.0       # 降级路径：白色质心初始捕获允许的平均偏移
    _ANCHOR_SEARCH_REF = 18.0     # 锚点搜索半径（参考像素；< 半个格距，避免跳到相邻交点）
    _ANCHOR_CAPTURE_DISP = 20.0   # 初始捕获（cur 为空）允许与默认标定的平均偏差
    _ANCHOR_VERIFY_DISP = 8.0     # 周期校验只接受基本回到默认机位的结果
    _RECAPTURE_SEARCH_REF = 22.0  # 以相位预测位置为中心的内置模板重捕获半径（< 半格距）
    _RECAPTURE_MAX_DISP = 25.0
    _ANCHOR_PERIOD = 4            # 每 N 次 track 做一次默认机位锚点校验（约 0.3s）
    _PHASE_SEARCH_REF = 14.0      # 相位预测后的模板精修搜索半径（预测准确时只需小范围）
    _PHASE_MAX_DISP = 25.0        # 相对相位预测位置的单应拟合平均偏差上限
    _PHASE_RESP_MIN = 0.05        # 帧间相位相关最低响应（自实现归一化峰高度）
    _PHASE_STEP_MAX = 180.0       # 单帧相位预测平移上限（参考 px）
    _TEMPLATE_MAX_DISP = 25.0     # 无相位时直接模板匹配的平均位移上限（< 半格距）
    _VERIFY_SCORE_MIN = 0.45      # 大位移相位引导结果用帧间纹理模板复核的最低分
    _DRIFT_OFFSET = 2             # 低频纠漂相位（与默认锚点 tick%4==0 错开）
    _DRIFT_PERIOD = 12            # 约每 12 次 track（~0.8s）做一次低频绝对纠漂
    _DRIFT_SEARCH_REF = 22.0      # 纠漂搜索半径（< 半个交点间距 41px）
    _DRIFT_MAX_DISP = 24.0
    _DRIFT_CORRECT_EPS = 1.2      # 纠漂偏差超过该值才修正（参考 px）
    _DRIFT_STATIC_EPS = 0.6       # 最近一帧观测位移 <= 该值才视为静止、允许纠漂
    _FAIL_HIDE_TICKS = 5          # 连续跟踪失败 ~0.35s（15fps）→ 隐藏格子蒙版
    _MISS_DISP_LIMIT = 900.0      # 相位预测残差累计限幅（参考 px）

    def __init__(self, builtin_templates=None) -> None:
        import threading
        self._lock = threading.Lock()
        self._lat: dict[str, Optional[list]] = {"2d": None, "3d": None}
        self._shown: dict[str, Optional[list]] = {"2d": None, "3d": None}
        self._ver: dict[str, int] = {"2d": 0, "3d": 0}
        self._tpl: dict[str, Optional[dict]] = {"2d": None, "3d": None}
        self._prev_small: dict = {"2d": None, "3d": None}
        self._tick: dict[str, int] = {"2d": 0, "3d": 0}
        self._miss: dict[str, int] = {"2d": 0, "3d": 0}
        self._miss_disp: dict[str, tuple[float, float]] = {"2d": (0.0, 0.0), "3d": (0.0, 0.0)}
        self._last_move: dict[str, float] = {"2d": 999.0, "3d": 999.0}
        self._lost: dict[str, bool] = {"2d": False, "3d": False}
        # None = 首次使用时从 track_templates 懒加载；{} = 显式禁用（测试合成场景用）
        self._builtin_raw = builtin_templates
        self._builtin_px: dict = {}
        self.current_view = "3d"
        self.fast_active = False

    @staticmethod
    def _norm_view(view: str) -> str:
        return "2d" if view == "2d" else "3d"

    @staticmethod
    def _lattice_mean_diff(a, b) -> float:
        try:
            vals = [float(np.hypot(a[m][k][0] - b[m][k][0], a[m][k][1] - b[m][k][1]))
                    for m in range(GRID_ROWS + 1) for k in range(GRID_COLS + 1)]
            return float(sum(vals) / len(vals))
        except Exception:
            return 999.0

    @staticmethod
    def _lattice_disp(a, b) -> tuple[float, float]:
        """格点表 a 相对 b 的平均平移量 (dx, dy)（参考 px）。"""
        try:
            vals = [(a[m][k][0] - b[m][k][0], a[m][k][1] - b[m][k][1])
                    for m in range(GRID_ROWS + 1) for k in range(GRID_COLS + 1)]
            n = float(len(vals))
            return (sum(v[0] for v in vals) / n, sum(v[1] for v in vals) / n)
        except Exception:
            return 0.0, 0.0

    def lattice(self, view: str) -> Optional[list]:
        with self._lock:
            lat = self._lat[self._norm_view(view)]
            if lat is None:
                return None
            return [[(float(x), float(y)) for x, y in row] for row in lat]

    def tracking_ok(self, view: str) -> bool:
        """当前格子位置是否可信（连续跟踪失败后为 False → 界面隐藏格子蒙版）。"""
        with self._lock:
            return not self._lost[self._norm_view(view)]

    def version(self, view: str) -> int:
        with self._lock:
            return self._ver[self._norm_view(view)]

    def prior(self, view: str) -> list:
        lat = self.lattice(view)
        return lat if lat is not None else default_lattice(view)

    def is_custom(self, view: str) -> bool:
        return self.lattice(view) is not None

    def _builtin_locked(self) -> dict:
        if self._builtin_raw is None:
            try:
                from .track_templates import load_builtin_templates
                self._builtin_raw = load_builtin_templates()
            except Exception:
                self._builtin_raw = {}
        return self._builtin_raw if isinstance(self._builtin_raw, dict) else {}

    def _builtin_px_locked(self, v: str, shape):
        """按当前帧像素尺度缩放内置模板（1837×1037 时尺寸一致、不缩放）。"""
        base = self._builtin_locked().get(v)
        if not base:
            return None
        H, W = shape[:2]
        sx, sy = W / REF_W, H / REF_H
        half_px = max(8, int(round(ANCHOR_HALF_REF * max(sx, sy))))
        size = 2 * half_px + 1
        key = (v, size)
        cached = self._builtin_px.get(key)
        if cached is not None:
            return cached
        out: dict = {}
        try:
            import cv2
            for k, tpl in base.items():
                arr = np.asarray(tpl, np.float32)
                if arr.shape[0] == size and arr.shape[1] == size:
                    out[k] = arr
                else:
                    out[k] = cv2.resize(arr, (size, size), interpolation=cv2.INTER_LINEAR)
        except Exception:
            out = dict(base)
        self._builtin_px[key] = out
        return out

    def _store_locked(self, v: str, norm: list) -> None:
        self._lat[v] = norm
        shown = self._shown[v]
        changed = shown is None
        if not changed:
            try:
                diff = max(
                    ((norm[m][k][0] - shown[m][k][0]) ** 2
                     + (norm[m][k][1] - shown[m][k][1]) ** 2) ** 0.5
                    for m in range(len(norm)) for k in range(len(norm[m])))
                changed = diff > self._NOTIFY_EPS
            except Exception:
                changed = True
        if changed:
            self._shown[v] = norm
            self._ver[v] += 1

    def set_refined(self, view: str, lat: list) -> None:
        v = self._norm_view(view)
        try:
            norm = [[(float(x), float(y)) for x, y in row] for row in lat]
        except Exception:
            return
        with self._lock:
            self._store_locked(v, norm)

    def track(self, frame_bgr, view: str):
        """推进一帧跟踪，返回 (lattice_ref | None, info)。

        线程安全：Detector 慢通道与快速角标跟踪线程都调用这里，共用格点与模板状态。
        """
        v = self._norm_view(view)
        if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
            return None, {"reason": "no_frame"}
        try:
            import cv2
            gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        except Exception:
            gray = frame_bgr if getattr(frame_bgr, "ndim", 0) == 2 else None
        if gray is None:
            return None, {"reason": "bad_frame"}
        with self._lock:
            cur = self._lat[v]
            tpl = self._tpl[v]
            prev_small = self._prev_small[v]
            small = _roi_gray_small(gray)
            builtin = self._builtin_px_locked(v, gray.shape)
            tick = self._tick[v]
            self._tick[v] = tick + 1
            miss_disp = self._miss_disp[v]
            prev_move = self._last_move[v]
            chosen = None
            info: dict = {"reason": "lost"}
            method = ""

            # 帧间相位相关（自实现确定性亚像素，无 cv2.phaseCorrelate 0.5px 偏置）：整帧平移预测
            phase = None
            if cur is not None and prev_small is not None and small is not None \
                    and prev_small.shape == small.shape:
                try:
                    H, W = gray.shape[:2]
                    (pdx, pdy), presp = phase_correlate(prev_small, small)
                    # _roi_gray_small 已缩小 0.5x
                    dxr = float(pdx) * 2.0 * REF_W / max(1, W)
                    dyr = float(pdy) * 2.0 * REF_H / max(1, H)
                    if float(presp) >= self._PHASE_RESP_MIN \
                            and abs(dxr) <= self._PHASE_STEP_MAX \
                            and abs(dyr) <= self._PHASE_STEP_MAX:
                        phase = (dxr, dyr, float(presp))
                except Exception:
                    phase = None
            # 预测位置 = 当前格点 + 之前失败帧累计残差 + 本帧相位平移
            lim = self._MISS_DISP_LIMIT
            pred_dx = max(-lim, min(lim, miss_disp[0] + (phase[0] if phase else 0.0)))
            pred_dy = max(-lim, min(lim, miss_disp[1] + (phase[1] if phase else 0.0)))
            pred = None
            if cur is not None:
                pred = [[(x + pred_dx, y + pred_dy) for x, y in row] for row in cur]
            pred_mag = float(np.hypot(pred_dx, pred_dy))

            # 0) 内置白色角标模板锚点：初始捕获 / 周期校验（镜头复位、累计漂移纠正）
            anchor_due = cur is None or (tick % self._ANCHOR_PERIOD == 0)
            if builtin and anchor_due:
                limit = self._ANCHOR_CAPTURE_DISP if cur is None else self._ANCHOR_VERIFY_DISP
                a_lat, a_info = refine_lattice_template(
                    gray, v, default_lattice(v), builtin,
                    search_ref=self._ANCHOR_SEARCH_REF, score_min=0.32,
                    spread_ref=10.0, max_disp=limit, mask=True, method="anchor")
                if a_lat is not None:
                    if cur is None:
                        chosen, info, method = a_lat, a_info, "anchor"
                    elif self._lattice_mean_diff(a_lat, cur) > 2.5:
                        chosen, info, method = a_lat, a_info, "anchor-reset"

            # 1) 相位预测 + 窄范围模板/白色角标精修（大位移/拖动主路径；
            #    搜索半径 14 < 半个交点间距，且大位移结果再用帧间纹理模板复核）
            if chosen is None and cur is not None and pred is not None:
                if phase is not None:
                    if tpl:
                        t_score = self._VERIFY_SCORE_MIN if pred_mag > 25.0 else TEMPLATE_SCORE_MIN
                        lat, p_info = refine_lattice_template(
                            gray, v, pred, tpl, search_ref=self._PHASE_SEARCH_REF,
                            score_min=t_score, max_disp=self._PHASE_MAX_DISP)
                        if lat is not None:
                            chosen, info, method = lat, p_info, "template"
                    if chosen is None and builtin:
                        lat, p_info = refine_lattice_template(
                            gray, v, pred, builtin, search_ref=self._PHASE_SEARCH_REF,
                            score_min=0.32, spread_ref=10.0, max_disp=self._PHASE_MAX_DISP,
                            mask=True, method="anchor+phase")
                        if lat is not None:
                            chosen, info, method = lat, p_info, "anchor+phase"
                elif miss_disp == (0.0, 0.0) and tpl:
                    # 相位响应低/不可用：只做近静止小位移模板匹配（搜索上限 25）
                    lat, t_info = refine_lattice_template(
                        gray, v, cur, tpl, search_ref=TEMPLATE_SEARCH_REF,
                        max_disp=self._TEMPLATE_MAX_DISP)
                    if lat is not None:
                        chosen, info, method = lat, t_info, "template"

            # 2) 帧间模板/相位失败：内置白色角标模板以预测位置为中心重捕获
            if chosen is None and cur is not None and builtin and pred is not None:
                r_lat, r_info = refine_lattice_template(
                    gray, v, pred, builtin, search_ref=self._RECAPTURE_SEARCH_REF,
                    score_min=0.32, spread_ref=10.0, max_disp=self._RECAPTURE_MAX_DISP,
                    mask=True, method="anchor-recapture")
                if r_lat is not None:
                    chosen, info, method = r_lat, r_info, "anchor-recapture"

            # 大位移的相位/角标引导结果：用上一帧纹理模板复核（防角标周期性/相位混叠跳到相邻格）
            if chosen is not None and cur is not None and tpl \
                    and method in ("anchor+phase", "anchor-recapture"):
                ddx, ddy = self._lattice_disp(chosen, cur)
                if float(np.hypot(ddx, ddy)) > 25.0:
                    v_lat, _v_info = refine_lattice_template(
                        gray, v, chosen, tpl, search_ref=8.0,
                        score_min=self._VERIFY_SCORE_MIN, spread_ref=10.0,
                        max_disp=20.0, method="verify")
                    if v_lat is None:
                        chosen = None
                        info = {"reason": "verify_failed", "method": method}

            # 3) 无内置模板数据时的降级路径（单元测试合成场景 / 模板数据缺失）
            if chosen is None and not builtin:
                if cur is None:
                    lat, _c_info = refine_lattice(
                        gray, v, prior=None, search_r=15.0,
                        max_disp=self._CAPTURE_MAX_DISP, min_inliers=5)
                    if lat is not None:
                        chosen = [[[float(x), float(y)] for x, y in row] for row in lat]
                        info = {"method": "capture", "reason": ""}
                        method = "capture"
                else:
                    lat, _c_info = refine_lattice(
                        gray, v, prior=cur, search_r=15.0, max_disp=22.0, min_inliers=5)
                    if lat is not None:
                        chosen = [[[float(x), float(y)] for x, y in row] for row in lat]
                        info = {"method": "white", "reason": ""}
                        method = "white"

            # 低频绝对纠漂：镜头静止（上一帧观测位移很小）时每 ~0.8s 用内置白色角标模板
            # 在当前格点 ±22px 匹配 6 个交点、重拟合单应并校验；偏差 >1.2px 才修正
            if chosen is not None and cur is not None and builtin \
                    and tick % self._DRIFT_PERIOD == self._DRIFT_OFFSET \
                    and prev_move <= self._DRIFT_STATIC_EPS:
                d_lat, d_info = refine_lattice_template(
                    gray, v, chosen, builtin, search_ref=self._DRIFT_SEARCH_REF,
                    score_min=0.32, spread_ref=10.0, max_disp=self._DRIFT_MAX_DISP,
                    mask=True, method="drift-anchor")
                if d_lat is not None and self._lattice_mean_diff(d_lat, chosen) > self._DRIFT_CORRECT_EPS:
                    chosen, info, method = d_lat, d_info, "drift-anchor"

            self._prev_small[v] = small
            if chosen is None:
                # 保持上次可信格点/模板不动；累计相位预测残差供下一次重捕获追赶
                if cur is not None:
                    self._miss_disp[v] = (pred_dx, pred_dy)
                else:
                    self._miss_disp[v] = (0.0, 0.0)
                self._miss[v] += 1
                self._last_move[v] = 999.0
                if self._miss[v] >= self._FAIL_HIDE_TICKS and not self._lost[v]:
                    self._lost[v] = True
                    self._ver[v] += 1  # 通知界面隐藏格子蒙版
                if self._miss[v] >= self._FAIL_HIDE_TICKS:
                    info = dict(info or {})
                    info["lost"] = True
                return None, info
            norm = [[[float(x), float(y)] for x, y in row] for row in chosen]
            moved_now = self._lattice_mean_diff(norm, cur) if cur is not None else 0.0
            self._miss[v] = 0
            self._miss_disp[v] = (0.0, 0.0)
            if self._lost[v]:
                self._lost[v] = False
                self._ver[v] += 1  # 通知界面恢复显示格子蒙版
            self._store_locked(v, norm)
            self._last_move[v] = moved_now
            # 刷新帧间模板：帧间跟踪只更新高分交点（低分可能是角色/特效遮挡，保留旧模板）；
            # 锚点/捕获/纠漂定位确定后用当前帧重新裁一套干净模板。
            scores = info.get("scores") if isinstance(info, dict) else None
            if method in ("template", "template+phase") and tpl and isinstance(scores, dict):
                fresh = extract_junction_templates(gray, norm)
                new_tpl = dict(tpl)
                for key, tpl_img in fresh.items():
                    if float(scores.get(key, 0.0)) >= TEMPLATE_UPDATE_SCORE:
                        new_tpl[key] = tpl_img
                self._tpl[v] = new_tpl or None
            elif method in ("anchor", "anchor-reset", "anchor-recapture",
                            "anchor+phase", "drift-anchor", "capture", "white"):
                self._tpl[v] = extract_junction_templates(gray, norm) or None
            return [[(float(x), float(y)) for x, y in row] for row in norm], info

    def clear(self, view: Optional[str] = None) -> None:
        with self._lock:
            views = [self._norm_view(view)] if view else ["2d", "3d"]
            for v in views:
                self._lat[v] = None
                self._shown[v] = None
                self._tpl[v] = None
                self._prev_small[v] = None
                self._tick[v] = 0
                self._miss[v] = 0
                self._miss_disp[v] = (0.0, 0.0)
                self._last_move[v] = 999.0
                self._lost[v] = False
                self._ver[v] += 1


GRID_TRACK = GridTrackState()


# --------------------------------------------------------------------------- #
# 沉浸模式：角色服装页简略服饰信息标签（攻略评价 / 定位 / 当前档位 SP·CD）
# --------------------------------------------------------------------------- #

# 标签面板位置（参考坐标）：服装页右栏技能说明/范围框下方的空白区，不遮挡立绘与按钮。
# 右栏技能说明/范围框的底部随技能文本长短浮动（实测 4 行约 520、常见最长 10 行约 691 参考 y，
# 带爆发页签再高约 48；字段见 roledex 图鉴），固定 y 会被长技能描述/范围框顶住遮挡。
# 因此面板改为「底边固定」：底边贴在右下「强化」按钮（参考 y≈924 起）上方的空白区，
# 随标签行数向上扩展（4 行完整标签顶约 705，仍在实测最长技能内容 691 下方），
# 短技能时也不会悬在说明中间。
COSTUME_PANEL = {"x": 1340.0, "w": 420.0, "bottom": 900.0, "y_min": 360.0}


def costume_panel_top(total_h: float) -> float:
    """标签面板顶边参考 y：底边锚定在 bottom - 高度（4 行完整面板顶约 705），
    极端超高面板时至多上移到 y_min（不会跑出右栏或盖到更上方的内容）。"""
    return max(float(COSTUME_PANEL["y_min"]),
               float(COSTUME_PANEL["bottom"]) - float(total_h))


# 服装页右栏顶部页签行：「技能」始终是最左一个（后面依次 简介/台词/皮肤/SD）。
# 选中时文字亮白（灰度 >190 像素多）+ 文字下方有一条亮色选中下划线（参考 y≈161）；
# 切到 简介/台词/皮肤/SD 等其它页签时该区域整体变暗（实测 max≈125，无下划线）。
_SKILL_TAB_TEXT = (1300, 104, 1410, 144)   # 参考坐标 x1, y1, x2, y2（技能文字区）
_SKILL_TAB_LINE = (1300, 150, 1410, 174)   # 参考坐标 x1, y1, x2, y2（选中下划线区）


def is_costume_skill_tab(frame_bgr) -> bool:
    """判断角色服装页右栏当前是否选中「技能」页签（仅据该页签区域亮度/下划线）。

    实测 1837×1037：选中时文字亮像素（>190）~380、下划线行亮像素（>150）67；
    切到 简介 时文字 max=125、下划线区 max=19（亮像素均为 0）→ 阈值取 60 / 16 很宽松。
    """
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return False
    try:
        import cv2
        arr = frame_bgr
        gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY) if getattr(arr, "ndim", 3) == 3 else arr
        H, W = gray.shape[:2]
        sx, sy = W / REF_W, H / REF_H

        def _count(box, thr: int) -> int:
            x1, y1, x2, y2 = box
            ax1, ax2 = max(0, int(x1 * sx)), min(W, int(x2 * sx))
            ay1, ay2 = max(0, int(y1 * sy)), min(H, int(y2 * sy))
            if ax2 - ax1 < 6 or ay2 - ay1 < 4:
                return 0
            return int((gray[ay1:ay2, ax1:ax2] > thr).sum())

        text_lit = _count(_SKILL_TAB_TEXT, 190)
        line_lit = _count(_SKILL_TAB_LINE, 150)
        return line_lit >= 16 or text_lit >= 60
    except Exception:
        return False

_GRADE_COLORS = {
    "T0": "#e05d5d", "T0.5": "#e07b4f", "T1": "#f2b350", "T1.5": "#f2b350",
    "T2": "#6aaef5", "T2.5": "#6aaef5", "T3": "#8ea2bc",
}
_ADVICE_COLORS = {
    "必抽": "#e05d5d", "建议抽": "#f2b350", "可抽": "#4fc9d8",
    "慎抽": "#c8a66a", "不抽": "#8ea2bc",
}


def grade_color(grade: str) -> str:
    """梯度标签底色（T0 最强 → T2 一般；与侧边服装卡片配色一致）。"""
    g = (grade or "").strip().upper()
    if g in _GRADE_COLORS:
        return _GRADE_COLORS[g]
    try:
        val = float(g.lstrip("T"))
        if val <= 0.5:
            return "#e05d5d"
        if val <= 1.0:
            return "#e07b4f"
        if val <= 1.5:
            return "#f2b350"
        return "#6aaef5"
    except Exception:
        return "#8ea2bc"


def advice_color(advice: str) -> str:
    """抽取建议标签的文字/描边颜色（与侧边服装卡片一致；未知建议用金色）。"""
    return _ADVICE_COLORS.get((advice or "").strip(), "#f2b350")


def _chip(text: str, *, bg: Optional[str] = None, fg: str = "#cfdcee",
          border: Optional[str] = None) -> dict:
    chip: dict = {"text": str(text), "fg": fg}
    if bg:
        chip["bg"] = bg
    if border:
        chip["border"] = border
    return chip


def build_costume_labels(role, costume, level: Optional[int]) -> Optional[dict]:
    """生成沉浸模式角色服装页的简略服饰信息标签 payload（供蒙版层绘制）。

    包含（有数据才显示）：
    - 角色属性 / 服装定位：星级、属性、攻击类型、角色定位、服装定位；
    - 攻略评价：梯度（彩色底）、抽取建议（描边彩色）、毕业破度；
    - 强度标签（最多 3 个）；
    - 当前强化档位对应的 SP / CD（识别到 +N 用 +N；游戏未显示 +N 视为 +0）。
    role/costume 缺失或没有任何可展示信息时返回 None（沉浸蒙版不显示）。
    """
    if role is None or costume is None:
        return None
    lv = level
    role_name = str(getattr(role, "name", "") or "").strip()
    c_name = str(getattr(costume, "name", "") or "").strip()
    title = " · ".join([b for b in (role_name, c_name) if b]) or "服装攻略"
    if lv is not None:
        title += f" +{lv}"
    rows: list[list[dict]] = []

    # 1) 角色属性 / 服装定位
    attr: list[dict] = []
    star = str(getattr(role, "star", "") or "").strip()
    if star:
        attr.append(_chip(star, bg="#16202e", fg="#cfdcee", border="#2a3d55"))
    element = str(getattr(role, "element", "") or "").strip()
    if element:
        el_txt = element if element.endswith("属性") else f"{element}属性"
        attr.append(_chip(el_txt, bg="#16202e", fg="#cfdcee", border="#2a3d55"))
    attack_type = str(getattr(role, "attack_type", "") or "").strip()
    if attack_type:
        attr.append(_chip(attack_type, bg="#16202e", fg="#cfdcee", border="#2a3d55"))
    role_pos = str(getattr(role, "role_position", "") or "").strip()
    if role_pos:
        attr.append(_chip(f"角色定位 {role_pos}", bg="#16202e", fg="#cfdcee", border="#2a3d55"))
    costume_pos = str(getattr(costume, "position", "") or "").strip()
    if costume_pos:
        attr.append(_chip(f"服装定位 {costume_pos}", bg="#16202e", fg="#cfdcee", border="#2a3d55"))
    if attr:
        rows.append(attr)

    # 2) 攻略评价：梯度 / 抽取建议 / 毕业破度
    evals: list[dict] = []
    grade = str(getattr(costume, "grade", "") or "").strip()
    if grade:
        evals.append(_chip(f"梯度 {grade}", bg=grade_color(grade), fg="#1b1206"))
    advice = str(getattr(costume, "advice", "") or "").strip()
    if advice:
        col = advice_color(advice)
        evals.append(_chip(f"抽取建议：{advice}", bg="#1c2739", fg=col, border=col))
    grad = str(getattr(costume, "graduation_level", "") or "").strip()
    if grad:
        evals.append(_chip(f"毕业破度 {grad}", bg="#16202e", fg="#e6edf7", border="#33465f"))
    if evals:
        rows.append(evals)

    # 3) 强度标签（最多 3 个）
    tags = [str(t).strip() for t in (getattr(costume, "tags", None) or []) if str(t).strip()]
    if tags:
        rows.append([_chip(t, bg="#16283f", fg="#7fb4ff", border="#2a4a72") for t in tags[:3]])

    # 4) 当前强化档位对应的 SP / CD
    tiers = list(getattr(costume, "tiers", None) or [])
    tier = None
    tier_label = ""
    if tiers:
        labels = [str(getattr(t, "label", "") or "") for t in tiers]
        if lv is not None and f"+{lv}" in labels:
            tier_label = f"+{lv}"
        elif lv is None and "+0" in labels:
            tier_label = "+0"  # 游戏左上角不显示 +N 即未强化（+0）
        elif "满破满潜力" in labels:
            tier_label = "满破满潜力"
        elif labels:
            tier_label = labels[0]
        tier = next((t for t in tiers if str(getattr(t, "label", "") or "") == tier_label), None)
    if tier is not None:
        sp = str(getattr(tier, "sp", "") or "").strip()
        cd = str(getattr(tier, "cd", "") or "").strip()
        if sp or cd:
            skill_row = [_chip(f"档位 {tier_label}", bg="#16202e", fg="#ffd67a", border="#33465f")]
            if sp:
                skill_row.append(_chip(f"SP {sp}", bg="#16202e", fg="#7fe0ee", border="#33465f"))
            if cd:
                skill_row.append(_chip(f"CD {cd}回合", bg="#16202e", fg="#ffbe6b", border="#33465f"))
            rows.append(skill_row)

    if not rows:
        return None
    return {"kind": "costume", "title": title, "rows": rows}



