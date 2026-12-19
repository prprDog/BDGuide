"""gamekee 角色 / 服装图鉴：抓取、解析、缓存与查询。

数据来源（2026-12 实测，无需登录）：
- GET /v1/wiki/entry?alias=zsca2
    「角色/物品图鉴」下 5星角色(122323) / 4星角色(122322) / 3星角色(122318) 的子节点
    = 每个角色（name、content_id、bind_updated）
- GET /v1/content/detail/{content_id} → content_cdn
- GET {content_cdn}（Referer: https://www.gamekee.com/）→ editor_type 3 的表格 JSON
    { "baseData": [[cell...]], "styleData": [ {"name": "皮肤1", "data": [[cell...]]}, ... ] }
  其中 styleData 每个元素是一个服装的表格：
    服装名称 / 服装定位 / 服装类型 / 服装简介 / 技能名称 / 技能图标 / 目标 / 击退
    技能效果表（+0 ~ +5、满破满潜力 的 SP / CD / 效果）
    爆发 1~3（消耗 SP / 效果）
    技能潜力 1~3
    服装梯度 / 强度描述 / 强度标签 1~3 / 抽取建议 / 服装毕业破度
    服装普通概率 / 服装up概率 / UP 时间 / 活动类型
    服装评测 / 角色评测（超链接 / 文本 / 图片）
"""
from __future__ import annotations

import datetime as _dt
import difflib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

from PySide6.QtCore import QThread, Signal

from . import gamekee, store

ROLE_ENTRY_IDS = (122323, 122322, 122318)  # 5星 / 4星 / 3星角色

ProgressFn = Optional[Callable[[str], None]]


# --------------------------------------------------------------------------- #
# 数据模型
# --------------------------------------------------------------------------- #

@dataclass
class SkillTier:
    label: str = ""  # "+0" ~ "+5" / "满破满潜力"
    sp: str = ""
    cd: str = ""
    effect: str = ""
    range_url: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SkillTier":
        return cls(**{k: d.get(k, f.default) for k, f in cls.__dataclass_fields__.items()})


@dataclass
class BurstInfo:
    label: str = ""  # "爆发1" ~ "爆发3"
    sp_cost: str = ""
    effect: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "BurstInfo":
        return cls(**{k: d.get(k, f.default) for k, f in cls.__dataclass_fields__.items()})


@dataclass
class ReviewLink:
    owner: str = ""  # "服装评测" / "角色评测"
    url: str = ""
    text: str = ""
    image_url: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ReviewLink":
        return cls(**{k: d.get(k, f.default) for k, f in cls.__dataclass_fields__.items()})


@dataclass
class CostumeGuide:
    name: str = ""
    position: str = ""  # 服装定位（辅助/输出/…）
    costume_type: str = ""  # 服装类型（原皮/…）
    intro: str = ""  # 服装简介
    skill_name: str = ""
    skill_icon_url: str = ""
    target_url: str = ""
    knockback_url: str = ""
    tiers: list[SkillTier] = field(default_factory=list)
    bursts: list[BurstInfo] = field(default_factory=list)
    potentials: list[list[str]] = field(default_factory=list)  # [[label, desc], ...]
    grade: str = ""  # 服装梯度，如 T1.5
    strength_desc: str = ""  # 强度描述
    tags: list[str] = field(default_factory=list)  # 强度标签 1~3
    advice: str = ""  # 抽取建议
    graduation_level: str = ""  # 服装毕业破度
    normal_prob: str = ""
    up_rate: str = ""
    up_time: str = ""
    event_type: str = ""
    reviews: list[ReviewLink] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CostumeGuide":
        return cls(
            name=d.get("name", ""),
            position=d.get("position", ""),
            costume_type=d.get("costume_type", ""),
            intro=d.get("intro", ""),
            skill_name=d.get("skill_name", ""),
            skill_icon_url=d.get("skill_icon_url", ""),
            target_url=d.get("target_url", ""),
            knockback_url=d.get("knockback_url", ""),
            tiers=[SkillTier.from_dict(t) for t in d.get("tiers", [])],
            bursts=[BurstInfo.from_dict(b) for b in d.get("bursts", [])],
            potentials=[list(p) for p in d.get("potentials", [])],
            grade=d.get("grade", ""),
            strength_desc=d.get("strength_desc", ""),
            tags=list(d.get("tags", [])),
            advice=d.get("advice", ""),
            graduation_level=d.get("graduation_level", ""),
            normal_prob=d.get("normal_prob", ""),
            up_rate=d.get("up_rate", ""),
            up_time=d.get("up_time", ""),
            event_type=d.get("event_type", ""),
            reviews=[ReviewLink.from_dict(r) for r in d.get("reviews", [])],
        )


