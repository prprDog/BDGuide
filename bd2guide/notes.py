"""关卡注释（remark）解析：把作者的攻略注释拆成按回合的要点。

注释写法不统一，因此这里的原则是：
- 原文永远完整保留（NoteHint.text）；
- 能确定性解析的（第 N 回合、N 号位、N 级爆发、剩 N SP）转成结构化字段；
- 解析不了的只做展示，不猜测。
"""
from __future__ import annotations

import re
from typing import Optional

from .model import BurstHint, NoteHint, RoundInfo

_TURN_RE = re.compile(r"^第?(\d+)\s*回合[\s，,：:]*")
_BURST_RE = re.compile(
    r"(?:开)?([^，,。；;（(]+?)\s*[（(]\s*([0-9一二两三四五六])\s*号?\s*位\s*[）)]\s*[，,：:\s]*([0-9一二两三四五六])\s*级爆发"
)
_BURST_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6}


def _num(token: str) -> Optional[int]:
    token = token.strip()
    if token.isdigit():
        return int(token)
    return _BURST_CN.get(token)


def _to_int(token: str) -> Optional[int]:
    token = token.strip()
    if token.isdigit():
        return int(token)
    return _BURST_CN.get(token)


def detect_flags(remark: str) -> list[str]:
    flags: list[str] = []
    text = remark or ""
    if re.search(r"(?:不开|无|无需|不用|不需要|不需)爆发", text):
        flags.append("不开爆发")
    if re.search(r"忽略\s*SP", text, re.IGNORECASE):
        flags.append("忽略SP")
    return flags


def _resolve_alias(alias: str, round_info: Optional[RoundInfo], aliases: dict[str, str]) -> str:
    alias = alias.strip()
    if not alias:
        return ""
    if alias in aliases:
        return aliases[alias]
    if round_info is None:
        return ""
    for cell in round_info.cells:
        if cell.kind == "empty":
            continue
        candidates = [cell.name, cell.skin, cell.skill]
        for cand in candidates:
            if not cand:
                continue
            if alias == cand or alias in cand or cand in alias:
                return cell.name
    return ""


def parse_note_line(line: str) -> NoteHint:
    """解析单行注释。"""
    text = line.strip()
    m = _TURN_RE.match(text)
    if not m:
        return NoteHint(text=text, turn=None, kind="general")

    turn = int(m.group(1))
    hint = NoteHint(text=text, turn=turn, kind="turn")

    sp_m = re.search(r"剩\s*(\d+)\s*sp", text, re.IGNORECASE)
    if sp_m:
        hint.sp_left = int(sp_m.group(1))

    for bm in _BURST_RE.finditer(text):
        alias = bm.group(1).strip()
        position = _to_int(bm.group(2))
        level = _to_int(bm.group(3))
        hint.bursts.append(BurstHint(who_alias=alias, position=position, level=level))
    return hint


def parse_remark(
    remark: str,
    rounds: list[RoundInfo],
    aliases: Optional[dict[str, str]] = None,
) -> tuple[list[NoteHint], list[str]]:
    """解析整段关卡注释。

    返回 (notes, flags)：
    - notes: 全部有效行（kind=turn 的带 turn 号）；
    - flags: 关卡级标记，如 ["不开爆发", "忽略SP"]。

    对 turn 行会用对应回合的 ourSortData（N号位）或别名表解析爆发角色。
    """
    aliases = aliases or {}
    notes: list[NoteHint] = []
    for raw_line in (remark or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        hint = parse_note_line(line)
        if hint.kind == "turn":
            round_info = next((r for r in rounds if r.turn == hint.turn), None)
            for b in hint.bursts:
                if b.position and round_info and 1 <= b.position <= len(round_info.order):
                    b.who = round_info.order[b.position - 1].name
                    b.via = "position"
                else:
                    who = _resolve_alias(b.who_alias, round_info, aliases)
                    if who:
                        b.who = who
                        b.via = "alias"
        notes.append(hint)
    return notes, detect_flags(remark or "")
