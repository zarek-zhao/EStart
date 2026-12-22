r"""从 Lucy link.db 导出可用条目，生成 uTools 插件 EStart 的出厂种子 seed-data.js。

用法：
    python export_plugin_seed.py            # 写到插件 src/seed-data.js
    python export_plugin_seed.py --dry-run  # 只打印清单

口径与 import_from_lucy.py 一致：Lucy 子分组 -> 中文场景分组；steam:// 协议 -> url；
exe/目录 -> file/folder；路径缺失的条目跳过。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3

LUCY_DB = r"D:\green_soft\Lucy快速启动v1.8.6\db\link.db"
OUT_JS = r"D:\ai\ai_workplace\doubao\work_project\UTools_plugins\plugins\EStart\src\seed-data.js"

GROUP_MAP = {
    "game": "游戏",
    "game_tool": "游戏工具",
    "game_plat": "游戏平台",
    "加速器": "加速器",
    "remote_control": "远程控制",
    "驱动": "外设驱动",
}
GROUP_ORDER = ["游戏", "游戏工具", "游戏平台", "加速器", "远程控制", "外设驱动"]
CANDIDATE_DRIVES = ["D:", "C:"]


def _resolve_drive(path: str) -> str:
    if not path:
        return path
    if len(path) >= 2 and path[1] == ":" and path[0] != "\\":
        return path
    if path.startswith(":\\"):
        rest = path[1:]
        for drv in CANDIDATE_DRIVES:
            if os.path.exists(drv + rest):
                return drv + rest
        return CANDIDATE_DRIVES[0] + rest
    if path.startswith("\\"):
        for drv in CANDIDATE_DRIVES:
            if os.path.exists(drv + path):
                return drv + path
        return CANDIDATE_DRIVES[0] + path
    return path


def _kind(target: str) -> str:
    if target.lower().startswith(("steam://", "http://", "https://", "ftp://", "mailto://")):
        return "url"
    if os.path.isdir(target):
        return "folder"
    return "file"


def collect() -> tuple[list[dict], list[dict]]:
    lucy = sqlite3.connect(LUCY_DB)
    lucy.row_factory = sqlite3.Row
    groups = {r["ID"]: r["NAME"] for r in lucy.execute("SELECT ID, NAME FROM Groups")}

    raw: dict[str, list[dict]] = {g: [] for g in GROUP_ORDER}
    skipped: list[str] = []
    for r in lucy.execute(
        "SELECT NAME, ParentGroup, TYPE, PATH, Parameter, WorkDir, ICON, Remark"
        " FROM Links ORDER BY ParentGroup, POS"
    ):
        gname = GROUP_MAP.get(groups.get(r["ParentGroup"], ""), "未分组")
        target = (r["PATH"] or "").strip()
        if target == ".\\Lucy.exe":
            target = os.path.join(os.path.dirname(os.path.dirname(LUCY_DB)), "Lucy.exe")
        else:
            target = _resolve_drive(target)
        if not (os.path.exists(target) or target.lower().startswith("steam://")):
            skipped.append((r["NAME"], target))
            continue
        if gname not in raw:
            gname = "常用工具"
        raw[gname].append({
            "name": (r["NAME"] or "").strip(),
            "kind": _kind(target),
            "target": target,
            "args": (r["Parameter"] or "").strip(),
            "note": (r["Remark"] or "").strip(),
        })
    lucy.close()

    groups_out, links_out = [], []
    gid = 0
    lid = 0
    for gname in GROUP_ORDER:
        items = raw[gname]
        if not items:
            continue
        gid += 1
        gref = f"g{gid}"
        groups_out.append({"id": gref, "name": gname, "sort_order": gid})
        for it in items:
            lid += 1
            links_out.append({
                "id": f"l{lid}",
                "group_id": gref,
                "tag_id": None,
                "kind": it["kind"],
                "name": it["name"],
                "target": it["target"],
                "args": it["args"],
                "note": it["note"],
                "hit_count": 0,
            })
    return groups_out, links_out, skipped


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(LUCY_DB):
        print(f"[ERR] Lucy 库不存在：{LUCY_DB}")
        return 1

    groups, links, skipped = collect()
    print(f"分组 {len(groups)} 个，条目 {len(links)} 条，跳过缺失 {len(skipped)} 条")
    for g in groups:
        n = sum(1 for l in links if l["group_id"] == g["id"])
        print(f"  【{g['name']}】{n}")
    for name, t in skipped:
        print(f"  缺失：{name} | {t}")

    if args.dry_run:
        return 0

    body = (
        "/**\n"
        " * 出厂种子：从 Lucy 快速启动库迁移的分组与条目。\n"
        " * 仅作为首次空库的默认数据；用户后续增删改存于 dbStorage/localStorage，不回写本文件。\n"
        " */\n"
        "(function (global) {\n"
        f"  const groups = {json.dumps(groups, ensure_ascii=False, indent=2)};\n"
        f"  const links = {json.dumps(links, ensure_ascii=False, indent=2)};\n"
        "  global.SeedData = { groups, links };\n"
        "})(window);\n"
    )
    os.makedirs(os.path.dirname(OUT_JS), exist_ok=True)
    with open(OUT_JS, "w", encoding="utf-8") as f:
        f.write(body)
    print(f"[done] 已写入 {OUT_JS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