@dataclass
class RoleGuide:
    content_id: int = 0
    name: str = ""
    star: str = ""  # "5星"
    element: str = ""
    attack_type: str = ""
    target: str = ""
    knockback: str = ""
    role_position: str = ""
    avatar_url: str = ""
    updated_at: int = 0
    version: str = ""
    bind_updated: int = 0
    costumes: list[CostumeGuide] = field(default_factory=list)

    @property
    def star_num(self) -> int:
        m = re.search(r"\d+", self.star or "")
        return int(m.group(0)) if m else 0

    def costume(self, name: str) -> Optional[CostumeGuide]:
        for c in self.costumes:
            if c.name == name:
                return c
        return None

    @property
    def url(self) -> str:
        return f"{gamekee.BASE}/zsca2/{self.content_id}.html" if self.content_id else ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RoleGuide":
        return cls(
            content_id=int(d.get("content_id", 0)),
            name=d.get("name", ""),
            star=d.get("star", ""),
            element=d.get("element", ""),
            attack_type=d.get("attack_type", ""),
            target=d.get("target", ""),
            knockback=d.get("knockback", ""),
            role_position=d.get("role_position", ""),
            avatar_url=d.get("avatar_url", ""),
            updated_at=int(d.get("updated_at", 0)),
            version=d.get("version", ""),
            bind_updated=int(d.get("bind_updated", 0)),
            costumes=[CostumeGuide.from_dict(c) for c in d.get("costumes", [])],
        )


@dataclass
class RoleDex:
    synced_at: str = ""
    roles: list[RoleGuide] = field(default_factory=list)

    def sorted_roles(self) -> list[RoleGuide]:
        return sorted(self.roles, key=lambda r: (-r.star_num, r.name))

    def by_name(self, name: str) -> Optional[RoleGuide]:
        for r in self.roles:
            if r.name == name:
                return r
        return None

    def role(self, content_id: int) -> Optional[RoleGuide]:
        for r in self.roles:
            if r.content_id == content_id:
                return r
        return None

    def to_dict(self) -> dict[str, Any]:
        return {"synced_at": self.synced_at, "roles": [asdict(r) for r in self.roles]}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RoleDex":
        return cls(
            synced_at=d.get("synced_at", ""),
            roles=[RoleGuide.from_dict(r) for r in d.get("roles", [])],
        )


# --------------------------------------------------------------------------- #
# 表格解析
# --------------------------------------------------------------------------- #

def _t(cell: Any) -> str:
    if isinstance(cell, dict):
        return str(cell.get("value") or "").strip()
    return str(cell or "").strip()


def _img(cell: Any) -> str:
    v = _t(cell)
    if v.startswith("//") or v.startswith("http"):
        return v
    return ""


def _row_has(row: list, label: str) -> bool:
    return any(_t(c) == label for c in row)


def _scalar(grid: list[list], label: str) -> str:
    """找标签单元格，返回其右侧第一个非空文本。"""
    for row in grid:
        for c, cell in enumerate(row):
            if _t(cell) == label:
                for cc in range(c + 1, len(row)):
                    v = _t(row[cc])
                    if v:
                        return v
    return ""


