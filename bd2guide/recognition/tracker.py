"""状态平滑：把逐帧 RawDetection 变成稳定的界面状态（阶段 / 关卡 / 回合）。

规则：
- 回合号连续两帧读到同一个新值才切换（避免误读/动画抖动导致的闪烁）；首次直接接受。
- 关卡号来自选关弹窗，同样连续两帧一致才更新；之后进入战斗/结算不再显示关卡号时沿用记忆值。
- 从规划画面切到战斗执行时（TURN 胶囊消失），相位变为 battle，保留最近一次回合；
  长时间没有战术教材相关信号则回到 not_in_tactics。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from .detector import RawDetection

GRACE = 2.5  # 页面切换过渡的宽限时间（秒）
BATTLE_HOLD = 120.0  # 进入战斗后保持“in tactics”上下文的最长时间（秒）


@dataclass
class TrackerState:
    phase: str = "not_in_tactics"
    # phase: no_window / not_in_tactics / stage_list / stage_popup / planning / battle / role_screen
    stage: Optional[int] = None
    turn: Optional[int] = None  # 仅 planning 相位下有效（当前画面上的 TURN）
    last_turn: Optional[int] = None  # 最近一次稳定回合号（战斗期间保留）
    in_tactics: bool = False
    game_period_days: Optional[int] = None
    stage_changed: bool = False
    turn_changed: bool = False
    entered_tactics: bool = False
    # 角色服装展示页（phase == "role_screen" 时有效）
    costume_title: str = ""
    costume_level: Optional[int] = None
    # 战斗规划画面视角（phase == "planning" 时有效）："2d" / "3d"
    battle_view: str = ""
    # 当轮检测是否真的读到了 TURN 胶囊（沉浸蒙版用：一旦读不到立即消失，不等平滑宽限）
    turn_live: bool = False
    # 实时精修/跟踪后的格子角点（4×5 参考坐标，lattice[m][k]；仅 planning 相位有效）
    battle_lattice: Optional[list] = None
    timestamp: float = field(default_factory=time.time)
    debug: str = ""


class Tracker:
    def __init__(self) -> None:
        self.phase = "not_in_tactics"
        self.stage: Optional[int] = None
        self.turn: Optional[int] = None
        self.last_turn: Optional[int] = None
        self.in_tactics = False
        self.game_period_days: Optional[int] = None
        self.last_signal_ts: Optional[float] = None
        self.last_kind: str = ""  # planning / list / popup
        self.turn_cand: Optional[int] = None
        self.turn_cand_count = 0
        self.stage_cand: Optional[int] = None
        self.stage_cand_count = 0
        self._prev_in_tactics = False
        # 角色服装展示页
        self.costume_title = ""
        self.costume_level: Optional[int] = None
        self.costume_cand: Optional[tuple[str, Optional[int]]] = None
        self.costume_cand_count = 0
        # 战斗规划画面视角
        self.battle_view = ""
        self.turn_live = False
        # 格子实时精修/跟踪：按视角保存指数平滑后的格点表（EMA），跨帧稳定
        self._lattice_ema: dict[str, list] = {}
        self.battle_lattice: Optional[list] = None

    def _update_lattice(self, view: str, measured: list) -> None:
        old = self._lattice_ema.get(view)
        try:
            if old is None:
                ema = [[[float(x), float(y)] for x, y in row] for row in measured]
            else:
                ema = []
                for m, row in enumerate(measured):
                    ema_row = []
                    for k, pt in enumerate(row):
                        ox, oy = old[m][k]
                        ema_row.append([ox * 0.55 + float(pt[0]) * 0.45,
                                        oy * 0.55 + float(pt[1]) * 0.45])
                    ema.append(ema_row)
            self._lattice_ema[view] = ema
        except Exception:
            pass

    def reset_for_no_window(self, now: Optional[float] = None) -> TrackerState:
        now = now if now is not None else time.time()
        self.phase = "no_window"
        self.turn = None
        self.in_tactics = False
        self.last_kind = ""
        self.turn_cand = None
        self.turn_cand_count = 0
        self.stage_cand = None
        self.stage_cand_count = 0
        self.costume_title = ""
        self.costume_level = None
        self.costume_cand = None
        self.costume_cand_count = 0
        self.battle_view = ""
        self.turn_live = False
        self.battle_lattice = None
        self.last_signal_ts = None
        return self._state(now, stage_changed=False, turn_changed=False, entered=False)

    def _state(self, now: float, *, stage_changed: bool, turn_changed: bool,
               entered: bool, debug: str = "") -> TrackerState:
        in_role = self.phase == "role_screen"
        return TrackerState(
            phase=self.phase,
            stage=self.stage,
            turn=self.turn if self.phase == "planning" else None,
            last_turn=self.last_turn,
            in_tactics=self.in_tactics,
            game_period_days=self.game_period_days,
            stage_changed=stage_changed,
            turn_changed=turn_changed,
            entered_tactics=entered,
            costume_title=self.costume_title if in_role else "",
            costume_level=self.costume_level if in_role else None,
            battle_view=self.battle_view if self.phase == "planning" else "",
            turn_live=bool(self.turn_live and self.phase == "planning"),
            battle_lattice=self.battle_lattice if self.phase == "planning" else None,
            timestamp=now,
            debug=debug,
        )

    def update(self, det: RawDetection, now: Optional[float] = None) -> TrackerState:
        now = now if now is not None else time.time()
        stage_changed = False
        turn_changed = False

        # ---- 回合号平滑 ----
        if det.turn is not None:
            if self.turn == det.turn and self.phase == "planning":
                self.turn_cand = None
                self.turn_cand_count = 0
            else:
                if det.turn == self.turn_cand:
                    self.turn_cand_count += 1
                else:
                    self.turn_cand = det.turn
                    self.turn_cand_count = 1
                if self.turn is None or self.turn_cand_count >= 2 or self.phase != "planning":
                    if self.turn != det.turn:
                        self.turn = det.turn
                        self.last_turn = det.turn
                        turn_changed = True
                    else:
                        self.last_turn = det.turn
                    self.turn_cand = None
                    self.turn_cand_count = 0
        else:
            self.turn_cand = None
            self.turn_cand_count = 0

        # ---- 关卡号平滑（来自选关弹窗）----
        if det.stage is not None:
            if det.stage == self.stage_cand:
                self.stage_cand_count += 1
            else:
                self.stage_cand = det.stage
                self.stage_cand_count = 1
            if (self.stage is None and self.stage_cand_count >= 1) or self.stage_cand_count >= 2:
                if det.stage != self.stage:
                    self.stage = det.stage
                    stage_changed = True
                self.stage_cand = None
                self.stage_cand_count = 0
        else:
            self.stage_cand = None
            self.stage_cand_count = 0

        if det.period_days is not None:
            self.game_period_days = det.period_days

        # ---- 角色服装标题平滑（换服装时需连续两帧一致；首次直接接受）----
        if det.role_marker:
            title = (det.costume_title or "").strip()
            level = det.costume_level
            if title:
                if self.phase == "role_screen" and title == self.costume_title:
                    self.costume_cand = None
                    self.costume_cand_count = 0
                    if level is not None:
                        self.costume_level = level
                else:
                    cand = (title, level)
                    if cand == self.costume_cand:
                        self.costume_cand_count += 1
                    else:
                        self.costume_cand = cand
                        self.costume_cand_count = 1
                    if self.phase != "role_screen" or not self.costume_title \
                            or self.costume_cand_count >= 2:
                        self.costume_title = title
                        self.costume_level = level
                        self.costume_cand = None
                        self.costume_cand_count = 0
            elif self.phase == "role_screen" and level is not None and self.costume_title:
                self.costume_level = level
        else:
            self.costume_cand = None
            self.costume_cand_count = 0

        # ---- 相位 ----
        self.turn_live = det.turn is not None
        if det.turn is not None:
            self.phase = "planning"
            self.last_kind = "planning"
            self.last_signal_ts = now
            self.in_tactics = True
            if det.battle_view:
                self.battle_view = det.battle_view
            if det.lattice is not None:
                self._update_lattice(self.battle_view or "3d", det.lattice)
            # 本帧没检出角标时沿用该视角上次平滑结果（首次则 None → 用内置标定）
            self.battle_lattice = self._lattice_ema.get(self.battle_view or "3d")
        elif det.title_seen:
            self.phase = "stage_popup" if det.stage is not None else "stage_list"
            self.last_kind = "popup" if det.stage is not None else "list"
            self.last_signal_ts = now
            self.in_tactics = True
        elif det.role_marker:
            self.phase = "role_screen"
            self.last_kind = "role"
            self.last_signal_ts = now
            self.in_tactics = False
        elif self.in_tactics and self.last_signal_ts is not None:
            dt = now - self.last_signal_ts
            if dt <= GRACE:
                pass  # 页面切换过渡，保持原相位
            elif self.last_kind == "planning" and dt <= BATTLE_HOLD:
                self.phase = "battle"
            elif self.last_kind == "popup" and dt <= GRACE * 2:
                # 弹窗可能关闭进入过场，短暂保持
                pass
            else:
                self.phase = "not_in_tactics"
                self.in_tactics = False
        elif self.last_kind == "role" and self.last_signal_ts is not None \
                and now - self.last_signal_ts <= GRACE:
            pass  # 角色界面 OCR 偶发丢帧，短暂保持
        else:
            self.phase = "not_in_tactics"
            self.in_tactics = False

        entered = self.in_tactics and not self._prev_in_tactics
        self._prev_in_tactics = self.in_tactics

        debug = " ".join(f"{k}={v}" for k, v in det.texts.items())
        return self._state(now, stage_changed=stage_changed, turn_changed=turn_changed,
                           entered=entered, debug=debug)
