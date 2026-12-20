"""角色界面筛选画框：页面卡片/头像定位 + 角色名 OCR 匹配 + 筛选颜色 + 共享扫描状态。

纯逻辑（不依赖 Qt / 不直接截图；截图与 OCR 由主窗口的 RoleScanThread / 测试注入）：
- 更换角色网格页（9 列角色卡片，可滚动）：按「角色名亮白文字行」定位当前可见各行
  （不再依赖固定滚动偏移），对每列名字 ROI 做 OCR → 角色图鉴名匹配 → 卡片框 bbox；
- 角色详情页（信息/服装/装备/谈心）：按左侧竖列头像亮块定位，头像正下方名字 ROI
  放大 + 对比度拉伸后 OCR → 角色名 → 头像框 bbox；
- 筛选条件与颜色：物理(红) / 魔法(蓝) / 输出(橙) / 辅助(绿) / 生命c(紫)，
  同一角色命中多项 → 返回按顺序的多层描边颜色（外层向外错开）；
- RoleScanState（ROLE_SCAN）：主窗口 / 扫描线程 / overlay 共享的当前页与卡片数据。

几何常量基于 1837×1037 客户区实测（换算为 1920×1080 参考坐标；其它尺寸按 sx/sy 缩放）。
"""
from __future__ import annotations

import difflib
from typing import Callable, Optional

import numpy as np

from .immersion import REF_H, REF_W, phase_correlate

# --------------------------------------------------------------------------- #
# 几何常量（参考坐标 1920×1080）
# --------------------------------------------------------------------------- #

# 更换角色网格页：9 列卡片（列位置固定），行随滚动自由移动 → 通过角色名文字行检测定位
ROLE_GRID = {
    "x0": 764.0,          # 第 1 列左边界
    "col_pitch": 115.6,   # 列间距
    "col_w": 105.6,       # 列宽
    "cols": 9,
    "name_h_ref": 17.7,   # 角色名文字行高度（检测的段高基准）
    "row_pitch": 214.4,   # 网格行距（参考 px，固定；用于按已检测行相位补全被遮挡/白图干扰的行）
    "costume_dy": (-21.0, -7.0),  # 服装名小字行相对角色名行顶的 y 范围（参考 px）
    "card_top_dy": -168.7,   # 卡片图顶 = 名字行顶 + 该偏移
    "card_bottom_dy": 40.0,  # 卡片底 = 名字行顶 + 该偏移
    "viewport": (762.0, 80.0, 1818.0, 986.0),  # 网格可见区（框裁剪边界）
}

# 角色详情页：左侧角色头像竖列（单列、可滚动）
ROLE_LIST = {
    "cx": 165.0,          # 头像列中心 x
    "detect_x": (120.0, 215.0),  # 头像亮块检测 ROI（x1, x2；避开右侧菜单「信息」文字）
    "detect_y1": 255.0,   # 头像列检测起点（避开上方菜单图标圆圈）
    "name_half_w": 56.0,  # 名字 OCR ROI 半宽
    "name_half_h": 12.5,  # 名字 OCR ROI 半高
    "name_dy": 55.2,      # 名字行中心 = 头像亮块中心 + 该偏移
    "retry_dys": (0.0, -4.0, 4.0),  # OCR 失败时上下微调重试（参考 px）
    "avatar_h_range": (18.0, 85.0),  # 头像亮块高度范围（过滤噪声）
    "frame_half_w": 33.0,  # 画框半宽（参考 px）
    "frame_top_dy": -30.0,
    "frame_bottom_dy": 14.0,  # 相对名字行中心
    "viewport": (96.0, 90.0, 242.0, 1014.0),
}

# 筛选条件定义（顺序 = 多层框从内到外的顺序）：(key, 显示名, 框颜色)
ROLE_FILTER_DEFS: list[tuple[str, str, str]] = [
    ("physical", "物理", "#ff5252"),
    ("magic", "魔法", "#3fa9ff"),
    ("output", "输出", "#ffa640"),
    ("support", "辅助", "#4fd69c"),
    ("tank", "生命c", "#b07cff"),
]
FILTER_KEYS: tuple[str, ...] = tuple(k for k, _l, _c in ROLE_FILTER_DEFS)
_FILTER_ATTR = {
    "physical": ("attack_type", "物理"),
    "magic": ("attack_type", "魔法"),
    "output": ("role_position", "输出"),
    "support": ("role_position", "辅助"),
    "tank": ("role_position", "生命c"),
}


def _costume_positions(role) -> set[str]:
    return {str(getattr(c, "position", "") or "").strip()
            for c in (getattr(role, "costumes", None) or [])}


def need_costume_ocr(role) -> bool:
    """是否需要 OCR 卡片服装名才能确定定位属性。

    - 所有服装都无定位（position 全空）→ 用角色定位，不需要；
    - 所有服装都有同一个非空定位（恒定为 e.g. 辅助）→ 不需要（直接按该属性）；
    - 既有空又有非空 / 多种非空并存 → 必须读服装名区分（混合角色）。
    """
    if role is None:
        return True
    pos = _costume_positions(role)
    nonempty = {p for p in pos if p}
    if not nonempty:
        return False
    if "" not in pos and len(nonempty) == 1:
        return False
    return True