def _scalar_ci(grid: list[list], label: str) -> str:
    lab = label.lower()
    for row in grid:
        for c, cell in enumerate(row):
            if _t(cell).lower() == lab:
                for cc in range(c + 1, len(row)):
                    v = _t(row[cc])
                    if v:
                        return v
    return ""


def _image_after(grid: list[list], label: str) -> str:
    for row in grid:
        for c, cell in enumerate(row):
            if _t(cell) == label:
                for cc in range(c + 1, len(row)):
                    v = _img(row[cc])
                    if v:
                        return v
    return ""


def _value_below(grid: list[list], keyword: str) -> str:
    """表头单元格（如 Gtext:服装定位）下方 1~3 行同列的第一个非空值。"""
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            if keyword in _t(cell) and isinstance(cell, dict) and cell.get("type") == "text":
                for rr in range(r + 1, min(len(grid), r + 4)):
                    if c >= len(grid[rr]):
                        continue
                    cc = grid[rr][c]
                    if isinstance(cc, dict) and cc.get("type") in ("image", "live2d", "video", "audio"):
                        continue
                    v = _t(cc)
                    if v and not (v.startswith("//") or v.startswith("http")):
                        return v
    return ""


def _find_row_index(grid: list[list], label: str, col0_only: bool = True) -> int:
    for r, row in enumerate(grid):
        if col0_only:
            if row and _t(row[0]) == label:
                return r
        elif _row_has(row, label):
            return r
    return -1


def _parse_skill_tiers(grid: list[list]) -> list[SkillTier]:
    r0 = _find_row_index(grid, "技能效果")
    if r0 < 0:
        return []
    header = grid[r0]
    cols: dict[str, int] = {}
    for c, cell in enumerate(header):
        t = _t(cell)
        if "技能范围" in t:
            cols["range"] = c
        elif "SP消耗" in t.upper():
            cols["sp"] = c
        elif t.upper() == "CD":
            cols["cd"] = c
        elif t == "效果":
            cols["effect"] = c
    tiers: list[SkillTier] = []
    for row in grid[r0 + 1:]:
        label = _t(row[0]) if row else ""
        if label in ("+0", "+1", "+2", "+3", "+4", "+5", "满破满潜力"):
            def g(key: str) -> str:
                c = cols.get(key)
                return _t(row[c]) if c is not None and c < len(row) else ""
            tiers.append(SkillTier(
                label=label,
                sp=g("sp"),
                cd=g("cd"),
                effect=g("effect"),
                range_url=_img(row[cols["range"]]) if "range" in cols and cols["range"] < len(row) else "",
            ))
        elif tiers:
            break
    return tiers


def _parse_bursts(grid: list[list]) -> list[BurstInfo]:
    r0 = _find_row_index(grid, "爆发")
    if r0 < 0:
        return []
    header = grid[r0]
    c_sp = c_eff = -1
    for c, cell in enumerate(header):
        t = _t(cell)
        if "消耗SP" in t.upper():
            c_sp = c
        elif "爆发效果" in t:
            c_eff = c
    out: list[BurstInfo] = []
    for row in grid[r0 + 1:]:
        label = _t(row[0]) if row else ""
        if label.startswith("爆发"):
            sp = _t(row[c_sp]) if 0 <= c_sp < len(row) else ""
            eff = _t(row[c_eff]) if 0 <= c_eff < len(row) else ""
            if sp or eff:
                out.append(BurstInfo(label=label, sp_cost=sp, effect=eff))
        elif out or (label and not label.startswith("爆发")):
            break
    return out


def _parse_potentials(grid: list[list]) -> list[list[str]]:
    r0 = _find_row_index(grid, "技能潜力")
    if r0 < 0:
        return []
    c_desc = -1
    for c, cell in enumerate(grid[r0]):
        if "潜力描述" in _t(cell):
            c_desc = c
            break
    if c_desc < 0:
        c_desc = 1
    out: list[list[str]] = []
    for row in grid[r0 + 1:]:
        label = _t(row[0]) if row else ""
        if label.startswith("潜力") and not label.endswith("（图片）"):
            desc = _t(row[c_desc]) if c_desc < len(row) else ""
            if desc:
                out.append([label, desc])
        elif out:
            break
    return out


