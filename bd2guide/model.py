"""攻略数据模型（可 JSON 序列化）。"""
from __future__ import annotations

import datetime as _dt
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

SCHEMA_VERSION = 2  # 缓存结构版本：2 起带图标 URL（avatar_url / skill_icon_url / repel_url）

ACTION_LABELS = {
    "skills": "技能",
    "damage": "普通攻击",
    "repel": "击退",
    "dead": "无法战斗",
}

KIND_LABELS = {
    "role": "角色",
    "pet": "召唤物",
}


def action_label(action_type: str) -> str:
    return ACTION_LABELS.get(action_type, action_type or "")


@dataclass
class Cell:
    """棋盘单格（4 列 x 3 行）。row/col 从 1 开始。"""

    row: int
    col: int
    kind: str = "empty"  # empty / role / pet
    name: str = ""
    skin: str = ""
    skill: str = ""
    strengthen: str = ""
    action_type: str = ""
    sp: int = 0
    cd: int = 0
    order: int = 0  # 1-based 行动顺序，0 表示未匹配到
    # gamekee 数据里自带的游戏图标 URL（协议相对，展示时经 icons.fix_image_url 改写）
    avatar_url: str = ""  # 服装头像 currentSkin.icon
    skill_icon_url: str = ""  # 技能图标 currentSkin.skill_icon
    repel_url: str = ""  # 击退图标 currentSkin.repel

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Cell":
        return cls(**{k: d.get(k, f.default) for k, f in cls.__dataclass_fields__.items()})


@dataclass
class OrderItem:
    """该回合行动顺序（ourSortData），order 从 1 开始即“N号位”。"""

    order: int
    name: str
    kind: str = "role"
    action_type: str = ""
    skin: str = ""
    skill: str = ""
    avatar_url: str = ""
    skill_icon_url: str = ""
    repel_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "OrderItem":
        return cls(**{k: d.get(k, f.default) for k, f in cls.__dataclass_fields__.items()})


@dataclass
class BurstHint:
    """从注释里解析出的爆发操作。"""

    who_alias: str
    position: Optional[int] = None  # N号位
    level: Optional[int] = None  # 爆发等级
    who: str = ""  # 解析出的角色名（可能为空）
    via: str = ""  # position / alias / ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "BurstHint":
        return cls(**{k: d.get(k, f.default) for k, f in cls.__dataclass_fields__.items()})


@dataclass
class NoteHint:
    """关卡注释中的一行。turn 为空表示通用备注/作者留言。"""

    text: str
    turn: Optional[int] = None
    kind: str = "general"  # turn / general
    bursts: list[BurstHint] = field(default_factory=list)
    sp_left: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "NoteHint":
        return cls(
            text=d.get("text", ""),
            turn=d.get("turn"),
            kind=d.get("kind", "general"),
            bursts=[BurstHint.from_dict(b) for b in d.get("bursts", [])],
            sp_left=d.get("sp_left"),
        )


@dataclass
class RoundInfo:
    """一个我方行动回合。turn 为攻略/模拟器显示的回合号（1, 3, 5...）。"""

    turn: int
    index: int = 0  # 在 roundInfos 中的下标（0-based）
    extra_add: int = 0
    cells: list[Cell] = field(default_factory=list)
    order: list[OrderItem] = field(default_factory=list)
    remark: str = ""
    hints: list[NoteHint] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn": self.turn,
            "index": self.index,
            "extra_add": self.extra_add,
            "cells": [c.to_dict() for c in self.cells],
            "order": [o.to_dict() for o in self.order],
            "remark": self.remark,
            "hints": [h.to_dict() for h in self.hints],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RoundInfo":
        return cls(
            turn=d.get("turn", 0),
            index=d.get("index", 0),
            extra_add=d.get("extra_add", 0),
            cells=[Cell.from_dict(c) for c in d.get("cells", [])],
            order=[OrderItem.from_dict(o) for o in d.get("order", [])],
            remark=d.get("remark", ""),
            hints=[NoteHint.from_dict(h) for h in d.get("hints", [])],
        )


