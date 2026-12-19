"""主窗口：挂载在游戏窗口旁的战术教材指南面板。"""
from __future__ import annotations

import datetime as _dt
import json
import threading
import time
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, QUrl, Signal, QThread
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import gamekee, icons as icon_files, store
from ..model import Guide, RoundInfo, Stage
from ..recognition import window as W
from ..recognition.detector import Detector
from ..recognition.tracker import Tracker, TrackerState
from . import art, render, theme
from .widgets import ActionChip, BoardWidget, FlowLayout, HintCard, OrderRow


def _enable_hfw(w: QWidget) -> None:
    """让 QVBoxLayout 里的流式布局宿主按 heightForWidth 正确计算高度。"""
    sp = w.sizePolicy()
    sp.setHeightForWidth(True)
    w.setSizePolicy(sp)

UI_STATE_FILE = store.DATA_DIR / "ui_state.json"


# --------------------------------------------------------------------------- #
# 后台线程
# --------------------------------------------------------------------------- #

class TrackerThread(QThread):
    """轮询游戏窗口：截图 → 单帧检测 → 状态平滑 → 发信号。"""

    state_changed = Signal(object)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def _sleep(self, sec: float) -> None:
        end = time.time() + sec
        while time.time() < end and not self._stop.is_set():
            time.sleep(0.04)

    def run(self) -> None:  # noqa: D401
        try:
            W.set_dpi_aware()
            detector = Detector()
            tracker = Tracker()
            while not self._stop.is_set():
                info = W.find_game_window()
                if info is None:
                    self.state_changed.emit(tracker.reset_for_no_window())
                    self._sleep(0.8)
                    continue
                img = W.capture_client(info.hwnd)
                if img is None:
                    self.state_changed.emit(tracker.reset_for_no_window())
                    self._sleep(0.6)
                    continue
                frame = cv2.cvtColor(np.ascontiguousarray(np.asarray(img)), cv2.COLOR_RGB2BGR)
                det = detector.detect(frame)
                st = tracker.update(det)
                self.state_changed.emit(st)
                self._sleep(0.10)
        except Exception as exc:  # noqa: BLE001
            print("TrackerThread stopped with error:", exc)


