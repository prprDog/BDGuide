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


if __name__ == "__main__":
    unittest.main()
