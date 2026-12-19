"""图例模式用到的图像资源：本地图标缓存（QPixmap）与自绘矢量图标。

注意：这里的函数会创建 QPixmap，只能在 QGuiApplication 创建之后、GUI 线程内调用。
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

from .. import icons as icon_files
from . import theme

# --------------------------------------------------------------------------- #
# 本地图标缓存
# --------------------------------------------------------------------------- #

class IconStore:
    """按 URL 懒加载 data/icons/ 下已下载的图标；不缓存“缺失”状态（下载完成后自动生效）。"""

    def __init__(self) -> None:
        self._cache: dict[str, QPixmap] = {}

    def pixmap(self, url: str) -> Optional[QPixmap]:
        if not url:
            return None
        key = icon_files.icon_key(url)
        pm = self._cache.get(key)
        if pm is not None:
            return None if pm.isNull() else pm
        path = icon_files.icon_path(url)
        if not path.exists():
            return None
        pm = QPixmap(str(path))
        if pm.isNull():
            return None
        self._cache[key] = pm
        return pm


ICONS = IconStore()

_NAME_COLORS = ["#3d6fa8", "#8a5cc7", "#b06a3b", "#3e8f7a", "#a84f6b", "#5f7bb8", "#9a7a36"]


def _name_color(name: str) -> str:
    if not name:
        return "#33465f"
    return _NAME_COLORS[sum(ord(ch) for ch in name) % len(_NAME_COLORS)]


def _center_square(src: QPixmap, size: int) -> QPixmap:
    w, h = src.width(), src.height()
    side = min(w, h)
    sx, sy = (w - side) // 2, (h - side) // 2
    return src.copy(sx, sy, side, side).scaled(
        size, size,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def rounded_avatar(src: Optional[QPixmap], size: int, radius: int, name: str = "",
                   dim: bool = False) -> QPixmap:
    """圆角方形头像；没有图片时用名字首字 + 底色占位；dim=True 用于阵亡灰显。"""
    size = max(8, int(size))
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)

    if src is not None and not src.isNull():
        p.setClipPath(path)
        if dim:
            p.setOpacity(0.38)
        p.drawPixmap(0, 0, _center_square(src, size))
        p.setOpacity(1.0)
        p.setClipping(False)
        if dim:
            p.fillPath(path, QColor(10, 14, 22, 150))
    else:
        p.fillPath(path, QColor(_name_color(name)))
        if name:
            f = QFont()
            f.setPixelSize(max(8, int(size * 0.46)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#f3f7fd"))
            p.drawText(QRectF(0, 0, size, size), int(Qt.AlignmentFlag.AlignCenter), name[0])

    p.setPen(QPen(QColor("#3b5074"), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), radius, radius)
    p.end()
    return out


# --------------------------------------------------------------------------- #
# 自绘图标
# --------------------------------------------------------------------------- #

_badge_cache: dict[tuple, QPixmap] = {}
_burst_cache: dict[int, QPixmap] = {}
_sp_cache: dict[int, QPixmap] = {}
_action_cache: dict[tuple, QPixmap] = {}

_ACTION_RING = {
    "skills": "#f2994a",
    "damage": "#c3cfdf",
    "repel": "#4fc9d8",
    "dead": "#e06c75",
}
_ACTION_BG = {
    "skills": "#241606",
    "damage": "#141b27",
    "repel": "#0c1c22",
    "dead": "#241114",
}


def order_badge_pixmap(order: int, size: int = 20, color: str = theme.ACCENT) -> QPixmap:
    key = (int(order), int(size), color)
    cached = _badge_cache.get(key)
    if cached is not None:
        return cached
    size = max(12, int(size))
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawEllipse(QRectF(0.5, 0.5, size - 1, size - 1))
    f = QFont()
    f.setPixelSize(int(size * 0.62))
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#231707"))
    p.drawText(QRectF(0, 0, size, size), int(Qt.AlignmentFlag.AlignCenter), str(order))
    p.end()
    _badge_cache[key] = out
    return out


def burst_pixmap(size: int = 16) -> QPixmap:
    """火焰图标（爆发等级）。"""
    size = max(8, int(size))
    cached = _burst_cache.get(size)
    if cached is not None:
        return cached
    s = float(size)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)

    outer = QPainterPath()
    outer.moveTo(s * 0.50, s * 0.96)
    outer.cubicTo(s * 0.12, s * 0.94, s * 0.06, s * 0.58, s * 0.36, s * 0.36)
    outer.cubicTo(s * 0.34, s * 0.52, s * 0.45, s * 0.50, s * 0.50, s * 0.05)
    outer.cubicTo(s * 0.68, s * 0.28, s * 0.96, s * 0.48, s * 0.86, s * 0.76)
    outer.cubicTo(s * 0.80, s * 0.90, s * 0.66, s * 0.96, s * 0.50, s * 0.96)
    p.setBrush(QBrush(QColor("#ff9c3f")))
    p.drawPath(outer)

    inner = QPainterPath()
    inner.moveTo(s * 0.50, s * 0.88)
    inner.cubicTo(s * 0.30, s * 0.86, s * 0.28, s * 0.64, s * 0.44, s * 0.52)
    inner.cubicTo(s * 0.46, s * 0.62, s * 0.54, s * 0.62, s * 0.56, s * 0.42)
    inner.cubicTo(s * 0.70, s * 0.58, s * 0.76, s * 0.72, s * 0.68, s * 0.82)
    inner.cubicTo(s * 0.62, s * 0.88, s * 0.56, s * 0.88, s * 0.50, s * 0.88)
    p.setBrush(QBrush(QColor("#ffe08a")))
    p.drawPath(inner)
    p.end()
    _burst_cache[size] = out
    return out


def sp_pixmap(size: int = 16) -> QPixmap:
    """菱形图标（剩余 SP）。"""
    size = max(8, int(size))
    cached = _sp_cache.get(size)
    if cached is not None:
        return cached
    s = float(size)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    diamond = QPolygonF([
        QPointF(s * 0.5, s * 0.04), QPointF(s * 0.96, s * 0.5),
        QPointF(s * 0.5, s * 0.96), QPointF(s * 0.04, s * 0.5),
    ])
    p.setBrush(QBrush(QColor("#4fc9d8")))
    p.drawPolygon(diamond)
    inner = QPolygonF([
        QPointF(s * 0.5, s * 0.26), QPointF(s * 0.74, s * 0.5),
        QPointF(s * 0.5, s * 0.74), QPointF(s * 0.26, s * 0.5),
    ])
    p.setBrush(QBrush(QColor("#0c1c22")))
    p.drawPolygon(inner)
    p.end()
    _sp_cache[size] = out
    return out


def _draw_sword(p: QPainter, s: float, color: str) -> None:
    c = s / 2.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    blade = QPolygonF([
        QPointF(c, c - 0.52 * s),
        QPointF(c + 0.10 * s, c - 0.33 * s),
        QPointF(c + 0.10 * s, c + 0.14 * s),
        QPointF(c - 0.10 * s, c + 0.14 * s),
        QPointF(c - 0.10 * s, c - 0.33 * s),
    ])
    p.drawPolygon(blade)
    p.drawRoundedRect(QRectF(c - 0.23 * s, c + 0.13 * s, 0.46 * s, 0.085 * s), 2, 2)
    p.drawRoundedRect(QRectF(c - 0.055 * s, c + 0.21 * s, 0.11 * s, 0.20 * s), 2, 2)
    p.drawEllipse(QRectF(c - 0.07 * s, c + 0.36 * s, 0.14 * s, 0.14 * s))


def _draw_skull(p: QPainter, s: float, color: str, dark: str) -> None:
    c = s / 2.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawEllipse(QRectF(c - 0.27 * s, c - 0.34 * s, 0.54 * s, 0.52 * s))
    p.drawRoundedRect(QRectF(c - 0.16 * s, c + 0.06 * s, 0.32 * s, 0.26 * s), 0.06 * s, 0.06 * s)
    p.setBrush(QBrush(QColor(dark)))
    p.drawEllipse(QRectF(c - 0.17 * s, c - 0.14 * s, 0.12 * s, 0.13 * s))
    p.drawEllipse(QRectF(c + 0.05 * s, c - 0.14 * s, 0.12 * s, 0.13 * s))
    p.drawRect(QRectF(c - 0.055 * s, c + 0.04 * s, 0.03 * s, 0.28 * s))
    p.drawRect(QRectF(c + 0.025 * s, c + 0.04 * s, 0.03 * s, 0.28 * s))


def _draw_push_arrow(p: QPainter, s: float, color: str) -> None:
    c = s / 2.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    # 被推的方块
    p.drawRoundedRect(QRectF(0.14 * s, c - 0.16 * s, 0.14 * s, 0.32 * s), 2, 2)
    # 箭头
    p.drawRoundedRect(QRectF(0.32 * s, c - 0.055 * s, 0.26 * s, 0.11 * s), 2, 2)
    head = QPolygonF([
        QPointF(0.84 * s, c), QPointF(0.56 * s, c - 0.22 * s), QPointF(0.56 * s, c + 0.22 * s),
    ])
    p.drawPolygon(head)


def _draw_spark(p: QPainter, s: float, color: str) -> None:
    c = s / 2.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))
    pts = []
    import math
    for i in range(8):
        ang = math.pi / 4 * i - math.pi / 2
        r = 0.56 * s if i % 2 == 0 else 0.16 * s
        pts.append(QPointF(c + r * math.cos(ang), c + r * math.sin(ang)))
    p.drawPolygon(QPolygonF(pts))


def action_pixmap(action_type: str, size: int = 24, skill_icon_url: str = "",
                  repel_url: str = "") -> QPixmap:
    """操作类型圆形徽章：技能（游戏技能图标）/ 普攻（剑）/ 击退（游戏图标或自绘箭头）/ 无法战斗（骷髅）。"""
    at = action_type or "damage"
    key = (at, int(size), skill_icon_url if at == "skills" else "", repel_url if at == "repel" else "")
    cached = _action_cache.get(key)
    if cached is not None:
        return cached
    size = max(14, int(size))
    s = float(size)
    ring = _ACTION_RING.get(at, theme.MUTED)
    bg = _ACTION_BG.get(at, "#141b27")
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    c = s / 2.0
    r = c - 1.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(bg)))
    p.drawEllipse(QRectF(1, 1, s - 2, s - 2))

    # 图标（游戏图片优先，其次自绘）
    src: Optional[QPixmap] = None
    if at == "skills" and skill_icon_url:
        src = ICONS.pixmap(skill_icon_url)
    elif at == "repel" and repel_url:
        src = ICONS.pixmap(repel_url)

    if src is not None and not src.isNull():
        clip = QPainterPath()
        clip.addEllipse(QRectF(2.5, 2.5, s - 5, s - 5))
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(0, 0, _center_square(src, size))
        p.restore()
    elif at == "skills":
        _draw_spark(p, s, ring)
    elif at == "repel":
        _draw_push_arrow(p, s, ring)
    elif at == "dead":
        _draw_skull(p, s, "#e8a0a6", bg)
    else:  # damage / 其它
        _draw_sword(p, s, "#dbe4f0")

    p.setPen(QPen(QColor(ring), 1.4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(1.2, 1.2, s - 2.4, s - 2.4))
    p.end()
    _action_cache[key] = out
    return out