class RefreshThread(QThread):
    """检查/抓取最新攻略并写入本地缓存。"""

    progress = Signal(str)
    finished_guide = Signal(object)  # Guide 或 None（无变化）
    failed = Signal(str)

    def __init__(self, cached: Optional[Guide], full: bool,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.cached = cached
        self.full = full

    def run(self) -> None:  # noqa: D401
        try:
            if self.cached is not None and not self.full:
                try:
                    sess = gamekee._make_session()
                    changed = gamekee.detail_changed(
                        sess, self.cached.content_id,
                        self.cached.updated_at, self.cached.version,
                    )
                except Exception:
                    changed = None
                if changed is None:
                    self.finished_guide.emit(None)
                    return
            aliases = store.load_aliases()
            guide, raw = gamekee.fetch_guide(aliases=aliases, progress=self.progress.emit, with_raw=True)
            store.save_guide(guide)
            if raw is not None:
                store.save_raw(raw)
            self.finished_guide.emit(guide)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


# --------------------------------------------------------------------------- #
# 主窗口
# --------------------------------------------------------------------------- #

class GuideWindow(QWidget):
    WIDTH_PREF = 420
    WIDTH_MIN = 330
    HEIGHT = 850

    def __init__(self, guide: Optional[Guide]) -> None:
        super().__init__()
        self.guide: Optional[Guide] = guide
        self.state = TrackerState(phase="no_window")
        self.manual = False
        self.display_stage: Optional[int] = None
        self.display_turn: Optional[int] = None
        self.pinned = True
        self.docked = True
        self.icon_mode = True  # 图例（图像）模式；False 为文字模式
        self._legend_open = True
        self._icon_thread = None
        self._pending_icon_urls: list[str] = []
        self._dock_side = ""
        self._hidden_for_minimize = False
        self._drag_offset: Optional[QPoint] = None
        self._fetching = False
        self._refresh_error = ""
        self._refresh_thread: Optional[RefreshThread] = None
        self._tracker_thread: Optional[TrackerThread] = None
        self._first_dock = True

        self._load_ui_state()

        flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        if self.pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("root")
        self.setStyleSheet(theme.QSS)
        self.setWindowTitle("BD2 战术指南")
        self.resize(self.WIDTH_PREF, self.HEIGHT)

        self._build_ui()
        self._update_mode_btn()
        if self.guide is not None:
            self._apply_guide(self.guide, initial=True)

        # 后台：识别线程
        self._tracker_thread = TrackerThread(self)
        self._tracker_thread.state_changed.connect(self._on_tracker_state)
        self._tracker_thread.start()

        # 后台：启动时检查攻略更新
        self._start_refresh(full=False)

        # 停靠定时器
        self._dock_timer = QTimer(self)
        self._dock_timer.timeout.connect(self._tick_dock)
        self._dock_timer.start(120)
        if not self.docked and self._free_pos is not None:
            self.move(*self._free_pos)

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- 标题栏 ----
        self.title_bar = QWidget()
        self.title_bar.setObjectName("titleBar")
        self.title_bar.setFixedHeight(40)
        tl = QHBoxLayout(self.title_bar)
        tl.setContentsMargins(12, 0, 6, 0)
        tl.setSpacing(4)
        dot = QLabel("◆")
        dot.setStyleSheet(f"color:{theme.ACCENT}; font-size:12px;")
        title = QLabel("BD2 战术指南")
        title.setObjectName("appTitle")
        tl.addWidget(dot)
        tl.addWidget(title)
        tl.addStretch(1)

        self.mode_btn = QPushButton("图例")
        self.mode_btn.setObjectName("iconBtn")
        self.mode_btn.setCheckable(True)
        self.mode_btn.setChecked(self.icon_mode)
        self.mode_btn.setToolTip("图例（图像）模式：头像 + 操作图标；点击切换为文字模式")
        self.mode_btn.clicked.connect(self._on_mode_clicked)
        tl.addWidget(self.mode_btn)

        self.pin_btn = QPushButton("置顶")
        self.pin_btn.setObjectName("iconBtn")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self.pinned)
        self.pin_btn.setToolTip("窗口始终显示在游戏上方")
        self.pin_btn.clicked.connect(self._on_pin_clicked)

        self.dock_btn = QPushButton("解除吸附")
        self.dock_btn.setObjectName("iconBtn")
        self.dock_btn.setToolTip("吸附在游戏窗口旁边 / 解除后可自由摆放")
        self.dock_btn.clicked.connect(self._on_dock_clicked)

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("iconBtn")
        self.refresh_btn.setToolTip("立即从 gamekee 重新抓取最新攻略")
        self.refresh_btn.clicked.connect(lambda: self._start_refresh(full=True))

        tl.addWidget(self.pin_btn)
        tl.addWidget(self.dock_btn)
        tl.addWidget(self.refresh_btn)
        root.addWidget(self.title_bar)

        for w in (self.title_bar, dot, title):
            w.installEventFilter(self)

        # ---- 状态栏 ----
        self.status_label = QLabel("○ 启动中…")
        self.status_label.setObjectName("statusBar")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        # ---- 手动模式提示条 ----
        self.manual_bar = QWidget()
        self.manual_bar.setObjectName("bannerBar")
        ml = QHBoxLayout(self.manual_bar)
        ml.setContentsMargins(12, 5, 8, 5)
        ml.setSpacing(8)
        self.manual_text = QLabel("✋ 手动模式 · 已暂停自动跟随")
        self.manual_text.setObjectName("bannerText")
        ml.addWidget(self.manual_text, 1)
        self.resume_btn = QPushButton("恢复自动跟随")
        self.resume_btn.setObjectName("bannerBtn")
        self.resume_btn.clicked.connect(self._on_resume_clicked)
        ml.addWidget(self.resume_btn, 0)
        self.manual_bar.setVisible(False)
        root.addWidget(self.manual_bar)

        # ---- 赛季提示条 ----
        self.season_bar = QWidget()
        self.season_bar.setObjectName("seasonWarn")
        sl = QHBoxLayout(self.season_bar)
        sl.setContentsMargins(0, 0, 0, 0)
        self.season_label = QLabel("")
        self.season_label.setObjectName("seasonWarnText")
        self.season_label.setWordWrap(True)
        sl.addWidget(self.season_label)
        self.season_bar.setVisible(False)
        root.addWidget(self.season_bar)

        # ---- 关卡 / 回合选择 ----
        selector = QWidget()
        selector.setObjectName("selectorBar")
        sel_lay = QVBoxLayout(selector)
        sel_lay.setContentsMargins(12, 8, 12, 8)
        sel_lay.setSpacing(6)

        self.stage_combo = QComboBox()
        self.stage_combo.setObjectName("stageCombo")
        self.stage_combo.currentIndexChanged.connect(self._on_stage_combo_changed)
        sel_lay.addWidget(self.stage_combo)

        self.turn_host = QWidget()
        self.turn_flow = FlowLayout(self.turn_host, margin=0, h_spacing=6, v_spacing=6)
        _enable_hfw(self.turn_host)
        sel_lay.addWidget(self.turn_host)
        root.addWidget(selector)

        # ---- 可滚动内容 ----
        self.scroll = QScrollArea()
        self.scroll.setObjectName("contentScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setObjectName("content")
        cl = QVBoxLayout(self.content)
        cl.setContentsMargins(9, 9, 9, 10)
        cl.setSpacing(6)
        cl.setAlignment(Qt.AlignmentFlag.AlignTop)

        # 卡片头
        self.card_title = QLabel("")
        self.card_title.setObjectName("cardTitle")
        self.card_title.setWordWrap(True)
        cl.addWidget(self.card_title)

        self.flags_host = QWidget()
        self.flags_lay = FlowLayout(self.flags_host, margin=0, h_spacing=5, v_spacing=4)
        _enable_hfw(self.flags_host)
        cl.addWidget(self.flags_host)

        self.card_sub = QLabel("")
        self.card_sub.setObjectName("cardSub")
        self.card_sub.setWordWrap(True)
        cl.addWidget(self.card_sub)

        # 棋盘
        self.board = BoardWidget()
        cl.addWidget(self.board)

        # 行动顺序
        self.order_title = QLabel("行动顺序（N 号位）")
        self.order_title.setObjectName("sectionLabel")
        cl.addWidget(self.order_title)
        self.order_host = QWidget()
        self.order_lay = QVBoxLayout(self.order_host)
        self.order_lay.setContentsMargins(0, 0, 0, 0)
        self.order_lay.setSpacing(2)
        cl.addWidget(self.order_host)

        # 概览（无回合时）
        self.overview_title = QLabel("各回合行动顺序一览")
        self.overview_title.setObjectName("sectionLabel")
        cl.addWidget(self.overview_title)
        self.overview_label = QLabel("")
        self.overview_label.setObjectName("orderLabel")
        self.overview_label.setWordWrap(True)
        self.overview_label.setTextFormat(Qt.TextFormat.RichText)
        cl.addWidget(self.overview_label)

        # 本回合要点
        self.hints_title = QLabel("本回合要点")
        self.hints_title.setObjectName("sectionLabel")
        cl.addWidget(self.hints_title)
        self.hints_host = QWidget()
        self.hints_lay = QVBoxLayout(self.hints_host)
        self.hints_lay.setContentsMargins(0, 0, 0, 0)
        self.hints_lay.setSpacing(6)
        cl.addWidget(self.hints_host)

        # 关卡备注
        self.notes_title = QLabel("关卡备注 / 作者留言")
        self.notes_title.setObjectName("sectionLabel")
        cl.addWidget(self.notes_title)
        self.notes_box = QFrame()
        self.notes_box.setObjectName("notesBox")
        nb = QVBoxLayout(self.notes_box)
        nb.setContentsMargins(10, 8, 10, 8)
        self.notes_label = QLabel("")
        self.notes_label.setObjectName("notesLabel")
        self.notes_label.setWordWrap(True)
        self.notes_label.setTextFormat(Qt.TextFormat.RichText)
        nb.addWidget(self.notes_label)
        cl.addWidget(self.notes_box)

        # 图例说明（仅图例模式 + 回合卡片时显示）
        self.legend_box = QFrame()
        self.legend_box.setObjectName("legendBox")
        lg = QVBoxLayout(self.legend_box)
        lg.setContentsMargins(8, 5, 8, 6)
        lg.setSpacing(4)
        lh = QHBoxLayout()
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(4)
        self.legend_title = QLabel("图例说明")
        self.legend_title.setObjectName("sectionLabel")
        lh.addWidget(self.legend_title)
        lh.addStretch(1)
        self.legend_toggle = QPushButton("收起")
        self.legend_toggle.setObjectName("linkBtn")
        self.legend_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.legend_toggle.clicked.connect(self._on_legend_toggle)
        lh.addWidget(self.legend_toggle)
        lg.addLayout(lh)
        self.legend_content = QWidget()
        self.legend_flow = FlowLayout(self.legend_content, margin=0, h_spacing=10, v_spacing=4)
        _enable_hfw(self.legend_content)
        lg.addWidget(self.legend_content)
        self.legend_box.setVisible(False)
        cl.addWidget(self.legend_box)

        # 占位说明
        self.placeholder = QLabel("")
        self.placeholder.setObjectName("placeholder")
        self.placeholder.setWordWrap(True)
        self.placeholder.setTextFormat(Qt.TextFormat.RichText)
        cl.addWidget(self.placeholder)

        # 底部
        foot = QHBoxLayout()
        self.link_btn = QPushButton("查看 gamekee 原帖 ↗")
        self.link_btn.setObjectName("linkBtn")
        self.link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link_btn.clicked.connect(self._open_source_url)
        foot.addWidget(self.link_btn)
        foot.addStretch(1)
        cl.addLayout(foot)
        self.footer_label = QLabel("")
        self.footer_label.setObjectName("footerLabel")
        self.footer_label.setWordWrap(True)
        cl.addWidget(self.footer_label)
        cl.addStretch(1)

        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

    # ------------------------------------------------------------ 数据 → UI

    def _apply_guide(self, guide: Guide, initial: bool = False) -> None:
        self.guide = guide
        if (self.display_stage is None or guide.stage(self.display_stage) is None):
            first = guide.stages[0]
            self.display_stage = first.index
            self.display_turn = first.rounds[0].turn if first.rounds else None
        else:
            stage = guide.stage(self.display_stage)
            if self.display_turn is not None and stage is not None \
                    and stage.round_for_turn(self.display_turn) is None:
                self.display_turn = None
        self._refresh_error = ""
        self._ensure_icons(icon_files.collect_urls(guide))
        self._build_legend_items()
        self._rebuild_stage_combo()
        self._rebuild_turn_buttons()
        self._refresh_card()
        self._update_season_bar()
        self._update_status()

    def _current_stage(self) -> Optional[Stage]:
        if self.guide is None or self.display_stage is None:
            return None
        return self.guide.stage(self.display_stage)

    def _rebuild_stage_combo(self) -> None:
        self.stage_combo.blockSignals(True)
        self.stage_combo.clear()
        if self.guide is not None:
            for s in self.guide.stages:
                self.stage_combo.addItem(f"第 {s.index} 关 · {s.name}", s.index)
            idx = self.stage_combo.findData(self.display_stage)
            if idx >= 0:
                self.stage_combo.setCurrentIndex(idx)
        self.stage_combo.blockSignals(False)

    @staticmethod
    def _drop_layout_widgets(lay) -> None:
        """立即移除布局里的控件（先脱离父子关系，避免 deleteLater 生效前残影重叠）。"""
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _rebuild_turn_buttons(self) -> None:
        self._drop_layout_widgets(self.turn_flow)
        stage = self._current_stage()
        if stage is None or not stage.rounds:
            self.turn_host.setVisible(False)
            return
        self.turn_host.setVisible(True)
        for r in stage.rounds:
            btn = QPushButton(f"回合 {r.turn}")
            btn.setObjectName("turnBtn")
            btn.setCheckable(True)
            btn.setChecked(self.display_turn == r.turn)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, t=r.turn: self._on_turn_clicked(t))
            self.turn_flow.addWidget(btn)
        self.turn_flow.invalidate()
        self.turn_host.updateGeometry()

    def _clear_flags(self) -> None:
        self._drop_layout_widgets(self.flags_lay)

    def _add_flag(self, text: str) -> None:
        chip = QLabel(text)
        chip.setObjectName("flagChip")
        self.flags_lay.addWidget(chip)

    def _clear_hints(self) -> None:
        self._drop_layout_widgets(self.hints_lay)

    def _clear_order(self) -> None:
        self._drop_layout_widgets(self.order_lay)

    def _set_turn_widgets_visible(self, visible: bool) -> None:
        for w in (self.board, self.order_title, self.order_host,
                  self.hints_title, self.hints_host):
            w.setVisible(visible)

    def _set_overview_widgets_visible(self, visible: bool) -> None:
        for w in (self.overview_title, self.overview_label):
            w.setVisible(visible)

    def _set_placeholder(self, text: str) -> None:
        self.placeholder.setText(text)
        self.placeholder.setVisible(bool(text))

    # ------------------------------------------------------- 图例（图像）模式

    def _fill_order_section(self, rnd: RoundInfo) -> None:
        if self.icon_mode:
            if not rnd.order:
                lbl = QLabel(f"<span style='color:{theme.DIM}; font-size:12px;'>本回合没有行动数据</span>")
                lbl.setObjectName("orderLabel")
                lbl.setTextFormat(Qt.TextFormat.RichText)
                self.order_lay.addWidget(lbl)
                return
            # 横向行动条：①头像→②头像→③头像
            strip = QWidget()
            flow = FlowLayout(strip, margin=0, h_spacing=2, v_spacing=4)
            _enable_hfw(strip)
            for i, item in enumerate(rnd.order):
                if i:
                    arrow = QLabel("→")
                    arrow.setObjectName("stripArrow")
                    arrow.setFixedHeight(ActionChip.H)
                    arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    flow.addWidget(arrow)
                flow.addWidget(ActionChip(item))
            self.order_lay.addWidget(strip)
            # 精简图文明细行
            cell_by_order = {c.order: c for c in rnd.cells if c.kind != "empty" and c.order}
            for item in rnd.order:
                self.order_lay.addWidget(OrderRow(item, cell_by_order.get(item.order)))
        else:
            for item_html in render.build_order_items(rnd):
                lbl = QLabel(item_html)
                lbl.setObjectName("orderLabel")
                lbl.setWordWrap(True)
                lbl.setTextFormat(Qt.TextFormat.RichText)
                self.order_lay.addWidget(lbl)

    def _icon_samples(self) -> dict[str, str]:
        out = {"avatar": "", "skill": "", "repel": ""}
        if self.guide is None:
            return out
        for st in self.guide.stages:
            for r in st.rounds:
                for o in r.order:
                    if not out["avatar"] and o.avatar_url:
                        out["avatar"] = o.avatar_url
                    if not out["skill"] and o.skill_icon_url:
                        out["skill"] = o.skill_icon_url
                    if not out["repel"] and o.repel_url:
                        out["repel"] = o.repel_url
                    if all(out.values()):
                        return out
        return out

    def _build_legend_items(self) -> None:
        self._drop_layout_widgets(self.legend_flow)
        samples = self._icon_samples()
        items = [
            (art.rounded_avatar(art.ICONS.pixmap(samples["avatar"]), 20, 5, "角"), "头像 = 角色"),
            (art.action_pixmap("skills", 22, samples["skill"], ""), "技能图标 = 施放技能"),
            (art.action_pixmap("damage", 22), "剑 = 普通攻击"),
            (art.action_pixmap("repel", 22, "", samples["repel"]), "箭头 = 击退"),
            (art.action_pixmap("dead", 22), "骷髅 = 无法战斗"),
            (art.order_badge_pixmap(1, 20), "数字 = 行动顺序号位"),
            (art.burst_pixmap(16), "火焰 = 爆发等级"),
            (art.sp_pixmap(16), "菱形 = 剩余 SP"),
        ]
        for pix, text in items:
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(4)
            ic = QLabel()
            ic.setPixmap(pix)
            ic.setFixedSize(22, 22)
            ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            h.addWidget(ic)
            lbl = QLabel(text)
            lbl.setObjectName("legendText")
            h.addWidget(lbl)
            self.legend_flow.addWidget(w)
        self.legend_flow.invalidate()
        self.legend_content.updateGeometry()

    def _update_legend_visibility(self, show_for_round: bool) -> None:
        vis = bool(show_for_round and self.icon_mode and self.guide is not None)
        self.legend_box.setVisible(vis)
        self.legend_content.setVisible(self._legend_open)
        self.legend_toggle.setText("收起" if self._legend_open else "展开")

    def _on_legend_toggle(self) -> None:
        self._legend_open = not self._legend_open
        self.legend_content.setVisible(self._legend_open)
        self.legend_toggle.setText("收起" if self._legend_open else "展开")
        self._save_ui_state()

    def _on_mode_clicked(self, checked: bool) -> None:
        self.icon_mode = bool(checked)
        self._update_mode_btn()
        self.board.set_icon_mode(self.icon_mode)
        self._refresh_card()
        self._save_ui_state()

    def _update_mode_btn(self) -> None:
        self.mode_btn.setChecked(self.icon_mode)
        if self.icon_mode:
            self.mode_btn.setToolTip("当前：图例（图像）模式 · 点击切换为文字模式")
        else:
            self.mode_btn.setToolTip("当前：文字模式 · 点击切换为图例（图像）模式")

    # ---- 图标后台下载 ----
    def _ensure_icons(self, urls: list[str]) -> None:
        missing = icon_files.missing_urls(urls)
        for u in missing:
            if u not in self._pending_icon_urls:
                self._pending_icon_urls.append(u)
        self._start_icon_thread()

    def _start_icon_thread(self) -> None:
        if self._icon_thread is not None and self._icon_thread.isRunning():
            return
        if not self._pending_icon_urls:
            return
        batch = self._pending_icon_urls
        self._pending_icon_urls = []
        th = icon_files.IconDownloadThread(batch, parent=self)
        th.icons_changed.connect(self._on_icons_changed)
        th.finished_batch.connect(self._on_icons_batch_done)
        self._icon_thread = th
        th.start()

    def _on_icons_changed(self) -> None:
        self.board.update()
        if self.guide is None:
            return
        self._build_legend_items()
        self._refresh_card()

    def _on_icons_batch_done(self, ok: int, fail: int) -> None:
        self._start_icon_thread()

    def _refresh_card(self) -> None:
        self._clear_flags()
        self._clear_hints()
        self._clear_order()
        self._set_placeholder("")

        guide = self.guide
        stage = self._current_stage()

        if guide is None:
            self.card_title.setText("尚未加载攻略")
            self.card_sub.setText("")
            self.board.set_round(None)
            self._set_turn_widgets_visible(False)
            self._set_overview_widgets_visible(False)
            self.notes_title.setVisible(False)
            self.notes_box.setVisible(False)
            self.legend_box.setVisible(False)
            self.link_btn.setVisible(False)
            self.footer_label.setText("")
            return

        if stage is None:
            self.card_title.setText("未选择关卡")
            self.card_sub.setText("")
            self.board.set_round(None)
            self._set_turn_widgets_visible(False)
            self._set_overview_widgets_visible(False)
            self.notes_title.setVisible(False)
            self.notes_box.setVisible(False)
            self.legend_box.setVisible(False)
            self._set_placeholder("请选择关卡")
            self.link_btn.setVisible(True)
            self.footer_label.setText(self._footer_text())
            return

        # 关卡标记
        for flag in stage.flags:
            self._add_flag(flag)

        rnd: Optional[RoundInfo] = None
        if self.display_turn is not None:
            rnd = stage.round_for_turn(self.display_turn)

        if rnd is None:
            # ---- 关卡概览 ----
            self.card_title.setText(f"第 {stage.index} 关")
            self.card_sub.setText(
                f"{stage.name} ｜ 共 {len(stage.rounds)} 个我方回合"
                f"（回合 {' / '.join(str(r.turn) for r in stage.rounds)}）"
            )
            self._set_turn_widgets_visible(False)
            self._set_overview_widgets_visible(True)
            self.overview_label.setText(render.build_overview_html(stage))
            msg = ""
            if self.display_turn is not None:
                msg = (f"<span style='color:{theme.YELLOW};'>攻略未覆盖回合 {self.display_turn} "
                       f"（本关攻略到回合 {stage.rounds[-1].turn if stage.rounds else '?'}）。</span>")
            self._set_placeholder(msg)
        else:
            # ---- 回合卡片 ----
            self.card_title.setText(f"第 {stage.index} 关 · 回合 {rnd.turn}")
            sub_parts = [stage.name, f"共 {len(stage.rounds)} 回合"]
            if stage.sp_total or stage.sp_round_add:
                sub_parts.append(f"初始 SP {stage.sp_total} · 每回合回复 {stage.sp_round_add}")
            self.card_sub.setText(" ｜ ".join(sub_parts))
            if rnd.extra_add:
                self._add_flag(f"额外 +{rnd.extra_add} SP")
            self._set_overview_widgets_visible(False)
            self._set_turn_widgets_visible(True)
            self.board.set_icon_mode(self.icon_mode)
            self.board.set_round(rnd)
            self._fill_order_section(rnd)
            if rnd.hints:
                for hint in rnd.hints:
                    self.hints_lay.addWidget(HintCard(hint, icon_mode=self.icon_mode, round_info=rnd))
            else:
                empty = QLabel("本回合无额外注释（按上方摆位与行动顺序出招即可）")
                empty.setObjectName("emptyHint")
                empty.setWordWrap(True)
                self.hints_lay.addWidget(empty)

        notes_html = render.build_notes_html(stage, rnd.remark if rnd is not None else "")
        if notes_html:
            self.notes_title.setVisible(True)
            self.notes_box.setVisible(True)
            self.notes_label.setText(notes_html)
        else:
            self.notes_title.setVisible(False)
            self.notes_box.setVisible(False)

        self._update_legend_visibility(rnd is not None)
        self.link_btn.setVisible(True)
        self.footer_label.setText(self._footer_text())

    def _footer_text(self) -> str:
        if self.guide is None:
            return ""
        parts = []
        if self.guide.updated_at:
            try:
                ts = _dt.datetime.fromtimestamp(self.guide.updated_at).strftime("%m-%d %H:%M")
                parts.append(f"攻略更新 {ts}")
            except Exception:
                pass
        if self.guide.season.title:
            parts.append(self.guide.season.title.replace("攻略", "").strip())
        return " · ".join(parts)

    # ---------------------------------------------------------- 状态与提示

    def _on_tracker_state(self, st: TrackerState) -> None:
        self.state = st
        self._update_status()
        self._update_season_bar()
        if self.guide is None:
            return

        if st.entered_tactics and self.manual:
            self._set_manual(False, resync=False)

        if self.manual:
            return

        if st.phase == "planning" and st.turn is not None and st.stage is not None:
            if self.guide.stage(st.stage) is None:
                return
            if self.display_stage != st.stage or self.display_turn != st.turn:
                self.display_stage = st.stage
                self.display_turn = st.turn
                self._rebuild_stage_combo()
                self._rebuild_turn_buttons()
                self._refresh_card()
        elif st.phase in ("stage_list", "stage_popup") and st.stage is not None:
            if self.guide.stage(st.stage) is None:
                return
            if self.display_stage != st.stage or self.display_turn is not None:
                self.display_stage = st.stage
                self.display_turn = None
                self._rebuild_stage_combo()
                self._rebuild_turn_buttons()
                self._refresh_card()
        # battle / not_in_tactics / no_window：保持当前卡片不变

    def _live_status(self) -> tuple[str, str]:
        st = self.state
        if self._fetching:
            return ("◌ 正在获取最新攻略…", theme.ACCENT)
        if self.guide is None:
            return ("○ 尚未加载攻略", theme.MUTED)
        phase = st.phase
        if phase == "no_window":
            return ("○ 等待游戏窗口…", theme.DIM)
        if phase == "not_in_tactics":
            return ("○ 未在战术教材页面", theme.MUTED)
        if phase == "stage_list":
            return ("● 已进入战术教材 · 关卡列表", theme.TEAL)
        if phase == "stage_popup":
            return (f"● 已识别关卡 · 第 {st.stage} 关", theme.TEAL)
        if phase == "battle":
            extra = f" · 第 {st.stage} 关" if st.stage else ""
            return (f"◐ 战斗中{extra} · 下一回合规划时自动跟随", theme.YELLOW)
        if phase == "planning":
            turn = st.turn if st.turn is not None else st.last_turn
            if st.stage is None:
                return (f"◐ 已识别回合 {turn} · 关卡未知（在关卡列表点一下目标关卡即可）", theme.YELLOW)
            return (f"● 已跟随 · 第 {st.stage} 关 · 回合 {turn}", theme.GREEN)
        return ("○ 未在战术教材页面", theme.MUTED)

    def _update_status(self) -> None:
        text, color = self._live_status()
        if self.manual and not self._fetching:
            text = f"✋ 手动模式 ｜ {text}"
            color = theme.YELLOW
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color:{color};")

    def _update_season_bar(self) -> None:
        msgs: list[str] = []
        if self._refresh_error:
            msgs.append(f"攻略刷新失败：{self._refresh_error}（继续使用本地缓存）")
        if self.guide is not None:
            season = self.guide.season
            if not season.covers():
                msgs.append(f"攻略赛季日期（{season.date_text or '未知'}）未覆盖今天，可能不是当前赛季")
            elif self.state.game_period_days is not None and season.days_left() is not None:
                expected = season.days_left()
                game_days = self.state.game_period_days
                if abs(game_days - expected) > 2:
                    msgs.append(
                        f"游戏内活动还剩 {game_days} 天，与攻略赛季日期（约剩 {expected} 天）不一致，"
                        "可能攻略尚未更新到当前赛季"
                    )
        if msgs:
            self.season_label.setText("⚠ " + "；".join(msgs))
            self.season_bar.setVisible(True)
        else:
            self.season_bar.setVisible(False)

    # ------------------------------------------------------ 手动选择与交互

    def _sync_controls(self) -> None:
        self._rebuild_stage_combo()
        self._rebuild_turn_buttons()
        self._refresh_card()

    def _set_manual(self, on: bool, *, resync: bool = True) -> None:
        self.manual = on
        self.manual_bar.setVisible(on)
        self._update_status()
        if not on and resync:
            self._resync_from_tracker()

    def _resync_from_tracker(self) -> None:
        if self.guide is None:
            return
        st = self.state
        changed = False
        if st.stage is not None and self.guide.stage(st.stage) is not None:
            if self.display_stage != st.stage:
                self.display_stage = st.stage
                changed = True
        if st.phase == "planning" and st.turn is not None and st.stage is not None \
                and self.guide.stage(st.stage) is not None:
            if self.display_turn != st.turn:
                self.display_turn = st.turn
                changed = True
        elif st.phase in ("stage_list", "stage_popup") and st.stage is not None:
            if self.display_turn is not None:
                self.display_turn = None
                changed = True
        if changed:
            self._sync_controls()

    def _on_stage_combo_changed(self, _index: int) -> None:
        data = self.stage_combo.currentData()
        if data is None:
            return
        self.display_stage = int(data)
        self.display_turn = None
        self._set_manual(True, resync=False)
        self._rebuild_turn_buttons()
        self._refresh_card()

    def _on_turn_clicked(self, turn: int) -> None:
        self.display_turn = turn
        self._set_manual(True, resync=False)
        self._rebuild_turn_buttons()
        self._refresh_card()

    def _on_resume_clicked(self) -> None:
        self._set_manual(False, resync=True)

    def _open_source_url(self) -> None:
        if self.guide is not None and self.guide.url:
            QDesktopServices.openUrl(QUrl(self.guide.url))

    # ------------------------------------------------------------ 攻略刷新

    def _start_refresh(self, full: bool) -> None:
        if self._fetching:
            return
        self._fetching = True
        self._refresh_error = ""
        self.refresh_btn.setEnabled(False)
        self._update_status()
        th = RefreshThread(self.guide, full=full, parent=self)
        th.progress.connect(self._on_refresh_progress)
        th.finished_guide.connect(self._on_refresh_done)
        th.failed.connect(self._on_refresh_failed)
        self._refresh_thread = th
        th.start()

    def _on_refresh_progress(self, msg: str) -> None:
        if self._fetching:
            self.status_label.setText(f"◌ {msg}")
            self.status_label.setStyleSheet(f"color:{theme.ACCENT};")

    def _on_refresh_done(self, guide) -> None:
        self._fetching = False
        self.refresh_btn.setEnabled(True)
        self._refresh_error = ""
        if guide is not None:
            self._apply_guide(guide)
        else:
            self._update_status()
            self._update_season_bar()

    def _on_refresh_failed(self, msg: str) -> None:
        self._fetching = False
        self.refresh_btn.setEnabled(True)
        self._refresh_error = msg
        self._update_status()
        self._update_season_bar()

    # ------------------------------------------------------ 窗口吸附/置顶/拖动

    def _load_ui_state(self) -> None:
        self._free_pos: Optional[tuple[int, int]] = None
        try:
            data = json.loads(UI_STATE_FILE.read_text(encoding="utf-8"))
            self.pinned = bool(data.get("pinned", True))
            self.docked = bool(data.get("docked", True))
            self.icon_mode = bool(data.get("icon_mode", True))
            self._legend_open = bool(data.get("legend_open", True))
            if data.get("x") is not None and data.get("y") is not None:
                self._free_pos = (int(data["x"]), int(data["y"]))
        except Exception:
            pass

    def _save_ui_state(self) -> None:
        try:
            store.DATA_DIR.mkdir(parents=True, exist_ok=True)
            data = {
                "pinned": bool(self.pinned),
                "docked": bool(self.docked),
                "icon_mode": bool(self.icon_mode),
                "legend_open": bool(self._legend_open),
                "x": int(self.x()) if not self.docked else None,
                "y": int(self.y()) if not self.docked else None,
            }
            UI_STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def _on_pin_clicked(self, checked: bool) -> None:
        self.pinned = bool(checked)
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.pinned)
        if visible:
            self.show()
        self._save_ui_state()

    def _on_dock_clicked(self) -> None:
        self.docked = not self.docked
        if self.docked:
            self._hidden_for_minimize = False
            self._dock_side = ""
        self._update_dock_btn()
        self._save_ui_state()
        if self.docked:
            self._tick_dock(force=True)

    def _update_dock_btn(self) -> None:
        self.dock_btn.setText("解除吸附" if self.docked else "吸附游戏")

    def _tick_dock(self, force: bool = False) -> None:
        if not self.docked:
            return
        info = W.find_game_window()
        if info is None:
            return
        if info.minimized:
            if self.isVisible():
                self.hide()
                self._hidden_for_minimize = True
            return
        if self._hidden_for_minimize or not self.isVisible():
            self.show()
            self._hidden_for_minimize = False

        center = QPoint(info.win_left + info.win_width // 2, info.win_top + info.win_height // 2)
        screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        gap = 6
        pref_w = self.WIDTH_PREF
        min_w = self.WIDTH_MIN
        right_space = avail.right() + 1 - (info.win_right + gap)
        left_space = (info.win_left - gap) - avail.left()

        if right_space >= pref_w:
            side, target_w, target_x = "right", pref_w, info.win_right + gap
        elif left_space >= min_w:
            side = "left"
            target_w = max(min_w, min(pref_w, left_space))
            target_x = info.win_left - gap - target_w
            if target_x < avail.left():
                target_x = avail.left()
        elif right_space >= min_w:
            side = "right"
            target_w = max(min_w, min(pref_w, right_space))
            target_x = info.win_right + gap
        else:
            side, target_w, target_x = "left", pref_w, avail.left()

        target_h = min(self.HEIGHT, avail.height())
        target_y = max(avail.top(), min(info.win_top, avail.bottom() + 1 - target_h))

        size_changed = force or self.width() != target_w or self.height() != target_h or self._dock_side != side
        if size_changed:
            self._dock_side = side
            self.resize(target_w, target_h)
        if self.x() != target_x or self.y() != target_y:
            self.move(target_x, target_y)
        self._first_dock = False

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        et = event.type()
        if obj in (self.title_bar,) or getattr(obj, "objectName", lambda: "")() in ("appTitle",) \
                or (isinstance(obj, QLabel) and obj.parent() is self.title_bar):
            if et == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                if self.docked:
                    self.docked = False
                    self._dock_side = ""
                    self._update_dock_btn()
                return True
            if et == QEvent.Type.MouseMove and self._drag_offset is not None \
                    and (event.buttons() & Qt.MouseButton.LeftButton):
                self.move(event.globalPosition().toPoint() - self._drag_offset)
                return True
            if et == QEvent.Type.MouseButtonRelease and self._drag_offset is not None:
                self._drag_offset = None
                self._save_ui_state()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------- 退出清理

    def closeEvent(self, event) -> None:  # noqa: N802
        self._dock_timer.stop()
        if self._tracker_thread is not None:
            self._tracker_thread.stop()
            self._tracker_thread.wait(2000)
        if self._refresh_thread is not None and self._refresh_thread.isRunning():
            self._refresh_thread.wait(800)
        if self._icon_thread is not None and self._icon_thread.isRunning():
            self._icon_thread.stop()
            self._icon_thread.wait(1500)
        self._save_ui_state()
        super().closeEvent(event)
