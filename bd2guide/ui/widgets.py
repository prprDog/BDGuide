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
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..model import RoundInfo, action_label
from . import theme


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
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(self.COL_GUTTER + self.ROWS * self.CELL_H
                              + (self.ROWS - 1) * self.GAP + 4)

    def set_round(self, round_info: Optional[RoundInfo]) -> None:
        self._round = round_info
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
                self._paint_cell(p, rect, cell)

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

    def __init__(self, hint, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("hintCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 7, 8, 7)
        lay.setSpacing(5)

        text = QLabel(hint.text)
        text.setObjectName("hintText")
        text.setWordWrap(True)
        lay.addWidget(text)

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