def _parse_rating(grid: list[list]) -> dict[str, Any]:
    r0 = -1
    cols: dict[str, int] = {}
    for r, row in enumerate(grid):
        found = False
        for c, cell in enumerate(row):
            t = _t(cell)
            if t.startswith("服装梯度"):
                cols["grade"] = c
                found = True
            elif t.startswith("强度描述"):
                cols["desc"] = c
                found = True
            elif t.startswith("强度标签1"):
                cols["tag1"] = c
                found = True
            elif t.startswith("强度标签2"):
                cols["tag2"] = c
                found = True
            elif t.startswith("强度标签3"):
                cols["tag3"] = c
                found = True
            elif t.startswith("抽取建议"):
                cols["advice"] = c
                found = True
        if found:
            r0 = r
            break
    if r0 < 0:
        return {}
    for row in grid[r0 + 1: r0 + 4]:
        col0 = _t(row[0]) if row else ""
        if col0 and not re.match(r"^[Tt]\d", col0):
            break  # 已经进入下一个区块（活动类型 / UP时间 等），说明评价为空

        def g(key: str) -> str:
            c = cols.get(key)
            return _t(row[c]) if c is not None and c < len(row) else ""
        grade = g("grade")
        advice = g("advice")
        desc = g("desc")
        tags = [g("tag1"), g("tag2"), g("tag3")]
        if any([grade, advice, desc] + tags):
            return {
                "grade": grade,
                "strength_desc": desc,
                "tags": [t for t in tags if t],
                "advice": advice,
            }
    return {}


def _parse_reviews(grid: list[list]) -> list[ReviewLink]:
    out: list[ReviewLink] = []
    for r, row in enumerate(grid):
        owner = _t(row[0]) if row else ""
        if owner not in ("服装评测", "角色评测"):
            continue
        cols: dict[str, int] = {}
        for rr in range(r - 1, max(-1, r - 4), -1):
            for c, cell in enumerate(grid[rr]):
                t = _t(cell)
                if t == "超链接":
                    cols["url"] = c
                elif t == "文本":
                    cols["text"] = c
                elif t == "图片":
                    cols["image"] = c
            if cols:
                break
        if not cols:
            cols = {"url": 1, "text": 2, "image": 3}

        def g(key: str) -> str:
            c = cols.get(key)
            return _t(row[c]) if c is not None and c < len(row) else ""
        url = g("url")
        text = g("text")
        image = _img(row[cols["image"]]) if "image" in cols and cols["image"] < len(row) else ""
        if url or text or image:
            if url and not (url.startswith("http") or url.startswith("//")):
                # 超链接列不是网址时当普通文本显示
                text = f"{text} {url}".strip()
                url = ""
            out.append(ReviewLink(owner=owner, url=url, text=text, image_url=image))
    return out


