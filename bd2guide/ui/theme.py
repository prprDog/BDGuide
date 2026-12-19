"""界面配色与 QSS。"""
from __future__ import annotations

BG = "#0e141f"
PANEL = "#151e2d"
PANEL_2 = "#1a2537"
PANEL_3 = "#202d43"
BORDER = "#2a3a54"
TEXT = "#e9eef6"
MUTED = "#8ea2bc"
DIM = "#5f7390"
ACCENT = "#f2b350"
GREEN = "#4fd69c"
TEAL = "#4fc9d8"
YELLOW = "#f2c94c"
RED = "#f27a7a"
BLUE = "#6aaef5"
PURPLE = "#b392ff"

ACTION_COLORS = {
    "skills": "#f2994a",
    "damage": "#8ea2bc",
    "repel": "#4fc9d8",
    "dead": "#e06c75",
}

QSS = f"""
* {{
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    color: {TEXT};
    outline: none;
}}
QWidget#root {{
    background-color: {BG};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QWidget#titleBar {{
    background-color: {PANEL};
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    border-bottom: 1px solid {BORDER};
}}
QLabel#appTitle {{
    font-size: 13px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#appSub {{
    font-size: 10px;
    color: {DIM};
}}
QPushButton#iconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 7px;
    font-size: 11px;
    color: {MUTED};
}}
QPushButton#iconBtn:hover {{
    background-color: {PANEL_3};
    color: {TEXT};
}}
QPushButton#iconBtn:checked {{
    background-color: #3a2f17;
    color: {ACCENT};
    border: 1px solid #6b5326;
}}
QPushButton#iconBtn:disabled {{
    color: {DIM};
}}
QLabel#statusBar {{
    background-color: {PANEL};
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
    color: {MUTED};
}}
QWidget#bannerBar {{
    background-color: #3a3015;
    border-bottom: 1px solid #6b5326;
}}
QLabel#bannerText {{
    color: #ffd67a;
    font-size: 12px;
    padding: 4px 0px;
}}
QPushButton#bannerBtn {{
    background-color: {ACCENT};
    color: #201607;
    font-size: 11px;
    font-weight: 700;
    border: none;
    border-radius: 5px;
    padding: 4px 10px;
}}
QPushButton#bannerBtn:hover {{
    background-color: #ffc66a;
}}
QWidget#seasonWarn {{
    background-color: #3a2a12;
    border-bottom: 1px solid #6b5326;
}}
QLabel#seasonWarnText {{
    color: #ffcf8a;
    font-size: 11px;
    padding: 4px 12px;
}}
QWidget#selectorBar {{
    background-color: {BG};
    border-bottom: 1px solid {BORDER};
}}
QComboBox#stageCombo {{
    background-color: {PANEL_2};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
    min-height: 22px;
}}
QComboBox#stageCombo:hover {{
    border: 1px solid {ACCENT};
}}
QComboBox#stageCombo::drop-down {{
    border: none;
    width: 18px;
}}
QComboBox#stageCombo QAbstractItemView {{
    background-color: {PANEL_2};
    border: 1px solid {BORDER};
    selection-background-color: {PANEL_3};
    selection-color: {ACCENT};
    outline: none;
}}
QPushButton#turnBtn {{
    background-color: {PANEL_2};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    color: {MUTED};
}}
QPushButton#turnBtn:hover {{
    border: 1px solid {ACCENT};
    color: {TEXT};
}}
QPushButton#turnBtn:checked {{
    background-color: {ACCENT};
    border: 1px solid {ACCENT};
    color: #201607;
    font-weight: 700;
}}
QScrollArea#contentScroll {{
    background-color: transparent;
    border: none;
}}
QWidget#content {{
    background-color: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px 2px 2px 0px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    border-radius: 3px;
    min-height: 30px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    height: 0px;
}}
QLabel#cardTitle {{
    font-size: 19px;
    font-weight: 800;
    color: {TEXT};
}}
QLabel#cardSub {{
    font-size: 11px;
    color: {MUTED};
}}
QLabel#flagChip {{
    background-color: #3a2f17;
    color: {ACCENT};
    border: 1px solid #6b5326;
    border-radius: 5px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#sectionLabel {{
    font-size: 12px;
    font-weight: 700;
    color: {MUTED};
    padding-top: 4px;
}}
QLabel#orderLabel {{
    font-size: 13px;
    color: {TEXT};
}}
QFrame#hintCard {{
    background-color: {PANEL_2};
    border-left: 3px solid {ACCENT};
    border-radius: 5px;
}}
QLabel#hintText {{
    font-size: 13px;
    color: {TEXT};
}}
QLabel#burstChip {{
    background-color: #4a2f16;
    color: #ffbe6b;
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 12px;
    font-weight: 700;
}}
QLabel#spChip {{
    background-color: #173a44;
    color: #7fe0ee;
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 12px;
    font-weight: 600;
}}
QLabel#emptyHint {{
    font-size: 12px;
    color: {DIM};
}}
QLabel#notesLabel {{
    font-size: 12px;
    color: {MUTED};
}}
QFrame#notesBox {{
    background-color: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QPushButton#linkBtn {{
    background-color: transparent;
    border: none;
    color: {BLUE};
    font-size: 12px;
    padding: 2px 0px;
    text-align: left;
}}
QPushButton#linkBtn:hover {{
    color: #9cc8ff;
    text-decoration: underline;
}}
QLabel#footerLabel {{
    font-size: 10px;
    color: {DIM};
}}
QLabel#placeholder {{
    font-size: 13px;
    color: {MUTED};
}}
QLabel#orderBadge {{
    background-color: {ACCENT};
    color: #231707;
    border-radius: 11px;
    font-size: 12px;
    font-weight: 800;
}}
QFrame#orderRow {{
    background-color: #141d2c;
    border: 1px solid #22324b;
    border-radius: 6px;
}}
QFrame#burstChipBox {{
    background-color: #4a2f16;
    border-radius: 4px;
}}
QLabel#chipBurstText {{
    color: #ffbe6b;
    font-size: 12px;
    font-weight: 700;
}}
QFrame#spChipBox {{
    background-color: #173a44;
    border-radius: 4px;
}}
QLabel#chipSpText {{
    color: #7fe0ee;
    font-size: 12px;
    font-weight: 600;
}}
QLabel#stripArrow {{
    color: #6f86a6;
    font-size: 16px;
    font-weight: 700;
}}
QFrame#legendBox {{
    background-color: #121a27;
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#legendText {{
    color: {MUTED};
    font-size: 11px;
}}
"""
