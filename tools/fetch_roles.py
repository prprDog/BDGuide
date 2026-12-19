"""命令行：抓取/增量更新 gamekee 角色图鉴（角色 + 各服装攻略数据）。

用法：
    python tools/fetch_roles.py            # 增量同步并保存到 data/roles_cache.json
    python tools/fetch_roles.py --show     # 同步后打印摘要
    python tools/fetch_roles.py --force    # 忽略 bind_updated 全量重抓
    python tools/fetch_roles.py --role 厄尔比斯 --show   # 只打印指定角色（需已有缓存）
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2guide import roledex  # noqa: E402


def show_role(role: roledex.RoleGuide) -> None:
    print(f"== {role.name}（{role.star} / {role.element} / {role.attack_type} / {role.role_position}）"
          f" content_id={role.content_id} 服装数={len(role.costumes)}")
    for c in role.costumes:
        print(f"  · 服装「{c.name}」 定位={c.position} 类型={c.costume_type} 梯度={c.grade} "
              f"建议={c.advice} 强度={c.strength_desc} 标签={c.tags} 毕业={c.graduation_level}")
        print(f"    技能：{c.skill_name}  | 简介：{c.intro[:40]}")
        for t in c.tiers:
            print(f"    档位 {t.label}: SP={t.sp} CD={t.cd} 效果={t.effect[:50]}")
        for b in c.bursts:
            print(f"    {b.label}: 消耗SP={b.sp_cost} 效果={b.effect[:50]}")
        for p in c.potentials:
            print(f"    {p[0]}: {p[1][:50]}")
        for rv in c.reviews:
            print(f"    评测[{rv.owner}]: url={rv.url} text={rv.text} image={rv.image_url[:60]}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true", help="打印摘要")
    parser.add_argument("--force", action="store_true", help="全量重抓")
    parser.add_argument("--role", help="只打印指定角色")
    args = parser.parse_args()

    cached = roledex.load_dex()
    if args.role and cached is not None and not args.force and not args.show:
        role = cached.by_name(args.role)
        if role is None:
            print("缓存里没有该角色：", args.role)
            return 1
        show_role(role)
        return 0

    dex, fetched, failed = roledex.sync_dex(cached, progress=print, force=args.force)
    roledex.save_dex(dex)
    print(f"\n同步完成：角色 {len(dex.roles)} 个，本次抓取 {fetched}，失败 {failed}")

    if args.role:
        role = dex.by_name(args.role)
        if role is None:
            print("没有找到角色：", args.role)
            return 1
        show_role(role)
        return 0
    if args.show:
        for role in dex.sorted_roles():
            names = "、".join(c.name for c in role.costumes)
            grades = " ".join(f"{c.name}:{c.grade or '-'}/{c.advice or '-'}" for c in role.costumes)
            print(f"  {role.star or '?':3s} {role.name}（{len(role.costumes)}套：{names}） {grades[:90]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
