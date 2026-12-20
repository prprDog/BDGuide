"""单帧画面检测：从游戏客户区截图里读出 回合 / 关卡 / 是否在战术教材页面。

所有 ROI 以 1920x1080 为参考坐标系，按当前窗口客户区尺寸等比缩放。
识别采用“固定位置小图 + 单行 OCR（rec-only）”，每次约 100ms。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from ..immersion import GRID_TRACK, detect_battle_view, is_costume_skill_tab
from ..roledex import parse_costume_title
from .ocr import RecOCR

REF_W, REF_H = 1920, 1080

# 参考坐标 ROI：(x1, y1, x2, y2)
ROIS: dict[str, tuple[int, int, int, int]] = {
    # 规划画面右下角 “TURN. N | BATTLE” 胶囊里的回合文字
    "turn": (1612, 958, 1702, 1018),
    # 关卡列表/弹窗页左上标题 “塔洛斯战术教材”
    "header_title": (235, 18, 535, 80),
    # 标题下方 “活动 还剩 N 天”
    "period": (236, 75, 425, 104),
    # 选关弹窗标题 “关卡N 普通”
    "popup_title": (490, 292, 668, 350),
    # 角色「服装」页：左上角 “服装名 +N”（右侧可能带入“强化预览”字样，解析时裁掉）
    "costume_title": (232, 20, 468, 82),
    # 角色「服装」页：左下角 “选择服装” 标记（仅服装展示页有）
    "costume_marker": (338, 946, 450, 986),
    # 角色界面：更换角色网格页标题（左上「更换角色」）
    "role_grid_title": (200, 15, 520, 80),
    # 角色详情页左侧菜单「信息」（信息/服装/装备/谈心 各页签通用）
    "role_menu_info": (225, 110, 330, 160),
}

_OCR_FIX = str.maketrans({
    "O": "0", "o": "0", "Q": "0", "D": "0",
    "I": "1", "l": "1", "i": "1", "|": "1", "L": "1",
    "Z": "2", "z": "2",
    "S": "5", "s": "5",
    "B": "8",
    "g": "9", "q": "9",
})


@dataclass
class RawDetection:
    turn: Optional[int] = None
    stage: Optional[int] = None
    title_seen: bool = False
    period_days: Optional[int] = None
    # 选关弹窗关卡号 OCR 置信度（≥0.80 时 Tracker 直接单帧确认，避免快速点战斗漏关）
    stage_score: float = 0.0
    # 角色服装展示页
    role_marker: bool = False
    costume_title: str = ""
    costume_level: Optional[int] = None
    # 服装页右栏当前是否选中「技能」页签（简介/台词/皮肤/SD 页签为 False）
    costume_skill_tab: bool = False
    # 角色界面页面：更换角色网格页 / 角色详情页（信息、服装、装备、谈心等）
    role_grid: bool = False
    role_detail: bool = False
    # 战斗规划画面视角："2d"（俯视网格）或 "3d"（透视场景）
    battle_view: str = ""
    texts: dict[str, str] = field(default_factory=dict)

    @property
    def has_signal(self) -> bool:
        return self.turn is not None or self.title_seen or self.role_marker


def _digits(token: str) -> str:
    return token.translate(_OCR_FIX)


def parse_turn(text: str) -> Optional[int]:
    """从 OCR 文本中解析回合号，例如 'TURN.3' / 'TURN, 12' / 'TURN.I'。"""
    if not text:
        return None
    t = text.upper().replace(" ", "")
    m = re.search(r"TURN[^0-9A-Z]*([0-9A-Z]{1,2})", t)
    if not m:
        m = re.search(r"TURN([0-9A-Z]{1,2})", t)
    if not m:
        return None
    raw = _digits(m.group(1))
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return None
    # 取合理范围内的回合号（1~99）；OCR 多读一位时优先两位
    value = int(digits)
    if 1 <= value <= 99:
        return value
    return None


def parse_stage(text: str) -> Optional[int]:
    """从弹窗标题 OCR 文本解析关卡号，例如 '关卡1普通' -> 1。"""
    if not text or "关" not in text:
        return None
    m = re.search(r"关\s*卡?\s*([0-9A-Za-z]{1,2})", text)
    if not m:
        m = re.search(r"关\s*([0-9A-Za-z]{1,2})", text)
    if not m:
        return None
    raw = _digits(m.group(1))
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return None
    value = int(digits)
    return value if 1 <= value <= 99 else None


def parse_period_days(text: str) -> Optional[int]:
    if not text:
        return None
    m = re.search(r"(?:还剩|剩)\s*([0-9A-Za-z]{1,2})\s*天?", text)
    if not m:
        return None
    raw = _digits(m.group(1))
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return None
    value = int(digits)
    return value if 0 <= value <= 120 else None


def _looks_like_tactics_title(text: str) -> bool:
    if not text:
        return False
    if "教材" in text:
        return True
    # OCR 偶发错字时的宽松匹配
    return ("战术" in text and "材" in text) or ("塔洛" in text and "斯" in text)


class Detector:
    def __init__(self, ocr: Optional[RecOCR] = None) -> None:
        self.ocr = ocr or RecOCR()

    def _crop(self, frame, name: str, scale_x: float, scale_y: float):
        x1, y1, x2, y2 = ROIS[name]
        h, w = frame.shape[:2]
        ax1 = max(0, min(w - 1, int(round(x1 * scale_x))))
        ay1 = max(0, min(h - 1, int(round(y1 * scale_y))))
        ax2 = max(ax1 + 1, min(w, int(round(x2 * scale_x))))
        ay2 = max(ay1 + 1, min(h, int(round(y2 * scale_y))))
        return frame[ay1:ay2, ax1:ax2]

    def _read(self, frame, name: str, sx: float, sy: float) -> tuple[str, float]:
        return self.ocr.read(self._crop(frame, name, sx, sy))

    def detect(self, frame_bgr) -> RawDetection:
        """frame_bgr: 游戏客户区截图的 BGR numpy 数组。"""
        det = RawDetection()
        if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
            return det
        h, w = frame_bgr.shape[:2]
        sx, sy = w / REF_W, h / REF_H

        # 1) 规划画面：TURN 胶囊
        text, score = self._read(frame_bgr, "turn", sx, sy)
        det.texts["turn"] = f"{text}({score:.2f})"
        if score >= 0.35:
            turn = parse_turn(text)
            if turn is not None:
                det.turn = turn
                # 仅规划画面需要区分 2D/3D 视角（沉浸模式站位蒙版用）
                view = detect_battle_view(frame_bgr)
                det.battle_view = view
                # 格子位置共享跟踪：帧间模板跟踪（与沉浸模式快速角标跟踪线程共用状态）
                GRID_TRACK.track(frame_bgr, view)
                return det

        # 2) 选关弹窗标题（提前读：弹窗可能一闪而过；命中即返回，不再多读标题/天数）
        popup, pscore = self._read(frame_bgr, "popup_title", sx, sy)
        det.texts["popup"] = f"{popup}({pscore:.2f})"
        if pscore >= 0.35 and "关" in popup:
            stage = parse_stage(popup)
            if stage is not None:
                det.stage = stage
                det.stage_score = round(float(pscore), 2)
                det.title_seen = True
                return det

        # 3) 关卡列表 / 左上标题 + 标题下方活动剩余天数
        text, score = self._read(frame_bgr, "header_title", sx, sy)
        det.texts["header"] = f"{text}({score:.2f})"
        title_seen = _looks_like_tactics_title(text) and (score >= 0.4 or "教材" in text)
        if title_seen:
            det.title_seen = True
            ptext, pscore = self._read(frame_bgr, "period", sx, sy)
            det.texts["period"] = f"{ptext}({pscore:.2f})"
            if pscore >= 0.35:
                det.period_days = parse_period_days(ptext)

        # 4) 角色「服装」展示页：左下角“选择服装”标记 + 左上角“服装名 (+N)”
        if det.turn is None and not det.title_seen and det.stage is None:
            mtext, mscore = self._read(frame_bgr, "costume_marker", sx, sy)
            det.texts["marker"] = f"{mtext}({mscore:.2f})"
            if mscore >= 0.45 and ("服装" in mtext or "服裝" in mtext or "选择" in mtext):
                det.role_marker = True
                # 服装展示页属于角色详情页框架（左侧角色头像竖列同样画筛选框）
                det.role_detail = True
                # 只有「技能」页签才显示沉浸标签（简介/台词/皮肤/SD 页签隐藏）
                det.costume_skill_tab = is_costume_skill_tab(frame_bgr)
                ttext, tscore = self._read(frame_bgr, "costume_title", sx, sy)
                det.texts["costume"] = f"{ttext}({tscore:.2f})"
                if tscore >= 0.35:
                    name, level = parse_costume_title(ttext)
                    det.costume_title = name
                    det.costume_level = level
            else:
                # 5) 角色界面：更换角色网格页标题 / 角色详情页左侧「信息」菜单
                gtext, gscore = self._read(frame_bgr, "role_grid_title", sx, sy)
                det.texts["role_grid"] = f"{gtext}({gscore:.2f})"
                if gscore >= 0.5 and "更换" in gtext:
                    det.role_grid = True
                else:
                    itext, iscore = self._read(frame_bgr, "role_menu_info", sx, sy)
                    det.texts["role_menu"] = f"{itext}({iscore:.2f})"
                    if iscore >= 0.55 and "信息" in itext:
                        det.role_detail = True

        return det
