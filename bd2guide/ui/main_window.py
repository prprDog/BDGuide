"""主窗口：挂载在游戏窗口旁的战术教材指南面板。"""
from __future__ import annotations

import ctypes
import datetime as _dt
import json
import queue
import sys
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

from .. import gamekee, icons as icon_files, immersion as imm_core, role_filter, roledex, store
from ..model import Guide, RoundInfo, Stage, action_label
from ..recognition import window as W
from ..recognition.detector import Detector
from ..recognition.tracker import Tracker, TrackerState
from . import art, render, theme
from .immersion import ImmersionExitBar, ImmersionFilterBar, ImmersionOverlay
from .widgets import (
    ActionChip,
    BoardWidget,
    CollapsibleSection,
    FlowLayout,
    HintCard,
    OrderRow,
)


def _enable_hfw(w: QWidget) -> None:
    """让 QVBoxLayout 里的流式布局宿主按 heightForWidth 正确计算高度。"""
    sp = w.sizePolicy()
    sp.setHeightForWidth(True)
    w.setSizePolicy(sp)


def _esc(text) -> str:
    import html
    return html.escape(str(text or ""))


# 梯度颜色（T0 最强 → T2 一般；与沉浸模式服装页标签共用同一套规则）
def _grade_color(grade: str) -> str:
    return imm_core.grade_color(grade)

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
                self._sleep(0.04)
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


