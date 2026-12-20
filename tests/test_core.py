"""核心逻辑单元测试（不依赖游戏与网络）。

运行：python -m unittest discover -s tests -v
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2guide.gamekee import build_stage, parse_season_from_nodes  # noqa: E402
from bd2guide.model import RoundInfo, Season, cn_to_int  # noqa: E402
from bd2guide.notes import detect_flags, parse_remark  # noqa: E402
from bd2guide.recognition.detector import (  # noqa: E402
    RawDetection,
    parse_period_days,
    parse_stage,
    parse_turn,
)
from bd2guide.recognition.tracker import Tracker  # noqa: E402


def _round(turn: int, names: list[str]) -> RoundInfo:
    from bd2guide.model import Cell, OrderItem
    rnd = RoundInfo(turn=turn)
    for i, name in enumerate(names):
        order = OrderItem(order=i + 1, name=name, action_type="skills", skin=f"皮肤{name}")
        rnd.order.append(order)
        rnd.cells.append(Cell(row=1, col=i + 1, kind="role", name=name, skin=f"皮肤{name}", order=i + 1))
    return rnd


class TestOcrParsers(unittest.TestCase):
    def test_parse_turn(self):
        self.assertEqual(parse_turn("TURN.3"), 3)
        self.assertEqual(parse_turn("TURN. 12"), 12)
        self.assertEqual(parse_turn("TURN,1"), 1)
        self.assertEqual(parse_turn("TURN.I"), 1)
        self.assertEqual(parse_turn("TURN.1O"), 10)
        self.assertEqual(parse_turn("TURN.S"), 5)
        self.assertIsNone(parse_turn("BATTLE"))
        self.assertIsNone(parse_turn(""))

    def test_parse_stage(self):
        self.assertEqual(parse_stage("关卡1普通"), 1)
        self.assertEqual(parse_stage("关卡12 困难"), 12)
        self.assertEqual(parse_stage("关卡" + "8" + "普通"), 8)
        self.assertIsNone(parse_stage("普通"))
        self.assertIsNone(parse_stage(""))

    def test_parse_period_days(self):
        self.assertEqual(parse_period_days("活动还剩25天"), 25)
        self.assertEqual(parse_period_days("还剩 7 天"), 7)
        self.assertIsNone(parse_period_days("活动"))


class TestSeason(unittest.TestCase):
    def test_cn_to_int(self):
        self.assertEqual(cn_to_int("十一"), 11)
        self.assertEqual(cn_to_int("二十"), 20)
        self.assertEqual(cn_to_int("二十三"), 23)
        self.assertEqual(cn_to_int("7"), 7)
        self.assertIsNone(cn_to_int("abc"))

    def test_season_range_wrap_year(self):
        s = Season(title="第十一赛季攻略", number=11, date_text="12月17日~1月14日",
                   start_month=12, start_day=17, end_month=1, end_day=14)
        today = dt.date(2026, 12, 19)
        rng = s.date_range(today)
        self.assertEqual(rng, (dt.date(2026, 12, 17), dt.date(2027, 1, 14)))
        self.assertTrue(s.covers(today))
        self.assertEqual(s.days_left(today), 26)
        self.assertFalse(s.covers(dt.date(2027, 1, 20)))
        self.assertTrue(s.covers(dt.date(2027, 1, 14)))
        self.assertFalse(s.covers(dt.date(2026, 12, 16)))

    def test_season_without_dates_is_not_negative(self):
        s = Season(title="第十一赛季攻略")
        self.assertTrue(s.covers(dt.date(2026, 12, 19)))
        self.assertIsNone(s.days_left())


class TestNotes(unittest.TestCase):
    def test_two_bursts_with_positions(self):
        rounds = [_round(1, ["威廉明娜", "达丽安"]), _round(3, ["威廉明娜", "达丽安"])]
        remark = "1回合，不开爆发\n3回合，开威廉（1号位）1级爆发，兔女郎大公主（2号位）2级爆发\n\n冰冰冰？"
        notes, flags = parse_remark(remark, rounds)
        self.assertEqual(flags, ["不开爆发"])
        turn_hints = [n for n in notes if n.kind == "turn"]
        self.assertEqual(len(turn_hints), 2)
        h = turn_hints[1]
        self.assertEqual(h.turn, 3)
        self.assertEqual(len(h.bursts), 2)
        self.assertEqual((h.bursts[0].who, h.bursts[0].position, h.bursts[0].level), ("威廉明娜", 1, 1))
        self.assertEqual((h.bursts[1].who, h.bursts[1].position, h.bursts[1].level), ("达丽安", 2, 2))
        self.assertEqual(h.bursts[1].via, "position")
        self.assertFalse(turn_hints[0].bursts)

    def test_sp_left_and_flags(self):
        rounds = [_round(1, ["墨菲亚", "卢班希亚", "莱维亚", "罗安"]),
                  _round(5, ["墨菲亚", "卢班希亚", "莱维亚", "罗安"])]
        remark = ("忽略SP\n"
                  "1回合，开摩托（2号位）3级爆发，注意墨菲亚击退，剩3sp\n"
                  "5回合，开摩托（1号位）3级爆发，剩2sp")
        notes, flags = parse_remark(remark, rounds)
        self.assertEqual(flags, ["忽略SP"])
        hints = [n for n in notes if n.kind == "turn"]
        self.assertEqual(hints[0].sp_left, 3)
        self.assertEqual(hints[0].bursts[0].who, "卢班希亚")
        self.assertEqual(hints[0].bursts[0].level, 3)
        self.assertEqual(hints[1].sp_left, 2)
        self.assertEqual(hints[1].bursts[0].who, "墨菲亚")

    def test_detect_flags(self):
        self.assertEqual(detect_flags("无爆发，忽略SP，本关需要小幅度调位置和顺序。"), ["不开爆发", "忽略SP"])
        self.assertEqual(detect_flags("不开爆发，SP刚好够用"), ["不开爆发"])
        self.assertEqual(detect_flags("忽略SP\n..."), ["忽略SP"])
        self.assertEqual(detect_flags("冰冰冰？"), [])

    def test_note_without_turn_stays_general(self):
        notes, _ = parse_remark("冰冰冰？\n3回合，推一下空过", [_round(3, ["A"])])
        kinds = [(n.kind, n.turn) for n in notes]
        self.assertEqual(kinds, [("general", None), ("turn", 3)])


class TestContentParsing(unittest.TestCase):
    def test_parse_season_from_nodes(self):
        nodes = [
            {"type": "paragraph", "children": [{"text": "说明"}]},
            {"type": "header4", "children": [{"text": "\ufeff第十一赛季攻略（12月17日~1月14日）"}]},
            {"type": "paragraph", "children": [{"text": "\ufeff1~3关"}]},
            {"type": "tabs", "children": [
                {"type": "tab-item", "title": "1", "children": [
                    {"type": "battle-array", "data": {"tempId": 101, "version": 2}}]},
                {"type": "tab-item", "title": "2", "children": [
                    {"type": "paragraph", "children": [
                        {"type": "battle-array", "data": {"tempId": 102, "version": 2}}]}]},
            ]},
        ]
        season, metas = parse_season_from_nodes(nodes)
        self.assertEqual(season.number, 11)
        self.assertEqual((season.start_month, season.start_day), (12, 17))
        self.assertEqual((season.end_month, season.end_day), (1, 14))
        self.assertEqual([(m["index"], m["temp_id"]) for m in metas], [(1, 101), (2, 102)])

    def test_build_stage_cells_and_order(self):
        pos = [{"type": 0} for _ in range(12)]
        pos[6] = {
            "type": "role", "name": "达丽安", "actionType": "skills",
            "currentSkin": {"name": "半糖余韵兔女郎", "skill_name": "雪之花",
                            "icon": "//cdnimg-v2.gamekee.com/a.png",
                            "skill_icon": "//cdnimg-v2.gamekee.com/sa.png",
                            "repel": "//cdnimg-v2.gamekee.com/ra.png"},
            "currentStrengthen": {"name": "满破满潜力", "sp": "6", "cd": "15"},
            "cover_url": "//cdnimg-v2.gamekee.com/cover.png",
        }
        pos[7] = {
            "type": "role", "name": "威廉明娜", "actionType": "repel",
            "currentSkin": {"name": "银雪凝光女王", "skill_name": "冰封意志",
                            "icon": "//cdnimg-v2.gamekee.com/b.png",
                            "skill_icon": "//cdnimg-v2.gamekee.com/sb.png",
                            "repel": "//cdnimg-v2.gamekee.com/rb.png"},
            "currentStrengthen": {"name": "满破满潜力", "sp": "3", "cd": "5"},
        }
        content = {
            "title": "Ⅺ战术教材2", "remark": "1回合，不开爆发\n3回合，开威廉（1号位）1级爆发",
            "spSetting": {"total": 17, "roundAdd": 0},
            "roundInfos": [
                {"extraAdd": 0, "ourPositionData": pos,
                 "ourSortData": [
                     {"name": "威廉明娜", "type": "role", "actionType": "repel",
                      "currentSkin": {"name": "银雪凝光女王", "skill_name": "冰封意志",
                                      "icon": "//cdnimg-v2.gamekee.com/b.png",
                                      "skill_icon": "//cdnimg-v2.gamekee.com/sb.png",
                                      "repel": "//cdnimg-v2.gamekee.com/rb.png"}},
                     {"name": "达丽安", "type": "role", "actionType": "skills",
                      "currentSkin": {"name": "半糖余韵兔女郎", "skill_name": "雪之花",
                                      "icon": "//cdnimg-v2.gamekee.com/a.png",
                                      "skill_icon": "//cdnimg-v2.gamekee.com/sa.png",
                                      "repel": "//cdnimg-v2.gamekee.com/ra.png"}},
                 ], "remark": ""},
                {"extraAdd": 0, "ourPositionData": pos,
                 "ourSortData": [
                     {"name": "威廉明娜", "type": "role", "actionType": "skills",
                      "currentSkin": {"name": "银雪凝光女王", "skill_name": "冰封意志",
                                      "icon": "//cdnimg-v2.gamekee.com/b.png",
                                      "skill_icon": "//cdnimg-v2.gamekee.com/sb.png",
                                      "repel": "//cdnimg-v2.gamekee.com/rb.png"}},
                     {"name": "达丽安", "type": "role", "actionType": "skills",
                      "currentSkin": {"name": "半糖余韵兔女郎", "skill_name": "雪之花",
                                      "icon": "//cdnimg-v2.gamekee.com/a.png",
                                      "skill_icon": "//cdnimg-v2.gamekee.com/sa.png",
                                      "repel": "//cdnimg-v2.gamekee.com/ra.png"}},
                 ], "remark": ""},
            ],
        }
        temp = {"content": json.dumps(content, ensure_ascii=False), "remark": content["remark"]}
        stage = build_stage({"index": 2, "temp_id": 123}, temp)
        self.assertEqual(stage.index, 2)
        self.assertEqual(stage.sp_total, 17)
        self.assertEqual([r.turn for r in stage.rounds], [1, 3])
        r1 = stage.rounds[0]
        cells = {(c.row, c.col): c for c in r1.cells}
        self.assertEqual(cells[(2, 3)].name, "达丽安")
        self.assertEqual(cells[(2, 3)].order, 2)
        self.assertEqual(cells[(2, 4)].name, "威廉明娜")
        self.assertEqual(cells[(2, 4)].order, 1)
        self.assertEqual(cells[(2, 4)].avatar_url, "//cdnimg-v2.gamekee.com/b.png")
        self.assertEqual(cells[(2, 4)].skill_icon_url, "//cdnimg-v2.gamekee.com/sb.png")
        self.assertEqual(cells[(2, 4)].repel_url, "//cdnimg-v2.gamekee.com/rb.png")
        self.assertEqual(cells[(2, 3)].avatar_url, "//cdnimg-v2.gamekee.com/a.png")
        self.assertEqual(r1.order[0].avatar_url, "//cdnimg-v2.gamekee.com/b.png")
        self.assertEqual(r1.order[1].skill_icon_url, "//cdnimg-v2.gamekee.com/sa.png")
        self.assertEqual(cells[(1, 1)].kind, "empty")
        self.assertEqual(r1.order[0].name, "威廉明娜")
        self.assertEqual([o.order for o in r1.order], [1, 2])
        # 注释落到对应回合
        self.assertEqual(len(stage.rounds[1].hints), 1)
        self.assertEqual(stage.rounds[1].hints[0].bursts[0].who, "威廉明娜")
        self.assertEqual(stage.rounds[0].hints[0].text, "1回合，不开爆发")
        self.assertEqual(stage.flags, ["不开爆发"])


class TestIconsAndSchema(unittest.TestCase):
    def test_fix_image_url(self):
        from bd2guide.icons import fix_image_url
        self.assertEqual(
            fix_image_url("//cdnimg-v2.gamekee.com/wiki2.0/images/w_256/h_256/1.png"),
            "https://cdnimg.gamekee.com/wiki2.0/images/w_256/h_256/1.png",
        )
        self.assertEqual(fix_image_url(""), "")
        self.assertEqual(fix_image_url("http://cdnimg-v2.gamekee.com/x.webp"),
                         "https://cdnimg.gamekee.com/x.webp")

    def test_collect_urls_dedup(self):
        from bd2guide.icons import collect_urls
        from bd2guide.model import Cell, Guide, OrderItem, RoundInfo, Stage
        g = Guide()
        st = Stage(index=1)
        r = RoundInfo(turn=1)
        r.cells = [
            Cell(row=1, col=1, kind="role", name="A", avatar_url="//a/1.png",
                 skill_icon_url="//a/2.png", repel_url="//a/3.png"),
            Cell(row=1, col=2, kind="role", name="B", avatar_url="//a/1.png",
                 skill_icon_url="//a/4.png"),
        ]
        r.order = [OrderItem(order=1, name="A", avatar_url="//a/1.png", skill_icon_url="//a/2.png")]
        st.rounds = [r]
        g.stages = [st]
        urls = collect_urls(g)
        # //a/1.png 重复出现只保留一次
        self.assertEqual(urls.count("//a/1.png"), 1)
        self.assertEqual(len(urls), 4)
        self.assertEqual(urls[0], "//a/1.png")

    def test_guide_schema_roundtrip(self):
        from bd2guide.model import SCHEMA_VERSION, Guide
        g = Guide(content_id=1)
        d = g.to_dict()
        self.assertEqual(d["schema"], SCHEMA_VERSION)
        self.assertEqual(Guide.from_dict(d).schema, SCHEMA_VERSION)
        self.assertEqual(Guide.from_dict({"schema": 1}).schema, 1)


class TestRoleDex(unittest.TestCase):
    @staticmethod
    def _mk(value, typ="text", g=False):
        return {"value": value, "type": typ, "isGlobal": g}

    def test_parse_costume_title(self):
        from bd2guide.roledex import parse_costume_title
        self.assertEqual(parse_costume_title("救赎之手 +5"), ("救赎之手", 5))
        self.assertEqual(parse_costume_title("暑假+5"), ("暑假", 5))
        self.assertEqual(parse_costume_title("明月强化预"), ("明月", None))
        self.assertEqual(parse_costume_title("禁忌圣诞"), ("禁忌圣诞", None))
        self.assertEqual(parse_costume_title(""), ("", None))

    def test_parse_costume_table(self):
        from bd2guide.roledex import parse_costume_table
        mk = self._mk
        grid = [
            [mk("服装名称"), mk("测试服装"), mk("服装定位", g=True), mk("服装类型", g=True)],
            [mk("服装类别"), mk(""), mk("辅助"), mk("")],
            [mk("服装简介", g=True), mk("简介文字")],
            [mk("技能名称"), mk("测试技能")],
            [mk("技能图标"), mk("//cdnimg-v2.gamekee.com/si.png", "image")],
            [mk("技能效果"), mk("技能范围", g=True), mk("SP消耗"), mk("CD"), mk("效果")],
            [mk("+0"), mk("//img/r.png", "image"), mk("3"), mk("5"), mk("效果0")],
            [mk("+5"), mk("//img/r.png", "image"), mk("2"), mk("5"), mk("效果5")],
            [mk("满破满潜力"), mk("//img/r.png", "image"), mk("2"), mk("5"), mk("效果满")],
            [mk("爆发"), mk("消耗SP"), mk("爆发效果")],
            [mk("爆发1"), mk("2"), mk("爆1效果")],
            [mk("爆发2"), mk(""), mk("")],
            [mk("技能潜力"), mk("潜力描述")],
            [mk("潜力1"), mk("伤害+10%")],
            [mk("服装梯度（4字符）", g=True), mk("强度描述（7字符）", g=True),
             mk("强度标签1（3字符）", g=True), mk("强度标签2（3字符）", g=True),
             mk("强度标签3（3字符）", g=True), mk("抽取建议（3字符）", g=True)],
            [mk("T1.5"), mk("测试定位"), mk("魔兽"), mk("会战"), mk(""), mk("慎抽")],
            [mk("活动类型"), mk("pickup")],
            [mk("UP时间"), mk("11.5"), mk("11.19")],
            [mk("服装毕业破度"), mk("+4")],
            [mk("服装评测"), mk(""), mk("测试测评"), mk("//img/rv.png", "image")],
        ]
        c = parse_costume_table(grid)
        self.assertEqual(c.name, "测试服装")
        self.assertEqual(c.position, "辅助")
        self.assertEqual(c.intro, "简介文字")
        self.assertEqual(c.skill_name, "测试技能")
        self.assertEqual(c.skill_icon_url, "//cdnimg-v2.gamekee.com/si.png")
        self.assertEqual([t.label for t in c.tiers], ["+0", "+5", "满破满潜力"])
        self.assertEqual((c.tiers[1].sp, c.tiers[1].cd, c.tiers[1].effect), ("2", "5", "效果5"))
        self.assertEqual([b.label for b in c.bursts], ["爆发1"])
        self.assertEqual((c.bursts[0].sp_cost, c.bursts[0].effect), ("2", "爆1效果"))
        self.assertEqual(c.potentials, [["潜力1", "伤害+10%"]])
        self.assertEqual(c.grade, "T1.5")
        self.assertEqual(c.strength_desc, "测试定位")
        self.assertEqual(c.tags, ["魔兽", "会战"])
        self.assertEqual(c.advice, "慎抽")
        self.assertEqual(c.event_type, "pickup")
        self.assertEqual(c.up_time, "11.5 ~ 11.19")
        self.assertEqual(c.graduation_level, "+4")
        self.assertEqual(len(c.reviews), 1)
        self.assertEqual(c.reviews[0].text, "测试测评")

    def test_rating_empty_does_not_grab_next_section(self):
        from bd2guide.roledex import parse_costume_table
        mk = self._mk
        grid = [
            [mk("服装名称"), mk("救赎之手")],
            [mk("服装梯度（4字符）", g=True), mk("强度描述（7字符）", g=True),
             mk("强度标签1（3字符）", g=True), mk("强度标签2（3字符）", g=True),
             mk("强度标签3（3字符）", g=True), mk("抽取建议（3字符）", g=True)],
            [mk(""), mk(""), mk(""), mk(""), mk(""), mk("")],
            [mk("活动类型"), mk("复刻/联动")],
            [mk("UP时间"), mk("XX.XX")],
        ]
        c = parse_costume_table(grid)
        self.assertEqual(c.name, "救赎之手")
        self.assertEqual(c.grade, "")
        self.assertEqual(c.advice, "")
        self.assertEqual(c.strength_desc, "")
        self.assertEqual(c.tags, [])

    def test_resolve_costume(self):
        from bd2guide.roledex import CostumeGuide, RoleDex, RoleGuide, resolve_costume
        dex = RoleDex(roles=[
            RoleGuide(name="厄尔比斯", star="4星", costumes=[CostumeGuide(name="救赎之手")]),
            RoleGuide(name="达非", star="5星", costumes=[
                CostumeGuide(name="明月"), CostumeGuide(name="暑假"), CostumeGuide(name="机智恋人")]),
            RoleGuide(name="神圣悠丝缇亚", star="5星", costumes=[
                CostumeGuide(name="找回的命运"), CostumeGuide(name="纯白圣诞")]),
        ])
        r = resolve_costume(dex, "救赎之手", level=5)
        self.assertEqual((r[0].name, r[1].name, r[2]), ("厄尔比斯", "救赎之手", 5))
        r = resolve_costume(dex, "暑假 +5")
        self.assertEqual((r[0].name, r[1].name, r[2]), ("达非", "暑假", 5))
        r = resolve_costume(dex, "明月强化预")
        self.assertEqual((r[0].name, r[1].name, r[2]), ("达非", "明月", None))
        self.assertIsNone(resolve_costume(dex, "完全不存在的服装"))
        self.assertIsNone(resolve_costume(dex, ""))
        # OCR 差一个字也能模糊匹配
        r = resolve_costume(dex, "救赎之乎")
        self.assertEqual((r[0].name, r[1].name), ("厄尔比斯", "救赎之手"))


class TestImmersion(unittest.TestCase):
    def test_cell_quads_geometry(self):
        from bd2guide import immersion as imm
        for view in ("2d", "3d"):
            centers = {}
            for r in range(1, imm.GRID_ROWS + 1):
                for c in range(1, imm.GRID_COLS + 1):
                    quad = imm.cell_quad(view, r, c)
                    self.assertEqual(len(quad), 4)
                    for x, y in quad:
                        self.assertTrue(0 < x < 1920 and 0 < y < 1080, (view, r, c, x, y))
                    cx, cy = imm.cell_center(view, r, c)
                    centers[(r, c)] = (cx, cy)
                    self.assertTrue(0.55 <= imm.cell_scale(view, r, c) <= 1.15)
            self.assertEqual(len(set((round(x, 1), round(y, 1)) for x, y in centers.values())), 12)
            # 同行：列越大中心越靠右；同列：行越大中心越靠下
            self.assertLess(centers[(1, 1)][0], centers[(1, 2)][0])
            self.assertLess(centers[(1, 1)][1], centers[(2, 1)][1])
        # 2D 与 3D 是两套不同的几何
        self.assertNotAlmostEqual(imm.cell_center("2d", 1, 1)[0], imm.cell_center("3d", 1, 1)[0], places=1)
        # 3D 格子沿透视，靠前的行格子更小（缩放系数）
        self.assertNotAlmostEqual(imm.cell_scale("3d", 1, 1), imm.cell_scale("3d", 3, 4), places=2)

    def test_roster_geometry(self):
        from bd2guide import immersion as imm
        x0, y0, x1, y1 = imm.roster_list_row_rect(0)
        x0b, y0b, x1b, y1b = imm.roster_list_row_rect(1)
        self.assertAlmostEqual(y0b - y0, 42.0 + 5.0, places=3)
        self.assertLess(x0, x1)
        # 列表在左侧竖列（5 行头像最低约 y=556）下方，不覆盖头像/顺序按钮区域
        self.assertGreaterEqual(y0, 560.0)
        # 列表底端仍高于左下“更换/更换顺序”按钮区域
        self.assertLess(imm.roster_list_row_rect(3)[3], 800.0)
        hx0, hy0, hx1, hy1 = imm.roster_list_header_rect()
        self.assertLess(hy1, y0)
        self.assertGreaterEqual(hy0, 520.0)

    def test_refine_lattice_tracks_shifted_grid(self):
        import numpy as np
        from bd2guide import immersion as imm
        # 合成参考分辨率画面 1920×1080：把 2D 默认格点整体平移 (+4, -3) 参考像素后画白色圆点
        h, w = 1080, 1920
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        lat0 = imm.default_lattice("2d")
        for m in range(4):
            for k in range(5):
                px = int(round(lat0[m][k][0] + 4.0))
                py = int(round(lat0[m][k][1] - 3.0))
                frame[max(0, py - 1):py + 2, max(0, px - 1):px + 2] = 255
        lat, info = imm.refine_lattice(frame, "2d")
        self.assertIsNotNone(lat, info)
        self.assertGreaterEqual(info["inliers"], 4)
        # 精修后的格点应与真实（平移后）格点一致
        self.assertAlmostEqual(lat[0][0][0], lat0[0][0][0] + 4.0, delta=1.5)
        self.assertAlmostEqual(lat[0][0][1], lat0[0][0][1] - 3.0, delta=1.5)
        self.assertAlmostEqual(lat[3][4][0], lat0[3][4][0] + 4.0, delta=1.5)
        self.assertAlmostEqual(lat[3][4][1], lat0[3][4][1] - 3.0, delta=1.5)
        # 没有任何白色角标 → 拒绝修正（调用方回退到初始标定）
        empty = np.zeros((h, w, 3), dtype=np.uint8)
        lat2, info2 = imm.refine_lattice(empty, "2d")
        self.assertIsNone(lat2)

    def test_lattice_quad_geometry(self):
        from bd2guide import immersion as imm
        lat = imm.default_lattice("3d")
        lat = [[(x + 5.0, y - 3.0) for x, y in row] for row in lat]
        q_def = imm.cell_quad("3d", 1, 1)
        q_lat = imm.cell_quad("3d", 1, 1, lattice=lat)
        self.assertAlmostEqual(q_lat[0][0], q_def[0][0] + 5.0, places=3)
        self.assertAlmostEqual(q_lat[0][1], q_def[0][1] - 3.0, places=3)
        self.assertAlmostEqual(imm.cell_scale("3d", 1, 1, lattice=lat), imm.cell_scale("3d", 1, 1), places=2)

    def test_detect_battle_view(self):
        import numpy as np
        from bd2guide.immersion import detect_battle_view
        gray = np.full((120, 200, 3), 120, dtype=np.uint8)  # 低饱和、中等亮度 → 2D
        self.assertEqual(detect_battle_view(gray), "2d")
        color = np.zeros((120, 200, 3), dtype=np.uint8)
        color[..., 0] = 220; color[..., 1] = 80; color[..., 2] = 20  # 高饱和场景 → 3D
        self.assertEqual(detect_battle_view(color), "3d")
        self.assertEqual(detect_battle_view(None), "3d")

    def test_costume_labels(self):
        """服装页简略服饰信息标签：完整数据/强化档位/无评价数据/空数据四种情况。"""
        from types import SimpleNamespace
        from bd2guide import immersion as imm

        role = SimpleNamespace(name="达非", star="5星", element="风", attack_type="魔法", role_position="输出")
        costume = SimpleNamespace(
            name="明月", position="", grade="T1", advice="可抽", tags=["魔兽", "会战"],
            graduation_level="+1",
            tiers=[
                SimpleNamespace(label="+0", sp="5", cd="7"),
                SimpleNamespace(label="+5", sp="4", cd="7"),
                SimpleNamespace(label="满破满潜力", sp="3", cd="7"),
            ],
        )
        # 未识别到 +N：游戏不显示 +N 即未强化(+0)，取 +0 档位 SP/CD
        p = imm.build_costume_labels(role, costume, None)
        self.assertIsNotNone(p)
        self.assertEqual(p["kind"], "costume")
        self.assertEqual(p["title"], "达非 · 明月")
        rows = p["rows"]
        self.assertEqual(len(rows), 4)
        flat = [c["text"] for row in rows for c in row]
        for txt in ("5星", "风属性", "魔法", "角色定位 输出",
                    "梯度 T1", "抽取建议：可抽", "毕业破度 +1",
                    "魔兽", "会战", "档位 +0", "SP 5", "CD 7回合"):
            self.assertIn(txt, flat)
        grade_chip = next(c for row in rows for c in row if c["text"] == "梯度 T1")
        self.assertEqual(grade_chip["bg"], "#f2b350")
        advice_chip = next(c for row in rows for c in row if c["text"].startswith("抽取建议"))
        self.assertEqual(advice_chip["fg"], "#4fc9d8")
        self.assertEqual(advice_chip["border"], "#4fc9d8")

        # 识别到 +5：标题带 +5，档位取 +5 的 SP/CD
        p5 = imm.build_costume_labels(role, costume, 5)
        self.assertEqual(p5["title"], "达非 · 明月 +5")
        flat5 = [c["text"] for row in p5["rows"] for c in row]
        self.assertIn("档位 +5", flat5)
        self.assertIn("SP 4", flat5)
        self.assertIn("CD 7回合", flat5)

        # 4★ 等无梯度/评价/标签的服装：只显示定位 + 档位 SP/CD，不显示空评价标签
        role2 = SimpleNamespace(name="厄尔比斯", star="4星", element="暗", attack_type="魔法", role_position="输出")
        costume2 = SimpleNamespace(
            name="救赎之手", position="辅助", grade="", advice="", tags=[], graduation_level="",
            tiers=[SimpleNamespace(label="+5", sp="2", cd="5")],
        )
        p2 = imm.build_costume_labels(role2, costume2, 5)
        self.assertIsNotNone(p2)
        flat2 = [c["text"] for row in p2["rows"] for c in row]
        self.assertIn("服装定位 辅助", flat2)
        self.assertIn("档位 +5", flat2)
        self.assertIn("SP 2", flat2)
        self.assertIn("CD 5回合", flat2)
        self.assertFalse(any(t.startswith(("梯度", "抽取建议", "毕业破度")) for t in flat2))

        # 缺失/完全无数据 → None（沉浸模式不显示蒙版）
        self.assertIsNone(imm.build_costume_labels(None, costume, 5))
        self.assertIsNone(imm.build_costume_labels(role, None, 5))
        empty_role = SimpleNamespace(name="", star="", element="", attack_type="", role_position="")
        empty_costume = SimpleNamespace(name="", position="", grade="", advice="", tags=[], graduation_level="", tiers=[])
        self.assertIsNone(imm.build_costume_labels(empty_role, empty_costume, None))

    def test_costume_panel_bottom_anchor(self):
        """服装页标签面板底边锚定在右下空白区（不遮挡长技能描述/范围框/强化按钮）。"""
        from bd2guide import immersion as imm
        p = imm.COSTUME_PANEL
        # 底边在强化按钮（参考 y≈924 起）上方，且在右栏空白区内
        self.assertLessEqual(p["bottom"], 905.0)
        self.assertGreaterEqual(p["bottom"], 880.0)
        # 4 行完整标签（约 195 高）顶边 ≈ 705：在实测最长常规技能内容（约 691）下方
        top_full = imm.costume_panel_top(195.0)
        self.assertAlmostEqual(top_full, 705.0, places=3)
        self.assertGreaterEqual(top_full, 691.0)
        # 更矮的面板仍贴住底边（向下靠），不会跑到内容中间
        self.assertAlmostEqual(imm.costume_panel_top(125.0), 775.0, places=3)
        # 极端高面板不会跑出右栏上方
        self.assertEqual(imm.costume_panel_top(900.0), p["y_min"])

    def test_costume_skill_tab_detect(self):
        """服装页「技能」页签选中检测：亮白文字 + 选中下划线；切到其它页签区域变暗。"""
        import numpy as np
        from bd2guide import immersion as imm
        h, w = 1037, 1837
        sx, sy = w / imm.REF_W, h / imm.REF_H
        base = np.full((h, w, 3), 18, dtype=np.uint8)
        self.assertFalse(imm.is_costume_skill_tab(base))
        self.assertFalse(imm.is_costume_skill_tab(None))
        tx1, ty1, tx2, ty2 = imm._SKILL_TAB_TEXT
        lx1, ly1, lx2, ly2 = imm._SKILL_TAB_LINE
        # 选中：亮白文字块 + 文字下方亮色选中下划线
        frame = base.copy()
        frame[int((ty1 + 8) * sy):int((ty2 - 8) * sy), int((tx1 + 25) * sx):int((tx2 - 25) * sx)] = 235
        frame[int(161 * sy):int(163 * sy), int((lx1 + 15) * sx):int((lx2 - 20) * sx)] = 211
        self.assertTrue(imm.is_costume_skill_tab(frame))
        self.assertTrue(imm.is_costume_skill_tab(frame[:, :, 0]))  # 灰度输入也支持
        # 只有亮文字或只有下划线 → 仍判选中
        only_text = base.copy()
        only_text[int((ty1 + 8) * sy):int((ty2 - 8) * sy), int((tx1 + 25) * sx):int((tx2 - 25) * sx)] = 235
        self.assertTrue(imm.is_costume_skill_tab(only_text))
        only_line = base.copy()
        only_line[int(161 * sy):int(163 * sy), int((lx1 + 15) * sx):int((lx2 - 20) * sx)] = 211
        self.assertTrue(imm.is_costume_skill_tab(only_line))
        # 切到 简介/台词/皮肤/SD 等页签：该区域变暗（灰字 max≈125、无下划线）→ 不选中
        dim = base.copy()
        dim[int((ty1 + 8) * sy):int((ty2 - 8) * sy), int((tx1 + 25) * sx):int((tx2 - 25) * sx)] = 120
        self.assertFalse(imm.is_costume_skill_tab(dim))

    def test_role_filter_resolver_colors_state(self):
        """角色名 OCR 文本匹配、筛选条件→多层颜色、RoleScanState 换页清空与过期写入拒绝。"""
        from types import SimpleNamespace
        from bd2guide import role_filter as rf
        names = ("黎维塔", "卡森", "辛西亚", "达非", "神圣悠丝缇亚", "英格利得", "君特")
        dex = SimpleNamespace(roles=[SimpleNamespace(name=n) for n in names])
        self.assertEqual(rf.resolve_role_name(dex, "黎维塔·"), "黎维塔")       # 尾部噪声
        self.assertEqual(rf.resolve_role_name(dex, "卡森”"), "卡森")
        self.assertEqual(rf.resolve_role_name(dex, "東卡森"), "卡森")          # 前缀噪声 → 包含
        self.assertEqual(rf.resolve_role_name(dex, "辛西业"), "辛西亚")        # OCR 错 1 字 → 模糊
        self.assertEqual(rf.resolve_role_name(dex, "神圣悠丝缇亚"), "神圣悠丝缇亚")
        self.assertIsNone(rf.resolve_role_name(dex, "Lv.100"))
        self.assertIsNone(rf.resolve_role_name(dex, ""))
        self.assertIsNone(rf.resolve_role_name(None, "黎维塔"))
        # 筛选颜色：物理红/魔法蓝；输出橙/辅助绿/生命c紫；按条件顺序
        r = SimpleNamespace(attack_type="物理", role_position="辅助")
        self.assertEqual(rf.role_filter_colors(r, {"physical", "support", "magic", "tank"}),
                         ["#ff5252", "#4fd69c"])
        self.assertEqual(rf.role_filter_colors(r, set()), [])
        r2 = SimpleNamespace(attack_type="魔法", role_position="生命c")
        self.assertEqual(rf.role_filter_colors(r2, {"magic", "tank"}), ["#3fa9ff", "#b07cff"])
        self.assertEqual(rf.role_filter_colors(r2, {"physical", "output"}), [])
        # 共享状态
        st = rf.RoleScanState()
        v0 = st.version
        st.set_active_page("grid")
        self.assertEqual(st.version, v0 + 1)
        self.assertTrue(st.set_cards("grid", [{"bbox": (0, 0, 10, 10), "role": "达非"}]))
        _p, cards, ver = st.snapshot("grid")
        self.assertEqual(len(cards), 1)
        self.assertGreater(ver, v0 + 1)
        # 换页（grid → detail）：清空旧卡片；旧页的 set_cards 被拒绝
        st.set_active_page("detail")
        self.assertFalse(st.set_cards("grid", []))
        _p, cards, _v = st.snapshot("detail")
        self.assertEqual(cards, [])
        st.clear()
        self.assertEqual(st.active_page, "")

    def test_role_scroll_offset_tracking(self):
        """滚动实时跟踪：相位相关+条带匹配位移估计、异常守卫状态机、RoleScanState 平移/隐藏。"""
        import cv2
        import numpy as np
        from bd2guide import role_filter as rf
        # 合成整屏纹理（1920x1080 参考 1:1）：上下裁剪模拟滚动不同位移
        H, W = 1080, 1920
        rng = np.random.default_rng(3)
        canvas = cv2.GaussianBlur(rng.integers(0, 255, (H + 320, W), dtype=np.uint8), (0, 0), 2.2)

        def frame_at(off: int):
            return cv2.cvtColor(np.ascontiguousarray(canvas[off:off + H]), cv2.COLOR_GRAY2BGR)

        f0 = frame_at(160)
        s0 = rf.grid_frame_sig(f0)
        # 静止帧：位移≈0（<0.3 不累计），不因 OpenCV phaseCorrelate 0.5px 偏置漂移
        est0 = rf.estimate_scroll_shift(s0[0], s0[0])
        self.assertIsNotNone(est0)
        self.assertLess(abs(est0["dy"]), 0.3)
        self.assertTrue(rf.sig_close(s0, rf.grid_frame_sig(frame_at(160)), tol=0.01))
        # 内容向下滚 37px（裁剪起点提前 37px）：dy ≈ +37
        f_down = frame_at(123)
        s_down = rf.grid_frame_sig(f_down)
        est_down = rf.estimate_scroll_shift(s0[0], s_down[0])
        self.assertIsNotNone(est_down)
        self.assertAlmostEqual(est_down["dy"], 37.0, delta=1.0)
        # 双路（相位/条带模板）一致（差 <=4px）
        self.assertLessEqual(abs(est_down["dy_phase"] - est_down["dy_match"]), 4.0)
        # 内容向上滚 28px：dy ≈ -28；连续滚动累计正确
        s_up1 = rf.grid_frame_sig(frame_at(188))
        s_up2 = rf.grid_frame_sig(frame_at(216))
        est_up1 = rf.estimate_scroll_shift(s0[0], s_up1[0])
        self.assertIsNotNone(est_up1)
        self.assertAlmostEqual(est_up1["dy"], -28.0, delta=1.0)
        tr = rf.RoleScrollTracker()
        tr.reset(s0)
        st, dy, step = tr.update(s_up1)
        self.assertEqual(st, "ok")
        self.assertAlmostEqual(step, -28.0, delta=1.0)
        self.assertAlmostEqual(dy, -28.0, delta=1.0)
        st, dy, step = tr.update(s_up2)
        self.assertEqual(st, "ok")
        self.assertAlmostEqual(step, -28.0, delta=1.0)
        self.assertAlmostEqual(dy, -56.0, delta=1.5)
        # 回归（2026-12-20）：真实客户区尺寸 1837x1037（特征 348x404）静止帧不得自动上飘
        # （cv2.phaseCorrelate 在该尺寸下 0.5px 偏置落在 x 轴，旧代码扣 y 导致 dy≈-1.3px/帧）
        Hr, Wr = 1037, 1837
        rng_r = np.random.default_rng(11)
        gray_r = cv2.GaussianBlur(rng_r.integers(0, 255, (Hr, Wr), dtype=np.uint8), (0, 0), 2.2)
        frame_r = cv2.cvtColor(gray_r, cv2.COLOR_GRAY2BGR)
        sig_r = rf.grid_frame_sig(frame_r)
        for _ in range(6):
            est_r = rf.estimate_scroll_shift(sig_r[0], rf.grid_frame_sig(frame_r)[0])
            self.assertIsNotNone(est_r)
            self.assertLess(abs(est_r["dy"]), 0.2)
            self.assertLess(abs(est_r["dy_phase"]), 0.1)
        tr_r = rf.RoleScrollTracker()
        tr_r.reset(sig_r)
        for _ in range(8):
            st_r, dy_r, step_r = tr_r.update(rf.grid_frame_sig(frame_r))
            self.assertEqual(st_r, "ok")
            self.assertEqual(step_r, 0.0)
        self.assertAlmostEqual(tr_r.dy, 0.0, delta=1e-9)
        # 水平大幅位移（非纯垂直滚动）→ 不可信
        shifted_x = np.roll(f0, 25, axis=1)
        self.assertIsNone(rf.estimate_scroll_shift(s0[0], rf.grid_frame_sig(shifted_x)[0]))
        # 异常守卫：单帧异常 hold 不更新基线；连续异常达阈值 → lost
        tr2 = rf.RoleScrollTracker()
        tr2.reset(s0)
        for _ in range(int(rf.GRID_SCROLL["lost_ticks"]) - 1):
            st, dy, step = tr2.update((None, s0[1]))
            self.assertEqual((st, dy, step), ("hold", None, None))
            self.assertFalse(tr2.lost)
        st, dy, step = tr2.update((None, s0[1]))
        self.assertEqual(st, "lost")
        self.assertTrue(tr2.lost)
        # 画面内容突变（完全不同页，缩略差异大）且位移不可信 → 立即 lost
        other = np.full((H, W), 225, dtype=np.uint8)
        other[200:700, 300:1500] = 30
        s_other = rf.grid_frame_sig(cv2.cvtColor(other, cv2.COLOR_GRAY2BGR))
        self.assertGreater(rf.frame_diff(s0, s_other), float(rf.GRID_SCROLL["thumb_change"]))
        tr3 = rf.RoleScrollTracker()
        tr3.reset(s0)
        st, dy, step = tr3.update(s_other)
        self.assertEqual(st, "lost")
        self.assertTrue(tr3.lost)
        # 滚动帧与实际扫描帧不再视为同一画面（OCR 提交校验）
        self.assertFalse(rf.grid_sig_close(s0, s_down, tol=9.0, max_dy=1.5))
        self.assertTrue(rf.grid_sig_close(s0, s0, tol=9.0, max_dy=1.5))

        # 状态：偏移平移 bbox；<0.4 不递增 version；lost 隐藏旧卡片直到新扫描提交
        st = rf.RoleScanState()
        st.set_active_page("grid")
        st.set_cards("grid", [{"bbox": (764.0, 100.0, 870.0, 305.0), "role": "达非"}])
        v0 = st.version
        _p, cards, _v = st.snapshot("grid")
        self.assertEqual(cards[0]["bbox"][1], 100.0)
        st.update_offset("grid", 37.0)
        self.assertEqual(st.version, v0 + 1)
        _p, cards, _v = st.snapshot("grid")
        self.assertEqual(cards[0]["bbox"][1], 137.0)
        self.assertEqual(cards[0]["bbox"][3], 342.0)
        st.update_offset("grid", 37.2)  # 微小变化不刷新
        self.assertEqual(st.version, v0 + 1)
        st.update_offset("grid", None)  # 失去对应 → 隐藏旧卡片
        self.assertEqual(st.version, v0 + 2)
        _p, cards, _v = st.snapshot("grid")
        self.assertEqual(cards, [])
        st.update_offset("grid", 12.0)  # lost 后数值偏移不会复活旧框
        self.assertEqual(st.version, v0 + 2)
        _p, cards, _v = st.snapshot("grid")
        self.assertEqual(cards, [])
        # 新扫描结果提交：恢复显示、偏移归零
        st.set_cards("grid", [{"bbox": (764.0, 500.0, 870.0, 705.0), "role": "卡森"}])
        _p, cards, _v = st.snapshot("grid")
        self.assertEqual(cards[0]["role"], "卡森")
        self.assertEqual(cards[0]["bbox"][1], 500.0)
        # 其它页的 offset 不影响本页
        st.update_offset("detail", 50.0)
        _p, cards, _v = st.snapshot("grid")
        self.assertEqual(cards[0]["bbox"][1], 500.0)

    def test_role_grid_incremental_reuse(self):
        """滚动后只 OCR 新滚入/变化的卡片；静止重叠行按偏移+缩略签名复用旧结果。"""
        import numpy as np
        from types import SimpleNamespace
        from bd2guide import role_filter as rf
        H, W = 1037, 1837
        sx, sy = W / rf.REF_W, H / rf.REF_H
        gx0, gp = rf.ROLE_GRID["x0"], rf.ROLE_GRID["col_pitch"]

        def make_frame(row_tops):
            fr = np.full((H, W, 3), 20, dtype=np.uint8)
            for rt in row_tops:
                for i in range(9):
                    cx = gx0 + i * gp
                    y1, y2 = int((rt + 1) * sy), int((rt + 17) * sy)
                    x1, x2 = int((cx + 12) * sx), int((cx + 88) * sx)
                    if 0 <= y1 < y2 <= H and 0 <= x1 < x2 <= W:
                        fr[y1:y2, x1:x2] = (235, 235, 235)
            return fr

        row_pitch = rf.ROLE_GRID["row_pitch"]
        rows_a = [250.0, 250.0 + row_pitch, 250.0 + 2 * row_pitch, 250.0 + 3 * row_pitch]
        frame_a = make_frame(rows_a)
        counter = [0]

        def read_a(_img):
            val = counter[0]
            counter[0] += 1
            return f"R{val}", 0.95

        def resolver(txt):
            return txt if str(txt).startswith("R") else None

        cards_a = rf.scan_role_grid_names(frame_a, read_a, resolver)
        self.assertEqual(len(cards_a), 36)
        self.assertEqual(counter[0], 36)
        self.assertEqual(cards_a[0]["role"], "R0")
        self.assertEqual(cards_a[9]["role"], "R9")
        self.assertIn("row_top", cards_a[0])
        # 画面内容上移 200 ref px：旧的 3 行仍可见（复用），底部滚入 1 个新行（需 OCR 9 张）
        rows_b = [264.4, 264.4 + row_pitch, 264.4 + 2 * row_pitch, 264.4 + 3 * row_pitch]
        frame_b = make_frame(rows_b)
        counter2 = [0]

        def read_b(_img):
            val = 36 + counter2[0]
            counter2[0] += 1
            return f"R{val}", 0.95

        cards_b = rf.scan_role_grid_names(frame_b, read_b, resolver,
                                          prev_cards=cards_a, cache_offset=-200.0)
        self.assertEqual(len(cards_b), 36)
        self.assertEqual(counter2[0], 9)  # 仅底部新行 OCR
        # 重叠行复用旧行的角色名（偏移对齐）
        self.assertEqual(cards_b[0]["role"], cards_a[9]["role"])
        self.assertEqual(cards_b[9]["role"], cards_a[18]["role"])
        self.assertEqual(cards_b[18]["role"], cards_a[27]["role"])
        # 新滚入的底行是新 OCR 结果
        self.assertEqual(cards_b[27]["role"], "R36")
        self.assertEqual(cards_b[35]["role"], "R44")
        # 屏幕内容变化（名字行缩略签名不同）时不得复用旧结果 → 退化为重新 OCR
        frame_c = make_frame(rows_b)
        for i in range(9):
            cx = gx0 + i * gp
            y1, y2 = int((rows_b[0] + 1) * sy), int((rows_b[0] + 17) * sy)
            x1, x2 = int((cx + 12) * sx), int((cx + 88) * sx)
            frame_c[y1:y2, x1:x2] = (90, 90, 90)  # 第一行白字变暗
        counter3 = [0]

        def read_c(_img):
            counter3[0] += 1
            return "R99", 0.95

        cards_c = rf.scan_role_grid_names(frame_c, read_c, resolver,
                                          prev_cards=cards_a, cache_offset=-200.0)
        # 第一行 9 张（内容变化）+ 底部未缓存新行 9 张重新 OCR；中间 2 行仍复用
        self.assertEqual(counter3[0], 18)
        self.assertEqual(cards_c[0]["role"], "R99")
        self.assertEqual(cards_c[9]["role"], cards_a[18]["role"])
        self.assertEqual(cards_c[18]["role"], cards_a[27]["role"])

    def test_role_costume_priority(self):
        """筛选服装属性优先：服装定位非空覆盖角色定位；服装名 OCR 文本→该角色服装匹配。"""
        import numpy as np
        from types import SimpleNamespace
        from bd2guide import role_filter as rf
        role = SimpleNamespace(attack_type="物理", role_position="输出")
        sup = SimpleNamespace(name="救赎之手", position="辅助")
        none_pos = SimpleNamespace(name="专家", position="")
        # 服装定位（辅助）优先于角色定位（输出）：勾辅助命中、勾输出不命中
        self.assertEqual(rf.role_filter_colors(role, {"support"}, costume=sup), ["#4fd69c"])
        self.assertEqual(rf.role_filter_colors(role, {"output"}, costume=sup), [])
        self.assertEqual(rf.role_filter_colors(role, {"physical", "support"}, costume=sup),
                         ["#ff5252", "#4fd69c"])
        # 服装无定位属性 → 回退角色定位（输出）
        self.assertEqual(rf.role_filter_colors(role, {"output"}, costume=none_pos), ["#ffa640"])
        self.assertEqual(rf.role_filter_colors(role, {"output"}, costume=None), ["#ffa640"])
        self.assertEqual(rf.role_filter_colors(role, {"support"}, costume=none_pos), [])
        # 服装名 OCR 文本 → 该角色的服装（截断/前后噪声容忍，仅限本角色服装集合）
        role_w = SimpleNamespace(name="威廉明娜", attack_type="物理", role_position="输出", costumes=[
            SimpleNamespace(name="银雪凝光女王", position=""),
            SimpleNamespace(name="钢铁君主", position="辅助"),
            SimpleNamespace(name="水上乐园女王", position="辅助"),
        ])
        self.assertEqual(rf.match_role_costume(role_w, "银雪凝光…").name, "银雪凝光女王")
        self.assertEqual(rf.match_role_costume(role_w, "钢铁君主").name, "钢铁君主")
        self.assertIsNone(rf.match_role_costume(role_w, "不存在服装"))
        self.assertIsNone(rf.match_role_costume(role_w, ""))
        # 网格扫描可选读服装名（read_costume_fn）：卡片数据带 costume 文本
        H, W = 1037, 1837
        sx, sy = W / rf.REF_W, H / rf.REF_H
        frame = np.full((H, W, 3), 20, dtype=np.uint8)
        gx0, gp = rf.ROLE_GRID["x0"], rf.ROLE_GRID["col_pitch"]
        rt = 300.0
        for i in range(9):
            cx = gx0 + i * gp
            frame[int((rt - 150) * sy):int((rt - 20) * sy), int(cx * sx):int((cx + 100) * sx)] = (40, 90, 150)
            frame[int((rt + 1) * sy):int((rt + 17) * sy), int((cx + 12) * sx):int((cx + 88) * sx)] = (235, 235, 235)
            frame[int((rt - 17) * sy):int((rt - 11) * sy), int((cx + 20) * sx):int((cx + 80) * sx)] = (200, 200, 200)
        gdex = SimpleNamespace(roles=[SimpleNamespace(name="威廉明娜")])
        ccalls = []

        def read_name(img):
            return ("威廉明娜", 0.95)

        def read_costume(img):
            ccalls.append(img.shape)
            return ("银雪凝光…", 0.9)

        cards = rf.scan_role_grid_names(frame, read_name, rf.make_role_resolver(gdex),
                                        read_costume_fn=read_costume)
        self.assertGreaterEqual(len(cards), 1)
        self.assertEqual(cards[0]["role"], "威廉明娜")
        self.assertTrue(any(c["costume"] == "银雪凝光…" for c in cards))
        self.assertGreaterEqual(len(ccalls), 1)
        cards2 = rf.scan_role_grid_names(frame, read_name, rf.make_role_resolver(gdex))
        self.assertTrue(all(c["costume"] == "" for c in cards2))
        # need_costume_ocr：仅混合角色需读服装名（全空/全同一定位都不需要）
        self.assertTrue(rf.need_costume_ocr(role_w))  # 含空 + 辅助混合
        sup_only = SimpleNamespace(costumes=[SimpleNamespace(name="a", position="辅助"),
                                             SimpleNamespace(name="b", position="辅助")])
        none_pos_role = SimpleNamespace(costumes=[SimpleNamespace(name="a", position=""),
                                                  SimpleNamespace(name="b", position="")])
        self.assertFalse(rf.need_costume_ocr(sup_only))
        self.assertFalse(rf.need_costume_ocr(none_pos_role))
        self.assertTrue(rf.need_costume_ocr(None))
        # 恒定服装定位（全辅助）不必 OCR 服装名也按服装属性；角色定位（输出）被覆盖
        fixed = SimpleNamespace(attack_type="物理", role_position="输出", costumes=sup_only.costumes)
        self.assertEqual(rf.role_filter_colors(fixed, {"support"}, costume=None), ["#4fd69c"])
        self.assertEqual(rf.role_filter_colors(fixed, {"output"}, costume=None), [])

    def test_role_grid_and_detail_detect(self):
        """合成帧：更换角色网格名字行检测+卡片框；详情竖列头像块检测+名字框。"""
        import numpy as np
        from types import SimpleNamespace
        from bd2guide import role_filter as rf
        H, W = 1037, 1837
        sx, sy = W / rf.REF_W, H / rf.REF_H
        # ---- 更换角色网格：两行卡片 + 名字白字带 + Lv 小条 ----
        frame = np.full((H, W, 3), 20, dtype=np.uint8)

        def fill_ref(x1, y1, x2, y2, color):
            frame[max(0, int(y1 * sy)):min(H, int(y2 * sy)),
                  max(0, int(x1 * sx)):min(W, int(x2 * sx))] = color

        gx0, gp, gw = rf.ROLE_GRID["x0"], rf.ROLE_GRID["col_pitch"], rf.ROLE_GRID["col_w"]
        pitch = rf.ROLE_GRID["row_pitch"]
        row_tops = [250.0, 250.0 + pitch]
        for rt in row_tops:
            fill_ref(gx0, rt - 150, gx0 + 9 * gp, rt - 20, (40, 90, 150))  # 卡片图片彩块
            for i in range(9):
                cx = gx0 + i * gp
                fill_ref(cx + 12, rt + 1, cx + 88, rt + 17, (235, 235, 235))   # 白色角色名行
                fill_ref(cx + 20, rt + 24, cx + 80, rt + 33, (240, 220, 150))  # 黄色 Lv 行（应被过滤）
        rows = rf.detect_role_grid_rows(frame)
        # 按固定行距补全视口内全部行（如 250, 464.4, 678.8, 893.2）
        self.assertGreaterEqual(len(rows), 2, rows)
        self.assertAlmostEqual(rows[0][0], 250.0, delta=2.0)
        self.assertAlmostEqual(rows[1][0], 250.0 + pitch, delta=2.0)
        for i in range(1, len(rows)):
            self.assertAlmostEqual(rows[i][0] - rows[i - 1][0], pitch, delta=2.0)

        grid_names = ["黎维塔", "达非", "斐杰", "卡森", "君特", "艾玛", "莎美", "威格", "罗安"]
        gdex = SimpleNamespace(roles=[SimpleNamespace(name=n) for n in grid_names])
        calls = []

        def read_fn(img):
            calls.append(img.shape)
            idx = (len(calls) - 1) % 9
            return (grid_names[idx] + ("·" if idx == 0 else ""), 0.95)

        cards = rf.scan_role_grid_names(frame, read_fn, rf.make_role_resolver(gdex))
        self.assertEqual(len(cards), len(rows) * 9)
        self.assertEqual(cards[0]["role"], "黎维塔")
        self.assertEqual(cards[9]["role"], "黎维塔")
        x1, y1, x2, y2 = cards[0]["bbox"]
        self.assertAlmostEqual(x1, gx0, delta=1.0)
        self.assertAlmostEqual(x2 - x1, gw, delta=1.0)
        self.assertAlmostEqual(y1, rows[0][0] + rf.ROLE_GRID["card_top_dy"], delta=5.0)
        self.assertLessEqual(cards[-1]["bbox"][3], rf.ROLE_GRID["viewport"][3] + 0.01)

        # ---- 角色详情：左侧竖列头像亮块 + 名字 ----
        frame2 = np.full((H, W, 3), 18, dtype=np.uint8)

        def fill2(x1, y1, x2, y2, color):
            frame2[max(0, int(y1 * sy)):min(H, int(y2 * sy)),
                   max(0, int(x1 * sx)):min(W, int(x2 * sx))] = color

        cys = [300.0, 407.0, 514.0]
        for cy in cys:
            fill2(rf.ROLE_LIST["cx"] - 28, cy - 26, rf.ROLE_LIST["cx"] + 28, cy + 26, (190, 170, 160))
        avs = rf.detect_role_detail_avatars(frame2)
        self.assertEqual(len(avs), 3, avs)
        for got, want in zip([a[0] for a in avs], cys):
            self.assertAlmostEqual(got, want, delta=4.0)
        lst_names = ["弗雷德", "辛西亚", "莉西安"]
        ldex = SimpleNamespace(roles=[SimpleNamespace(name=n) for n in lst_names])
        calls2 = []

        def read_fn2(img):
            calls2.append(img.shape)
            return (lst_names[(len(calls2) - 1) % 3], 0.95)

        cards2 = rf.scan_role_detail_names(frame2, read_fn2, rf.make_role_resolver(ldex))
        self.assertEqual([c["role"] for c in cards2], lst_names)
        self.assertLessEqual(cards2[-1]["bbox"][3], rf.ROLE_LIST["viewport"][3] + 0.01)


class TestTracker(unittest.TestCase):
    def test_full_flow(self):
        tr = Tracker()
        t = 1000.0
        st = tr.update(RawDetection(title_seen=True, period_days=25), now=t)
        self.assertEqual(st.phase, "stage_list")
        self.assertTrue(st.entered_tactics)
        self.assertIsNone(st.stage)

        # 弹窗关卡：首次从无到有直接接受
        st = tr.update(RawDetection(title_seen=True, stage=5), now=t + 0.3)
        self.assertEqual(st.phase, "stage_popup")
        self.assertEqual(st.stage, 5)
        self.assertTrue(st.stage_changed)

        # 进入规划画面 TURN.1：首次直接接受
        st = tr.update(RawDetection(turn=1), now=t + 0.6)
        self.assertEqual(st.phase, "planning")
        self.assertEqual(st.turn, 1)
        self.assertTrue(st.turn_changed)
        self.assertFalse(st.entered_tactics)

        # 过渡帧保持
        st = tr.update(RawDetection(), now=t + 0.9)
        self.assertEqual(st.phase, "planning")

        # 超过宽限时间：无信号 → 战斗中
        st = tr.update(RawDetection(), now=t + 4.0)
        self.assertEqual(st.phase, "battle")
        self.assertIsNone(st.turn)
        self.assertEqual(st.last_turn, 1)
        self.assertEqual(st.stage, 5)

        # 战斗中出错一个字（TURN 胶囊抖动）不应影响上下文
        # 回到规划画面 TURN.3：从 battle 进入直接接受
        st = tr.update(RawDetection(turn=3), now=t + 6.0)
        self.assertEqual(st.phase, "planning")
        self.assertEqual(st.turn, 3)

        # 规划画面内 3 → 5 需要连续两帧
        st = tr.update(RawDetection(turn=5), now=t + 6.3)
        self.assertEqual(st.turn, 3)
        st = tr.update(RawDetection(turn=5), now=t + 6.6)
        self.assertEqual(st.turn, 5)
        self.assertTrue(st.turn_changed)

        # 误读一帧不切换
        st = tr.update(RawDetection(turn=8), now=t + 6.9)
        st = tr.update(RawDetection(turn=5), now=t + 7.2)
        self.assertEqual(st.turn, 5)

        # 回到关卡列表 → stage_list，回合清空但记忆保留
        st = tr.update(RawDetection(title_seen=True), now=t + 7.5)
        self.assertEqual(st.phase, "stage_list")
        self.assertIsNone(st.turn)
        self.assertEqual(st.last_turn, 5)
        self.assertEqual(st.stage, 5)

        # 另选关卡 8：需要两帧一致
        st = tr.update(RawDetection(title_seen=True, stage=8), now=t + 7.8)
        self.assertEqual(st.phase, "stage_popup")
        self.assertEqual(st.stage, 5)
        st = tr.update(RawDetection(title_seen=True, stage=8), now=t + 8.1)
        self.assertEqual(st.stage, 8)
        self.assertTrue(st.stage_changed)

        # 长时间无信号 → not_in_tactics
        st = tr.update(RawDetection(), now=t + 200.0)
        self.assertEqual(st.phase, "not_in_tactics")
        self.assertFalse(st.in_tactics)

        # 重新进入 → entered_tactics
        st = tr.update(RawDetection(turn=1), now=t + 201.0)
        self.assertTrue(st.entered_tactics)
        self.assertEqual(st.phase, "planning")
        self.assertEqual(st.turn, 1)
        self.assertEqual(st.stage, 8)

        # 无窗口
        st = tr.reset_for_no_window(now=t + 202.0)
        self.assertEqual(st.phase, "no_window")

    def test_stage_fast_single_frame_and_stale_guard(self):
        """关卡识别提速：高置信单帧直接生效；低置信仍需两帧；未确认就进规划不沿用旧关卡。"""
        tr = Tracker()
        t = 2000.0
        # 首次检测到关卡：直接接受（历史行为），并视为本轮已确认
        st = tr.update(RawDetection(title_seen=True, stage=5, stage_score=0.5), now=t)
        self.assertEqual(st.phase, "stage_popup")
        self.assertEqual(st.stage, 5)
        self.assertTrue(st.stage_changed)
        # 进入规划：本轮已确认 → 保留关卡
        st = tr.update(RawDetection(turn=1), now=t + 0.1)
        self.assertEqual(st.phase, "planning")
        self.assertEqual(st.stage, 5)
        # 再次进入关卡列表：新一轮选关，尚未确认
        st = tr.update(RawDetection(title_seen=True), now=t + 0.2)
        self.assertEqual(st.phase, "stage_list")
        # 低置信单帧：仅记为候选，不更新旧关 5
        st = tr.update(RawDetection(title_seen=True, stage=8, stage_score=0.5), now=t + 0.3)
        self.assertEqual(st.phase, "stage_popup")
        self.assertEqual(st.stage, 5)
        # 低置信连续两帧一致 → 更新
        st = tr.update(RawDetection(title_seen=True, stage=8, stage_score=0.5), now=t + 0.4)
        self.assertEqual(st.stage, 8)
        self.assertTrue(st.stage_changed)
        st = tr.update(RawDetection(turn=1), now=t + 0.5)
        self.assertEqual(st.stage, 8)
        # 再进关卡列表；高置信单帧弹窗：立即切换到新关卡（不要求两帧）
        st = tr.update(RawDetection(title_seen=True), now=t + 0.6)
        st = tr.update(RawDetection(title_seen=True, stage=3, stage_score=0.92), now=t + 0.7)
        self.assertEqual(st.phase, "stage_popup")
        self.assertEqual(st.stage, 3)
        self.assertTrue(st.stage_changed)
        st = tr.update(RawDetection(turn=2), now=t + 0.8)
        self.assertEqual(st.stage, 3)
        # 再进关卡列表，弹窗只被低置信采到 1 帧（未确认）就进入战斗：
        # 不沿用旧关 3 → 清空为未知，避免展示旧关攻略/蒙版
        st = tr.update(RawDetection(title_seen=True), now=t + 0.9)
        st = tr.update(RawDetection(title_seen=True, stage=4, stage_score=0.4), now=t + 1.0)
        self.assertEqual(st.stage, 3)  # 低置信单帧尚未确认
        st = tr.update(RawDetection(turn=2), now=t + 1.1)
        self.assertEqual(st.phase, "planning")
        self.assertEqual(st.turn, 2)
        self.assertIsNone(st.stage)
        self.assertTrue(st.stage_changed)
        # 继续停留在规划画面：保持未知，不复活旧关卡
        st = tr.update(RawDetection(turn=2), now=t + 1.2)
        self.assertIsNone(st.stage)

    def test_role_screen_flow(self):
        tr = Tracker()
        t = 5000.0
        # 进入角色服装展示页：首次直接接受
        st = tr.update(RawDetection(role_marker=True, costume_title="救赎之手", costume_level=5), now=t)
        self.assertEqual(st.phase, "role_screen")
        self.assertEqual(st.costume_title, "救赎之手")
        self.assertEqual(st.costume_level, 5)
        self.assertFalse(st.in_tactics)

        # 换服装：第一帧只是候选，连续两帧一致才切换
        st = tr.update(RawDetection(role_marker=True, costume_title="明月"), now=t + 0.6)
        self.assertEqual(st.costume_title, "救赎之手")
        st = tr.update(RawDetection(role_marker=True, costume_title="明月"), now=t + 1.2)
        self.assertEqual(st.costume_title, "明月")
        self.assertIsNone(st.costume_level)

        # 偶发丢帧：宽限期内保持 role_screen
        st = tr.update(RawDetection(), now=t + 1.8)
        self.assertEqual(st.phase, "role_screen")

        # 离开角色页去大厅：超过宽限期后 not_in_tactics
        st = tr.update(RawDetection(), now=t + 5.0)
        self.assertEqual(st.phase, "not_in_tactics")
        self.assertEqual(st.costume_title, "")

        # 再进入角色页（从 not_in_tactics）：直接接受新标题
        st = tr.update(RawDetection(role_marker=True, costume_title="暑假", costume_level=5), now=t + 6.0)
        self.assertEqual(st.phase, "role_screen")
        self.assertEqual(st.costume_title, "暑假")
        self.assertEqual(st.costume_level, 5)

        # 切到战术教材规划画面：role_screen → planning
        st = tr.update(RawDetection(turn=1), now=t + 7.0)
        self.assertEqual(st.phase, "planning")
        self.assertTrue(st.in_tactics)

        # 再切回角色页：phase 不是 role_screen，直接接受标题
        st = tr.update(RawDetection(role_marker=True, costume_title="纯白圣诞"), now=t + 8.0)
        self.assertEqual(st.phase, "role_screen")
        self.assertEqual(st.costume_title, "纯白圣诞")

    def test_role_live_grace(self):
        """服装页展示标记的短宽限：容忍偶发丢帧不闪，离开页面约 1.2s 内隐藏（沉浸标签用）。"""
        tr = Tracker()
        t = 20000.0
        st = tr.update(RawDetection(role_marker=True, costume_title="明月"), now=t)
        self.assertEqual(st.phase, "role_screen")
        self.assertTrue(st.role_live)
        # 一帧 OCR 偶发没读到标记：短宽限内 role_live 保持 True（标签不闪烁）
        st = tr.update(RawDetection(), now=t + 0.6)
        self.assertEqual(st.phase, "role_screen")
        self.assertTrue(st.role_live)
        # 离开服装页超过短宽限：role_live 立即 False（沉浸蒙版隐藏），相位仍在 2.5s 宽限内
        st = tr.update(RawDetection(), now=t + 1.6)
        self.assertEqual(st.phase, "role_screen")
        self.assertFalse(st.role_live)
        # 再重新读到标记 → 立即恢复 True
        st = tr.update(RawDetection(role_marker=True, costume_title="明月"), now=t + 2.0)
        self.assertTrue(st.role_live)
        # 无窗口时清零
        st = tr.reset_for_no_window(now=t + 2.2)
        self.assertFalse(st.role_live)
        # 其它相位（规划画面）下 role_live 不生效
        st = tr.update(RawDetection(turn=1), now=t + 3.0)
        self.assertEqual(st.phase, "planning")
        self.assertFalse(st.role_live)

    def test_costume_skill_tab_tracker(self):
        """服装页只有在「技能」页签才保留 costume_skill_tab=True（沉浸标签据此显示/隐藏）。"""
        tr = Tracker()
        t = 30000.0
        st = tr.update(RawDetection(role_marker=True, costume_title="专家", costume_level=5,
                                    costume_skill_tab=True), now=t)
        self.assertEqual(st.phase, "role_screen")
        self.assertTrue(st.role_live)
        self.assertTrue(st.costume_skill_tab)
        # 切到简介/台词/皮肤/SD 页签（仍在服装页 role_marker=True，但技能页签未选中）→ 立即 False
        st = tr.update(RawDetection(role_marker=True, costume_title="专家", costume_level=5,
                                    costume_skill_tab=False), now=t + 0.5)
        self.assertEqual(st.phase, "role_screen")
        self.assertTrue(st.role_live)
        self.assertFalse(st.costume_skill_tab)
        # 切回技能页签 → 立即恢复 True
        st = tr.update(RawDetection(role_marker=True, costume_title="专家", costume_level=5,
                                    costume_skill_tab=True), now=t + 1.0)
        self.assertTrue(st.costume_skill_tab)
        # OCR 偶发丢帧（无 role_marker）在短宽限内保持上次页签状态；role_live 仍在
        st = tr.update(RawDetection(), now=t + 1.4)
        self.assertTrue(st.role_live)
        self.assertTrue(st.costume_skill_tab)
        # 离开服装页超过短宽限 → role_live False
        st = tr.update(RawDetection(), now=t + 2.4)
        self.assertFalse(st.role_live)
        # 无窗口时清零
        st = tr.reset_for_no_window(now=t + 3.0)
        self.assertFalse(st.costume_skill_tab)

    def test_role_page_flow(self):
        """角色界面页面状态：更换角色网格页 / 角色详情页（含服装页），宽容丢帧、切其它页立即失效。"""
        tr = Tracker()
        t = 40000.0
        st = tr.update(RawDetection(role_grid=True), now=t)
        self.assertEqual(st.role_page, "grid")
        self.assertEqual(st.phase, "not_in_tactics")
        # OCR 偶发丢帧：0.8s 宽限内保持
        st = tr.update(RawDetection(), now=t + 0.5)
        self.assertEqual(st.role_page, "grid")
        # 超过宽限仍无角色页信号 → 失效
        st = tr.update(RawDetection(), now=t + 1.0)
        self.assertEqual(st.role_page, "")
        # 角色详情页（信息/服装/装备/谈心 任一页签）
        st = tr.update(RawDetection(role_detail=True), now=t + 1.3)
        self.assertEqual(st.role_page, "detail")
        # 服装展示页同时带 role_marker + role_detail + 技能页签
        st = tr.update(RawDetection(role_marker=True, role_detail=True, costume_title="专家",
                                    costume_level=5, costume_skill_tab=True), now=t + 1.6)
        self.assertEqual(st.role_page, "detail")
        self.assertEqual(st.phase, "role_screen")
        self.assertTrue(st.role_live)
        self.assertTrue(st.costume_skill_tab)
        # 切到规划画面等明确其它页面 → 角色页立即失效
        st = tr.update(RawDetection(turn=1), now=t + 1.8)
        self.assertEqual(st.role_page, "")
        self.assertEqual(st.phase, "planning")
        # 再回角色网格页；无窗口时清零
        st = tr.update(RawDetection(role_grid=True), now=t + 2.0)
        self.assertEqual(st.role_page, "grid")
        st = tr.reset_for_no_window(now=t + 2.1)
        self.assertEqual(st.role_page, "")

    def test_battle_view_in_planning(self):
        tr = Tracker()
        t = 9000.0
        st = tr.update(RawDetection(title_seen=True, stage=1), now=t)
        st = tr.update(RawDetection(turn=1, battle_view="2d"), now=t + 0.4)
        self.assertEqual(st.phase, "planning")
        self.assertEqual(st.battle_view, "2d")
        self.assertTrue(st.turn_live)
        # 当轮没读到 TURN（如刚点了 BATTLE 进入战斗）：相位仍在宽限期内保持 planning，
        # 但 turn_live 立即为 False → 沉浸蒙版立刻消失
        st = tr.update(RawDetection(), now=t + 0.7)
        self.assertEqual(st.phase, "planning")
        self.assertFalse(st.turn_live)
        st = tr.update(RawDetection(turn=1, battle_view="3d"), now=t + 0.8)
        self.assertTrue(st.turn_live)
        self.assertEqual(st.battle_view, "3d")
        # 离开规划画面后不再暴露 battle_view / turn_live
        st = tr.update(RawDetection(title_seen=True), now=t + 1.2)
        self.assertEqual(st.phase, "stage_list")
        self.assertEqual(st.battle_view, "")
        self.assertFalse(st.turn_live)
        # 回到规划画面且没带视角信息时，沿用上次
        st = tr.update(RawDetection(turn=1), now=t + 1.6)
        self.assertEqual(st.phase, "planning")
        self.assertEqual(st.battle_view, "3d")
        self.assertTrue(st.turn_live)

    def test_grid_track_state(self):
        from bd2guide import immersion as imm
        gt = imm.GridTrackState()
        self.assertIsNone(gt.lattice("3d"))
        self.assertFalse(gt.is_custom("3d"))
        self.assertEqual(gt.prior("3d"), imm.default_lattice("3d"))
        v0 = gt.version("3d")
        lat = imm.default_lattice("3d")
        shifted = [[(x + 3.0, y - 2.0) for x, y in row] for row in lat]
        gt.set_refined("3d", shifted)
        self.assertTrue(gt.is_custom("3d"))
        self.assertEqual(gt.version("3d"), v0 + 1)
        cur = gt.lattice("3d")
        self.assertAlmostEqual(cur[0][0][0], lat[0][0][0] + 3.0, places=3)
        # 返回拷贝，外部修改不影响内部状态
        cur[0][0] = (0.0, 0.0)
        self.assertAlmostEqual(gt.lattice("3d")[0][0][0], lat[0][0][0] + 3.0, places=3)
        # 亚阈值抖动：先验总是更新到最新观测，但不递增 version（避免镜头静止时每帧重绘蒙版）
        tiny = [[(x + 0.05, y - 0.03) for x, y in row] for row in shifted]
        gt.set_refined("3d", tiny)
        self.assertEqual(gt.version("3d"), v0 + 1)
        self.assertAlmostEqual(gt.lattice("3d")[0][0][0], lat[0][0][0] + 3.05, places=3)
        # 超过阈值（相对上次通知界面的位置）→ 递增 version，界面刷新蒙版
        moved = [[(x + 1.2, y) for x, y in row] for row in shifted]
        gt.set_refined("3d", moved)
        self.assertEqual(gt.version("3d"), v0 + 2)
        self.assertAlmostEqual(gt.lattice("3d")[0][0][0], lat[0][0][0] + 4.2, places=3)
        # 2D 与 3D 视角独立
        self.assertFalse(gt.is_custom("2d"))
        gt.clear("3d")
        self.assertFalse(gt.is_custom("3d"))
        self.assertGreater(gt.version("3d"), v0 + 2)

    def test_refine_tracking_large_shift(self):
        """拖动镜头后格子整体移动超过初始修正阈值：默认先验拒绝，跟踪模式（放宽 max_disp）接受。"""
        import numpy as np
        from bd2guide import immersion as imm
        h, w = 1080, 1920
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        lat0 = imm.default_lattice("2d")
        dx, dy = 12.0, -9.0
        for m in range(4):
            for k in range(5):
                px = int(round(lat0[m][k][0] + dx))
                py = int(round(lat0[m][k][1] + dy))
                frame[max(0, py - 1):py + 2, max(0, px - 1):px + 2] = 255
        # 先验为默认标定且 max_disp=6.5：偏移 ~15px → 拒绝（不会把默认机位误当拖动）
        lat1, _ = imm.refine_lattice(frame, "2d", prior=lat0, search_r=15.0, max_disp=6.5)
        self.assertIsNone(lat1)
        # 先验是上一帧跟踪结果时放宽搜索半径与 max_disp：跟踪成功并还原平移
        lat2, info2 = imm.refine_lattice(frame, "2d", prior=lat0, search_r=20.0, max_disp=40.0)
        self.assertIsNotNone(lat2, info2)
        self.assertAlmostEqual(lat2[0][0][0], lat0[0][0][0] + dx, delta=1.5)
        self.assertAlmostEqual(lat2[0][0][1], lat0[0][0][1] + dy, delta=1.5)

    # ---- 帧间模板跟踪（合成平移帧序列）----

    @staticmethod
    def _make_grid_scene():
        """生成 1920×1080 参考尺度的大画布场景：暗纹理背景 + 6 个内部交点的白色 L 形角标。"""
        import numpy as np
        from bd2guide import immersion as imm
        h, w = 1300, 2200
        rng = np.random.default_rng(7)
        canvas = rng.integers(20, 105, (h, w, 3), dtype=np.uint8)
        canvas = np.ascontiguousarray(canvas)
        cx_off, cy_off = 150.0, 100.0
        lat = imm.default_lattice("2d")
        white = (245, 245, 245)
        for k, m in imm._INNER_JUNCTIONS:
            cx = int(round(lat[m][k][0] + cx_off))
            cy = int(round(lat[m][k][1] + cy_off))
            # 交点周围 4 个对称的 L 形白色角标（离中心 gap=4，长 9，粗 2）
            for sx_, sy_ in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                x_v = cx + sx_ * 12
                y_v = cy + sy_ * 12
                xl0, xl1 = (cx - 13, cx - 4) if sx_ < 0 else (cx + 4, cx + 13)
                yl0, yl1 = (cy - 13, cy - 4) if sy_ < 0 else (cy + 4, cy + 13)
                canvas[y_v:y_v + 2, xl0:xl1] = white
                canvas[yl0:yl1, x_v:x_v + 2] = white
        return canvas, (cx_off, cy_off)

    @staticmethod
    def _scene_frame(canvas, off, offset):
        """从画布裁出一帧：帧内格子位置 = 内置标定 + offset（参考坐标，sx=sy=1）。"""
        import numpy as np
        from bd2guide import immersion as imm
        H, W = int(imm.REF_H), int(imm.REF_W)
        x0 = int(round(off[0] - offset[0]))
        y0 = int(round(off[1] - offset[1]))
        return np.ascontiguousarray(canvas[y0:y0 + H, x0:x0 + W])

    def test_template_tracker_follows_frame_shifts(self):
        """拖动镜头造成画面平移：模板跟踪逐帧跟随，格点位置误差 < 1.5px。"""
        from bd2guide import immersion as imm
        canvas, off = self._make_grid_scene()
        base = imm.default_lattice("2d")
        gt = imm.GridTrackState(builtin_templates={})  # 合成场景：禁用真实内置模板，走白色质心降级捕获
        # 首帧：内置标定初始捕获（白色角标质心）
        f0 = self._scene_frame(canvas, off, (0, 0))
        lat, info = gt.track(f0, "2d")
        self.assertIsNotNone(lat, info)
        self.assertAlmostEqual(lat[1][1][0], base[1][1][0], delta=1.5)
        self.assertAlmostEqual(lat[1][1][1], base[1][1][1], delta=1.5)
        # 连续平移（模拟拖动中的帧序列）：每帧位移 18px / 25px
        for (dx, dy) in ((18, -11), (25, 8), (-14, 19), (-9, -16)):
            fr = self._scene_frame(canvas, off, (dx, dy))
            lat, info = gt.track(fr, "2d")
            self.assertIsNotNone(lat, info)
            self.assertEqual(info.get("method"), "template")
            self.assertAlmostEqual(lat[1][1][0], base[1][1][0] + dx, delta=1.5)
            self.assertAlmostEqual(lat[1][1][1], base[1][1][1] + dy, delta=1.5)
            self.assertAlmostEqual(lat[3][4][0], base[3][4][0] + dx, delta=1.5)
            self.assertAlmostEqual(lat[3][4][1], base[3][4][1] + dy, delta=1.5)
        # 静止帧：格点保持不漂移
        lat_a, _ = gt.track(self._scene_frame(canvas, off, (-9, -16)), "2d")
        lat_b, _ = gt.track(self._scene_frame(canvas, off, (-9, -16)), "2d")
        for m in range(4):
            for k in range(5):
                self.assertAlmostEqual(lat_a[m][k][0], lat_b[m][k][0], delta=0.3)
                self.assertAlmostEqual(lat_a[m][k][1], lat_b[m][k][1], delta=0.3)

    def test_template_tracker_corrects_wrong_prior(self):
        """先验偏 12px 内时，相位预测 + 窄范围模板匹配仍能锁定真实角标纠正回来。"""
        from bd2guide import immersion as imm
        canvas, off = self._make_grid_scene()
        base = imm.default_lattice("2d")
        gt = imm.GridTrackState(builtin_templates={})
        lat0, info0 = gt.track(self._scene_frame(canvas, off, (0, 0)), "2d")
        self.assertIsNotNone(lat0, info0)
        # 人为把跟踪状态改成偏 (+10, +7) 的错误先验（模板仍来自正确画面）
        wrong = [[(x + 10.0, y + 7.0) for x, y in row] for row in lat0]
        gt.set_refined("2d", wrong)
        self.assertAlmostEqual(gt.lattice("2d")[1][1][0], base[1][1][0] + 10.0, delta=1.5)
        # 下一帧真实位移 (8, -6)：应输出真实位置（default + (8,-6)），而不是错误先验附近
        lat, info = gt.track(self._scene_frame(canvas, off, (8, -6)), "2d")
        self.assertIsNotNone(lat, info)
        self.assertAlmostEqual(lat[1][1][0], base[1][1][0] + 8.0, delta=2.0)
        self.assertAlmostEqual(lat[1][1][1], base[1][1][1] - 6.0, delta=2.0)

    def test_phase_correlate_deterministic(self):
        """自实现相位相关：零位移严格 (0,0)（不受图像尺寸影响）；平移方向/亚像素正确。"""
        import cv2
        import numpy as np
        from bd2guide import immersion as imm
        for (h, w) in ((348, 404), (372, 414), (404, 634)):
            rng = np.random.default_rng(5)
            a = cv2.GaussianBlur(rng.random((h, w)).astype(np.float32), (0, 0), 1.2)
            (dx, dy), resp = imm.phase_correlate(a, a.copy())
            self.assertLess(abs(dx), 1e-3)
            self.assertLess(abs(dy), 1e-3)
            self.assertGreater(resp, 0.95)
            # 内容向下 3px、向左 2px
            b = np.roll(np.roll(a, 3, axis=0), -2, axis=1)
            (dx, dy), resp = imm.phase_correlate(a, b)
            self.assertAlmostEqual(dy, 3.0, delta=0.25)
            self.assertAlmostEqual(dx, -2.0, delta=0.25)
            self.assertGreater(resp, 0.5)

    def test_template_tracker_phase_fallback_for_big_jump(self):
        """帧间位移超过模板搜索半径（65px）：相位相关粗估平移 + 模板匹配兜底恢复。"""
        from bd2guide import immersion as imm
        canvas, off = self._make_grid_scene()
        base = imm.default_lattice("2d")
        gt = imm.GridTrackState(builtin_templates={})
        lat0, info0 = gt.track(self._scene_frame(canvas, off, (0, 0)), "2d")
        self.assertIsNotNone(lat0, info0)
        lat, info = gt.track(self._scene_frame(canvas, off, (65, -40)), "2d")
        self.assertIsNotNone(lat, info)
        self.assertIn(info.get("method"), ("template", "template+phase"))
        self.assertAlmostEqual(lat[1][1][0], base[1][1][0] + 65.0, delta=2.5)
        self.assertAlmostEqual(lat[1][1][1], base[1][1][1] - 40.0, delta=2.5)

    def test_template_tracker_no_neighbor_snap(self):
        """画面平移约一个格距-30px：不得误锁相邻交点（旧搜索半径 40px 会整行错位）。"""
        from bd2guide import immersion as imm
        canvas, off = self._make_grid_scene()
        base = imm.default_lattice("2d")
        gt = imm.GridTrackState(builtin_templates={})
        lat0, info0 = gt.track(self._scene_frame(canvas, off, (0, 0)), "2d")
        self.assertIsNotNone(lat0, info0)
        pitch = float(imm.GRID_2D["dy"])
        # 向下平移一个格距 - 30px：真实角标超出 25px 搜索半径，相邻角标落在 -30px 旧搜索圈内
        dy = pitch - 30.0
        lat, info = gt.track(self._scene_frame(canvas, off, (0.0, dy)), "2d")
        self.assertIsNotNone(lat, info)
        self.assertAlmostEqual(lat[1][1][1], base[1][1][1] + dy, delta=2.5)
        # 之后连续小位移跟踪保持正确，不会沿错误行继续
        lat2, info2 = gt.track(self._scene_frame(canvas, off, (0.0, dy + 5.0)), "2d")
        self.assertIsNotNone(lat2, info2)
        self.assertAlmostEqual(lat2[1][1][1], base[1][1][1] + dy + 5.0, delta=2.5)

    def test_grid_tracker_lost_hides_and_recovers(self):
        """连续跟踪失败达到阈值：tracking_ok=False（界面隐藏格子蒙版）；重新锁定后恢复。"""
        import numpy as np
        from bd2guide import immersion as imm
        canvas, off = self._make_grid_scene()
        gt = imm.GridTrackState(builtin_templates={})
        frame = self._scene_frame(canvas, off, (0, 0))
        lat, info = gt.track(frame, "2d")
        self.assertIsNotNone(lat, info)
        self.assertTrue(gt.tracking_ok("2d"))
        # 空白帧（无角标）：前几帧仅保持，不隐藏；达到连续失败阈值后隐藏
        blank = np.full_like(frame, 40)
        for _ in range(gt._FAIL_HIDE_TICKS - 1):
            out, _info = gt.track(blank, "2d")
            self.assertIsNone(out)
            self.assertTrue(gt.tracking_ok("2d"))
        out, info = gt.track(blank, "2d")
        self.assertIsNone(out)
        self.assertFalse(gt.tracking_ok("2d"))
        self.assertTrue((info or {}).get("lost"))
        # 重新出现清晰角标帧：恢复锁定并通知界面重新显示
        v_lost = gt.version("2d")
        lat2, info2 = gt.track(frame, "2d")
        self.assertIsNotNone(lat2, info2)
        self.assertTrue(gt.tracking_ok("2d"))
        self.assertGreater(gt.version("2d"), v_lost)
        self.assertAlmostEqual(lat2[1][1][0], imm.default_lattice("2d")[1][1][0], delta=1.5)
        self.assertAlmostEqual(lat2[1][1][1], imm.default_lattice("2d")[1][1][1], delta=1.5)
        # 视角独立：2d 正常不影响 3d 的默认状态
        self.assertTrue(gt.tracking_ok("3d"))

    def test_lattice_plausible_geometry(self):
        from bd2guide import immersion as imm
        lat = imm.default_lattice("2d")
        self.assertTrue(imm._lattice_plausible(lat, lat))
        # 某一格点被拉飞（行列顺序破坏）→ 不合理
        bad = [[list(p) for p in row] for row in lat]
        bad[2][2] = [bad[2][2][0] + 300.0, bad[2][2][1] - 250.0]
        self.assertFalse(imm._lattice_plausible(bad, lat))
        # 水平压扁（边长比越界）→ 不合理
        squash = [[[x * 0.4, y] for x, y in row] for row in lat]
        self.assertFalse(imm._lattice_plausible(squash, lat))


if __name__ == "__main__":
    unittest.main()