def effective_costume_position(role, costume=None) -> str:
    """定位属性：有服装属性（服装定位 position）时优先按服装属性，否则回退角色定位。

    costume 为 None（未 OCR 服装名 / 未传入）时：若该角色所有服装定位恒定为同一非空值，
    则直接采用该恒定服装属性；否则回退角色定位 role_position。
    """
    role_pos = str(getattr(role, "role_position", "") or "").strip()
    if costume is not None:
        cp = str(getattr(costume, "position", "") or "").strip()
        return cp if cp else role_pos
    pos = _costume_positions(role)
    nonempty = {p for p in pos if p}
    if nonempty and "" not in pos and len(nonempty) == 1:
        return next(iter(nonempty))
    return role_pos


def role_filter_colors(role, selected, costume=None) -> list[str]:
    """返回该角色/服装命中已勾选筛选条件的颜色列表（按 ROLE_FILTER_DEFS 顺序）。

    - 攻击类型（物理/魔法）：始终按角色 attack_type；
    - 定位（输出/辅助/生命c）：**有服装属性（服装定位 position）时优先按服装属性**，
      否则回退到角色定位 role_position（见 effective_costume_position）。
    """
    if role is None or not selected:
        return []
    eff_pos = effective_costume_position(role, costume)
    out: list[str] = []
    for key, _label, color in ROLE_FILTER_DEFS:
        if key not in selected:
            continue
        attr, val = _FILTER_ATTR[key]
        if attr == "role_position":
            if eff_pos == val:
                out.append(color)
        else:
            if str(getattr(role, attr, "") or "").strip() == val:
                out.append(color)
    return out


def match_role_costume(role, text: str):
    """把网格卡片服装名 OCR 文本匹配到该角色的服装对象（服装属性优先筛选用）。

    仅在 role.costumes 内匹配（角色名已识别，避免跨角色同名服装）：完全一致 →
    前缀/包含（处理截断「银雪凝光…」与前后噪声）→ 模糊（OCR 错字）。找不到返回 None。
    """
    if role is None:
        return None
    q = _clean_name(text)
    if not q:
        return None
    costumes = list(getattr(role, "costumes", None) or [])
    if not costumes:
        return None
    for c in costumes:
        if _clean_name(getattr(c, "name", "")) == q:
            return c
    contain = [c for c in costumes
               if len(_clean_name(getattr(c, "name", ""))) >= 2
               and (_clean_name(getattr(c, "name", "")) in q
                    or (len(q) >= 2 and q in _clean_name(getattr(c, "name", ""))))]
    if len(contain) == 1:
        return contain[0]
    if q in contain:
        return q
    best = None
    best_r = 0.0
    second_r = 0.0
    for c in costumes:
        cn = _clean_name(getattr(c, "name", ""))
        if not cn:
            continue
        ratio = difflib.SequenceMatcher(None, q, cn).ratio()
        if ratio > best_r:
            second_r = best_r
            best_r = ratio
            best = c
        elif ratio > second_r:
            second_r = ratio
    if best is not None and best_r >= 0.55 and (best_r - second_r) >= 0.05:
        return best
    return None


# --------------------------------------------------------------------------- #
# 角色名 OCR 文本 → 角色图鉴名 匹配
# --------------------------------------------------------------------------- #

def _clean_name(text: str) -> str:
    """只保留汉字/字母/数字，去掉 OCR 常见的引号、间隔号、空格等噪声。"""
    return "".join(ch for ch in str(text or "")
                   if ("\u4e00" <= ch <= "\u9fff") or ("0" <= ch <= "9")
                   or ("a" <= ch <= "z") or ("A" <= ch <= "Z"))


def make_role_resolver(dex) -> Callable[[str], Optional[str]]:
    """构造 OCR 文本 → 标准角色名 的解析函数（预先清理 88 个角色名）。"""
    pairs: list[tuple[str, str]] = []
    if dex is not None:
        for r in getattr(dex, "roles", []) or []:
            name = str(getattr(r, "name", "") or "")
            cn = _clean_name(name)
            if name and cn:
                pairs.append((name, cn))

    def resolve(text: str) -> Optional[str]:
        q = _clean_name(text)
        if not q or not pairs:
            return None
        # 1) 完全一致
        for name, cn in pairs:
            if cn == q:
                return name
        # 2) 前后噪声 / 截断包含（长度 ≥2 才用，避免单字误配）
        contain = [name for name, cn in pairs if len(cn) >= 2 and (cn in q or (len(q) >= 2 and q in cn))]
        if len(contain) == 1:
            return contain[0]
        if q in contain:
            return q
        # 3) 模糊匹配（OCR 错 1 字等）
        best_name: Optional[str] = None
        best_r = 0.0
        second_r = 0.0
        for name, cn in pairs:
            ratio = difflib.SequenceMatcher(None, q, cn).ratio()
            if ratio > best_r:
                second_r = best_r
                best_r = ratio
                best_name = name
            elif ratio > second_r:
                second_r = ratio
        if best_name is not None and best_r >= 0.66 and (best_r - second_r) >= 0.04:
            return best_name
        return None

    return resolve


def resolve_role_name(dex, text: str) -> Optional[str]:
    return make_role_resolver(dex)(text)


# --------------------------------------------------------------------------- #
# 更换角色网格页：角色名行检测 / 卡片 OCR 扫描 / 视觉签名
# --------------------------------------------------------------------------- #