def parse_costume_table(grid: list[list]) -> CostumeGuide:
    if not grid:
        return CostumeGuide()
    up_vals: list[str] = []
    r_up = -1
    for r, row in enumerate(grid):
        if row and _t(row[0]) == "UP时间":
            for c in range(1, len(row)):
                v = _t(row[c])
                if v and v.upper() != "XX.XX":
                    up_vals.append(v)
            if up_vals:
                r_up = r
                break
    # 服装名称：右侧第一个非空
    name = ""
    for row in grid:
        for c, cell in enumerate(row):
            if _t(cell) == "服装名称":
                for cc in range(c + 1, len(row)):
                    v = _t(row[cc])
                    if v and v not in ("服装定位", "尊爵不凡服装名"):
                        name = v
                        break
                break
        if name:
            break
    cg = CostumeGuide(
        name=name,
        position=_value_below(grid, "服装定位"),
        costume_type=_value_below(grid, "服装类型"),
        intro=_scalar_ci(grid, "服装简介"),
        skill_name=_scalar_ci(grid, "技能名称"),
        skill_icon_url=_image_after(grid, "技能图标"),
        target_url=_image_after(grid, "目标"),
        knockback_url=_image_after(grid, "击退"),
        tiers=_parse_skill_tiers(grid),
        bursts=_parse_bursts(grid),
        potentials=_parse_potentials(grid),
        graduation_level=_scalar_ci(grid, "服装毕业破度"),
        normal_prob=_scalar_ci(grid, "服装普通概率"),
        up_rate=_scalar_ci(grid, "服装up概率"),
        up_time=" ~ ".join(up_vals[:2]) if up_vals else _scalar_ci(grid, "服装UP时间"),
        event_type=_scalar_ci(grid, "活动类型"),
        reviews=_parse_reviews(grid),
    )
    rating = _parse_rating(grid)
    if rating:
        cg.grade = rating.get("grade", "")
        cg.strength_desc = rating.get("strength_desc", "")
        cg.tags = rating.get("tags", [])
        cg.advice = rating.get("advice", "")
    return cg


def parse_role_content(detail: dict, content: dict, entry: dict) -> RoleGuide:
    base_rows = content.get("baseData") or []
    info: dict[str, str] = {}
    avatar = ""
    for row in base_rows:
        if not isinstance(row, list) or not row:
            continue
        label = _t(row[0])
        if not label:
            continue
        if label == "角色头像":
            for cell in row[1:]:
                v = _img(cell)
                if v:
                    avatar = v
                    break
            continue
        if label in ("角色名称", "星级", "元素属性", "攻击属性", "攻击目标", "击退", "角色定位"):
            if label not in info:
                info[label] = _t(row[1]) if len(row) > 1 else ""

    costumes: list[CostumeGuide] = []
    seen: set[str] = set()
    for style in content.get("styleData") or []:
        if not isinstance(style, dict):
            continue
        grid = style.get("data") or []
        cg = parse_costume_table(grid)
        if cg.name and cg.name not in seen:
            seen.add(cg.name)
            costumes.append(cg)

    return RoleGuide(
        content_id=int(detail.get("id") or entry.get("content_id") or 0),
        name=info.get("角色名称") or str(detail.get("title") or entry.get("name") or ""),
        star=info.get("星级") or str(entry.get("star") or ""),
        element=info.get("元素属性", ""),
        attack_type=info.get("攻击属性", ""),
        target=info.get("攻击目标", ""),
        knockback=info.get("击退", ""),
        role_position=info.get("角色定位", ""),
        avatar_url=avatar,
        updated_at=int(detail.get("updated_at") or 0),
        version=str(detail.get("version") or ""),
        bind_updated=int(entry.get("bind_updated") or 0),
        costumes=costumes,
    )


# --------------------------------------------------------------------------- #
# 抓取 / 同步
# --------------------------------------------------------------------------- #

def fetch_role_entries(session) -> list[dict]:
    """从 wiki 目录树取 5/4/3 星角色节点，返回 [{name, content_id, bind_updated, star}]。"""
    data = gamekee._get_json(session, f"{gamekee.API}/wiki/entry", params={"alias": "zsca2"})
    entries_nodes = (data.get("data") or {}).get("entry_list") or []
    by_id: dict[int, dict] = {}
    for n in gamekee._walk_nodes(entries_nodes):
        by_id[int(n.get("id") or 0)] = n
    out: list[dict] = []
    for entry_id in ROLE_ENTRY_IDS:
        node = by_id.get(entry_id) or {}
        star = (node.get("name") or "").strip()
        if star.endswith("角色"):
            star = star[:-2]
        kids = node.get("child") or node.get("children") or node.get("child_list") or []
        for k in kids:
            cid = k.get("content_id") or k.get("contentId")
            if not cid:
                continue
            out.append({
                "name": str(k.get("name") or "").strip(),
                "content_id": int(cid),
                "bind_updated": int(k.get("bind_updated") or 0),
                "star": star,
            })
    return out


