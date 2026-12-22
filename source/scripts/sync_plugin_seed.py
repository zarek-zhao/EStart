r"""把桌面版本机常用清单同步为 uTools 插件 EStart 出厂种子 seed-data.js。

结构：单分组「常用软件」，桌面各分组转为类别标签；条目挂到对应标签。
仅读取本机库（release/data/estart.db），不回写桌面库。

用法：
    python sync_plugin_seed.py            # 生成插件种子
    python sync_plugin_seed.py --dry-run  # 只打印清单，不写文件
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DB = os.path.join(ROOT, "release", "data", "estart.db")
OUT = os.path.abspath(
    os.path.join(ROOT, "..", "UTools_plugins", "plugins", "EStart", "src", "seed-data.js")
)

# 桌面分组名 -> 插件标签名（其余分组名原样沿用）
TAG_RENAME = {"常用软件": "系统工具"}

# system 裸名 -> 本机真实绝对路径（便于插件端 getFileIcon 取到系统图标）
SYSTEM_EXE_PATH = {
    "notepad.exe": r"C:\Windows\System32\notepad.exe",
    "calc.exe": r"C:\Windows\System32\calc.exe",
    "cmd.exe": r"C:\Windows\System32\cmd.exe",
    "mspaint.exe": r"C:\Users\Administrator\AppData\Local\Microsoft\WindowsApps\mspaint.exe",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(DB):
        print(f"[ERR] 桌面本机库不存在：{DB}")
        return 1

    con = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row

    groups = list(con.execute(
        "SELECT id, name, sort_order FROM groups ORDER BY sort_order, id"
    ))

    tags_out, tag_by_gid = [], {}
    for i, g in enumerate(groups, start=1):
        tid = f"t{i}"
        tag_name = TAG_RENAME.get(g["name"], g["name"])
        tags_out.append({"id": tid, "group_id": "g1", "name": tag_name, "sort_order": i})
        tag_by_gid[g["id"]] = tid

    links_out, lid = [], 0
    for g in groups:
        rows = con.execute(
            "SELECT * FROM links WHERE group_id=? ORDER BY sort_order, hit_count DESC, id",
            (g["id"],),
        )
        for r in rows:
            lid += 1
            target = (r["target"] or "").strip()
            if r["kind"] == "system" and target in SYSTEM_EXE_PATH:
                target = SYSTEM_EXE_PATH[target]
            links_out.append({
                "id": f"l{lid}",
                "group_id": "g1",
                "tag_id": tag_by_gid[g["id"]],
                "kind": r["kind"],
                "name": (r["name"] or "").strip(),
                "target": target,
                "args": (r["args"] or "").strip(),
                "note": (r["note"] or "").strip(),
                "hit_count": 0,
            })
    con.close()

    groups_out = [{"id": "g1", "name": "常用软件", "sort_order": 1}]

    print(f"分组 1，标签 {len(tags_out)}，条目 {len(links_out)}")
    for t in tags_out:
        n = sum(1 for l in links_out if l["tag_id"] == t["id"])
        print(f"  [{t['name']}] {n}")

    if args.dry_run:
        for l in links_out:
            print(f"    {l['kind']:6} {l['name']} | {l['target']}")
        return 0

    body = (
        "/**\n"
        " * 出厂种子：本机常用应用清单（单分组 + 类别标签）。\n"
        " * 条目目标为本机私有路径，随安装机器而定，在其他设备可能打不开；均可在界面内删除。\n"
        " * 仅作为首次空库默认数据；后续增删改存于 dbStorage/localStorage，不回写本文件。\n"
        " */\n"
        "(function (global) {\n"
        f"  const groups = {json.dumps(groups_out, ensure_ascii=False, indent=2)};\n"
        f"  const tags = {json.dumps(tags_out, ensure_ascii=False, indent=2)};\n"
        f"  const links = {json.dumps(links_out, ensure_ascii=False, indent=2)};\n"
        "  global.SeedData = { groups, tags, links };\n"
        "})(window);\n"
    )
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    print(f"[done] 已写入 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
