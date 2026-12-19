"""gamekee 战术教材攻略抓取与结构化解析。

接口来自前端 bundle 逆向（2026-12 实测）：
- GET /v1/wiki/entry?alias=zsca2                          → 目录树，找“战术教材攻略”节点的 content_id
- GET /v1/content/detail/{content_id}                     → 帖子元数据（updated_at / version / content_cdn）
- GET {content_cdn}  (Referer: https://www.gamekee.com/)  → 正文（Slate JSON 字符串）
- GET /v1/userBattleTemp/detail?id={tempId}               → 每关阵容模拟器数据（content 为 JSON 字符串）

注意：同一篇帖子按赛季持续更新，帖子标题可能滞后，赛季以正文 header4 为准。
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import time
from typing import Any, Callable, Optional

import requests

from .model import (
    Cell,
    Guide,
    NoteHint,
    OrderItem,
    RoundInfo,
    Season,
    Stage,
    cn_to_int,
)
from .notes import parse_remark

BASE = "https://www.gamekee.com"
API = BASE + "/v1"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

COMMON_HEADERS = {
    "User-Agent": USER_AGENT,
    "game-alias": "zsca2",
    "X-Requested-With": "XMLHttpRequest",
    "Lang": "zh-cn",
    "device-num": "1",
}

ProgressFn = Optional[Callable[[str], None]]


class GameKeeError(RuntimeError):
    pass


def _make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(COMMON_HEADERS)
    return s


def _get_json(session: requests.Session, url: str, *, params: dict | None = None,
              headers: dict | None = None, timeout: float = 20.0, retries: int = 2) -> Any:
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            r = session.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code == 200 and r.text.lstrip().startswith(("{", "[")):
                return r.json()
            last_err = GameKeeError(f"HTTP {r.status_code} {url}")
        except Exception as e:  # noqa: BLE001
            last_err = e
        if attempt < retries:
            time.sleep(0.8 * (attempt + 1))
    raise GameKeeError(f"请求失败：{url}（{last_err}）")


def _walk_nodes(nodes: list[dict]):
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        yield n
        for key in ("children", "child"):
            yield from _walk_nodes(n.get(key) or [])


def _node_text(node: Any) -> str:
    if isinstance(node, dict):
        if isinstance(node.get("text"), str):
            return node["text"]
        return "".join(_node_text(c) for c in (node.get("children") or []))
    if isinstance(node, list):
        return "".join(_node_text(c) for c in node)
    return ""


# --------------------------------------------------------------------------- #
# 接口层
# --------------------------------------------------------------------------- #

def find_guide_entry(session: requests.Session, entry_name: str = "战术教材攻略") -> dict:
    """在 wiki 目录树里找到“战术教材攻略”节点，返回含 content_id 的节点。"""
    data = _get_json(session, f"{API}/wiki/entry", params={"alias": "zsca2"})
    nodes = (data.get("data") or {}).get("entry_list") or []
    candidates = []
    for n in _walk_nodes(nodes):
        name = (n.get("name") or "").strip()
        cid = n.get("content_id") or n.get("contentId")
        if cid and "战术教材" in name and "攻略" in name:
            candidates.append(n)
    if not candidates:
        # 放宽：只要名字含“战术教材”且有 content_id
        for n in _walk_nodes(nodes):
            name = (n.get("name") or "").strip()
            cid = n.get("content_id") or n.get("contentId")
            if cid and "战术教材" in name:
                candidates.append(n)
    if not candidates:
        raise GameKeeError("wiki 目录里没有找到“战术教材攻略”节点")
    exact = [n for n in candidates if (n.get("name") or "").strip() == entry_name]
    return (exact or candidates)[0]


def fetch_content_detail(session: requests.Session, content_id: int) -> dict:
    data = _get_json(session, f"{API}/content/detail/{content_id}")
    if data.get("code") not in (0, None):
        raise GameKeeError(f"content/detail 返回错误：{data.get('msg')}")
    return data.get("data") or {}


def fetch_content_nodes(session: requests.Session, content_cdn: str) -> list[dict]:
    url = content_cdn
    if url.startswith("//"):
        url = "https:" + url
    raw = _get_json(session, url, headers={"Referer": "https://www.gamekee.com/"})
    content = raw.get("content")
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception as e:  # noqa: BLE001
            raise GameKeeError(f"正文 content 不是合法 JSON：{e}") from e
    if not isinstance(content, list):
        raise GameKeeError("正文 content 结构异常")
    return content


def fetch_battle_temp(session: requests.Session, temp_id: int) -> dict:
    data = _get_json(session, f"{API}/userBattleTemp/detail", params={"id": temp_id})
    if data.get("code") not in (0, None):
        raise GameKeeError(f"userBattleTemp 返回错误：{data.get('msg')} (id={temp_id})")
    d = data.get("data") or {}
    if not d:
        raise GameKeeError(f"userBattleTemp 数据为空 (id={temp_id})")
    return d


# --------------------------------------------------------------------------- #
# 解析层
# --------------------------------------------------------------------------- #

_SEASON_RE = re.compile(r"第\s*([0-9一二两三四五六七八九十]+)\s*赛季")
_DATE_RANGE_RE = re.compile(
    r"(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*[~～〜\-—–至到]\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
)


def parse_season_from_nodes(nodes: list[dict]) -> tuple[Season, list[dict]]:
    """从正文 Slate 节点中找到最新赛季标题与各关卡 tab。

    返回 (season, stage_metas)，stage_metas 形如
    [{"index": 1, "tab_title": "1", "temp_id": 2377, "temp_version": 2}, ...]
    """
    header_idx = -1
    season_text = ""
    for i, n in enumerate(nodes):
        if not isinstance(n, dict):
            continue
        if n.get("type") != "header4":
            continue
        text = _node_text(n).replace("\ufeff", "").strip()
        if "赛季" in text and _SEASON_RE.search(text):
            header_idx = i
            season_text = text
    if header_idx < 0:
        raise GameKeeError("正文里没有找到“第X赛季”的 header4 标题")

    season = Season(title=season_text)
    m = _SEASON_RE.search(season_text)
    if m:
        season.number = cn_to_int(m.group(1))
    dm = _DATE_RANGE_RE.search(season_text)
    if dm:
        season.date_text = dm.group(0)
        season.start_month = int(dm.group(1))
        season.start_day = int(dm.group(2))
        season.end_month = int(dm.group(3))
        season.end_day = int(dm.group(4))

    metas: list[dict] = []
    for n in nodes[header_idx + 1:]:
        if not isinstance(n, dict) or n.get("type") != "tabs":
            continue
        for item in n.get("children") or []:
            if not isinstance(item, dict) or item.get("type") != "tab-item":
                continue
            title_raw = str(item.get("title") or "").strip()
            nm = re.search(r"\d+", title_raw)
            if not nm:
                continue
            stage_index = int(nm.group(0))
            battle_arrays = [b for b in _walk_nodes(item.get("children") or [])
                             if b.get("type") == "battle-array"]
            if not battle_arrays:
                continue
            for ba in battle_arrays:
                bd = ba.get("data") or {}
                tid = bd.get("tempId") or bd.get("temp_id") or bd.get("id")
                if not tid:
                    continue
                metas.append({
                    "index": stage_index,
                    "tab_title": title_raw,
                    "temp_id": int(tid),
                    "temp_version": bd.get("version"),
                })
                break  # MVP：每个 tab 只取第一套阵容
    if not metas:
        raise GameKeeError("正文里没有找到任何关卡阵容（tabs/battle-array）")
    return season, metas


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(str(value)))
    except (TypeError, ValueError):
        return default


def _norm_kind(raw: Any) -> str:
    if raw in (0, "0", None, "", "none", "None"):
        return "empty"
    return str(raw)


def build_stage(meta: dict, temp_data: dict, aliases: Optional[dict] = None) -> Stage:
    content_raw = temp_data.get("content") or "{}"
    content = json.loads(content_raw) if isinstance(content_raw, str) else content_raw
    remark = (temp_data.get("remark") or content.get("remark") or "").strip()
    sp = content.get("spSetting") or {}

    stage = Stage(
        index=int(meta.get("index") or 0),
        name=str(content.get("title") or temp_data.get("title") or "").strip(),
        remark=remark,
        sp_total=_to_int(sp.get("total")),
        sp_round_add=_to_int(sp.get("roundAdd")),
        temp_id=_to_int(meta.get("temp_id")),
    )

    rounds: list[RoundInfo] = []
    for ri, r in enumerate(content.get("roundInfos") or []):
        if not isinstance(r, dict):
            continue
        cells: list[Cell] = []
        for idx, p in enumerate(r.get("ourPositionData") or []):
            if not isinstance(p, dict):
                continue
            row, col = idx // 4 + 1, idx % 4 + 1
            kind = _norm_kind(p.get("type"))
            cell = Cell(row=row, col=col, kind=kind)
            if kind != "empty":
                skin = p.get("currentSkin") or {}
                strengthen = p.get("currentStrengthen") or {}
                cell.name = str(p.get("name") or "")
                cell.skin = str(skin.get("name") or "")
                cell.skill = str(skin.get("skill_name") or "")
                cell.strengthen = str(strengthen.get("name") or "")
                cell.action_type = str(p.get("actionType") or "")
                cell.sp = _to_int(strengthen.get("sp"))
                cell.cd = _to_int(strengthen.get("cd"))
                cell.avatar_url = str(skin.get("icon") or p.get("cover_url") or p.get("icon_1") or p.get("icon") or "")
                cell.skill_icon_url = str(skin.get("skill_icon") or "")
                cell.repel_url = str(skin.get("repel") or "")
            cells.append(cell)

        order: list[OrderItem] = []
        for oi, o in enumerate(r.get("ourSortData") or []):
            if not isinstance(o, dict):
                continue
            skin = o.get("currentSkin") or {}
            order.append(OrderItem(
                order=oi + 1,
                name=str(o.get("name") or ""),
                kind=str(o.get("type") or "role"),
                action_type=str(o.get("actionType") or ""),
                skin=str(skin.get("name") or ""),
                skill=str(skin.get("skill_name") or ""),
                avatar_url=str(skin.get("icon") or o.get("cover_url") or o.get("icon_1") or o.get("icon") or ""),
                skill_icon_url=str(skin.get("skill_icon") or ""),
                repel_url=str(skin.get("repel") or ""),
            ))

        # 行动顺序 → 棋盘格子
        for item in order:
            target: Optional[Cell] = None
            for c in cells:
                if c.kind == "empty" or c.order:
                    continue
                if c.name == item.name and (not item.skin or c.skin == item.skin):
                    target = c
                    break
            if target is None:
                for c in cells:
                    if c.kind != "empty" and not c.order and c.name == item.name:
                        target = c
                        break
            if target is not None:
                target.order = item.order

        rounds.append(RoundInfo(
            turn=2 * ri + 1,
            index=ri,
            extra_add=_to_int(r.get("extraAdd")),
            cells=cells,
            order=order,
            remark=str(r.get("remark") or "").strip(),
        ))

    aliases = aliases or {}
    stage_aliases = dict(aliases.get("global") or {})
    stage_aliases.update((aliases.get("stages") or {}).get(str(stage.index)) or {})
    notes, flags = parse_remark(remark, rounds, stage_aliases)
    stage.flags = flags
    for hint in notes:
        if hint.kind == "turn" and hint.turn is not None:
            target_round = next((r for r in rounds if r.turn == hint.turn), None)
            if target_round is not None:
                target_round.hints.append(hint)
                continue
        stage.notes.append(hint)

    stage.rounds = rounds
    return stage


def fetch_guide(
    *,
    content_id: Optional[int] = None,
    aliases: Optional[dict] = None,
    progress: ProgressFn = None,
    timeout: float = 20.0,
    with_raw: bool = False,
) -> tuple[Guide, Optional[dict]]:
    """抓取最新的战术教材攻略并解析为 Guide。

    content_id 为空时，从 wiki 目录树里自动定位“战术教材攻略”节点。
    返回 (guide, raw_snapshot)；raw_snapshot 仅在 with_raw=True 时非空。
    """
    say = progress or (lambda _msg: None)
    session = _make_session()

    if content_id is None:
        say("定位攻略目录节点…")
        node = find_guide_entry(session)
        content_id = int(node.get("content_id"))
    say(f"读取帖子元数据（content_id={content_id}）…")
    detail = fetch_content_detail(session, content_id)

    content_cdn = detail.get("content_cdn") or ""
    if not content_cdn:
        raise GameKeeError("帖子没有 content_cdn 正文地址")
    say("读取攻略正文…")
    nodes = fetch_content_nodes(session, content_cdn)
    season, metas = parse_season_from_nodes(nodes)
    say(f"当前赛季：{season.title}（{season.date_text}），共 {len(metas)} 关")

    stages: list[Stage] = []
    raw_temps: dict[str, Any] = {}
    for meta in sorted(metas, key=lambda m: m["index"]):
        say(f"抓取第 {meta['index']} 关阵容数据（tempId={meta['temp_id']}）…")
        temp_data = fetch_battle_temp(session, int(meta["temp_id"]))
        if with_raw:
            raw_temps[str(meta["temp_id"])] = temp_data
        stages.append(build_stage(meta, temp_data, aliases))

    guide = Guide(
        content_id=content_id,
        url=f"{BASE}/zsca2/{content_id}.html",
        post_title=str(detail.get("title") or ""),
        updated_at=_to_int(detail.get("updated_at")),
        version=str(detail.get("version") or ""),
        fetched_at=_dt.datetime.now().isoformat(timespec="seconds"),
        season=season,
        stages=stages,
    )
    raw = None
    if with_raw:
        raw = {
            "content_id": content_id,
            "detail": {k: detail.get(k) for k in
                       ("id", "title", "updated_at", "version", "content_cdn", "image_num", "word_count")},
            "content_nodes": nodes,
            "temps": raw_temps,
        }
    say("攻略解析完成")
    return guide, raw


def detail_changed(session: requests.Session, content_id: int, cached_updated_at: int,
                   cached_version: str) -> Optional[dict]:
    """检查帖子是否有更新；有更新或无法判断时返回 detail，否则返回 None。"""
    try:
        detail = fetch_content_detail(session, content_id)
    except Exception:
        return None
    if int(detail.get("updated_at") or 0) != int(cached_updated_at or 0):
        return detail
    if str(detail.get("version") or "") != str(cached_version or ""):
        return detail
    return None