def fetch_role_guide(entry: dict, timeout: float = 20.0) -> Optional[RoleGuide]:
    """抓取并解析单个角色页。失败返回 None。"""
    try:
        session = gamekee._make_session()
        cid = int(entry["content_id"])
        detail = gamekee.fetch_content_detail(session, cid)
        cdn = detail.get("content_cdn") or ""
        if not cdn:
            return None
        url = "https:" + cdn if cdn.startswith("//") else cdn
        raw = gamekee._get_json(session, url, headers={"Referer": "https://www.gamekee.com/"}, timeout=timeout)
        content = raw.get("content")
        if isinstance(content, str):
            content = json.loads(content)
        if not isinstance(content, dict):
            return None
        return parse_role_content(detail, content, entry)
    except Exception:
        return None


def sync_dex(
    cached: Optional[RoleDex],
    *,
    progress: ProgressFn = None,
    force: bool = False,
    max_workers: int = 6,
) -> tuple[RoleDex, int, int]:
    """增量同步角色图鉴。返回 (new_dex, fetched_count, failed_count)。"""
    say = progress or (lambda _m: None)
    session = gamekee._make_session()
    say("读取角色图鉴目录…")
    entries = fetch_role_entries(session)
    if not entries:
        raise gamekee.GameKeeError("没有找到角色图鉴条目")

    cached_by_cid: dict[int, RoleGuide] = {}
    old_by_cid: dict[int, RoleGuide] = {}
    if cached is not None:
        for r in cached.roles:
            cached_by_cid[r.content_id] = r
            old_by_cid[r.content_id] = r

    todo: list[dict] = []
    for e in entries:
        old = cached_by_cid.get(e["content_id"])
        if force or old is None or old.bind_updated != e["bind_updated"] or not old.costumes:
            todo.append(e)

    fetched = 0
    failed = 0
    if todo:
        say(f"更新角色图鉴：{len(todo)}/{len(entries)} 个角色需要抓取…")
        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as ex:
            results = list(ex.map(fetch_role_guide, todo))
        for e, role in zip(todo, results):
            if role is not None and role.name and (role.costumes or True):
                cached_by_cid[e["content_id"]] = role
                fetched += 1
            else:
                failed += 1
                say(f"角色页抓取失败：{e['name']}（content_id={e['content_id']}）")
        say(f"角色图鉴更新完成：成功 {fetched}，失败 {failed}")

    roles: list[RoleGuide] = []
    for e in entries:
        r = cached_by_cid.get(e["content_id"])
        if r is not None:
            # 以最新目录信息校准名字/星级
            if e.get("star"):
                r.star = e["star"]
            roles.append(r)
    new_dex = RoleDex(
        synced_at=_dt.datetime.now().isoformat(timespec="seconds"),
        roles=roles,
    )
    return new_dex, fetched, failed


# --------------------------------------------------------------------------- #
# 缓存
# --------------------------------------------------------------------------- #

def load_dex() -> Optional[RoleDex]:
    if not store.ROLES_CACHE_FILE.exists():
        return None
    try:
        data = json.loads(store.ROLES_CACHE_FILE.read_text(encoding="utf-8"))
        dex = RoleDex.from_dict(data)
        return dex if dex.roles else None
    except Exception:
        return None


