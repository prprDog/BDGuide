"""卡片内容的富文本渲染。"""
from __future__ import annotations

import html

from ..model import RoundInfo, Stage, action_label
from . import theme


def esc(text) -> str:
    return html.escape(str(text or ""))


def _find_cell(rnd: RoundInfo, order: int):
    for c in rnd.cells:
        if c.kind != "empty" and c.order == order:
            return c
    return None


def build_order_items(rnd: RoundInfo) -> list[str]:
    """每个行动顺序项返回一段富文本（不用表格，避免窄窗口下不换行撑宽）。"""
    if not rnd.order:
        return [f"<span style='color:{theme.DIM}; font-size:12px;'>本回合没有行动数据</span>"]
    rows: list[str] = []
    for item in rnd.order:
        cell = _find_cell(rnd, item.order)
        action = action_label(item.action_type)
        color = theme.ACTION_COLORS.get(item.action_type, theme.MUTED)
        line1 = (
            f"<span style='color:{theme.ACCENT}; font-size:14px; font-weight:800;'>{item.order}</span>&nbsp;"
            f"<span style='color:{theme.TEXT}; font-size:13px; font-weight:700;'>{esc(item.name)}</span>&nbsp;"
            f"<span style='color:{color}; font-size:12px; font-weight:700;'>{esc(action)}</span>"
        )
        if item.skill:
            line1 += f"<span style='color:#a9bdd8; font-size:12px;'> · {esc(item.skill)}</span>"
        meta = []
        if cell is not None:
            meta.append(f"坐标 第{cell.row}行·第{cell.col}列")
        if item.kind == "pet":
            meta.append("召唤物")
        elif item.skin:
            meta.append(f"服装「{item.skin}」")
        if cell is not None and cell.strengthen:
            meta.append(cell.strengthen)
        if cell is not None and cell.sp > 0:
            meta.append(f"SP {cell.sp}")
        if cell is not None and cell.cd > 0:
            meta.append(f"CD {cell.cd}")
        line2 = f"<span style='color:{theme.MUTED}; font-size:11px;'>{esc(' ｜ '.join(meta))}</span>"
        rows.append(f"<div style='margin-bottom:5px;'>{line1}<br>{line2}</div>")
    return rows


def build_overview_html(stage: Stage) -> str:
    if not stage.rounds:
        return f"<span style='color:{theme.DIM};'>本关没有回合数据</span>"
    parts = []
    for r in stage.rounds:
        orders = " ".join(
            f"<span style='color:{theme.ACCENT};font-weight:700;'>{o.order}</span> {esc(o.name)}"
            f"<span style='color:{theme.MUTED};'>({esc(action_label(o.action_type))})</span>"
            for o in r.order
        )
        extra = f" <span style='color:{theme.TEAL};font-weight:700;'>额外 +{r.extra_add} SP</span>" if r.extra_add else ""
        parts.append(
            f"<div style='margin-bottom:5px;'>"
            f"<span style='color:{theme.TEXT};font-weight:700;'>回合 {r.turn}</span>{extra}"
            f"<span style='color:{theme.MUTED};'> ｜ </span>{orders}</div>"
        )
    return "".join(parts)


def build_notes_html(stage: Stage, extra_remark: str = "") -> str:
    lines = []
    if extra_remark:
        lines.append(extra_remark)
    for n in stage.notes:
        lines.append(n.text)
    if not lines:
        return ""
    items = "".join(
        f"<div style='margin-bottom:3px;'>· {esc(line)}</div>" for line in lines
    )
    return f"<div style='color:{theme.MUTED}; font-size:12px;'>{items}</div>"