class CornerTrackThread(QThread):
    """沉浸模式快速角标跟踪线程（约 15fps）：镜头被拖动时让格子蒙版实时跟随。

    纯外部：截取游戏窗口画面 → 调用共享 immersion.GRID_TRACK.track()：
    先由帧间相位相关预测整帧平移（扣 0.5px y 偏置），再在预测位置 ±14px 内用上一帧
    6 个内部十字角标图案模板 / 内置白色角标模板匹配 + 单应拟合；大位移再用纹理模板复核；
    失败时保持上次可信位置并累计预测残差，用内置模板 ±22px 重捕获；连续失败约 0.35s
    标记 lost（界面隐藏格子蒙版，退出按钮保留）；镜头静止时每 ~0.8s 低频绝对纠漂。
    界面每 16ms tick 读取并刷新蒙版。
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def _sleep(self, sec: float) -> None:
        end = time.time() + sec
        while not self._stop.is_set():
            left = end - time.time()
            if left <= 0:
                break
            time.sleep(min(0.01, left))

    def run(self) -> None:  # noqa: D401
        try:
            W.set_dpi_aware()
            while not self._stop.is_set():
                gt = imm_core.GRID_TRACK
                if not gt.fast_active:
                    self._sleep(0.04)
                    continue
                view = gt.current_view if gt.current_view in ("2d", "3d") else "3d"
                info = W.find_game_window()
                if info is None or info.minimized:
                    self._sleep(0.08)
                    continue
                img = W.capture_client(info.hwnd)
                if img is None:
                    self._sleep(0.05)
                    continue
                frame = cv2.cvtColor(np.ascontiguousarray(np.asarray(img)), cv2.COLOR_RGB2BGR)
                try:
                    gt.track(frame, view)
                except Exception:
                    pass
                self._sleep(0.004)
        except Exception as exc:  # noqa: BLE001
            print("CornerTrackThread stopped with error:", exc)


class RoleScanThread(QThread):
    """角色界面（更换角色网格 / 角色详情左侧竖列）角色名扫描 + 滚动实时跟踪线程。

    主循环（检测线程）高频截图（约 13fps）：
    - 用网格可视区灰度特征（约 0.4x）帧间相位相关 + 中间条带模板匹配双路估垂直位移，
      经 RoleScrollTracker 异常守卫（单帧异常保持/连续异常隐藏/画面突变立即隐藏）
      累加 track dy → ROLE_SCAN.update_offset：画框随列表滚动实时平移，不等重新 OCR；
    - 滚动时立即取消正在跑的过期 OCR（避免旧整屏扫描拖慢新扫描）；连续静止
      约 0.10~0.18s 后把帧交给内部 OCR 工作线程；
    - OCR 优先复用上次扫描结果中仍可见且内容未变的卡片（按追踪偏移对齐 + 名字行
      缩略签名校验），只识别新滚入/变化的卡片（通常 9 张 ≈0.4s，首次全屏约 1.5s）；
    - OCR 完成后只有画面仍与扫描帧一致（缩略差 <=9 且相位位移 <=1.5px）才提交结果
      （滚动/换页过的结果丢弃）。
    """

    STABLE_FAST = 0.10   # 连续静止最短时间（缩略稳定且达到该时长）
    STABLE_SLOW = 0.18   # 静止兜底时长（缩略动画波动时）

    def __init__(self, dex_provider, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._dex_provider = dex_provider
        self._stop = threading.Event()
        self._job_in: "queue.Queue" = queue.Queue(maxsize=1)
        self._job_out: "queue.Queue" = queue.Queue()
        self._job_id = 0

    def stop(self) -> None:
        self._stop.set()

    def _sleep(self, sec: float) -> None:
        end = time.time() + sec
        while not self._stop.is_set():
            left = end - time.time()
            if left <= 0:
                break
            time.sleep(min(0.01, left))

    def _ocr_worker(self) -> None:
        """内部 OCR 工作线程：识别角色名 → 结果放 _job_out（由检测线程校验后提交）。"""
        try:
            from ..recognition.ocr import RecOCR
            ocr = RecOCR()
            scan = role_filter.ROLE_SCAN
            while not self._stop.is_set():
                try:
                    job = self._job_in.get(timeout=0.1)
                except queue.Empty:
                    continue
                if job is None:
                    break
                _jid, page, frame, sig, cache_cards, cache_offset, cancel_evt = job

                def _cancel() -> bool:
                    return (self._stop.is_set() or scan.active_page != page
                            or cancel_evt.is_set())

                try:
                    dex = self._dex_provider()
                    resolver = role_filter.make_role_resolver(dex)
                    if page == "grid":
                        # 额外 OCR 卡片上方服装名小字（仅对服装定位混合/不确定的角色）
                        need_fn = None
                        if dex is not None:
                            need_fn = lambda n: role_filter.need_costume_ocr(dex.by_name(n))  # noqa: E731
                        cards = role_filter.scan_role_grid_names(
                            frame, ocr.read, resolver, cancel=_cancel,
                            read_costume_fn=ocr.read, need_costume_fn=need_fn,
                            prev_cards=cache_cards, cache_offset=cache_offset)
                    else:
                        cards = []
                except Exception as exc:  # noqa: BLE001
                    print(f"RoleScanThread worker error: {exc!r}", file=sys.stderr, flush=True)
                    cards = []
                self._job_out.put((page, sig, cards))
        except Exception as exc:  # noqa: BLE001
            print("RoleScanThread OCR worker stopped with error:", exc)

    def run(self) -> None:  # noqa: D401
        try:
            W.set_dpi_aware()
            scan = role_filter.ROLE_SCAN
            worker = threading.Thread(target=self._ocr_worker, daemon=True)
            worker.start()
            last_scanned = None   # (page, sig) 最近一次提交 OCR 结果对应的画面签名
            last_cards: list[dict] = []  # 最近一次提交的原始卡片结果（供增量复用）
            pending = None        # (page, sig, since) 画面静止检测起点
            ocr_busy = False
            active_cancel: Optional[threading.Event] = None
            tracker = role_filter.RoleScrollTracker()  # 帧间位移累计 + 异常守卫
            track_scan = None     # 跟踪基线对应的 last_scanned
            track_ok = False
            prev_sig = None
            while not self._stop.is_set():
                page = scan.active_page
                if page != "grid":
                    if active_cancel is not None:
                        active_cancel.set()
                    pending = None
                    last_scanned = None
                    last_cards = []
                    track_scan = None
                    track_ok = False
                    tracker.reset(None)
                    prev_sig = None
                    while True:
                        try:
                            self._job_out.get_nowait()
                            ocr_busy = False
                            active_cancel = None
                        except queue.Empty:
                            break
                    self._sleep(0.08)
                    continue
                info = W.find_game_window()
                if info is None or info.minimized:
                    self._sleep(0.1)
                    continue
                img = W.capture_client(info.hwnd)
                if img is None:
                    self._sleep(0.05)
                    continue
                frame = cv2.cvtColor(np.ascontiguousarray(np.asarray(img)), cv2.COLOR_RGB2BGR)
                sig = role_filter.grid_frame_sig(frame)
                # A) 回收 OCR 结果：当前画面须与扫描帧内容相近且无明显位移（滚动/取消/换页结果丢弃）
                if ocr_busy:
                    try:
                        rpage, rsig, cards = self._job_out.get_nowait()
                        ocr_busy = False
                        was_canceled = bool(active_cancel is not None and active_cancel.is_set())
                        active_cancel = None
                        ok = (not self._stop.is_set() and not was_canceled
                              and rpage == page and scan.active_page == page
                              and role_filter.grid_sig_close(rsig, sig, tol=9.0, max_dy=1.5))
                        if ok:
                            scan.set_cards(page, cards)
                            last_scanned = (page, rsig)
                            last_cards = [dict(c) for c in cards]
                            pending = None
                            track_scan = None
                            track_ok = False
                    except queue.Empty:
                        pass
                # B) 实时滚动偏移：网格区域灰度相位相关 + 中间条带模板匹配双路估帧间位移
                #    （不再依赖角色名行锚点，无行距周期/白发卡图/出战中遮罩歧义）
                moved = False
                scrolling = False
                est_ok = False
                if last_scanned is not None and last_scanned[0] == page:
                    if track_scan is not last_scanned:
                        track_scan = last_scanned
                        track_ok = True
                        tracker.reset(last_scanned[1])
                    if track_ok:
                        status, tdy, step = tracker.update(sig)
                        if status == "ok":
                            est_ok = True
                            if tdy is not None:
                                scan.update_offset(page, tdy)
                            moved = step is not None and abs(step) >= float(
                                role_filter.GRID_SCROLL["min_dy"])
                            scrolling = moved
                        elif status == "lost":
                            scan.update_offset(page, None)
                            last_cards = []  # 旧卡片与画面失去对应，缓存作废
                            track_ok = False
                            moved = True
                            scrolling = True
                        else:  # hold：单帧异常不更新，保持上次可信位置
                            moved = True
                    else:
                        # 已失去旧框对应（lost）→ 用缩略差异检测是否仍在滚动
                        moved = prev_sig is not None and \
                            role_filter.frame_diff(prev_sig, sig) > 3.5
                        scrolling = moved
                else:
                    moved = prev_sig is not None and \
                        role_filter.frame_diff(prev_sig, sig) > 3.5
                    scrolling = moved
                prev_sig = sig
                # 滚动时立即通知正在跑的旧 OCR 中止（避免旧整屏扫描阻塞新扫描）
                if ocr_busy and scrolling and active_cancel is not None:
                    active_cancel.set()
                # C) 当前画面已是最新扫描结果且无滚动偏移 → 跳过
                if last_scanned is not None and last_scanned[0] == page \
                        and track_ok and track_scan is last_scanned and est_ok \
                        and abs(tracker.dy) <= 1.0 \
                        and role_filter.sig_close(last_scanned[1], sig, tol=12.0):
                    pending = None
                    self._sleep(0.08)
                    continue
                # D) 画面静止检测（连续静止 0.10~0.18s）→ 提交 OCR 任务
                now = time.time()
                if moved:
                    pending = (page, sig, now)
                    self._sleep(0.03)
                    continue
                if pending is None or pending[0] != page:
                    pending = (page, sig, now)
                    self._sleep(0.03)
                    continue
                stable = (role_filter.sig_close(pending[1], sig, tol=3.5)
                          and now - pending[2] >= self.STABLE_FAST) \
                    or (now - pending[2] >= self.STABLE_SLOW)
                if not stable:
                    self._sleep(0.03)
                    continue
                if not ocr_busy:
                    cache_cards = None
                    cache_offset = 0.0
                    if last_cards and track_ok and last_scanned is not None \
                            and last_scanned[0] == page:
                        cache_cards = last_cards
                        cache_offset = float(tracker.dy)
                    try:
                        cancel_evt = threading.Event()
                        self._job_in.put_nowait((self._job_id, page, frame, sig,
                                                 cache_cards, cache_offset, cancel_evt))
                        active_cancel = cancel_evt
                        self._job_id += 1
                        ocr_busy = True
                    except queue.Full:
                        pass
                # OCR 期间继续低频刷新滚动偏移（用户此刻滚动列表时框仍实时跟随）
                self._sleep(0.03)
            try:
                self._job_in.put_nowait(None)
            except Exception:
                pass
            worker.join(timeout=0.5)
        except Exception as exc:  # noqa: BLE001
            print("RoleScanThread stopped with error:", exc)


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
        self._corner_thread: Optional[CornerTrackThread] = None
        self._role_scan_thread: Optional[RoleScanThread] = None
        self._role_filters: set[str] = set()  # 沉浸模式角色界面筛选勾选（物理/魔法/输出/辅助/生命c）
        self._first_dock = True
        # ---- 角色 / 服装攻略 ----
        self.dex: Optional[roledex.RoleDex] = None
        self.view = "tactics"  # tactics / costume
        self._view_ready = False
        self.display_role: Optional[str] = None
        self.display_costume: Optional[str] = None
        self._costume_level: Optional[int] = None
        self._tier_label: Optional[str] = None
        self._costume_note = ""
        self._costume_card_key = None
        self._dex_thread: Optional[roledex.DexRefreshThread] = None
        self._dex_syncing = False
        self._dex_progress = ""
        # ---- 沉浸模式（把提示蒙版直接画在游戏画面上）----
        self.immersion = False
        self.overlay: Optional[ImmersionOverlay] = None
        self.exit_bar: Optional[ImmersionExitBar] = None
        self.filter_bar: Optional[ImmersionFilterBar] = None
        self._imm_payload: Optional[dict] = None
        self._imm_payload_key = None
        self._imm_lattice_sig = None
        self._imm_icon_serial = 0

        self._load_ui_state()

        # 不使用 WindowStaysOnTopHint：由 _tick_dock/_tick_immersion 按 z-order 保持在游戏窗口
        # 正上方；其它程序窗口激活时会自然盖住指南/顶部栏（不再遮挡其它程序）
        flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("root")
        self.setStyleSheet(theme.QSS)
        self.setWindowTitle("BD2 战术指南")
        self.resize(self.WIDTH_PREF, self.HEIGHT)

        self.dex = roledex.load_dex()
        self._build_ui()
        self._update_mode_btn()
        if self.guide is not None:
            self._apply_guide(self.guide, initial=True)

        # 后台：识别线程
        self._tracker_thread = TrackerThread(self)
        self._tracker_thread.state_changed.connect(self._on_tracker_state)
        self._tracker_thread.start()

        # 后台：沉浸模式快速角标跟踪线程（拖动镜头时让格子蒙版实时跟随）
        self._corner_thread = CornerTrackThread(self)
        self._corner_thread.start()

        # 后台：角色界面（更换角色网格 / 详情竖列）角色名扫描线程（筛选画框用）
        self._role_scan_thread = RoleScanThread(lambda: self.dex, self)
        self._role_scan_thread.start()

        # 后台：启动时检查攻略更新（同时增量检查角色图鉴）
        self._start_refresh(full=False)

        # 停靠跟随定时器：~60Hz 精密定时；每次只读缓存游戏窗口句柄的几何（微秒级开销），
        # 拖动游戏窗口时指南窗口能平滑紧跟（原先 120ms 轮询 + 每次全量枚举窗口会明显台阶感）
        self._dock_timer = QTimer(self)
        self._dock_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._dock_timer.timeout.connect(self._tick_dock)
        self._dock_timer.start(16)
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
        self._title_dot = dot
        self._title_label = title
        tl.addWidget(dot)
        tl.addWidget(title)
        tl.addStretch(1)

        self.imm_btn = QPushButton("沉浸")
        self.imm_btn.setObjectName("iconBtn")
        self.imm_btn.setCheckable(True)
        self.imm_btn.setToolTip("沉浸模式：隐藏侧边窗口，把攻略提示蒙版直接画在游戏画面上（游戏画面右上角有「退出沉浸」按钮）")
        self.imm_btn.clicked.connect(self._on_immersion_clicked)
        tl.addWidget(self.imm_btn)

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
        self.pin_btn.setToolTip("保持在游戏窗口上方（不全局置顶，其它程序窗口可自然盖住）")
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

        # 战术教材选择器（关卡 + 回合）
        self.tac_selector = QWidget()
        tac_lay = QVBoxLayout(self.tac_selector)
        tac_lay.setContentsMargins(0, 0, 0, 0)
        tac_lay.setSpacing(6)
        self.stage_combo = QComboBox()
        self.stage_combo.setObjectName("stageCombo")
        self.stage_combo.currentIndexChanged.connect(self._on_stage_combo_changed)
        tac_lay.addWidget(self.stage_combo)

        self.turn_host = QWidget()
        self.turn_flow = FlowLayout(self.turn_host, margin=0, h_spacing=6, v_spacing=6)
        _enable_hfw(self.turn_host)
        tac_lay.addWidget(self.turn_host)
        sel_lay.addWidget(self.tac_selector)

        # 角色 / 服装选择器（角色下拉 + 该角色服装按钮）
        self.costume_selector = QWidget()
        cs_lay = QVBoxLayout(self.costume_selector)
        cs_lay.setContentsMargins(0, 0, 0, 0)
        cs_lay.setSpacing(6)
        self.role_combo = QComboBox()
        self.role_combo.setObjectName("stageCombo")
        self.role_combo.currentIndexChanged.connect(self._on_role_combo_changed)
        cs_lay.addWidget(self.role_combo)
        self.costume_host = QWidget()
        self.costume_flow = FlowLayout(self.costume_host, margin=0, h_spacing=6, v_spacing=6)
        _enable_hfw(self.costume_host)
        cs_lay.addWidget(self.costume_host)
        self.costume_selector.setVisible(False)
        sel_lay.addWidget(self.costume_selector)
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

        self._build_costume_panel()
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

    def _build_costume_panel(self) -> None:
        """构造「角色 / 服装攻略」视图的内容面板（与战术教材视图共用滚动区）。"""
        self.costume_content = QWidget()
        self.costume_content.setObjectName("content")
        ccl = QVBoxLayout(self.costume_content)
        ccl.setContentsMargins(9, 9, 9, 10)
        ccl.setSpacing(6)
        ccl.setAlignment(Qt.AlignmentFlag.AlignTop)

        # 标题：头像 + 服装名 + 角色信息
        head = QHBoxLayout()
        head.setSpacing(8)
        self.c_avatar = QLabel()
        self.c_avatar.setFixedSize(46, 46)
        head.addWidget(self.c_avatar, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        self.c_title = QLabel("")
        self.c_title.setObjectName("cardTitle")
        self.c_title.setWordWrap(True)
        col.addWidget(self.c_title)
        self.c_sub = QLabel("")
        self.c_sub.setObjectName("cardSub")
        self.c_sub.setWordWrap(True)
        col.addWidget(self.c_sub)
        head.addLayout(col, 1)
        ccl.addLayout(head)

        self.c_flags_host = QWidget()
        self.c_flags_lay = FlowLayout(self.c_flags_host, margin=0, h_spacing=5, v_spacing=4)
        _enable_hfw(self.c_flags_host)
        ccl.addWidget(self.c_flags_host)

        self.c_intro_box = QFrame()
        self.c_intro_box.setObjectName("notesBox")
        ib = QVBoxLayout(self.c_intro_box)
        ib.setContentsMargins(10, 7, 10, 7)
        self.c_intro = QLabel("")
        self.c_intro.setObjectName("notesLabel")
        self.c_intro.setWordWrap(True)
        self.c_intro.setTextFormat(Qt.TextFormat.RichText)
        ib.addWidget(self.c_intro)
        ccl.addWidget(self.c_intro_box)

        # 技能效果（档位可切）
        self.sec_skill = CollapsibleSection("技能效果（随强化等级变化）", expanded=True)
        sc = self.sec_skill.body_lay
        skill_head = QHBoxLayout()
        skill_head.setSpacing(8)
        self.c_skill_icon = QLabel()
        self.c_skill_icon.setFixedSize(38, 38)
        skill_head.addWidget(self.c_skill_icon, 0, Qt.AlignmentFlag.AlignTop)
        self.c_skill_name = QLabel("")
        self.c_skill_name.setObjectName("orderLabel")
        self.c_skill_name.setWordWrap(True)
        self.c_skill_name.setTextFormat(Qt.TextFormat.RichText)
        skill_head.addWidget(self.c_skill_name, 1)
        sc.addLayout(skill_head)
        self.c_tier_host = QWidget()
        self.c_tier_flow = FlowLayout(self.c_tier_host, margin=0, h_spacing=5, v_spacing=5)
        _enable_hfw(self.c_tier_host)
        sc.addWidget(self.c_tier_host)
        self.c_tier_stats = QLabel("")
        self.c_tier_stats.setObjectName("orderLabel")
        self.c_tier_stats.setWordWrap(True)
        self.c_tier_stats.setTextFormat(Qt.TextFormat.RichText)
        sc.addWidget(self.c_tier_stats)
        self.c_tier_effect_frame = QFrame()
        self.c_tier_effect_frame.setObjectName("hintCard")
        tef = QVBoxLayout(self.c_tier_effect_frame)
        tef.setContentsMargins(9, 7, 8, 7)
        self.c_tier_effect = QLabel("")
        self.c_tier_effect.setObjectName("hintText")
        self.c_tier_effect.setWordWrap(True)
        tef.addWidget(self.c_tier_effect)
        sc.addWidget(self.c_tier_effect_frame)
        ccl.addWidget(self.sec_skill)

        # 爆发 / 潜力 / 评测
        self.sec_burst = CollapsibleSection("爆发", expanded=True)
        ccl.addWidget(self.sec_burst)
        self.sec_potential = CollapsibleSection("技能潜力", expanded=False)
        ccl.addWidget(self.sec_potential)
        self.sec_review = CollapsibleSection("评测 / 攻略链接", expanded=False)
        ccl.addWidget(self.sec_review)

        self.c_placeholder = QLabel("")
        self.c_placeholder.setObjectName("placeholder")
        self.c_placeholder.setWordWrap(True)
        self.c_placeholder.setTextFormat(Qt.TextFormat.RichText)
        ccl.addWidget(self.c_placeholder)

        foot = QHBoxLayout()
        self.c_link_btn = QPushButton("查看 gamekee 角色图鉴 ↗")
        self.c_link_btn.setObjectName("linkBtn")
        self.c_link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.c_link_btn.clicked.connect(self._open_role_url)
        foot.addWidget(self.c_link_btn)
        foot.addStretch(1)
        ccl.addLayout(foot)
        self.c_footer = QLabel("")
        self.c_footer.setObjectName("footerLabel")
        self.c_footer.setWordWrap(True)
        ccl.addWidget(self.c_footer)
        ccl.addStretch(1)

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
            else:
                self.stage_combo.setCurrentIndex(-1)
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
        self._imm_icon_serial += 1
        if self.view == "costume":
            self._refresh_costume_card(force=True)
            return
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

    # ------------------------------------------------------ 角色 / 服装攻略

    def _set_view(self, view: str) -> None:
        view = "costume" if view == "costume" else "tactics"
        if view == self.view and self._view_ready:
            return
        self._view_ready = True
        self.view = view
        self.scroll.takeWidget()
        if view == "costume":
            self.tac_selector.setVisible(False)
            self.costume_selector.setVisible(True)
            self.mode_btn.setVisible(False)
            self.scroll.setWidget(self.costume_content)
        else:
            self.costume_selector.setVisible(False)
            self.tac_selector.setVisible(True)
            self.mode_btn.setVisible(True)
            self.scroll.setWidget(self.content)
        self.scroll.verticalScrollBar().setValue(0)
        self._update_season_bar()

    def _enter_costume_view(self) -> None:
        if self.view != "costume":
            self.manual = False
            self.manual_bar.setVisible(False)
            self._set_view("costume")
            self._tier_label = None
            self.display_role = None
            self.display_costume = None
            self._costume_level = None
            self._costume_note = ""
            self._costume_card_key = None
            self._rebuild_role_combo()
            self._rebuild_costume_buttons()
        self._sync_costume_from_tracker()
        self._update_status()

    def _leave_costume_view(self) -> None:
        self.manual = False
        self.manual_bar.setVisible(False)
        self._set_view("tactics")
        if self.guide is not None:
            self._resync_from_tracker()
        self._update_status()

    def _sync_costume_from_tracker(self) -> None:
        st = self.state
        if st.phase != "role_screen":
            self._update_status()
            return
        raw_title = st.costume_title or ""
        if self.dex is None:
            if self._dex_syncing:
                self._costume_note = f"图鉴数据尚未就绪，正在后台更新… {self._dex_progress}".strip()
            else:
                self._costume_note = "尚未加载角色图鉴，请点右上角「刷新」或在上方手动选择角色"
            self._refresh_costume_card()
            self._update_status()
            return
        res = roledex.resolve_costume(self.dex, raw_title, level=st.costume_level) if raw_title else None
        if res is None:
            self._costume_note = (
                f"检测到角色界面，但未能匹配服装（顶部文字：{raw_title or '未读出'}）。"
                "可在上方手动选择角色与服装。"
            )
        else:
            role, costume, lv = res
            self._costume_note = ""
            changed = (role.name != self.display_role or costume.name != self.display_costume)
            if changed:
                self.display_role = role.name
                self.display_costume = costume.name
                self._tier_label = None
                self._rebuild_role_combo()
                self._rebuild_costume_buttons()
            self._costume_level = lv
        self._refresh_costume_card()
        self._update_status()

    def _effective_tier(self, costume) -> str:
        if costume is None or not costume.tiers:
            return ""
        labels = [t.label for t in costume.tiers]
        if self._tier_label and self._tier_label in labels:
            return self._tier_label
        if self._costume_level is not None:
            lab = f"+{self._costume_level}"
            if lab in labels:
                return lab
        if "满破满潜力" in labels:
            return "满破满潜力"
        return labels[-1]

    def _on_tier_clicked(self, label: str) -> None:
        self._tier_label = label
        self._refresh_costume_card()

    def _rebuild_role_combo(self) -> None:
        self.role_combo.blockSignals(True)
        self.role_combo.clear()
        if self.dex is not None:
            for role in self.dex.sorted_roles():
                self.role_combo.addItem(f"{role.star or '?'} · {role.name}", role.name)
            idx = self.role_combo.findData(self.display_role)
            if idx >= 0:
                self.role_combo.setCurrentIndex(idx)
        self.role_combo.blockSignals(False)

    def _rebuild_costume_buttons(self) -> None:
        self._drop_layout_widgets(self.costume_flow)
        role = None
        if self.dex is not None and self.display_role:
            role = self.dex.by_name(self.display_role)
        if role is None or not role.costumes:
            self.costume_host.setVisible(False)
            return
        self.costume_host.setVisible(True)
        for c in role.costumes:
            btn = QPushButton(c.name)
            btn.setObjectName("turnBtn")
            btn.setCheckable(True)
            btn.setChecked(c.name == self.display_costume)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, n=c.name: self._on_costume_clicked(n))
            self.costume_flow.addWidget(btn)
        self.costume_flow.invalidate()
        self.costume_host.updateGeometry()

    def _on_role_combo_changed(self, _index: int) -> None:
        name = self.role_combo.currentData()
        if name is None or self.dex is None:
            return
        role = self.dex.by_name(str(name))
        if role is None:
            return
        self.manual = True
        self.manual_bar.setVisible(True)
        self.display_role = role.name
        self.display_costume = role.costumes[0].name if role.costumes else None
        self._costume_level = None
        self._tier_label = None
        self._costume_note = ""
        self._rebuild_costume_buttons()
        self._refresh_costume_card(force=True)
        self._update_status()

    def _on_costume_clicked(self, name: str) -> None:
        self.manual = True
        self.manual_bar.setVisible(True)
        self.display_costume = name
        self._costume_level = None
        self._tier_label = None
        self._costume_note = ""
        self._rebuild_costume_buttons()
        self._refresh_costume_card(force=True)
        self._update_status()

    def _dex_footer_text(self, role=None) -> str:
        parts = []
        if role is not None and role.updated_at:
            try:
                ts = _dt.datetime.fromtimestamp(role.updated_at).strftime("%m-%d %H:%M")
                parts.append(f"角色图鉴更新 {ts}")
            except Exception:
                pass
        if self.dex is not None:
            parts.append(f"收录 {len(self.dex.roles)} 个角色")
        if self._dex_syncing:
            parts.append("后台更新中…")
        return " · ".join(parts)

    def _open_url(self, url: str) -> None:
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _open_role_url(self) -> None:
        role = None
        if self.dex is not None and self.display_role:
            role = self.dex.by_name(self.display_role)
        if role is not None and role.url:
            self._open_url(role.url)

    def _clear_costume_dynamic(self) -> None:
        self._drop_layout_widgets(self.c_flags_lay)
        self._drop_layout_widgets(self.c_tier_flow)
        self._drop_layout_widgets(self.sec_burst.body_lay)
        self._drop_layout_widgets(self.sec_potential.body_lay)
        self._drop_layout_widgets(self.sec_review.body_lay)

    def _refresh_costume_card(self, force: bool = False) -> None:
        if self.view != "costume":
            return
        role = None
        if self.dex is not None and self.display_role:
            role = self.dex.by_name(self.display_role)
        costume = role.costume(self.display_costume) if (role is not None and self.display_costume) else None
        tier_label = self._effective_tier(costume) if costume is not None else ""
        note = self._costume_note
        key = (
            role.content_id if role else 0,
            role.updated_at if role else 0,
            role.name if role else "",
            costume.name if costume else "",
            tier_label,
            self._costume_level,
            note,
            self.dex.synced_at if self.dex is not None else "",
        )
        if not force and key == self._costume_card_key:
            return
        self._costume_card_key = key
        self._clear_costume_dynamic()
        for sec in (self.sec_skill, self.sec_burst, self.sec_potential, self.sec_review):
            sec.setVisible(False)
        self.c_intro_box.setVisible(False)
        self.c_link_btn.setVisible(False)
        self.c_placeholder.setText("")

        if role is None or costume is None:
            self.c_title.setText("服装攻略")
            self.c_sub.setText("")
            self.c_avatar.setPixmap(art.rounded_avatar(None, 46, 10, "?"))
            self.c_placeholder.setText(
                note or "尚未识别到服装。请进入游戏「角色 → 服装」页，或在上方手动选择角色与服装。"
            )
            self.c_footer.setText(self._dex_footer_text(None))
            return

        # ---- 头部 ----
        self.c_avatar.setPixmap(art.rounded_avatar(art.ICONS.pixmap(role.avatar_url), 46, 10, role.name))
        title = costume.name or "（未命名服装）"
        if self._costume_level is not None:
            title += f"  +{self._costume_level}"
        self.c_title.setText(title)
        sub = [role.name, role.star, role.element, role.attack_type, role.role_position]
        if costume.position:
            sub.append(costume.position)
        self.c_sub.setText(" · ".join([s for s in sub if s]))

        # ---- 评价标签 ----
        if costume.grade:
            gc = _grade_color(costume.grade)
            chip = QLabel(f"梯度 {costume.grade}")
            chip.setStyleSheet(
                f"background-color:{gc}; color:#1b1206; border-radius:5px;"
                " padding:2px 8px; font-size:12px; font-weight:800;"
            )
            self.c_flags_lay.addWidget(chip)
        if costume.advice:
            advice_colors = {"必抽": "#e05d5d", "建议抽": "#f2b350", "可抽": "#4fc9d8",
                             "慎抽": "#c8a66a", "不抽": "#8ea2bc"}
            col = advice_colors.get(costume.advice.strip(), theme.ACCENT)
            chip = QLabel(f"抽取建议：{costume.advice}")
            chip.setStyleSheet(
                f"background-color:#1c2739; color:{col}; border:1px solid {col};"
                " border-radius:5px; padding:1px 7px; font-size:11px; font-weight:700;"
            )
            self.c_flags_lay.addWidget(chip)
        if costume.strength_desc:
            chip = QLabel(costume.strength_desc)
            chip.setObjectName("flagChip")
            self.c_flags_lay.addWidget(chip)
        for tag in costume.tags:
            chip = QLabel(tag)
            chip.setStyleSheet(
                "background-color:#16283f; color:#7fb4ff; border:1px solid #2a4a72;"
                " border-radius:5px; padding:1px 7px; font-size:11px; font-weight:600;"
            )
            self.c_flags_lay.addWidget(chip)
        if costume.graduation_level:
            chip = QLabel(f"毕业破度 {costume.graduation_level}")
            chip.setObjectName("flagChip")
            self.c_flags_lay.addWidget(chip)
        if costume.event_type:
            chip = QLabel(costume.event_type)
            chip.setObjectName("flagChip")
            self.c_flags_lay.addWidget(chip)
        if costume.up_time:
            chip = QLabel(f"UP {costume.up_time}")
            chip.setObjectName("flagChip")
            self.c_flags_lay.addWidget(chip)

        # ---- 简介 ----
        if costume.intro:
            self.c_intro_box.setVisible(True)
            self.c_intro.setText(f"<span style='color:{theme.MUTED}; font-size:12px;'>{_esc(costume.intro)}</span>")

        # ---- 技能效果 ----
        if costume.tiers or costume.skill_name:
            self.sec_skill.setVisible(True)
            self.c_skill_icon.setPixmap(art.action_pixmap("skills", 38, costume.skill_icon_url, ""))
            self.c_skill_name.setText(
                f"<span style='color:{theme.ACCENT}; font-size:11px; font-weight:700;'>技能</span>&nbsp;"
                f"<span style='color:{theme.TEXT}; font-size:14px; font-weight:700;'>"
                f"{_esc(costume.skill_name or '（无技能名）')}</span>"
            )
            for t in costume.tiers:
                btn = QPushButton(t.label)
                btn.setObjectName("turnBtn")
                btn.setCheckable(True)
                btn.setChecked(t.label == tier_label)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, lab=t.label: self._on_tier_clicked(lab))
                self.c_tier_flow.addWidget(btn)
            tier = next((t for t in costume.tiers if t.label == tier_label), None)
            if tier is not None:
                stats = []
                if tier.sp:
                    stats.append(f"SP <b style='color:#7fe0ee;'>{_esc(tier.sp)}</b>")
                if tier.cd:
                    stats.append(f"CD <b style='color:#ffbe6b;'>{_esc(tier.cd)}</b>")
                if self._tier_label is None and self._costume_level is not None \
                        and tier.label == f"+{self._costume_level}":
                    stats.append(
                        f"<span style='color:{theme.MUTED}; font-size:11px;'>"
                        f"（按识别到的强化等级 +{self._costume_level} 显示）</span>"
                    )
                self.c_tier_stats.setText(
                    " ｜ ".join(stats) if stats
                    else f"<span style='color:{theme.DIM};'>该档位无 SP/CD 数据</span>"
                )
                self.c_tier_effect.setText(tier.effect or "（该档位无效果描述）")
            else:
                self.c_tier_stats.setText(
                    f"<span style='color:{theme.DIM};'>图鉴暂无技能效果档位数据</span>"
                )
                self.c_tier_effect.setText("")

        # ---- 爆发 ----
        if costume.bursts:
            self.sec_burst.setVisible(True)
            for b in costume.bursts:
                html = f"<span style='color:{theme.ACCENT}; font-weight:700;'>{_esc(b.label)}</span>"
                if b.sp_cost:
                    html += f"<span style='color:{theme.TEAL}; font-weight:700;'> 消耗SP {_esc(b.sp_cost)}</span>"
                html += (f"<br><span style='color:{theme.TEXT}; font-size:12px;'>"
                         f"{_esc(b.effect)}</span>")
                lbl = QLabel(html)
                lbl.setObjectName("orderLabel")
                lbl.setWordWrap(True)
                lbl.setTextFormat(Qt.TextFormat.RichText)
                self.sec_burst.body_lay.addWidget(lbl)

        # ---- 潜力 ----
        if costume.potentials:
            self.sec_potential.setVisible(True)
            for lab, desc in costume.potentials:
                lbl = QLabel(
                    f"<span style='color:{theme.ACCENT}; font-weight:700;'>{_esc(lab)}</span> "
                    f"<span style='color:{theme.TEXT}; font-size:12px;'>{_esc(desc)}</span>"
                )
                lbl.setObjectName("orderLabel")
                lbl.setWordWrap(True)
                lbl.setTextFormat(Qt.TextFormat.RichText)
                self.sec_potential.body_lay.addWidget(lbl)

        # ---- 评测 / 攻略链接 ----
        review_widgets = 0
        for rv in costume.reviews:
            if rv.url and rv.url.startswith("http"):
                btn = QPushButton(f"↗ {rv.text or rv.url}（{rv.owner}）")
                btn.setObjectName("linkBtn")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, u=rv.url: self._open_url(u))
                self.sec_review.body_lay.addWidget(btn)
                review_widgets += 1
            elif rv.text:
                lbl = QLabel(f"· {rv.text}")
                lbl.setObjectName("notesLabel")
                lbl.setWordWrap(True)
                self.sec_review.body_lay.addWidget(lbl)
                review_widgets += 1
        if review_widgets:
            self.sec_review.setVisible(True)

        # ---- 占位/提示 ----
        if note:
            self.c_placeholder.setText(
                f"<span style='color:{theme.YELLOW};'>{_esc(note)}</span>"
            )

        # ---- 底部 ----
        self.c_link_btn.setVisible(True)
        self.c_footer.setText(self._dex_footer_text(role))

        # 按需下载角色头像 / 技能图标
        self._ensure_icons([u for u in (role.avatar_url, costume.skill_icon_url) if u])

    def _start_dex_refresh(self, force: bool = False) -> None:
        if self._dex_thread is not None and self._dex_thread.isRunning():
            return
        self._dex_syncing = True
        th = roledex.DexRefreshThread(self.dex, force=force, parent=self)
        th.progress.connect(self._on_dex_progress)
        th.done.connect(self._on_dex_done)
        th.failed.connect(self._on_dex_failed)
        self._dex_thread = th
        th.start()
        if self.view == "costume":
            self._update_status()

    def _on_dex_progress(self, msg: str) -> None:
        self._dex_progress = msg
        if self.view == "costume":
            if self.dex is None and self.state.phase == "role_screen" and not self.manual:
                self._sync_costume_from_tracker()
            else:
                self._update_status()

    def _on_dex_done(self, dex) -> None:
        self._dex_syncing = False
        self._dex_progress = ""
        if dex is not None:
            self.dex = dex
        if self.view == "costume":
            if not self.manual and self.state.phase == "role_screen":
                self._sync_costume_from_tracker()
            else:
                self._rebuild_role_combo()
                self._rebuild_costume_buttons()
                self._refresh_costume_card()
        self._update_status()

    def _on_dex_failed(self, msg: str) -> None:
        self._dex_syncing = False
        self._dex_progress = ""
        if self.view == "costume":
            if self.dex is None:
                self._costume_note = f"角色图鉴更新失败：{msg}"
                self._refresh_costume_card()
        self._update_status()

    def _costume_live_status(self) -> tuple[str, str]:
        st = self.state
        if self._fetching:
            return ("◌ 正在获取最新攻略…", theme.ACCENT)
        if self.dex is None and self._dex_syncing:
            prog = f" {self._dex_progress}" if self._dex_progress else ""
            return (f"◌ 正在更新角色图鉴…{prog}", theme.ACCENT)
        if self.guide is None and self.dex is None and not self._dex_syncing:
            return ("○ 尚未加载攻略", theme.MUTED)
        if st.phase != "role_screen":
            return ("○ 未在角色界面", theme.MUTED)
        if self.dex is None:
            return ("◐ 检测到角色界面 · 角色图鉴尚未就绪", theme.YELLOW)
        if self.display_role and self.display_costume and not self._costume_note:
            lv = f" +{self._costume_level}" if self._costume_level is not None else ""
            return (f"● 已识别 · {self.display_role} · {self.display_costume}{lv}", theme.GREEN)
        return ("◐ 检测到角色界面 · 未能识别服装（请手动选择）", theme.YELLOW)

    # ---------------------------------------------------------- 状态与提示

    def _on_tracker_state(self, st: TrackerState) -> None:
        self.state = st
        # ---- 角色「服装」展示页：自动切到服装攻略视图 ----
        if st.phase == "role_screen":
            if self.view != "costume":
                self._enter_costume_view()
            elif not self.manual:
                self._sync_costume_from_tracker()
            self._update_status()
            self._update_season_bar()
            return
        # ---- 离开角色界面：自动回到战术教材视图 ----
        if self.view == "costume":
            self._leave_costume_view()
            self._update_season_bar()
            return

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
        elif st.phase == "planning" and st.stage is None:
            # 本轮未确认关卡（选关弹窗漏检/点击过快）：不沿用旧关卡卡片与回合
            if self.display_stage is not None or self.display_turn is not None:
                self.display_stage = None
                self.display_turn = None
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
        if self.view == "costume":
            return self._costume_live_status()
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
                return (f"◐ 关卡未识别 · 已识别回合 {turn}（请回关卡列表重新点一下目标关卡）", theme.YELLOW)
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
        if self.view == "costume":
            if self._refresh_error:
                self.season_label.setText(
                    f"⚠ 攻略刷新失败：{self._refresh_error}（继续使用本地缓存）"
                )
                self.season_bar.setVisible(True)
            else:
                self.season_bar.setVisible(False)
            return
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
        if st.phase == "planning" and st.stage is None:
            if self.display_stage is not None or self.display_turn is not None:
                self.display_stage = None
                self.display_turn = None
                changed = True
        elif st.stage is not None and self.guide.stage(st.stage) is not None:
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
        if self.view == "costume":
            self.manual = False
            self.manual_bar.setVisible(False)
            self._tier_label = None
            if self.state.phase == "role_screen":
                self._sync_costume_from_tracker()
            else:
                self._leave_costume_view()
            self._update_status()
            return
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
        # 同时检查/刷新角色图鉴（启动时增量、手动刷新时全量重抓）
        self._start_dex_refresh(force=full)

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
        self._role_filters = set()
        try:
            data = json.loads(UI_STATE_FILE.read_text(encoding="utf-8"))
            self.pinned = bool(data.get("pinned", True))
            self.docked = bool(data.get("docked", True))
            self.icon_mode = bool(data.get("icon_mode", True))
            self._legend_open = bool(data.get("legend_open", True))
            rf = data.get("role_filters")
            if isinstance(rf, list):
                self._role_filters = {str(k) for k in rf if str(k) in role_filter.FILTER_KEYS}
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
                "role_filters": sorted(self._role_filters),
                "x": int(self.x()) if not self.docked else None,
                "y": int(self.y()) if not self.docked else None,
            }
            UI_STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def _on_pin_clicked(self, checked: bool) -> None:
        # 不再切换系统全局置顶（会遮挡其它程序）；仅控制是否保持在游戏窗口上方
        self.pinned = bool(checked)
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

    # ------------------------------------------------------ 沉浸模式（蒙版直接画在游戏画面上）

    def _on_immersion_clicked(self, checked: bool) -> None:
        if checked:
            self._enter_immersion()
        else:
            self._exit_immersion()

    def _enter_immersion(self) -> None:
        self.immersion = True
        self.imm_btn.setChecked(True)
        if self.overlay is None:
            self.overlay = ImmersionOverlay()
        if self.exit_bar is None:
            self.exit_bar = ImmersionExitBar(self._exit_immersion)
        if self.filter_bar is None:
            self.filter_bar = ImmersionFilterBar(self._on_role_filter_toggled)
        self.filter_bar.set_filters(self._role_filters)
        self.filter_bar.hide()
        self._imm_payload = None
        self._imm_payload_key = None
        self.overlay.set_payload(None)
        self.hide()  # 隐藏侧边指南窗口，只保留游戏画面上的蒙版 + 小退出按钮
        self.overlay.show()
        self.exit_bar.show()
        self._tick_immersion(W.find_game_window())

    def _exit_immersion(self) -> None:
        if not self.immersion:
            return
        self.immersion = False
        imm_core.GRID_TRACK.fast_active = False
        role_filter.ROLE_SCAN.clear()
        self.imm_btn.setChecked(False)
        if self.overlay is not None:
            self.overlay.hide()
        if self.exit_bar is not None:
            self.exit_bar.hide()
        if self.filter_bar is not None:
            self.filter_bar.hide()
        self.show()
        self._tick_dock(force=True)

    def _tick_immersion(self, info) -> None:
        """每帧维护：蒙版层覆盖游戏客户区、退出/筛选条位置、蒙版内容刷新。"""
        if not self.immersion:
            return
        if self.overlay is None or self.exit_bar is None:
            return
        gt = imm_core.GRID_TRACK
        scan = role_filter.ROLE_SCAN
        if info is None or info.minimized:
            gt.fast_active = False
            scan.set_active_page("")
            if self.overlay.isVisible():
                self.overlay.hide()
            if self.filter_bar is not None and self.filter_bar.isVisible():
                self.filter_bar.hide()
            # 找不到游戏 / 游戏最小化：退出按钮固定到屏幕右上角，保证随时可退出
            scr = QGuiApplication.primaryScreen()
            if scr is not None:
                avail = scr.availableGeometry()
                tx = avail.right() - ImmersionExitBar.W - 8
                ty = avail.top() + 8
                if (self.exit_bar.x(), self.exit_bar.y()) != (tx, ty):
                    self.exit_bar.move(tx, ty)
            if not self.exit_bar.isVisible():
                self.exit_bar.show()
            return
        geo = (info.client_left, info.client_top, info.client_width, info.client_height)
        if (self.overlay.x(), self.overlay.y(),
                self.overlay.width(), self.overlay.height()) != geo:
            self.overlay.setGeometry(*geo)
        # 先刷新蒙版内容：当轮没检测到对应页面（规划画面/角色界面）时立即清空并隐藏蒙版层
        self._refresh_imm_payload()
        if self._imm_payload is None:
            gt.fast_active = False
            scan.set_active_page("")
            if self.overlay.isVisible():
                self.overlay.hide()
        else:
            # 仅规划画面格子蒙版需要快速角标跟踪线程（拖动镜头时实时跟随格子）；
            # 角色界面筛选画框/服装标签是静态信息层，由角色名扫描线程单独处理
            kind = self._imm_payload.get("kind") or "planning"
            is_grid = kind == "planning"
            scan_page = "grid" if kind == "role_grid" else ""
            scan.set_active_page(scan_page)
            gt.current_view = self._imm_payload.get("view") or "3d"
            gt.fast_active = is_grid
            if not self.overlay.isVisible():
                self.overlay.show()
        # 退出按钮：优先贴在游戏窗口标题栏右侧（不挡游戏内容），放不下时贴客户区右上角
        scan_page_active = bool(
            self._imm_payload is not None
            and (self._imm_payload.get("kind") or "") == "role_grid"
        )
        screen = QGuiApplication.screenAt(
            QPoint(info.client_left + info.client_width // 2, info.client_top + 8)
        ) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            ex = info.client_left + info.client_width - ImmersionExitBar.W - 8
            ey = info.client_top - ImmersionExitBar.H - 4
            if ey < avail.top() + 2:
                ey = info.client_top + 6
            ex = max(avail.left() + 2, min(ex, avail.right() - ImmersionExitBar.W - 2))
            ey = max(avail.top() + 2, ey)
            if (self.exit_bar.x(), self.exit_bar.y()) != (ex, ey):
                self.exit_bar.move(ex, ey)
            # 角色界面筛选勾选条：与退出按钮同一标题栏行、位于其左侧（只占标题栏，不挡游戏画面）
            if self.filter_bar is not None:
                if scan_page_active:
                    fw = self.filter_bar.width()
                    fx = ex - fw - 8
                    fx = max(avail.left() + 2, min(fx, avail.right() - fw - 2))
                    fy = ey
                    if (self.filter_bar.x(), self.filter_bar.y()) != (fx, fy):
                        self.filter_bar.move(fx, fy)
                    if not self.filter_bar.isVisible():
                        self.filter_bar.show()
                elif self.filter_bar.isVisible():
                    self.filter_bar.hide()
        if not self.exit_bar.isVisible():
            self.exit_bar.show()
        # 蒙版层 / 退出按钮 / 筛选条统一按 z-order 插在游戏窗口正上方（不全局置顶；
        # 其它程序窗口在前台时自然盖住它们，不遮挡其它程序）
        self._place_overlay_above_game(info)

    @staticmethod
    def _foreground_is_game(info) -> bool:
        """当前前台窗口是否为游戏窗口（或游戏同名根窗口）。"""
        if info is None:
            return False
        try:
            u = ctypes.windll.user32
            u.GetForegroundWindow.restype = ctypes.c_void_p
            u.GetAncestor.restype = ctypes.c_void_p
            u.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            fg = int(u.GetForegroundWindow() or 0)
            if not fg:
                return False
            game = int(info.hwnd)
            if fg == game:
                return True
            root = int(u.GetAncestor(ctypes.c_void_p(fg), 2) or 0)  # GA_ROOT=2
            return root == game
        except Exception:
            return False

    @staticmethod
    def _window_above_game(hwnd_target: int, hwnd_game: int) -> bool:
        """目标窗口当前是否已在游戏窗口上方（沿 z-order 向上查找，避免每 tick 重复挪动）。"""
        try:
            u = ctypes.windll.user32
            u.GetWindow.restype = ctypes.c_void_p
            u.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            cur = int(hwnd_game)
            for _ in range(256):
                prev = u.GetWindow(ctypes.c_void_p(cur), 3)  # GW_HWNDPREV
                if not prev:
                    return False
                cur = int(prev)
                if cur == int(hwnd_target):
                    return True
            return False
        except Exception:
            return False

    def _place_window_above_game(self, hwnd_target: int, info) -> None:
        """用 Win32 SetWindowPos 把窗口插在游戏窗口正上方的 z-order 位置（不全局置顶）。

        - 仅当游戏窗口在前台时维护：其它程序在前台时不动，普通窗口层级下它们自然在上面；
          这样指南主窗口、沉浸退出/筛选条、蒙版都不会遮挡其它程序窗口。
        - hWndInsertAfter 语义是“插到该窗口之后（其下方）”：插到“游戏正上方那个窗口”之后
          即位于游戏之上、该窗口之下；已在游戏上方则跳过。
        """
        if not hwnd_target or info is None:
            return
        try:
            game = int(info.hwnd)
            hwnd_target = int(hwnd_target)
            if hwnd_target == game:
                return
            if not self._foreground_is_game(info):
                return
            if self._window_above_game(hwnd_target, game):
                return
            u = ctypes.windll.user32
            u.GetWindow.restype = ctypes.c_void_p
            u.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            u.GetWindowLongW.restype = ctypes.c_long
            GW_HWNDPREV = 3
            GWL_EXSTYLE = -20
            WS_EX_TOPMOST = 0x00000008
            prev = u.GetWindow(ctypes.c_void_p(game), GW_HWNDPREV)
            prev_hwnd = int(prev) if prev else 0
            if not prev_hwnd or (u.GetWindowLongW(ctypes.c_void_p(prev_hwnd), GWL_EXSTYLE) & WS_EX_TOPMOST):
                insert_after = None  # HWND_TOP：放到普通窗口层最顶（仍在所有置顶窗口之下）
            else:
                insert_after = prev_hwnd
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOACTIVATE = 0x0010
            u.SetWindowPos(
                ctypes.c_void_p(hwnd_target),
                ctypes.c_void_p(insert_after) if insert_after else None,
                0, 0, 0, 0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE,
            )
        except Exception:
            pass

    def _place_overlay_above_game(self, info) -> None:
        if self.overlay is None:
            return
        for w in (self.overlay, self.exit_bar, self.filter_bar):
            if w is not None and w.isVisible():
                self._place_window_above_game(int(w.winId()), info)

    @staticmethod
    def _lattice_sig(lat) -> Optional[tuple]:
        if not lat:
            return None
        try:
            return tuple(round(float(v), 1) for row in lat for pt in row for v in pt)
        except Exception:
            return None

    def _refresh_imm_payload(self) -> None:
        st = self.state
        guide = self.guide
        dex = self.dex
        # 仅更换角色网格页做筛选画框（角色详情页左侧竖列不画框）
        rpage = "grid" if st.role_page == "grid" else ""
        _sp, _cards, rver = role_filter.ROLE_SCAN.snapshot(rpage)
        key = (
            st.phase, st.stage, st.turn, st.battle_view, st.turn_live,
            st.costume_title, st.costume_level, st.role_live, st.costume_skill_tab,
            rpage, rver, tuple(sorted(self._role_filters)),
            (dex.synced_at, len(dex.roles)) if dex is not None else ("", 0),
            guide.version if guide is not None else "",
            self._imm_icon_serial,
        )
        view = st.battle_view if st.battle_view in ("2d", "3d") else "3d"
        gt = imm_core.GRID_TRACK
        if st.phase == "planning" and st.turn_live:
            # 格子位置来自共享跟踪状态：识别线程精修 / 快速角标跟踪线程随拖动实时更新；
            # 连续跟踪失败（lost）时 grid_ready=False → 隐藏格子蒙版（行动顺序列表保留）
            lat = gt.lattice(view)
            ready = bool(gt.tracking_ok(view))
            sig = (gt.version(view), ready, self._lattice_sig(lat))
        else:
            lat = None
            ready = False
            sig = None
        if key != self._imm_payload_key:
            self._imm_payload_key = key
            self._imm_payload = self._build_imm_payload()
            self._imm_lattice_sig = sig
            if self._imm_payload is not None \
                    and (self._imm_payload.get("kind") or "planning") == "planning":
                self._imm_payload["lattice"] = lat
                self._imm_payload["grid_ready"] = ready
            if self.overlay is not None:
                self.overlay.set_payload(self._imm_payload)
            return
        # 同一回合内格子跟踪持续更新（拖动画面/慢通道精修/lost 隐藏）→ 轻量刷新蒙版里的格点表
        if self._imm_payload is not None \
                and (self._imm_payload.get("kind") or "planning") == "planning" \
                and sig != self._imm_lattice_sig:
            self._imm_lattice_sig = sig
            self._imm_payload["lattice"] = lat
            self._imm_payload["grid_ready"] = ready
            if self.overlay is not None:
                self.overlay.set_payload(self._imm_payload)

    def _build_role_page_payload(self, page: str = "grid") -> dict:
        """更换角色网格页：按勾选的筛选条件生成画框列表（服装属性优先于角色属性）。"""
        _pg, cards, _ver = role_filter.ROLE_SCAN.snapshot("grid")
        selected = set(self._role_filters)
        frames: list[dict] = []
        dex = self.dex
        if dex is not None and selected and cards:
            for card in cards:
                role = dex.by_name(str(card.get("role") or ""))
                if role is None:
                    continue
                # 服装名 → 该角色的服装（有服装定位则优先按服装属性筛）
                costume = role_filter.match_role_costume(role, str(card.get("costume") or ""))
                colors = role_filter.role_filter_colors(role, selected, costume=costume)
                if colors:
                    frames.append({"bbox": card.get("bbox"), "colors": colors})
        return {"kind": "role_grid", "frames": frames,
                "clip": role_filter.ROLE_GRID["viewport"]}

    def _on_role_filter_toggled(self, key: str) -> None:
        """沉浸模式角色界面筛选勾选条点击：切换条件、记住、立即重绘画框。"""
        key = str(key or "")
        if key not in role_filter.FILTER_KEYS:
            return
        if key in self._role_filters:
            self._role_filters.discard(key)
        else:
            self._role_filters.add(key)
        if self.filter_bar is not None:
            self.filter_bar.set_filters(self._role_filters)
        self._save_ui_state()
        self._imm_payload_key = None  # 下一 tick 重建 payload（画框立即更新）

    def _build_costume_imm_payload(self) -> Optional[dict]:
        """沉浸模式角色服装页：生成右栏空白区的简略服饰信息标签 payload。"""
        st = self.state
        dex = self.dex
        if dex is None:
            return None
        raw_title = (st.costume_title or "").strip()
        res = roledex.resolve_costume(dex, raw_title, level=st.costume_level) if raw_title else None
        if res is None:
            return None
        role, costume, lv = res
        payload = imm_core.build_costume_labels(role, costume, lv)
        if payload is None:
            return None
        if role.avatar_url:
            self._ensure_icons([role.avatar_url])
        payload["avatar_pm"] = art.rounded_avatar(
            art.ICONS.pixmap(role.avatar_url), 40, 9, role.name)
        return payload

    def _build_imm_payload(self) -> Optional[dict]:
        """由当前追踪状态 + 攻略数据生成蒙版内容（只在页面/回合/角色/筛选/图标变化时重建）。"""
        st = self.state
        # 仅更换角色网格页做筛选画框（角色详情页左侧竖列不画框）
        if st.role_page == "grid":
            return self._build_role_page_payload("grid")
        # 服装展示页：仅「技能」页签显示右栏简略服饰标签
        # （简介/台词/皮肤/SD 及角色详情信息/装备等页面返回 None → 蒙版隐藏）
        if st.phase == "role_screen" and st.role_live and st.costume_skill_tab:
            return self._build_costume_imm_payload()
        guide = self.guide
        if guide is None or st.phase != "planning" or not st.turn_live \
                or st.turn is None or st.stage is None:
            return None
        stage = guide.stage(st.stage)
        if stage is None:
            return None
        rnd = stage.round_for_turn(st.turn)
        if rnd is None or (not rnd.cells and not rnd.order):
            return None
        view = st.battle_view if st.battle_view in ("2d", "3d") else "3d"

        def icon_pm(url: str):
            return art.ICONS.pixmap(url) if url else None

        cells = []
        for c in rnd.cells:
            if c.kind == "empty":
                continue
            cells.append({
                "row": c.row, "col": c.col, "order": c.order, "name": c.name,
                "action_type": c.action_type, "action": action_label(c.action_type),
                "skill": c.skill,
                "avatar_pm": art.rounded_avatar(icon_pm(c.avatar_url), 40, 9, c.name,
                                                dim=(c.action_type == "dead")),
            })
        order_items = []
        for o in rnd.order:
            order_items.append({
                "order": o.order, "name": o.name, "action_type": o.action_type,
                "action": action_label(o.action_type), "skill": o.skill, "kind": o.kind,
                "avatar_pm": art.rounded_avatar(icon_pm(o.avatar_url), 48, 10, o.name,
                                                dim=(o.action_type == "dead")),
                "action_pm": art.action_pixmap(o.action_type, 24, o.skill_icon_url, o.repel_url),
            })
        # 确保蒙版需要的头像/图标进入下载队列（下载完会触发 _on_icons_changed 重建蒙版）
        urls = [u for o in rnd.order for u in (o.avatar_url, o.skill_icon_url, o.repel_url) if u]
        urls += [c.avatar_url for c in rnd.cells if c.kind != "empty" and c.avatar_url]
        if urls:
            self._ensure_icons(urls)
        return {
            "kind": "planning",
            "stage": stage.index,
            "turn": rnd.turn,
            "view": view,
            "cells": cells,
            "order": order_items,
            "lattice": None,  # 稍后由 _refresh_imm_payload 填入 GRID_TRACK 的当前格点表
            "grid_ready": True,
            "notice": "",
        }

    def _tick_dock(self, force: bool = False) -> None:
        info = W.find_game_window() if (self.docked or self.immersion or self.pinned) else None
        if self.immersion:
            self._tick_immersion(info)
            return  # 沉浸模式下侧边窗口隐藏，不参与吸附
        if info is None:
            return
        if not self.docked:
            # 未吸附但“保持在游戏上方”：仅在游戏前台时维护 z-order（不全局置顶）
            if self.pinned and not info.minimized and self.isVisible():
                self._place_window_above_game(int(self.winId()), info)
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
        # pinned：保持在游戏窗口上方（仅当游戏在前台时按 z-order 插入；其它程序可自然盖住）
        if self.pinned:
            self._place_window_above_game(int(self.winId()), info)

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

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_title_for_width()

    def _update_title_for_width(self) -> None:
        """窄宽度（贴靠收窄时）下用短标题，给标题栏按钮腾出空间。"""
        narrow = self.width() < 398
        label = getattr(self, "_title_label", None)
        if label is not None:
            label.setText("BD2 指南" if narrow else "BD2 战术指南")
        dot = getattr(self, "_title_dot", None)
        if dot is not None:
            dot.setVisible(not narrow)

    # ------------------------------------------------------------- 退出清理

    def closeEvent(self, event) -> None:  # noqa: N802
        self._dock_timer.stop()
        if self.overlay is not None:
            try:
                self.overlay.close()
            except Exception:
                pass
        if self.exit_bar is not None:
            try:
                self.exit_bar.close()
            except Exception:
                pass
        if self.filter_bar is not None:
            try:
                self.filter_bar.close()
            except Exception:
                pass
        if self._tracker_thread is not None:
            self._tracker_thread.stop()
            self._tracker_thread.wait(2000)
        if self._corner_thread is not None:
            self._corner_thread.stop()
            self._corner_thread.wait(1500)
        if self._role_scan_thread is not None:
            self._role_scan_thread.stop()
            self._role_scan_thread.wait(2000)
        if self._refresh_thread is not None and self._refresh_thread.isRunning():
            self._refresh_thread.wait(800)
        if self._icon_thread is not None and self._icon_thread.isRunning():
            self._icon_thread.stop()
            self._icon_thread.wait(1500)
        if self._dex_thread is not None and self._dex_thread.isRunning():
            self._dex_thread.wait(4000)
        self._save_ui_state()
        super().closeEvent(event)
