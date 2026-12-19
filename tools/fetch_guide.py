"""命令行：抓取/刷新最新一期战术教材攻略到本地缓存。

用法：
    python tools/fetch_guide.py            # 抓取并保存
    python tools/fetch_guide.py --show     # 抓取后打印摘要
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2guide import icons as icon_files  # noqa: E402
from bd2guide.gamekee import fetch_guide  # noqa: E402
from bd2guide.store import load_aliases, save_guide, save_raw  # noqa: E402


def download_missing_icons(guide, log=print) -> tuple[int, int]:
    """并发下载攻略用到的缺失图标，返回 (成功数, 失败数)。"""
    from concurrent.futures import ThreadPoolExecutor

    missing = icon_files.missing_urls(icon_files.collect_urls(guide))
    if not missing:
        log("图标缓存已齐全")
        return 0, 0
    log(f"下载缺失图标 {len(missing)} 个…")
    ok = fail = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for success in ex.map(icon_files.download_icon, missing):
            if success:
                ok += 1
            else:
                fail += 1
    log(f"图标下载完成：成功 {ok}，失败 {fail}")
    return ok, fail


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true", help="打印解析结果摘要")
    parser.add_argument("--no-raw", action="store_true", help="不保存原始快照")
    parser.add_argument("--no-icons", action="store_true", help="不下载图标")
    args = parser.parse_args()

    aliases = load_aliases()
    guide, raw = fetch_guide(aliases=aliases, progress=print, with_raw=not args.no_raw)
    save_guide(guide)
    if raw is not None:
        save_raw(raw)
    if not args.no_icons:
        download_missing_icons(guide)

    print(f"\n赛季：{guide.season.title} | {guide.season.date_text} | 覆盖今天={guide.season.covers()}")
    print(f"帖子：{guide.post_title} | updated_at={guide.updated_at} | version={guide.version}")
    print(f"关卡数：{len(guide.stages)}")
    for stage in guide.stages:
        print(f"  第{stage.index}关 {stage.name}：{len(stage.rounds)} 个我方回合 | flags={stage.flags}")
        if args.show:
            for note in stage.notes:
                print(f"    [备注] {note.text}")
            for r in stage.rounds:
                units = "，".join(
                    f"{c.order or '-'}. {c.name}@{c.row}行{c.col}列[{c.action_type}]"
                    for c in sorted([c for c in r.cells if c.kind != 'empty'], key=lambda c: c.order or 99)
                )
                print(f"    回合{r.turn}（行动顺序）：{units}")
                for h in r.hints:
                    burst = "；".join(
                        f"{b.who or b.who_alias}({b.position}号位,{b.level}级爆发)"
                        for b in h.bursts
                    )
                    print(f"      [要点] {h.text} | 结构化: {burst or '-'} | 剩SP={h.sp_left}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
