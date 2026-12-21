r"""从 Lucy 快速启动 link.db 迁移条目到 EStart 数据库。

用法：
    python import_from_lucy.py --dry-run     # 只核对，不写库
    python import_from_lucy.py               # 写入 EStart 库（release/data 或 source/data 视运行环境）

映射口径：
    Lucy 子分组 -> EStart 场景分组（group）；条目直接挂组，tag_id 留空。
    steam:// 等协议 -> kind=url；exe / 文件夹路径 -> kind=file。
    Lucy 中缺盘符的 ":\..." 路径依次补 D:、C: 校验存在性；不存在则跳过并告警。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

LUCY_DB = r"D:\green_soft\Lucy快速启动v1.8.6\db\link.db"

# Lucy 子分组名 -> EStart 中文场景名
GROUP_MAP = {
    "game": "游戏",
    "game_tool": "游戏工具",
    "game_plat": "游戏平台",
    "加速器": "加速器",
    "remote_control": "远程控制",
    "驱动": "外设驱动",
}

CANDIDATE_DRIVES = ["D:", "C:"]


def _resolve_drive(path: str) -> str:
    """补全缺失盘符；返回存在的绝对路径，否则原样返回。"""
    if not path:
        return path
    # 已是 "X:\..." 绝对路径
    if len(path) >= 2 and path[1] == ":" and path[0] != "\\":
        return path
    # Lucy 中形如 ":\game\..."（冒号前缺盘符），依次补 D:、C:
    if path.startswith(":\\"):
        rest = path[1:]  # 去掉前导冒号，保留 "\game\..."
        for drv in CANDIDATE_DRIVES:
            cand = drv + rest
            if os.path.exists(cand):
                return cand
        return CANDIDATE_DRIVES[0] + rest
    if path.startswith("\\"):
        for drv in CANDIDATE_DRIVES:
            cand = drv + path
            if os.path.exists(cand):
                return cand
        return CANDIDATE_DRIVES[0] + path
    return path


def _kind(target: str) -> str:
    if target.lower().startswith(("steam://", "http://", "https://", "ftp://", "mailto://")):
        return "url"
    if os.path.isdir(target):
        return "folder"
    return "file"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只核对不写库")
    ap.add_argument("--db", default="", help="覆盖 EStart 数据库路径（默认走 app 数据层）")
    args = ap.parse_args()

    if not os.path.exists(LUCY_DB):
        print(f"[ERR] Lucy 库不存在：{LUCY_DB}")
        return 1

    lucy = sqlite3.connect(LUCY_DB)
    lucy.row_factory = sqlite3.Row
    groups = {r["ID"]: r["NAME"] for r in lucy.execute("SELECT ID, NAME FROM Groups")}

    rows = []
    for r in lucy.execute(
        "SELECT NAME, ParentGroup, TYPE, PATH, Parameter, WorkDir, ICON, Remark"
        " FROM Links ORDER BY ParentGroup, POS"
    ):
        gname = groups.get(r["ParentGroup"], "未分组")
        target = (r["PATH"] or "").strip()
        if target == ".\\Lucy.exe":
            target = os.path.join(os.path.dirname(os.path.dirname(LUCY_DB)), "Lucy.exe")
        else:
            target = _resolve_drive(target)
        exists = os.path.exists(target) or target.lower().startswith("steam://")
        kind = _kind(target)
        rows.append({
            "group": GROUP_MAP.get(gname, gname),
            "name": (r["NAME"] or "").strip(),
            "kind": kind,
            "target": target,
            "args": (r["Parameter"] or "").strip(),
            "workdir": (r["WorkDir"] or "").strip(),
            "icon_loc": (r["ICON"] or "").strip(),
            "note": (r["Remark"] or "").strip(),
            "exists": exists,
        })
    lucy.close()

    print(f"Lucy 条目共 {len(rows)} 条\n")
    cur_group = ""
    for x in rows:
        if x["group"] != cur_group:
            cur_group = x["group"]
            print(f"【{cur_group}】")
        flag = "OK " if x["exists"] else "缺失"
        print(f"  [{flag}] {x['name']}  ({x['kind']})  {x['target']}")

    missing = [x for x in rows if not x["exists"]]
    print(f"\n可写入 {len(rows) - len(missing)} 条，路径缺失 {len(missing)} 条。")
    for x in missing:
        print("  - 缺失：", x["name"], "|", x["target"])

    if args.dry_run:
        print("\n[dry-run] 未写库。")
        return 0

    # 写库：复用 app 数据层
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
    import database  # noqa: E402

    db = database.Database(args.db or None)
    # 分组名 -> group_id
    gid_by_name = {g["name"]: g["id"] for g in db.list_groups()}
    written = 0
    for x in rows:
        if not x["exists"]:
            continue
        if x["group"] not in gid_by_name:
            gid_by_name[x["group"]] = db.add_group(x["group"])
        db.add_link(
            group_id=gid_by_name[x["group"]],
            name=x["name"], kind=x["kind"], target=x["target"],
            args=x["args"], tag_id=None, note=x["note"],
            icon_loc=x["icon_loc"], workdir=x["workdir"],
        )
        written += 1
    db.close()
    print(f"\n[done] 已写入 {written} 条到 EStart 库。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