@dataclass
class Stage:
    index: int  # 关卡号
    name: str = ""
    remark: str = ""
    sp_total: int = 0
    sp_round_add: int = 0
    temp_id: int = 0
    rounds: list[RoundInfo] = field(default_factory=list)
    notes: list[NoteHint] = field(default_factory=list)  # 通用备注（不含按回合的行）
    flags: list[str] = field(default_factory=list)  # 例如：不开爆发 / 忽略SP

    def round_for_turn(self, turn: int) -> Optional[RoundInfo]:
        for r in self.rounds:
            if r.turn == turn:
                return r
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "remark": self.remark,
            "sp_total": self.sp_total,
            "sp_round_add": self.sp_round_add,
            "temp_id": self.temp_id,
            "rounds": [r.to_dict() for r in self.rounds],
            "notes": [n.to_dict() for n in self.notes],
            "flags": self.flags,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Stage":
        return cls(
            index=d.get("index", 0),
            name=d.get("name", ""),
            remark=d.get("remark", ""),
            sp_total=d.get("sp_total", 0),
            sp_round_add=d.get("sp_round_add", 0),
            temp_id=d.get("temp_id", 0),
            rounds=[RoundInfo.from_dict(r) for r in d.get("rounds", [])],
            notes=[NoteHint.from_dict(n) for n in d.get("notes", [])],
            flags=list(d.get("flags", [])),
        )


_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}


def cn_to_int(text: str) -> Optional[int]:
    """中文数字转整数，支持 1~99（如 十一、二十三）；纯阿拉伯数字直接转。"""
    text = text.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(text) == 1 and text in _CN_DIGITS:
        return _CN_DIGITS[text]
    total = 0
    for ch in text:
        if ch not in _CN_DIGITS:
            return None
        total = total * 10 + _CN_DIGITS[ch]
    return total


@dataclass
class Season:
    title: str = ""  # 例如“第十一赛季攻略”
    number: Optional[int] = None
    date_text: str = ""  # 例如“12月17日~1月14日”
    start_month: Optional[int] = None
    start_day: Optional[int] = None
    end_month: Optional[int] = None
    end_day: Optional[int] = None

    def date_range(self, today: Optional[_dt.date] = None) -> Optional[tuple[_dt.date, _dt.date]]:
        """把“12月17日~1月14日”解析成一个具体的日期区间（自动处理跨年）。"""
        if None in (self.start_month, self.start_day, self.end_month, self.end_day):
            return None
        today = today or _dt.date.today()
        sm, sd, em, ed = self.start_month, self.start_day, self.end_month, self.end_day
        best: Optional[tuple[_dt.date, _dt.date, int]] = None
        for year in (today.year - 1, today.year, today.year + 1):
            try:
                start = _dt.date(year, sm, sd)
                end_year = year + 1 if (em, ed) < (sm, sd) else year
                end = _dt.date(end_year, em, ed)
            except ValueError:
                continue
            if start <= today <= end:
                return start, end
            dist = min(abs((today - start).days), abs((today - end).days))
            if best is None or dist < best[2]:
                best = (start, end, dist)
        return (best[0], best[1]) if best else None

    def covers(self, today: Optional[_dt.date] = None) -> bool:
        rng = self.date_range(today)
        if rng is None:
            return True  # 没有日期信息时不做否定判断
        today = today or _dt.date.today()
        return rng[0] <= today <= rng[1]

    def days_left(self, today: Optional[_dt.date] = None) -> Optional[int]:
        rng = self.date_range(today)
        if rng is None:
            return None
        today = today or _dt.date.today()
        return (rng[1] - today).days

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Season":
        return cls(**{k: d.get(k, f.default) for k, f in cls.__dataclass_fields__.items()})


@dataclass
class Guide:
    content_id: int = 0
    url: str = ""
    post_title: str = ""  # gamekee 帖子标题（可能滞后）
    updated_at: int = 0
    version: str = ""
    fetched_at: str = ""
    schema: int = SCHEMA_VERSION
    season: Season = field(default_factory=Season)
    stages: list[Stage] = field(default_factory=list)

    def stage(self, index: int) -> Optional[Stage]:
        for s in self.stages:
            if s.index == index:
                return s
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "content_id": self.content_id,
            "url": self.url,
            "post_title": self.post_title,
            "updated_at": self.updated_at,
            "version": self.version,
            "fetched_at": self.fetched_at,
            "schema": self.schema,
            "season": self.season.to_dict(),
            "stages": [s.to_dict() for s in self.stages],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Guide":
        return cls(
            content_id=d.get("content_id", 0),
            url=d.get("url", ""),
            post_title=d.get("post_title", ""),
            updated_at=d.get("updated_at", 0),
            version=d.get("version", ""),
            fetched_at=d.get("fetched_at", ""),
            schema=d.get("schema", 1),
            season=Season.from_dict(d.get("season", {})),
            stages=[Stage.from_dict(s) for s in d.get("stages", [])],
        )