def save_dex(dex: RoleDex) -> None:
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    store.ROLES_CACHE_FILE.write_text(
        json.dumps(dex.to_dict(), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- #
# 标题解析与查询
# --------------------------------------------------------------------------- #

def parse_costume_title(text: str) -> tuple[str, Optional[int]]:
    """解析游戏角色服装页左上角的标题，例如：
    '救赎之手 +5' -> ('救赎之手', 5)；'暑假+5' -> ('暑假', 5)；
    '明月强化预' -> ('明月', None)；'禁忌圣诞' -> ('禁忌圣诞', None)
    """
    t = (text or "").strip()
    if not t:
        return "", None
    for suffix in ("强化预览", "强化预", "强化", "预览"):
        idx = t.find(suffix)
        if idx > 0:
            t = t[:idx].strip()
    level: Optional[int] = None
    m = re.search(r"[+＋]\s*([0-9OoIlSs]{1,2})\s*$", t)
    if m:
        fix = {"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "s": "5"}
        digits = "".join(fix.get(ch, ch) for ch in m.group(1))
        digits = "".join(ch for ch in digits if ch.isdigit())
        if digits and 0 <= int(digits) <= 5:
            level = int(digits)
            t = t[:m.start()].strip()
    t = t.strip(" \t·:：|")
    return t, level


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", "", name or "")


def resolve_costume(
    dex: Optional[RoleDex],
    title_text: str,
    role_hint: str = "",
    level: Optional[int] = None,
) -> Optional[tuple[RoleGuide, CostumeGuide, Optional[int]]]:
    """把 OCR 到的左上角标题解析为 (角色, 服装, 强化等级)。找不到返回 None。

    title_text 可以是完整标题（'救赎之手 +5'）或已去掉等级的名称（'救赎之手'）；
    level 为检测器已解析出的强化等级（优先使用）。
    """
    if dex is None:
        return None
    name, parsed_level = parse_costume_title(title_text)
    if level is None:
        level = parsed_level
    if not name:
        if role_hint:
            role = dex.by_name(role_hint)
            if role and role.costumes:
                return role, role.costumes[0], level
        return None
    target = _norm_name(name)
    exact: list[tuple[RoleGuide, CostumeGuide]] = []
    partial: list[tuple[RoleGuide, CostumeGuide]] = []
    for role in dex.roles:
        for c in role.costumes:
            cn = _norm_name(c.name)
            if not cn:
                continue
            if cn == target:
                exact.append((role, c))
            elif len(target) >= 2 and (target in cn or cn in target):
                partial.append((role, c))
    candidates = exact or partial
    if len(candidates) > 1 and role_hint:
        hinted = [rc for rc in candidates if rc[0].name == role_hint or role_hint in rc[0].name]
        if hinted:
            candidates = hinted
    if not candidates:
        # 模糊匹配（OCR 偶发错字），要求足够接近且唯一
        scored: list[tuple[float, RoleGuide, CostumeGuide]] = []
        for role in dex.roles:
            for c in role.costumes:
                cn = _norm_name(c.name)
                if not cn:
                    continue
                ratio = difflib.SequenceMatcher(None, target, cn).ratio()
                if ratio >= 0.72:
                    scored.append((ratio, role, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08):
            _, role, c = scored[0]
            return role, c, level
        return None
    if len(candidates) > 1:
        scored2 = sorted(
            ((difflib.SequenceMatcher(None, target, _norm_name(c.name)).ratio(), r, c)
             for r, c in candidates),
            key=lambda x: x[0], reverse=True,
        )
        return scored2[0][1], scored2[0][2], level
    r, c = candidates[0]
    return r, c, level


# --------------------------------------------------------------------------- #
# 后台同步线程（GUI 用）
# --------------------------------------------------------------------------- #

class DexRefreshThread(QThread):
    progress = Signal(str)
    done = Signal(object)  # RoleDex 或 None（无变化）
    failed = Signal(str)

    def __init__(self, cached: Optional[RoleDex], force: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.cached = cached
        self.force = force

    def run(self) -> None:  # noqa: D401
        try:
            dex, fetched, failed = sync_dex(
                self.cached, progress=self.progress.emit, force=self.force
            )
            if fetched == 0 and failed == 0 and self.cached is not None and not self.force \
                    and _same_ids(self.cached, dex):
                self.done.emit(None)
                return
            save_dex(dex)
            self.done.emit(dex)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


def _same_ids(a: RoleDex, b: RoleDex) -> bool:
    if len(a.roles) != len(b.roles):
        return False
    return {r.content_id for r in a.roles} == {r.content_id for r in b.roles}
