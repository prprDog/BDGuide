"""自定义控件：流式布局、摆位棋盘格、要点卡片。"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..model import OrderItem, RoundInfo, action_label
from . import art, theme


class FlowLayout(QLayout):
    """自动换行的流式布局（用于回合按钮）。"""

    def __init__(self, parent: Optional[QWidget] = None, margin: int = 0,
                 h_spacing: int = 6, v_spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list = []
        self._h = h_spacing
        self._v = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        x = rect.x() + m.left()
        y = rect.y() + m.top()
        right = rect.right() - m.right()
        line_h = 0
        for item in self._items:
            hint = item.sizeHint()
            w, h = hint.width(), hint.height()
            if x + w > right + 1 and line_h > 0:
                x = rect.x() + m.left()
                y += line_h + self._v
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += w + self._h
            line_h = max(line_h, h)
        return y + line_h - rect.y() + m.bottom()


def _elide(fm: QFontMetrics, text: str, width: int) -> str:
    if width <= 0:
        return ""
    return fm.elidedText(text, Qt.TextElideMode.ElideRight, width)


class BoardWidget(QWidget):
    """4 列 × 3 行 的摆位网格（与 gamekee 阵容模拟器一致）。"""

    ROWS, COLS = 3, 4
    GAP = 5
    ROW_GUTTER = 10
    COL_GUTTER = 15
    CELL_H = 82

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._round: Optional[RoundInfo] = None
        self._icon_mode = True
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(self.COL_GUTTER + self.ROWS * self.CELL_H
                              + (self.ROWS - 1) * self.GAP + 4)

    def set_round(self, round_info: Optional[RoundInfo]) -> None:
        self._round = round_info
        self.update()

    def set_icon_mode(self, on: bool) -> None:
        on = bool(on)
        if on != self._icon_mode:
            self._icon_mode = on
            self.update()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return False

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(360, self.minimumHeight())

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w = self.width()
        cell_w = (w - self.ROW_GUTTER - (self.COLS - 1) * self.GAP) / self.COLS

        small_font = QFont(self.font())
        small_font.setPixelSize(9)
        p.setFont(small_font)
        p.setPen(QPen(QColor(theme.DIM)))
        # 列号
        for c in range(self.COLS):
            x = self.ROW_GUTTER + c * (cell_w + self.GAP)
            p.drawText(QRectF(x, 0, cell_w, self.COL_GUTTER - 1),
                       int(Qt.AlignmentFlag.AlignCenter), str(c + 1))
        # 行号
        for r in range(self.ROWS):
            y = self.COL_GUTTER + r * (self.CELL_H + self.GAP)
            p.drawText(QRectF(0, y, self.ROW_GUTTER - 2, self.CELL_H),
                       int(Qt.AlignmentFlag.AlignCenter), str(r + 1))

        cell_map = {}
        if self._round is not None:
            for c in self._round.cells:
                cell_map[(c.row, c.col)] = c

        for r in range(self.ROWS):
            for c in range(self.COLS):
                x = self.ROW_GUTTER + c * (cell_w + self.GAP)
                y = self.COL_GUTTER + r * (self.CELL_H + self.GAP)
                rect = QRectF(x, y, cell_w, self.CELL_H)
                cell = cell_map.get((r + 1, c + 1))
                if cell is None or cell.kind == "empty":
                    p.setPen(QPen(QColor(theme.BORDER), 1, Qt.PenStyle.DashLine))
                    p.setBrush(QBrush(QColor("#121a27")))
                    p.drawRoundedRect(rect, 6, 6)
                    continue
                if self._icon_mode:
                    self._paint_cell_icon(p, rect, cell)
                else:
                    self._paint_cell(p, rect, cell)

    def _paint_cell_icon(self, p: QPainter, rect: QRectF, cell) -> None:
        """图例模式：头像 + 行动顺序角标 + 操作图标角标 + 名字。"""
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        dead = cell.action_type == "dead"
        p.setPen(QPen(QColor("#3a4f72"), 1))
        p.setBrush(QBrush(QColor("#1a2539")))
        p.drawRoundedRect(rect, 7, 7)

        # 头像（居中偏上）
        av = int(min(w - 8, 52))
        ax = x + (w - av) / 2.0
        ay = y + 3.0
        src = art.ICONS.pixmap(cell.avatar_url)
        p.drawPixmap(int(round(ax)), int(round(ay)),
                     art.rounded_avatar(src, av, 9, cell.name, dim=dead))

        # 名字（底部居中，自动缩字号）
        name_w = max(10, int(w - 6))
        size = 11
        nf = QFont(self.font())
        while size > 8:
            nf.setPixelSize(size)
            nf.setBold(True)
            if QFontMetrics(nf).horizontalAdvance(cell.name) <= name_w:
                break
            size -= 1
        nf.setPixelSize(size)
        nf.setBold(True)
        p.setFont(nf)
        fm = QFontMetrics(nf)
        p.setPen(QPen(QColor(theme.DIM if dead else theme.TEXT)))
        p.drawText(QRectF(x + 3, y + h - 17, w - 6, 14),
                   int(Qt.AlignmentFlag.AlignCenter),
                   _elide(fm, cell.name, name_w))

        # 操作类型徽章（头像右下角）
        badge_size = 24 if w >= 86 else 22
        badge = art.action_pixmap(cell.action_type, badge_size,
                                  cell.skill_icon_url, cell.repel_url)
        bx = ax + av - badge_size + 6
        by = ay + av - badge_size + 6
        bx = min(bx, x + w - badge_size - 1)
        by = max(y + 1, min(by, y + h - badge_size - 1))
        p.drawPixmap(int(round(bx)), int(round(by)), badge)

        # 行动顺序徽章（左上角）
        if cell.order:
            ob = art.order_badge_pixmap(cell.order, 18)
            p.drawPixmap(int(round(x + 1)), int(round(y + 1)), ob)

    def _paint_cell(self, p: QPainter, rect: QRectF, cell) -> None:
        # 底板
        p.setPen(QPen(QColor("#3a4f72"), 1))
        p.setBrush(QBrush(QColor("#1d2a40")))
        p.drawRoundedRect(rect, 7, 7)

        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        pad = 4

        # 角色名（自动缩小字号以尽量显示全名）
        name_w = int(w - pad * 2 - 9)
        size = 12
        name_font = QFont(self.font())
        while size > 8:
            name_font.setPixelSize(size)
            name_font.setBold(True)
            if QFontMetrics(name_font).horizontalAdvance(cell.name) <= name_w:
                break
            size -= 1
        name_font.setPixelSize(size)
        name_font.setBold(True)
        p.setFont(name_font)
        fm = QFontMetrics(name_font)
        p.setPen(QPen(QColor(theme.TEXT)))
        p.drawText(QRectF(x + pad, y + 3, w - pad * 2, 16),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   _elide(fm, cell.name, int(w - pad * 2)))

        # 行动顺序小圆徽章（右上角）
        if cell.order:
            r_badge = 7.0
            cx, cy = x + w - 8, y + 8
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(theme.ACCENT)))
            p.drawEllipse(QRectF(cx - r_badge, cy - r_badge, r_badge * 2, r_badge * 2))
            bf = QFont(self.font())
            bf.setPixelSize(9)
            bf.setBold(True)
            p.setFont(bf)
            p.setPen(QPen(QColor("#231707")))
            p.drawText(QRectF(cx - r_badge, cy - r_badge, r_badge * 2, r_badge * 2),
                       int(Qt.AlignmentFlag.AlignCenter), str(cell.order))

        # 第二行：召唤物 / 服装名
        sub_font = QFont(self.font())
        sub_font.setPixelSize(9)
        p.setFont(sub_font)
        fm2 = QFontMetrics(sub_font)
        line2 = "召唤物" if cell.kind == "pet" else (cell.skin or cell.skill or "")
        p.setPen(QPen(QColor("#f0c27a" if cell.kind != "pet" else "#b392ff")))
        p.drawText(QRectF(x + pad, y + 19, w - pad * 2, 12),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   _elide(fm2, line2, int(w - pad * 2)))

        # 第三行：技能名
        if cell.skill:
            p.setPen(QPen(QColor("#a9bdd8")))
            p.drawText(QRectF(x + pad, y + 32, w - pad * 2, 12),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       _elide(fm2, "技·" + cell.skill, int(w - pad * 2)))

        # 底部行动类型胶囊
        label = action_label(cell.action_type)
        if label:
            color = theme.ACTION_COLORS.get(cell.action_type, theme.MUTED)
            pf = QFont(self.font())
            pf.setPixelSize(9)
            pf.setBold(True)
            p.setFont(pf)
            fmp = QFontMetrics(pf)
            tw = min(int(fmp.horizontalAdvance(label)) + 9, int(w - pad * 2))
            th = 15
            pr = QRectF(x + pad, y + h - th - 4, tw, th)
            chip = QColor(color)
            chip.setAlpha(48)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(chip))
            p.drawRoundedRect(pr, 4, 4)
            p.setPen(QPen(QColor(color)))
            p.drawText(pr, int(Qt.AlignmentFlag.AlignCenter),
                       _elide(fmp, label, max(10, int(w - pad * 2 - 4))))


class HintCard(QFrame):
    """一条按回合的要点（原文 + 结构化爆发/SP 提示）。"""

    def __init__(self, hint, parent: Optional[QWidget] = None, *,
                 icon_mode: bool = False, round_info: Optional[RoundInfo] = None) -> None:
        super().__init__(parent)
        self.setObjectName("hintCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 7, 8, 7)
        lay.setSpacing(5)

        text = QLabel(hint.text)
        text.setObjectName("hintText")
        text.setWordWrap(True)
        lay.addWidget(text)

        avatar_by_name: dict[str, str] = {}
        if round_info is not None:
            for item in round_info.order:
                avatar_by_name.setdefault(item.name, item.avatar_url)

        if icon_mode:
            boxes: list[QWidget] = []
            for b in hint.bursts:
                who = b.who or b.who_alias
                pos = f"（{b.position}号位）" if b.position else ""
                level = f"Lv.{b.level}" if b.level is not None else ""
                box = QFrame()
                box.setObjectName("burstChipBox")
                bl = QHBoxLayout(box)
                bl.setContentsMargins(6, 2, 8, 2)
                bl.setSpacing(4)
                ic = QLabel()
                ic.setPixmap(art.burst_pixmap(14))
                ic.setFixedSize(14, 16)
                ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                bl.addWidget(ic)
                if level:
                    lv = QLabel(level)
                    lv.setObjectName("chipBurstText")
                    bl.addWidget(lv)
                if b.who:
                    av_url = avatar_by_name.get(b.who, "")
                    av = QLabel()
                    av.setPixmap(art.rounded_avatar(art.ICONS.pixmap(av_url), 18, 5, b.who))
                    av.setFixedSize(18, 18)
                    bl.addWidget(av)
                name_lbl = QLabel(f"{who}{pos}")
                name_lbl.setObjectName("chipBurstText")
                bl.addWidget(name_lbl)
                boxes.append(box)
            if hint.sp_left is not None:
                box = QFrame()
                box.setObjectName("spChipBox")
                bl = QHBoxLayout(box)
                bl.setContentsMargins(6, 2, 8, 2)
                bl.setSpacing(4)
                ic = QLabel()
                ic.setPixmap(art.sp_pixmap(14))
                ic.setFixedSize(14, 16)
                ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                bl.addWidget(ic)
                sp_lbl = QLabel(f"剩余 SP {hint.sp_left}")
                sp_lbl.setObjectName("chipSpText")
                bl.addWidget(sp_lbl)
                boxes.append(box)
            if boxes:
                flow_host = QWidget()
                flow = FlowLayout(flow_host, margin=0, h_spacing=6, v_spacing=5)
                sp = flow_host.sizePolicy()
                sp.setHeightForWidth(True)
                flow_host.setSizePolicy(sp)
                for box in boxes:
                    flow.addWidget(box)
                lay.addWidget(flow_host)
            return

        chips: list[QLabel] = []
        for b in hint.bursts:
            who = b.who or b.who_alias
            pos = f"（{b.position}号位）" if b.position else ""
            level = f"{b.level} 级" if b.level is not None else ""
            chip = QLabel(f"爆发 {level} ｜ {who}{pos}")
            chip.setObjectName("burstChip")
            chips.append(chip)
        if hint.sp_left is not None:
            chip = QLabel(f"剩余 SP {hint.sp_left}")
            chip.setObjectName("spChip")
            chips.append(chip)
        if chips:
            row = QHBoxLayout()
            row.setSpacing(6)
            row.setContentsMargins(0, 0, 0, 0)
            for chip in chips:
                row.addWidget(chip)
            row.addStretch(1)
            lay.addLayout(row)


class ActionChip(QWidget):
    """横向行动条里的单个角色：头像 + 行动顺序角标 + 操作图标 + 名字 + 操作简称。"""

    W, H = 60, 80

    def __init__(self, item: OrderItem, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setFixedSize(self.W, self.H)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        it = self.item
        dead = it.action_type == "dead"
        av = 44
        ax, ay = (self.W - av) // 2, 0
        p.drawPixmap(ax, ay, art.rounded_avatar(art.ICONS.pixmap(it.avatar_url), av, 10, it.name, dim=dead))
        # 操作徽章
        badge = art.action_pixmap(it.action_type, 24, it.skill_icon_url, it.repel_url)
        p.drawPixmap(ax + av - 18, ay + av - 18, badge)
        # 行动顺序
        ob = art.order_badge_pixmap(it.order, 18)
        p.drawPixmap(ax - 3, ay - 3, ob)
        # 名字
        name_w = self.W - 2
        size = 11
        nf = QFont(self.font())
        while size > 8:
            nf.setPixelSize(size)
            nf.setBold(True)
            if QFontMetrics(nf).horizontalAdvance(it.name) <= name_w:
                break
            size -= 1
        nf.setPixelSize(size)
        nf.setBold(True)
        p.setFont(nf)
        fm = QFontMetrics(nf)
        p.setPen(QPen(QColor(theme.DIM if dead else theme.TEXT)))
        p.drawText(QRectF(0, 46, self.W, 15), int(Qt.AlignmentFlag.AlignCenter),
                   _elide(fm, it.name, name_w))
        # 操作简称
        label = action_label(it.action_type)
        lf = QFont(self.font())
        lf.setPixelSize(9)
        lf.setBold(True)
        p.setFont(lf)
        color = theme.ACTION_COLORS.get(it.action_type, theme.MUTED)
        p.setPen(QPen(QColor(color)))
        p.drawText(QRectF(0, 62, self.W, 14), int(Qt.AlignmentFlag.AlignCenter),
                   _elide(QFontMetrics(lf), label, name_w))


class OrderRow(QFrame):
    """图例模式下的行动顺序明细行：号位 + 头像 + 操作图标 + 名字/技能/坐标。"""

    def __init__(self, item: OrderItem, cell=None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("orderRow")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 5, 8, 5)
        lay.setSpacing(7)

        badge = QLabel(str(item.order))
        badge.setObjectName("orderBadge")
        badge.setFixedSize(22, 22)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

        dead = item.action_type == "dead"
        av = QLabel()
        av.setFixedSize(34, 34)
        av.setPixmap(art.rounded_avatar(art.ICONS.pixmap(item.avatar_url), 34, 8, item.name, dim=dead))
        lay.addWidget(av, 0, Qt.AlignmentFlag.AlignVCenter)

        act = QLabel()
        act.setFixedSize(26, 26)
        act.setPixmap(art.action_pixmap(item.action_type, 26, item.skill_icon_url, item.repel_url))
        lay.addWidget(act, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        color = theme.ACTION_COLORS.get(item.action_type, theme.MUTED)
        line1 = (
            f"<span style='color:{theme.TEXT}; font-size:13px; font-weight:700;'>{_html(item.name)}</span>&nbsp;"
            f"<span style='color:{color}; font-size:12px; font-weight:700;'>{_html(action_label(item.action_type))}</span>"
        )
        if item.skill:
            line1 += f"<span style='color:#a9bdd8; font-size:12px;'> · {_html(item.skill)}</span>"
        l1 = QLabel(line1)
        l1.setObjectName("orderLabel")
        l1.setWordWrap(True)
        l1.setTextFormat(Qt.TextFormat.RichText)
        col.addWidget(l1)

        meta = []
        if cell is not None:
            meta.append(f"坐标 第{cell.row}行·第{cell.col}列")
        if item.kind == "pet":
            meta.append("召唤物")
        elif item.skin:
            meta.append(f"服装「{item.skin}」")
        if cell is not None and cell.sp > 0:
            meta.append(f"SP {cell.sp}")
        if cell is not None and cell.cd > 0:
            meta.append(f"CD {cell.cd}")
        l2 = QLabel(f"<span style='color:{theme.MUTED}; font-size:11px;'>{_html(' ｜ '.join(meta))}</span>")
        l2.setObjectName("orderLabel")
        l2.setWordWrap(True)
        l2.setTextFormat(Qt.TextFormat.RichText)
        col.addWidget(l2)
        lay.addLayout(col, 1)


def _html(text) -> str:
    import html
    return html.escape(str(text or ""))


class CollapsibleSection(QFrame):
    """可折叠区块：标题行（带 收起/展开 按钮）+ 内容容器（body_lay 往里面加控件）。"""

    def __init__(self, title: str, expanded: bool = True,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.expanded = bool(expanded)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(4)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("sectionLabel")
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.toggle_btn = QPushButton("收起")
        self.toggle_btn.setObjectName("linkBtn")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self.toggle)
        head.addWidget(self.toggle_btn)
        lay.addLayout(head)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(5)
        lay.addWidget(self.body)
        self._apply()

    def _apply(self) -> None:
        self.body.setVisible(self.expanded)
        self.toggle_btn.setText("收起" if self.expanded else "展开")

    def toggle(self) -> None:
        self.set_expanded(not self.expanded)

    def set_expanded(self, on: bool) -> None:
        self.expanded = bool(on)
        self._apply()
