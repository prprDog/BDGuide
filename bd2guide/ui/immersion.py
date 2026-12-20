"""沉浸模式：覆盖在游戏客户区上的点击穿透透明蒙版层 + 小「退出沉浸」悬浮按钮。"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QWidget

from .. import immersion as imm
from . import theme


def _elide(fm: QFontMetrics, text: str, width: float) -> str:
    if width <= 2:
        return ""
    return fm.elidedText(str(text or ""), Qt.TextElideMode.ElideRight, int(width))


class ImmersionOverlay(QWidget):
    """透明、置顶、点击穿透的蒙版层，覆盖整个游戏客户区（仅负责绘制）。"""

    def __init__(self) -> None:
        super().__init__()
        # 注意：不用 WindowStaysOnTopHint——蒙版层由主窗口用 SetWindowPos 插在游戏窗口正上方
        # 的 z-order 位置，这样其它程序窗口盖住游戏时也会正常盖住蒙版，不会画到别的窗口上。
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setObjectName("immOverlay")
        self.setWindowTitle("BD2 沉浸蒙版")
        self.setStyleSheet("QWidget#immOverlay { background: transparent; }")
        self._payload: Optional[dict] = None

    def set_payload(self, payload: Optional[dict]) -> None:
        self._payload = payload
        self.update()

    # ------------------------------------------------------------------ 绘制

    def paintEvent(self, event) -> None:  # noqa: N802
        payload = self._payload
        if not payload:
            return
        w, h = self.width(), self.height()
        if w < 32 or h < 32:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        sx, sy = w / imm.REF_W, h / imm.REF_H

        # 角色界面（更换角色网格 / 角色详情页）：筛选画框（+ 服装页技能页签的简略标签）
        kind = payload.get("kind") or "planning"
        if kind == "role_grid":
            self._paint_role_frames(p, payload, sx, sy)
            p.end()
            return
        if kind == "role_detail":
            self._paint_role_frames(p, payload, sx, sy)
            cp = payload.get("costume")
            if cp:
                self._paint_costume_hud(p, cp, sx, sy)
            p.end()
            return
        # 角色服装展示页：画简略服饰信息标签面板（不与规划画面蒙版同时出现）
        if kind == "costume":
            self._paint_costume_hud(p, payload, sx, sy)
            p.end()
            return

        # 1) 行动顺序提示列表（左侧竖列正下方的空白区，不遮挡游戏左列任何可交互 UI）
        order_items = payload.get("order") or []
        if order_items:
            self._paint_roster_header(p, sx, sy)
        for i, item in enumerate(order_items):
            self._paint_roster_slot(p, item, i, sx, sy)

        # 2) 战场格子：人物站位蒙版（2D / 3D 使用各自的格子几何；优先用实时跟踪的格点表）
        view = payload.get("view") or "3d"
        lattice = payload.get("lattice")
        if payload.get("grid_ready", True):
            for cell in payload.get("cells") or []:
                self._paint_cell_mask(p, cell, view, sx, sy, lattice)

        # 顶部提示（如攻略未覆盖当前回合）
        notice = payload.get("notice") or ""
        if notice:
            self._paint_notice(p, notice, sx, sy)
        p.end()

    def _paint_roster_header(self, p: QPainter, sx: float, sy: float) -> None:
        x0, y0, x1, y1 = imm.roster_list_header_rect()
        f = QFont(self.font())
        f.setPixelSize(11)
        f.setBold(True)
        rect = QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy)
        text = "行动顺序（建议按此顺序释放/行动）"
        fm = QFontMetrics(f)
        p.setFont(f)
        p.setPen(QColor(8, 12, 20, 230))
        p.drawText(rect.translated(1.0, 1.0),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
        p.setPen(QColor("#ffd67a"))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   _elide(fm, text, rect.width()))

    def _paint_roster_slot(self, p: QPainter, item: dict, i: int, sx: float, sy: float) -> None:
        # --- 紧凑提示行（位于左侧竖列正下方空白区，不遮挡头像/顺序箭头/HP/按钮等游戏 UI）---
        x0, y0, x1, y1 = imm.roster_list_row_rect(i)
        panel = QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy)
        p.setPen(QPen(QColor(242, 179, 80, 150), 1.2))
        p.setBrush(QBrush(QColor(8, 14, 24, 200)))
        p.drawRoundedRect(panel, 8, 8)

        cy = (y0 + y1) / 2.0
        order_num = str(item.get("order", i + 1))

        # --- 序号圆 ---
        ccx, r_small = x0 + 20.0, 12.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(theme.ACCENT)))
        p.drawEllipse(QRectF((ccx - r_small) * sx, (cy - r_small) * sy,
                             2 * r_small * sx, 2 * r_small * sy))
        sf = QFont(self.font())
        sf.setPixelSize(14)
        sf.setBold(True)
        p.setFont(sf)
        p.setPen(QColor("#231707"))
        p.drawText(QRectF((ccx - r_small) * sx, (cy - r_small) * sy,
                          2 * r_small * sx, 2 * r_small * sy),
                   int(Qt.AlignmentFlag.AlignCenter), order_num)

        # --- wiki 头像 ---
        av_pm: Optional[QPixmap] = item.get("avatar_pm")
        av_size = 32.0
        ax = x0 + 40.0
        ay = cy - av_size / 2.0
        if av_pm is not None and not av_pm.isNull():
            p.drawPixmap(QRectF(ax * sx, ay * sy, av_size * sx, av_size * sy),
                         av_pm, QRectF(av_pm.rect()))

        # --- 名字 ---
        nf = QFont(self.font())
        nf.setPixelSize(14)
        nf.setBold(True)
        p.setFont(nf)
        fm = QFontMetrics(nf)
        name = str(item.get("name") or "")
        nx, nw = x0 + 80.0, 84.0
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(nx * sx, (cy - 10) * sy, nw * sx, 20 * sy),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   _elide(fm, name, nw * sx))

        # --- 操作图标 ---
        apm: Optional[QPixmap] = item.get("action_pm")
        ic_size = 22.0
        ix = x0 + 168.0
        iy = cy - ic_size / 2.0
        if apm is not None and not apm.isNull():
            p.drawPixmap(QRectF(ix * sx, iy * sy, ic_size * sx, ic_size * sy),
                         apm, QRectF(apm.rect()))

        # --- 操作文字：彩色操作类型 + 技能名 ---
        tx = x0 + 196.0
        tw = (x1 - 8.0) - tx
        af = QFont(self.font())
        af.setPixelSize(12)
        af.setBold(True)
        p.setFont(af)
        fam = QFontMetrics(af)
        action = str(item.get("action") or "")
        action_color = QColor(theme.ACTION_COLORS.get(item.get("action_type") or "", theme.MUTED))
        p.setPen(action_color)
        p.drawText(QRectF(tx * sx, (cy - 10) * sy, tw * sx, 20 * sy),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   _elide(fam, action, tw * sx))
        aw = fam.horizontalAdvance(action) + 6
        skill = str(item.get("skill") or "")
        if skill and aw < tw - 20:
            mf = QFont(self.font())
            mf.setPixelSize(11)
            p.setFont(mf)
            fmm = QFontMetrics(mf)
            p.setPen(QColor("#c7d6ea"))
            p.drawText(QRectF((tx + aw) * sx, (cy - 10) * sy, (tw - aw) * sx, 20 * sy),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       _elide(fmm, skill, (tw - aw) * sx))

    def _paint_cell_mask(self, p: QPainter, cell: dict, view: str, sx: float, sy: float,
                         lattice: Optional[list] = None) -> None:
        row, col = int(cell.get("row") or 1), int(cell.get("col") or 1)
        if not (1 <= row <= imm.GRID_ROWS and 1 <= col <= imm.GRID_COLS):
            return
        quad_ref = imm.cell_quad(view, row, col, shrink=0.90, lattice=lattice)
        quad = [QPointF(x * sx, y * sy) for x, y in quad_ref]
        cx = sum(pt.x() for pt in quad) / 4.0
        cy = sum(pt.y() for pt in quad) / 4.0
        k = imm.cell_scale(view, row, col, lattice=lattice) * (sx + sy) / 2.0  # 参考单位 → 控件像素

        action_type = cell.get("action_type") or ""
        color = QColor(theme.ACTION_COLORS.get(action_type, theme.ACCENT))
        fill = QColor(color)
        fill.setAlpha(70)
        pen = QColor(color)
        pen.setAlpha(240)
        p.setPen(QPen(pen, max(1.6, 2.6 * k)))
        p.setBrush(QBrush(fill))
        p.drawPolygon(QPolygonF(quad))

        # 头像
        av_pm: Optional[QPixmap] = cell.get("avatar_pm")
        av_size = 38.0 * k
        if av_pm is not None and not av_pm.isNull():
            p.drawPixmap(QRectF(cx - av_size / 2.0, cy - 35.0 * k, av_size, av_size),
                         av_pm, QRectF(av_pm.rect()))

        # 名字（带描边阴影）
        top_w = ((quad[1].x() - quad[0].x()) ** 2 + (quad[1].y() - quad[0].y()) ** 2) ** 0.5
        name = str(cell.get("name") or "")
        nf = QFont(self.font())
        nf.setPixelSize(max(9, int(round(13 * k))))
        nf.setBold(True)
        fm = QFontMetrics(nf)
        name_w = max(24.0, top_w - 8.0 * k)
        name_txt = _elide(fm, name, name_w)
        self._draw_text_shadow(p, nf, QRectF(cx - name_w / 2.0, cy + 2.0 * k, name_w, 16.0 * k),
                               name_txt, "#ffffff", "#08101c")

        # 操作类型文字
        action = str(cell.get("action") or "")
        af = QFont(self.font())
        af.setPixelSize(max(8, int(round(11 * k))))
        af.setBold(True)
        fam = QFontMetrics(af)
        act_txt = _elide(fam, action, max(24.0, top_w - 6.0 * k))
        self._draw_text_shadow(p, af, QRectF(cx - top_w / 2.0, cy + 17.5 * k, top_w, 15.0 * k),
                               act_txt, color.name(), "#08101c")

        # 行动顺序小徽章（贴近格子左上角）
        order = int(cell.get("order") or 0)
        if order:
            bx = quad[0].x() + (cx - quad[0].x()) * 0.30
            by = quad[0].y() + (cy - quad[0].y()) * 0.30
            r_b = max(8.0, 12.0 * k)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(theme.ACCENT)))
            p.drawEllipse(QRectF(bx - r_b, by - r_b, 2 * r_b, 2 * r_b))
            of = QFont(self.font())
            of.setPixelSize(max(9, int(round(13 * k))))
            of.setBold(True)
            p.setFont(of)
            p.setPen(QColor("#231707"))
            p.drawText(QRectF(bx - r_b, by - r_b, 2 * r_b, 2 * r_b),
                       int(Qt.AlignmentFlag.AlignCenter), str(order))

    def _draw_text_shadow(self, p: QPainter, font: QFont, rect: QRectF, text: str,
                          color: str, shadow: str) -> None:
        if not text:
            return
        p.setFont(font)
        p.setPen(QColor(shadow))
        p.drawText(rect.translated(1.2, 1.2), int(Qt.AlignmentFlag.AlignCenter), text)
        p.setPen(QColor(color))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), text)

    def _paint_notice(self, p: QPainter, text: str, sx: float, sy: float) -> None:
        f = QFont(self.font())
        f.setPixelSize(14)
        f.setBold(True)
        fm = QFontMetrics(f)
        tw = min(fm.horizontalAdvance(text) + 40, self.width() - 40)
        th = 34.0
        x = (self.width() - tw) / 2.0
        y = 86.0 * sy
        rect = QRectF(x, y, tw, th * sy)
        p.setPen(QPen(QColor(242, 179, 80, 200), 1.4))
        p.setBrush(QBrush(QColor(8, 14, 24, 224)))
        p.drawRoundedRect(rect, 8, 8)
        p.setFont(f)
        p.setPen(QColor("#ffd67a"))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), _elide(fm, text, tw - 16))

    # ------------------------------------------------------------------ 服装页标签

    def _paint_costume_hud(self, p: QPainter, payload: dict, sx: float, sy: float) -> None:
        """角色服装页右侧空白区的简略服饰信息标签面板（头像 + 角色·服装名 + 彩色信息 chips）。"""
        title = str(payload.get("title") or "")
        rows = payload.get("rows") or []
        if not rows:
            return
        x0 = imm.COSTUME_PANEL["x"]
        w = imm.COSTUME_PANEL["w"]
        scale = max(0.85, min(1.3, (sx + sy) / 2.0))
        pad = 14.0
        header_h = 52.0       # 头像 + 金色小标「服装攻略」+ 角色·服装名
        chip_h = 27.0
        chip_gap = 7.0
        row_gap = 7.0
        inner_w = w - pad * 2.0

        f_chip = QFont(self.font())
        f_chip.setPixelSize(max(9, int(round(13 * scale))))
        f_chip.setBold(True)
        fm_chip = QFontMetrics(f_chip)

        # ---- 先测量流式布局（参考坐标）：每个 chip 宽度按当前字体测量后换算回参考尺度 ----
        placed: list[tuple[float, float, float, dict]] = []
        flow_y = header_h
        for row in rows:
            cx = 0.0
            row_used = False
            for chip in row:
                text = str(chip.get("text") or "")
                if not text:
                    continue
                tw_ref = fm_chip.horizontalAdvance(text) / max(0.5, sx)
                cw = min(inner_w, tw_ref + 18.0)
                if cx > 0.0 and cx + cw > inner_w:
                    flow_y += chip_h + row_gap
                    cx = 0.0
                placed.append((cx, flow_y, cw, chip))
                cx += cw + chip_gap
                row_used = True
            if row_used:
                flow_y += chip_h + row_gap
        total_h = flow_y - row_gap + pad
        # 底边锚定在右栏空白区下沿（强化按钮上方）：技能描述再长也不会被面板遮挡
        y0 = imm.costume_panel_top(total_h)

        # ---- 面板背景（与行动顺序列表同款深色半透明 + 金色描边）----
        panel = QRectF(x0 * sx, y0 * sy, w * sx, total_h * sy)
        p.setPen(QPen(QColor(242, 179, 80, 155), 1.2))
        p.setBrush(QBrush(QColor(8, 14, 24, 208)))
        p.drawRoundedRect(panel, 10, 10)

        # ---- 头部：角色头像 + 小标 + 标题 ----
        av_x, av_y, av_size = x0 + pad, y0 + 11.0, 34.0
        av_pm = payload.get("avatar_pm")
        if isinstance(av_pm, QPixmap) and not av_pm.isNull():
            p.drawPixmap(QRectF(av_x * sx, av_y * sy, av_size * sx, av_size * sy),
                         av_pm, QRectF(av_pm.rect()))
        text_x = av_x + av_size + 10.0
        text_w = max(40.0, (x0 + w - pad) - text_x)
        f_small = QFont(self.font())
        f_small.setPixelSize(max(9, int(round(11 * scale))))
        f_small.setBold(True)
        p.setFont(f_small)
        small_rect = QRectF(text_x * sx, (y0 + 9.0) * sy, text_w * sx, 15.0 * sy)
        p.setPen(QColor(8, 12, 20, 230))
        p.drawText(small_rect.translated(1.0, 1.0),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "服装攻略")
        p.setPen(QColor("#ffd67a"))
        p.drawText(small_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "服装攻略")
        f_title = QFont(self.font())
        f_title.setPixelSize(max(11, int(round(16 * scale))))
        f_title.setBold(True)
        fm_title = QFontMetrics(f_title)
        p.setFont(f_title)
        title_rect = QRectF(text_x * sx, (y0 + 25.0) * sy, text_w * sx, 24.0 * sy)
        title_txt = _elide(fm_title, title, title_rect.width())
        p.setPen(QColor(8, 12, 20, 235))
        p.drawText(title_rect.translated(1.2, 1.2),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title_txt)
        p.setPen(QColor("#f4f8ff"))
        p.drawText(title_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title_txt)

        # ---- 信息 chips ----
        p.setFont(f_chip)
        for cx, cy, cw, chip in placed:
            rect = QRectF((x0 + pad + cx) * sx, (y0 + cy) * sy, cw * sx, chip_h * sy)
            bg = chip.get("bg")
            border = chip.get("border")
            p.setBrush(QBrush(QColor(bg) if bg else QColor(22, 32, 46, 235)))
            if border:
                p.setPen(QPen(QColor(border), 1.2))
            else:
                p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(rect, 6, 6)
            p.setPen(QColor(chip.get("fg") or theme.TEXT))
            txt = _elide(fm_chip, str(chip.get("text") or ""), rect.width() - 10.0)
            p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), txt)


    # ------------------------------------------------------------------ 角色筛选画框

    def _paint_role_frames(self, p: QPainter, payload: dict, sx: float, sy: float) -> None:
        """角色界面筛选画框：命中多项筛选的角色画多层向外错开的彩色圆角描边。"""
        frames = payload.get("frames") or []
        if not frames:
            return
        clip = payload.get("clip")
        clip_rect = None
        if clip and len(clip) == 4:
            clip_rect = QRectF(clip[0] * sx, clip[1] * sy,
                               (clip[2] - clip[0]) * sx, (clip[3] - clip[1]) * sy)
        scale = max(0.85, min(1.3, (sx + sy) / 2.0))
        for item in frames:
            colors = item.get("colors") or []
            bbox = item.get("bbox")
            if not colors or not bbox or len(bbox) != 4:
                continue
            x1, y1, x2, y2 = [float(v) for v in bbox]
            for i, color in enumerate(colors):
                off = 1.5 + i * 4.2  # 第 1 层贴近原框，后续层依次向外错开
                rect = QRectF((x1 - off) * sx, (y1 - off) * sy,
                              (x2 - x1 + 2.0 * off) * sx, (y2 - y1 + 2.0 * off) * sy)
                if clip_rect is not None:
                    rect = rect.intersected(clip_rect)
                    if rect.width() < 4.0 or rect.height() < 4.0:
                        continue
                pen = QPen(QColor(color), max(2.0, 2.8 * scale))
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect, 7.0 * scale, 7.0 * scale)


class ImmersionFilterBar(QWidget):
    """沉浸模式角色界面标题栏上的筛选勾选条（可点击，只占标题栏、不遮挡游戏画面）。

    5 个可切换选项（点击即勾选/取消）：物理(红) / 魔法(蓝) / 输出(橙) / 辅助(绿) / 生命c(紫)。
    """

    H = 28
    PAD = 6
    GAP = 5

    def __init__(self, on_toggle: Callable[[str], None]) -> None:
        super().__init__()
        self._on_toggle = on_toggle
        self._selected: set[str] = set()
        self._rects: list[tuple[str, float, float, float, float]] = []
        # 不置顶：由主窗口插在游戏窗口正上方，其它程序窗口激活时会自然盖住
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("BD2 筛选")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("勾选角色筛选条件：物理 / 魔法 / 输出 / 辅助 / 生命c")
        self._refresh_size()

    @staticmethod
    def _chip_font() -> QFont:
        f = QFont()
        f.setPixelSize(12)
        f.setBold(True)
        return f

    def _layout_chips(self) -> tuple[list[tuple[str, str, str, float, float, float]], float]:
        from ..role_filter import ROLE_FILTER_DEFS
        fm = QFontMetrics(self._chip_font())
        x = float(self.PAD)
        chips: list[tuple[str, str, str, float, float, float]] = []
        for key, label, color in ROLE_FILTER_DEFS:
            w = float(fm.horizontalAdvance(label) + 16)
            chips.append((key, label, color, x, 5.0, w))
            x += w + self.GAP
        return chips, x - self.GAP + self.PAD

    def _refresh_size(self) -> None:
        _chips, total_w = self._layout_chips()
        w, h = int(round(total_w)), self.H
        if self.width() != w or self.height() != h:
            self.setFixedSize(w, h)

    def set_filters(self, selected) -> None:
        sel = set(selected or ())
        if sel != self._selected:
            self._selected = sel
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(QColor(242, 179, 80, 225), 1.4))
        p.setBrush(QBrush(QColor(12, 18, 30, 235)))
        p.drawRoundedRect(rect, 13, 13)
        p.setFont(self._chip_font())
        chips, _total_w = self._layout_chips()
        self._rects = []
        for key, label, color, x, y, w in chips:
            chip = QRectF(x, y, w, 18.0)
            self._rects.append((key, x, y, w, 18.0))
            sel = key in self._selected
            c = QColor(color)
            if sel:
                fill = QColor(c)
                fill.setAlpha(95)
                p.setBrush(QBrush(fill))
                p.setPen(QPen(c, 1.5))
            else:
                p.setBrush(QBrush(QColor(22, 32, 46, 225)))
                p.setPen(QPen(QColor(66, 84, 108, 255), 1.0))
            p.drawRoundedRect(chip, 9.0, 9.0)
            if sel:
                p.setPen(c.lighter(135))
            else:
                p.setPen(QColor("#9fb0c8"))
            p.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), label)
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for key, x, y, w, h in self._rects:
                if x <= pos.x() <= x + w and y <= pos.y() <= y + h:
                    cb = self._on_toggle
                    if cb is not None:
                        cb(key)
                    event.accept()
                    return
        super().mousePressEvent(event)


class ImmersionExitBar(QWidget):
    """沉浸模式下的小悬浮「退出沉浸」按钮（可点击；仅贴在游戏上方，不全局置顶）。"""

    W, H = 108, 28

    def __init__(self, on_exit: Callable[[], None]) -> None:
        super().__init__()
        self._on_exit = on_exit
        # 不置顶：主窗口按 z-order 插在游戏窗口正上方，其它程序窗口可自然遮挡
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.W, self.H)
        self.setWindowTitle("BD2 退出沉浸")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("退出沉浸模式，恢复侧边指南窗口")

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(QColor(242, 179, 80, 225), 1.4))
        p.setBrush(QBrush(QColor(12, 18, 30, 235)))
        p.drawRoundedRect(rect, 13, 13)
        f = QFont(self.font())
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffd67a"))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "✕ 退出沉浸")
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            cb = self._on_exit
            if cb is not None:
                cb()
            event.accept()
            return
        super().mousePressEvent(event)