def _grid_col_px(i: int, sx: float, W: int) -> tuple[int, int]:
    a = int(round((ROLE_GRID["x0"] + i * ROLE_GRID["col_pitch"]) * sx)) + 2
    b = int(round((ROLE_GRID["x0"] + i * ROLE_GRID["col_pitch"] + ROLE_GRID["col_w"]) * sx)) - 2
    return max(0, min(W, a)), max(0, min(W, b))


def detect_role_grid_rows(frame_bgr) -> list[tuple[float, float]]:
    """检测更换角色网格页当前可见的各行「角色名亮白文字带」（参考坐标 y 区间）。

    9 列角色名都是粗体白字（低饱和、gray>195），行高约 17.7 ref px；星级/Lv 行更小
    （约 12 ref px）且黄星高饱和被过滤、卡片图区段远高于 24 ref px → 只保留 15~23 ref px 的段。
    """
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []
    try:
        import cv2
        H, W = frame_bgr.shape[:2]
        sx, sy = W / REF_W, H / REF_H
        vx1, vy1, vx2, vy2 = ROLE_GRID["viewport"]
        py1, py2 = max(0, int(vy1 * sy)), min(H, int(vy2 * sy))
        px1, px2 = max(0, int(vx1 * sx)), min(W, int(vx2 * sx))
        roi = frame_bgr[py1:py2, px1:px2]
        if roi.size == 0:
            return []
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        white = (gray > 195) & (hsv[..., 1] < 85)
        col_thr = max(4, int(round(6 * sx)))
        cnts = []
        for i in range(int(ROLE_GRID["cols"])):
            a, b = _grid_col_px(i, sx, W)
            a -= px1
            b -= px1
            a, b = max(0, a), min(px2 - px1, b)
            if b - a < 8:
                continue
            cnts.append(white[:, a:b].sum(axis=1))
        if not cnts:
            return []
        cnt = np.stack(cnts)
        agg = (cnt >= col_thr).sum(axis=0)  # 每行有多少列出现白字像素
        segs: list[tuple[int, int]] = []
        start: Optional[int] = None
        gap = 0
        for i, v in enumerate(agg):
            if v >= 4:
                if start is None:
                    start = i
                gap = 0
            elif start is not None:
                gap += 1
                if gap > 2:
                    segs.append((start, i - gap))
                    start = None
                    gap = 0
        if start is not None:
            segs.append((start, len(agg) - 1))
        hmin = ROLE_GRID["name_h_ref"] * 0.88 * sy
        hmax = ROLE_GRID["name_h_ref"] * 1.30 * sy
        raw: list[tuple[float, float]] = []
        for s, e in segs:
            h = e - s + 1
            if h < hmin or h > hmax:
                continue
            # 角色名行在 9 列中几乎每列都有白字（≥7 列）；卡片图内的高光/“出战中”字通常只覆盖少数列
            if int(agg[s:e + 1].max()) < 7:
                continue
            raw.append((round((py1 + s) / sy, 1), round((py1 + e + 1) / sy, 1)))
        if not raw:
            return []
        # 行距固定（参考 px）：白图/白发角色卡或“出战中”遮罩会让某些行白带与卡图合并而漏检，
        # 用已检测行的相位（top mod row_pitch）按行距补全视口内所有行，保证每行都能被扫描/跟踪。
        pitch = float(ROLE_GRID["row_pitch"])
        name_h = float(ROLE_GRID["name_h_ref"])
        phases = [r[0] % pitch for r in raw]
        best_phase = phases[0]
        best_score = 0
        for ph in phases:
            score = 0
            for p2 in phases:
                d = abs(p2 - ph) % pitch
                d = min(d, pitch - d)
                if d <= 4.0:
                    score += 1
            if score > best_score:
                best_score = score
                best_phase = ph
        vx1r, vy1r, vx2r, vy2r = ROLE_GRID["viewport"]
        out: list[tuple[float, float]] = []
        k0 = int((vy1r - best_phase) // pitch) - 1
        for kk in range(k0, k0 + 10):
            top = best_phase + kk * pitch
            if top < vy1r + 1.0 or top + name_h > vy2r - 1.0:
                continue
            out.append((round(top, 1), round(top + name_h, 1)))
        return out if out else raw
    except Exception:
        return []


def _prep_grid_costume_roi(roi_bgr):
    """卡片服装名小字（灰白 ~11 ref px）：放大 3x + 灰度百分位拉伸提高 OCR 成功率。"""
    import cv2
    up = cv2.resize(roi_bgr, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    g = cv2.cvtColor(up, cv2.COLOR_BGR2GRAY)
    lo, hi = np.percentile(g, 5.0), np.percentile(g, 99.5)
    g = np.clip((g.astype(np.float32) - lo) * 255.0 / max(1.0, float(hi - lo)), 0, 255).astype(np.uint8)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


ROLE_CACHE_POS_TOL = 3.0     # 缓存卡片对齐容差（参考 px）
ROLE_CACHE_SIG_MAX = 16.0    # 名字行缩略灰度平均绝对差上限（防内容变化复用旧结果）


def _slot_sig(roi_bgr):
    """卡片名字行 ROI 的 12x5 灰度缩略签名（用于判断缓存卡片内容是否未变）。"""
    try:
        import cv2
        if roi_bgr is None or getattr(roi_bgr, "size", 0) == 0:
            return None
        if roi_bgr.shape[0] < 4 or roi_bgr.shape[1] < 8:
            return None
        g = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (12, 5), interpolation=cv2.INTER_AREA).astype(np.float32)
    except Exception:
        return None


def _slot_sig_similar(a, b) -> bool:
    try:
        if a is None or b is None or getattr(a, "shape", None) != getattr(b, "shape", None):
            return False
        return float(np.abs(np.asarray(a, np.float32) - np.asarray(b, np.float32)).mean()) \
            <= ROLE_CACHE_SIG_MAX
    except Exception:
        return False


def scan_role_grid_names(frame_bgr, read_fn, resolve_fn, cancel=None,
                         read_costume_fn=None, need_costume_fn=None,
                         prev_cards=None, cache_offset: float = 0.0) -> list[dict]:
    """OCR 网格页当前可见各卡片角色名（+ 可选服装名），返回 [{"bbox", "role", "costume"}]。

    read_fn(img_bgr) -> (text, score)；resolve_fn(text) -> 标准角色名 | None；
    cancel() -> True 时尽快中止（返回已识别部分/空）；
    read_costume_fn(img_bgr) -> (text, score)：提供时额外 OCR 卡片角色名上方的服装名
    （供服装属性优先筛选：如服装定位 辅助 覆盖角色定位 输出）；
    need_costume_fn(role_name) -> bool：仅对混合角色（服装定位可能不同）读服装名，省 OCR；
    prev_cards / cache_offset：上一轮扫描结果及其到当前画面的垂直滚动偏移（参考 px）。
      当旧卡片的 row_top + cache_offset 与当前行对齐、且名字行缩略签名相近时，直接复用
      旧卡片的角色名/服装名（不重新 OCR），只识别新滚入/内容变化的卡片。
    """
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []
    try:
        import cv2
    except Exception:
        return []
    rows = detect_role_grid_rows(frame_bgr)
    if not rows:
        return []
    H, W = frame_bgr.shape[:2]
    sx, sy = W / REF_W, H / REF_H
    vx1, vy1, vx2, vy2 = ROLE_GRID["viewport"]
    cdy1, cdy2 = ROLE_GRID["costume_dy"]
    cache_by_x: dict[int, list[tuple[float, dict]]] = {}
    for pc in prev_cards or []:
        try:
            rt_old = float(pc["row_top"])
            px0 = int(round(float(pc["bbox"][0])))
            cache_by_x.setdefault(px0, []).append((rt_old, pc))
        except Exception:
            continue
    out: list[dict] = []
    for (rt_ref, rb_ref) in rows:
        y1 = max(0, int(np.floor(rt_ref * sy)) - 1)
        y2 = min(H, int(np.ceil(rb_ref * sy)) + 1)
        if y2 - y1 < 6:
            continue
        cy1 = int(round((rt_ref + cdy1) * sy))
        cy2 = int(round((rt_ref + cdy2) * sy))
        costume_visible = (read_costume_fn is not None and cy1 >= int(vy1 * sy) + 1
                           and cy2 <= H and cy2 - cy1 >= 4)
        for i in range(int(ROLE_GRID["cols"])):
            if cancel is not None and cancel():
                return []
            a, b = _grid_col_px(i, sx, W)
            if b - a < 12:
                continue
            col_l = ROLE_GRID["x0"] + i * ROLE_GRID["col_pitch"]
            bx1 = max(vx1, col_l)
            bx2 = min(vx2, col_l + ROLE_GRID["col_w"])
            bbox = (bx1, max(vy1, rt_ref + ROLE_GRID["card_top_dy"]),
                    bx2, min(vy2, rt_ref + ROLE_GRID["card_bottom_dy"]))
            if bbox[3] - bbox[1] < 12.0 or bbox[2] - bbox[0] < 12.0:
                continue
            roi = frame_bgr[y1:y2, a:b]
            sig = _slot_sig(roi)
            cached = None
            if cache_by_x:
                row_h_ref = max(4.0, float(rb_ref - rt_ref))
                for old_top, pc in cache_by_x.get(int(round(bx1)), ()):
                    pred_top = float(old_top) + float(cache_offset)
                    if abs(pred_top - rt_ref) > ROLE_CACHE_POS_TOL:
                        continue
                    # 用旧行对齐后的预测位置（而非当前检测行顶）裁当前帧名字行再比签名，
                    # 避免行检测/滚动估计的亚像素差导致同一内容签名偏差过大
                    py1 = max(0, int(np.floor(pred_top * sy)) - 1)
                    py2 = min(H, int(np.ceil((pred_top + row_h_ref) * sy)) + 1)
                    sig_p = _slot_sig(frame_bgr[py1:py2, a:b]) if py2 - py1 >= 4 else sig
                    if _slot_sig_similar(pc.get("slot_sig"), sig_p):
                        cached = pc
                        break
            if cached is not None and str(cached.get("role") or ""):
                out.append({"bbox": tuple(round(float(v), 1) for v in bbox),
                            "role": str(cached.get("role") or ""),
                            "costume": str(cached.get("costume") or ""),
                            "row_top": round(float(rt_ref), 1),
                            "slot_sig": sig})
                continue
            up = cv2.resize(roi, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
            txt, _sc = read_fn(up)
            name = resolve_fn(txt)
            if not name:
                # 偶发小字识别失败：换 3x 放大再试一次
                up3 = cv2.resize(roi, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
                txt, _sc = read_fn(up3)
                name = resolve_fn(txt)
            if not name:
                continue
            costume_txt = ""
            want_costume = True
            if need_costume_fn is not None:
                try:
                    want_costume = bool(need_costume_fn(name))
                except Exception:
                    want_costume = True
            if costume_visible and want_costume:
                croi = frame_bgr[cy1:cy2, a:b]
                ct, _csc = read_costume_fn(_prep_grid_costume_roi(croi))
                costume_txt = str(ct or "").strip()
            out.append({"bbox": tuple(round(float(v), 1) for v in bbox),
                        "role": name, "costume": costume_txt,
                        "row_top": round(float(rt_ref), 1), "slot_sig": sig})
    return out


# --------------------------------------------------------------------------- #
# 角色详情页：左侧角色竖列头像检测 / 名字 OCR 扫描 / 视觉签名
# --------------------------------------------------------------------------- #

def detect_role_detail_avatars(frame_bgr) -> list[tuple[float, float, float]]:
    """检测角色详情页左侧竖列头像亮块；返回 [(cy_ref, top_ref, bottom_ref), ...]。"""
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []
    try:
        import cv2
        H, W = frame_bgr.shape[:2]
        sx, sy = W / REF_W, H / REF_H
        dx1, dx2 = ROLE_LIST["detect_x"]
        vx1, vy1, vx2, vy2 = ROLE_LIST["viewport"]
        ax1, ax2 = max(0, int(dx1 * sx)), min(W, int(dx2 * sx))
        ay1, ay2 = max(0, int(ROLE_LIST["detect_y1"] * sy)), min(H, int(vy2 * sy))
        if ax2 - ax1 < 8 or ay2 - ay1 < 16:
            return []
        gray = cv2.cvtColor(frame_bgr[ay1:ay2, ax1:ax2], cv2.COLOR_BGR2GRAY)
        bright = (gray > 105).sum(axis=1)
        row_thr = max(4, int(round(5 * sx)))
        hits = bright >= row_thr
        # 连续亮块（允许 8 行间隙：暗色头像中部亮像素较少时会短暂变暗）
        segs: list[tuple[int, int]] = []
        start: Optional[int] = None
        gap = 0
        for i, v in enumerate(hits):
            if v:
                if start is None:
                    start = i
                gap = 0
            elif start is not None:
                gap += 1
                if gap > 8:
                    segs.append((start, i - gap))
                    start = None
                    gap = 0
        if start is not None:
            segs.append((start, len(hits) - 1))
        # 换算参考坐标并合并被暗部拆开的同一头像（段中心距 < 45 ref；相邻头像中心距 ≈107 ref）
        blocks: list[list[float]] = []
        for s, e in segs:
            top_ref = (ay1 + s) / sy
            bot_ref = (ay1 + e + 1) / sy
            if blocks:
                prev = blocks[-1]
                pc = (prev[0] + prev[1]) / 2.0
                cc = (top_ref + bot_ref) / 2.0
                if abs(cc - pc) < 45.0:
                    prev[0] = min(prev[0], top_ref)
                    prev[1] = max(prev[1], bot_ref)
                    continue
            blocks.append([top_ref, bot_ref])
        hmin, hmax = ROLE_LIST["avatar_h_range"]
        out: list[tuple[float, float, float]] = []
        for top_ref, bot_ref in blocks:
            h_ref = bot_ref - top_ref
            if h_ref < hmin or h_ref > hmax:
                continue
            cy_ref = (top_ref + bot_ref) / 2.0
            out.append((round(cy_ref, 1), round(top_ref, 1), round(bot_ref, 1)))
        return out
    except Exception:
        return []


def _prep_list_name_roi(roi_bgr):
    """竖列名字小字（灰白 ~13px）：放大 4x + 灰度百分位拉伸，显著提升 OCR 成功率。"""
    import cv2
    up = cv2.resize(roi_bgr, None, fx=4.0, fy=4.0, interpolation=cv2.INTER_CUBIC)
    g = cv2.cvtColor(up, cv2.COLOR_BGR2GRAY)
    lo, hi = np.percentile(g, 5.0), np.percentile(g, 99.5)
    g = np.clip((g.astype(np.float32) - lo) * 255.0 / max(1.0, float(hi - lo)), 0, 255).astype(np.uint8)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


def scan_role_detail_names(frame_bgr, read_fn, resolve_fn, cancel=None) -> list[dict]:
    """OCR 角色详情页左侧竖列各头像下方角色名，返回 [{"bbox": ..., "role": 名称}]。"""
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return []
    try:
        import cv2
    except Exception:
        return []
    avatars = detect_role_detail_avatars(frame_bgr)
    if not avatars:
        return []
    H, W = frame_bgr.shape[:2]
    sx, sy = W / REF_W, H / REF_H
    cx = float(ROLE_LIST["cx"])
    hw = float(ROLE_LIST["name_half_w"])
    hh = float(ROLE_LIST["name_half_h"])
    vx1, vy1, vx2, vy2 = ROLE_LIST["viewport"]
    rx1, rx2 = max(0, int(round((cx - hw) * sx))), min(W, int(round((cx + hw) * sx)))
    out: list[dict] = []
    for (cy, _top, _bot) in avatars:
        if cancel is not None and cancel():
            return []
        name = None
        used_cy = cy
        for dy in ROLE_LIST["retry_dys"]:
            ncy = cy + float(dy)
            ny = (ncy + float(ROLE_LIST["name_dy"])) * sy
            ry1 = max(0, int(round(ny - hh * sy)))
            ry2 = min(H, int(round(ny + hh * sy)))
            if ry2 - ry1 < 8 or rx2 - rx1 < 16:
                continue
            roi = frame_bgr[ry1:ry2, rx1:rx2]
            txt, _sc = read_fn(_prep_list_name_roi(roi))
            nm = resolve_fn(txt)
            if nm:
                name = nm
                used_cy = ncy
                break
        if not name:
            continue
        x1 = cx - float(ROLE_LIST["frame_half_w"])
        x2 = cx + float(ROLE_LIST["frame_half_w"])
        y1 = used_cy + float(ROLE_LIST["frame_top_dy"])
        y2 = used_cy + float(ROLE_LIST["name_dy"]) + float(ROLE_LIST["frame_bottom_dy"])
        bbox = (max(vx1, x1), max(vy1, y1), min(vx2, x2), min(vy2, y2))
        if bbox[3] - bbox[1] < 12.0:
            continue
        out.append({"bbox": tuple(round(float(v), 1) for v in bbox), "role": name})
    return out


# --------------------------------------------------------------------------- #
# 视觉签名（判断滚动 / 换页 / 画面是否稳定，避免重复 OCR）
# --------------------------------------------------------------------------- #

def _region_thumb(frame_bgr, viewport, size: tuple[int, int]):
    import cv2
    H, W = frame_bgr.shape[:2]
    sx, sy = W / REF_W, H / REF_H
    x1, y1, x2, y2 = viewport
    a, b = max(0, int(x1 * sx)), min(W, int(x2 * sx))
    c, d = max(0, int(y1 * sy)), min(H, int(y2 * sy))
    if b - a < 8 or d - c < 8:
        return np.zeros((size[1], size[0]), np.float32)
    roi = cv2.cvtColor(frame_bgr[c:d, a:b], cv2.COLOR_BGR2GRAY)
    return cv2.resize(roi, size, interpolation=cv2.INTER_AREA).astype(np.float32)


# 角色网格滚动实时跟踪：网格可视区灰度缩到约 0.4x 做帧间相位相关（纯垂直平移），
# 再用中间条带模板匹配做第二路校验（两路差 >4px 视为不可信）。不依赖角色名行检测锚点，
# 不受白发/白衣卡图、“出战中”遮罩、行距周期性或整行位移歧义影响。
GRID_SCROLL = {
    "scale": 0.4,           # 特征图缩放比例（网格 ROI 实际像素 → 特征小图像素）
    "min_dy": 0.3,          # 参考 px；低于该值视为静止（不累计，防亚像素漂移）
    "max_dy_frac": 0.45,    # 单帧位移上限 = 网格视口高度 * 该比例
    "max_dx": 3.0,          # 参考 px；只允许近似纯垂直滚动，水平漂移超限视为异常
    "phase_resp_min": 0.08, # 相位相关最低响应（自实现归一化峰高度）
    "strip_score_min": 0.50,# 中间条带模板匹配最低归一化相关
    "agree_px": 4.0,        # 相位相关与条带模板位移的一致性阈值（参考 px）
    "thumb_change": 6.0,    # 相邻帧缩略图平均绝对差 > 该值且位移≈0 → 画面内容突变
    "lost_ticks": 5,        # 连续异常帧数 → 隐藏旧框（约 13fps 下 ~0.4s）
}


def frame_diff(sig_a, sig_b) -> float:
    """两个页面签名缩略图的平均绝对差；形状不一致/缺失返回 inf。"""
    try:
        ta, tb = sig_a[1], sig_b[1]
        if ta is None or tb is None or getattr(ta, "shape", None) != getattr(tb, "shape", None):
            return float("inf")
        return float(np.abs(ta - tb).mean())
    except Exception:
        return float("inf")


def grid_scroll_feature(frame_bgr) -> Optional[dict]:
    """提取网格可视区的灰度缩小特征（约 0.4x，float32），供帧间位移估计。"""
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return None
    try:
        import cv2
        H, W = frame_bgr.shape[:2]
        sx, sy = W / REF_W, H / REF_H
        vx1, vy1, vx2, vy2 = ROLE_GRID["viewport"]
        x1, x2 = max(0, int(round(vx1 * sx))), min(W, int(round(vx2 * sx)))
        y1, y2 = max(0, int(round(vy1 * sy))), min(H, int(round(vy2 * sy)))
        if x2 - x1 < 16 or y2 - y1 < 16:
            return None
        gray = cv2.cvtColor(frame_bgr[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
        sc = float(GRID_SCROLL["scale"])
        small = cv2.resize(gray, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
        if small.shape[0] < 24 or small.shape[1] < 24:
            return None
        small = np.ascontiguousarray(small.astype(np.float32))
        return {"img": small, "scale_y": float(small.shape[0]) / float(vy2 - vy1),
                "height_ref": float(vy2 - vy1), "width_ref": float(vx2 - vx1)}
    except Exception:
        return None


def estimate_scroll_shift(prev_feat: Optional[dict], cur_feat: Optional[dict]) -> Optional[dict]:
    """双路估计两帧网格区域的垂直滚动位移（参考 px，新帧相对旧帧，向下为正）。

    - 路 1：全网格特征图相位相关（自实现确定性 FFT 相位相关 + 抛物线亚像素，
      零位移严格返回 (0,0)，规避 cv2.phaseCorrelate 随图像尺寸变化的 0.5px 偏置），
      给出 dy/dx/响应；
    - 路 2：中间横条带模板匹配（在限定水平范围内匹配，防横向错配），给出 dy/响应；
    - 有效路要求响应达标、|dx|<=3、|dy|<=视口高度*45%；
      两路都有效但 dy 差 >4px → 视为不可信返回 None；仅一路有效时采用该路。
    """
    if not prev_feat or not cur_feat:
        return None
    a, b = prev_feat.get("img"), cur_feat.get("img")
    if a is None or b is None or getattr(a, "shape", None) != getattr(b, "shape", None):
        return None
    try:
        import cv2
        h, w = a.shape[:2]
        sy = float(prev_feat.get("scale_y") or 1.0)
        max_dy = float(prev_feat.get("height_ref") or ROLE_GRID["viewport"][3]) \
            * float(GRID_SCROLL["max_dy_frac"])
        max_dx = float(GRID_SCROLL["max_dx"])
        (dx_s, dy_s), resp = phase_correlate(a, b)
        dx_p, dy_p, resp = float(dx_s) / sy, float(dy_s) / sy, float(resp)
        valid_p = (resp >= GRID_SCROLL["phase_resp_min"]
                   and abs(dx_p) <= max_dx and abs(dy_p) <= max_dy)
        # 路 2：中间条带模板匹配（水平仅允许 ±max_dx，避免横向错配）
        dy_m = None
        score_m = 0.0
        valid_m = False
        try:
            bh = max(24, int(round(h * 0.34)))
            ty0 = max(0, (h - bh) // 2)
            x0, x1 = int(w * 0.14), int(w * 0.86)
            if x1 - x0 >= 16:
                tpl = a[ty0:ty0 + bh, x0:x1]
                mx_s = max(1, int(np.ceil(max_dx * sy)))
                sx0, sx1 = max(0, x0 - mx_s), min(w, x1 + mx_s)
                search = b[:, sx0:sx1]
                if search.shape[0] >= tpl.shape[0] and search.shape[1] >= tpl.shape[1]:
                    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
                    _mn, mxv, _ml, loc = cv2.minMaxLoc(res)
                    score_m = float(mxv)
                    dy_m = float(loc[1] - ty0) / sy
                    dx_m = float(loc[0] - (x0 - sx0)) / sy
                    valid_m = (score_m >= GRID_SCROLL["strip_score_min"]
                               and abs(dx_m) <= max_dx and abs(dy_m) <= max_dy)
        except Exception:
            valid_m = False
        if valid_p and valid_m:
            if abs(dy_p - dy_m) > GRID_SCROLL["agree_px"]:
                return None
            dy = dy_p
        elif valid_p:
            dy = dy_p
        elif valid_m:
            dy = dy_m
        else:
            return None
        return {"dy": float(dy), "dx": float(dx_p if valid_p else 0.0),
                "resp": round(resp, 3), "match": round(score_m, 3),
                "dy_phase": round(dy_p, 2), "dy_match": round(dy_m, 2) if dy_m is not None else None}
    except Exception:
        return None


def grid_frame_sig(frame_bgr):
    """网格页帧签名：(滚动特征 dict, 网格区域缩略图 36x28)。"""
    return grid_scroll_feature(frame_bgr), _region_thumb(frame_bgr, ROLE_GRID["viewport"], (36, 28))


def grid_sig_close(a, b, tol: float = 9.0, max_dy: float = 1.5) -> bool:
    """OCR 提交校验：当前画面与扫描帧内容相近（缩略差 <= tol）且像素位移近似为 0。"""
    if a is None or b is None:
        return False
    if frame_diff(a, b) > tol:
        return False
    est = estimate_scroll_shift(a[0], b[0])
    return est is not None and abs(est["dy"]) <= max_dy


def detail_frame_sig(frame_bgr):
    avs = detect_role_detail_avatars(frame_bgr)
    thumb = _region_thumb(frame_bgr, (100.0, 230.0, 240.0, 1012.0), (16, 36))
    return avs, thumb


def sig_close(a, b, tol: float = 3.5) -> bool:
    """比较两个页面签名是否视为同一稳定画面。

    网格页新签名 (滚动特征 dict, 缩略图)：只比较缩略图差异；
    详情竖列/旧格式 (锚点列表, 缩略图)：锚点位置一致且缩略图差异小。
    """
    if a is None or b is None:
        return False
    sa, ta = a
    sb, tb = b
    if isinstance(sa, dict) or isinstance(sb, dict) or sa is None or sb is None:
        return frame_diff(a, b) <= tol
    if len(sa) != len(sb):
        return False
    for x, y in zip(sa, sb):
        if len(x) != len(y):
            return False
        if any(abs(float(u) - float(v)) > 2.0 for u, v in zip(x, y)):
            return False
    if getattr(ta, "shape", None) != getattr(tb, "shape", None):
        return False
    try:
        return float(np.abs(ta - tb).mean()) <= tol
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# 列表滚动实时跟踪器：帧间相位相关/条带匹配位移累计 + 异常守卫
# --------------------------------------------------------------------------- #

class RoleScrollTracker:
    """角色网格滚动跟踪状态机（纯逻辑，供 RoleScanThread 与单元测试使用）。

    - 正常位移逐帧累计 → 调用方 update_offset 平移旧卡片框；
    - 单帧异常（位移估计不可信/超限/双路不一致）→ hold：不更新累计也不改基线，
      保持上次可信位置；连续异常达到 lost_ticks → lost（隐藏旧框）；
    - 位移≈0 但画面内容突变（缩略差大）→ 立即 lost（旧框已不对应当前内容）；
    - reset(sig) 以新扫描帧为新基线（偏移归零）。
    """

    def __init__(self) -> None:
        self.dy = 0.0
        self.bad = 0
        self.lost = False
        self._prev = None

    def reset(self, sig=None) -> None:
        self.dy = 0.0
        self.bad = 0
        self.lost = False
        self._prev = sig

    def _fail(self):
        self.bad += 1
        if self.bad >= int(GRID_SCROLL["lost_ticks"]):
            self.lost = True
            return "lost", None, None
        return "hold", None, None

    def update(self, sig) -> tuple[str, Optional[float], Optional[float]]:
        """输入当前帧签名；返回 (状态, 累计位移 dy, 本帧步进 step)。

        状态："ok"（可更新偏移；step=0 表示静止）、"hold"（单帧异常保持）、
        "lost"（旧框失效）。
        """
        if self.lost:
            return "lost", None, None
        if sig is None or sig[0] is None:
            return self._fail()
        if self._prev is None:
            self._prev = sig
            return "ok", self.dy, 0.0
        prev = self._prev
        est = estimate_scroll_shift(prev[0], sig[0])
        diff = frame_diff(prev, sig)
        if est is None:
            if diff > float(GRID_SCROLL["thumb_change"]):
                self.lost = True
                return "lost", None, None
            return self._fail()
        step = float(est["dy"])
        if abs(step) < float(GRID_SCROLL["min_dy"]):
            if diff > float(GRID_SCROLL["thumb_change"]):
                self.lost = True
                return "lost", None, None
            self.bad = 0
            self._prev = sig
            return "ok", self.dy, 0.0
        self.dy += step
        self.bad = 0
        self._prev = sig
        return "ok", self.dy, step


# --------------------------------------------------------------------------- #
# 共享扫描状态
# --------------------------------------------------------------------------- #

class RoleScanState:
    """当前角色界面页（grid/detail）、最新识别的角色卡片与实时滚动偏移（线程安全）。

    - cards 保存的是「上次 OCR 扫描帧」中的 bbox；滚动时扫描线程通过 RoleScrollTracker
      （帧间相位相关 + 条带模板匹配位移估计）计算累计偏移并调用 update_offset →
      snapshot 返回平移后的 bbox，让画框随列表滚动实时移动（不等重新 OCR 完成）；
    - 滚动到与旧卡片完全无重叠（或无重叠且画面内容已变）时 update_offset(None)
      标记偏移失效，snapshot 返回空列表（隐藏旧框），等新一次扫描完成；
    - 新扫描完成 set_cards 时偏移归零并记录画面版本。
    """

    def __init__(self) -> None:
        import threading
        self._lock = threading.Lock()
        self.active_page = ""   # 由主窗口根据 TrackerState.role_page 设置：""/"grid"/"detail"
        self.page = ""          # 已扫描完成数据的页面
        self._cards: list[dict] = []
        self._offset = 0.0
        self._lost = False
        self._version = 0
        self.scans = 0

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def set_active_page(self, page: str) -> None:
        page = page if page in ("grid", "detail") else ""
        with self._lock:
            if page == self.active_page:
                return
            self.active_page = page
            self.page = ""
            self._cards = []
            self._offset = 0.0
            self._lost = False
            self._version += 1

    def set_cards(self, page: str, cards: list[dict], anchors=None) -> bool:
        with self._lock:
            if page != self.active_page:
                return False
            self.page = page
            self._cards = [dict(c) for c in cards]
            self._offset = 0.0
            self._lost = False
            self._version += 1
            self.scans += 1
            return True

    def update_offset(self, page: str, dy: Optional[float]) -> None:
        """更新滚动偏移（参考 px，累计值）；None 表示旧卡片与画面失去对应 → 隐藏旧框。

        一旦进入 lost（隐藏旧框），在 set_cards 提交新扫描结果或换页前保持隐藏，
        不会用后续估算值重新显示可能内容已不匹配的旧框。
        """
        with self._lock:
            if page != self.active_page or self.page != page:
                return
            if self._lost:
                return
            if dy is None:
                self._lost = True
                self._offset = 0.0
                self._version += 1
                return
            try:
                val = round(float(dy), 1)
            except Exception:
                return
            if abs(val - self._offset) >= 0.4:
                self._offset = val
                self._version += 1

    def snapshot(self, page: Optional[str] = None) -> tuple[str, list[dict], int]:
        with self._lock:
            pg = page if page is not None else self.page
            cards: list[dict] = []
            if pg and self.page == pg and self._cards and not self._lost:
                off = self._offset
                for c in self._cards:
                    cc = dict(c)
                    if off:
                        try:
                            b = cc.get("bbox")
                            if b and len(b) == 4:
                                cc["bbox"] = (b[0], round(float(b[1]) + off, 1),
                                              b[2], round(float(b[3]) + off, 1))
                        except Exception:
                            pass
                    cards.append(cc)
            return pg, cards, self._version

    def clear(self) -> None:
        with self._lock:
            self.active_page = ""
            self.page = ""
            self._cards = []
            self._offset = 0.0
            self._lost = False
            self._version += 1


ROLE_SCAN = RoleScanState()
