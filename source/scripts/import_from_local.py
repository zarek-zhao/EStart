r"""扫描本机已安装程序，归类后导入 EStart 运行库。

来源：开始菜单 .lnk、桌面 .lnk、注册表卸载项；按关键词归入浏览器 / 网盘下载 /
AI 助手 / 开发编程 / 常用工具 分组；跳过游戏、更新器、卸载器、系统组件。

用法：
    python import_from_local.py --dry-run          # 只扫描分类，不写库
    python import_from_local.py                    # 写回 release/data 运行库
    python import_from_local.py --db <路径>        # 指定数据库
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import winreg
import glob

try:
    import win32com.client  # type: ignore
except ImportError:
    win32com = None  # noqa: N816

# ---------------------------------------------------------------- 分类规则
GROUPS = ["浏览器", "网盘下载", "AI 助手", "开发编程", "常用工具"]

RULES = [
    ("浏览器", ["chrome", "edge", "firefox", "brave", "opera", "arc", "vivaldi",
               "360浏览器", "qq浏览器", "微信浏览器", "doubao浏览器"]),
    ("网盘下载", ["网盘", "云盘", "onedrive", "dropbox", "迅雷", "下载工具",
               "百度网盘", "阿里云盘", "天翼云", "夸克网盘", "timemachine"]),
    ("AI 助手", ["chatgpt", "argus", "enjoy", "openspeedy", "piik", "ima",
               "rapoo", "copilot", "gemini", "deepseek", "豆包", "kimi",
               "通义", "文心", "agent", "ai-", "aihive", "助手", "llm"]),
    ("开发编程", ["code", "git", "idea", "pycharm", "goland", "webstorm", "studio",
               "jdk", "java", "node", "python", "android", "eclipse", "mysql",
               "navicat", "postman", "docker", "postgre", "开发", "编程", "sdk",
               "gradle", "maven", "hive", "spark", "vscode", "cursor", "rust",
               "goLand", "terminal", "powershell", "cmd"]),
]

# 跳过的关键词（更新器 / 卸载器 / 驱动 / 系统组件 / 游戏 / 运行库 / 文档帮助）
SKIP = ["uninstall", "update", "updater", "setup", "install", "installer",
        "driver", "驱动", "runtime", "redist", "redistributable", "卸载",
        "安装程序", "补丁", "helper", "service", "kb", "microsoft edge 更新",
        "directx", "vc++", "dotnet", "java updater", "flash", "games", "游戏",
        "steam", "steamtools", "mayfly", "北通", "启动器", "repair", "帮助",
        "help", ".chm", "documentation", "manual", "tutorial", "文档", "手册",
        "release notes", "readme", "index.html", "release note", "changelog",
        # 游戏 / 外设 / 加速 / 远程 / 模拟器（已有对应组或本次不补）
        "game", "战网", "炉石", "diablo", "poe", "天龙", "梦幻", "小黑盒",
        "黑盒", "wegame", "vortex", "mod_manage", "加速器", "远程", "moonlight",
        "sunshine", "模拟器", "cheat", "刷", "tracker", "flydigi", "logi",
        "octans", "nvidia", "shadowplay", "physx", "frameview", "anticheat",
        "外设", "手柄", "罗技", "飞智", "云玩", "直播姬", "mumu", "tcgames",
        "deck tracker", " hearthstone", "wallpaper", "anti-cheat",
        "regedit", "registry editor", "lucy"]

# 系统目录下的管理工具，不进常用启动器
SYSTEM_DIRS = (r"\windows\system32", r"\windows\syswow64")

# 冗余变体（同主程序的附带入口，只留主 exe）
REDUNDANT = ["git cmd", "git gui", "git release notes", "powershell ise",
             "command prompt", "idle (python", "32-bit", "x86", "i386",
             "sse4", "avx2", "release notes"]

START_MENU = [
    os.path.join(os.environ["ProgramData"], "Microsoft", "Windows", "Start Menu", "Programs"),
    os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs"),
]
DESKTOP = [
    os.path.join(os.environ["USERPROFILE"], "Desktop"),
    r"C:\Users\Public\Desktop",
]


def _excluded(name: str, target: str) -> bool:
    low = (name + " " + target).lower()
    if any(k in low for k in SKIP):
        return True
    if any(d in low for d in SYSTEM_DIRS):
        return True
    if any(k in low for k in REDUNDANT):
        return True
    return False


def classify(name: str, target: str) -> str | None:
    if _excluded(name, target):
        return None
    low = (name + " " + target).lower()
    for group, keys in RULES:
        if any(k in low for k in keys):
            return group
    # 其余日常程序归入常用工具
    return "常用工具"


def _resolve_target(target: str) -> str:
    target = (target or "").strip().strip('"')
    if not target:
        return ""
    if target.lower().startswith(("http://", "https://", "steam://", "mailto:")):
        return target
    if os.path.isabs(target) and os.path.exists(target):
        return target
    # 相对名（如 notepad.exe）交给系统 PATH 解析
    base = os.path.basename(target)
    if os.path.sep not in target:
        return target
    return target


def kind_of(target: str) -> str:
    if target.lower().startswith(("http://", "https://", "steam://", "mailto:")):
        return "url"
    if os.path.isdir(target):
        return "folder"
    return "file"


def scan_lnk() -> list[dict]:
    items: dict[str, dict] = {}
    if win32com is not None:
        shell = win32com.client.Dispatch("WScript.Shell")
    else:
        shell = None
    for root in START_MENU + DESKTOP:
        if not os.path.isdir(root):
            continue
        for lnk in glob.glob(os.path.join(root, "**", "*.lnk"), recursive=True):
            name = os.path.splitext(os.path.basename(lnk))[0]
            target, args, icon = "", "", ""
            if shell is not None:
                try:
                    sc = shell.CreateShortcut(lnk)
                    target = sc.TargetPath or ""
                    args = sc.Arguments or ""
                    icon = sc.IconLocation or ""
                except Exception:
                    target = ""
            target = _resolve_target(target)
            if not target:
                continue
            key = target.lower()
            if key in items:
                continue
            grp = classify(name, target)
            if grp is None:
                continue
            items[key] = {"name": name, "kind": kind_of(target), "target": target,
                          "args": args.strip(), "icon_loc": icon, "note": "", "group": grp}
    return list(items.values())


def scan_registry() -> list[dict]:
    items: dict[str, dict] = {}
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for root, path in roots:
        try:
            k = winreg.OpenKey(root, path)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(k)[0]):
            try:
                sub = winreg.OpenKey(k, winreg.EnumKey(k, i))
                def val(name: str) -> str:
                    try:
                        return winreg.QueryValueEx(sub, name)[0]
                    except OSError:
                        return ""
                name = val("DisplayName")
                loc = val("InstallLocation")
                icon = val("DisplayIcon")
                if not name:
                    continue
                target = loc if loc and os.path.isdir(loc) else ""
                if not target:
                    # 卸载器路径不作为启动目标
                    continue
                target = _resolve_target(target)
                if not target:
                    continue
                key = target.lower()
                if key in items:
                    continue
                grp = classify(name, target)
                if grp is None:
                    continue
                items[key] = {"name": name, "kind": "folder" if os.path.isdir(target) else "file",
                              "target": target, "args": "", "icon_loc": icon, "note": "", "group": grp}
            except OSError:
                continue
    return list(items.values())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--db", default="")
    args = ap.parse_args()

    rows = scan_lnk() + scan_registry()
    # 只保留可启动的 exe / 网址，目录项不作为启动条目
    rows = [x for x in rows if x["kind"] != "folder"]
    # 按 target 去重
    seen: dict[str, dict] = {}
    for x in rows:
        seen.setdefault(x["target"].lower(), x)
    rows = list(seen.values())
    rows.sort(key=lambda x: (x["group"], x["name"]))

    print(f"扫描候选 {len(rows)} 条\n")
    cur = ""
    for x in rows:
        if x["group"] != cur:
            cur = x["group"]
            print(f"【{cur}】")
        exists = os.path.exists(x["target"]) or x["kind"] == "url"
        flag = "OK " if exists else "缺失"
        print(f"  [{flag}] {x['name']}  ({x['kind']})  {x['target']}")

    missing = [x for x in rows if not (os.path.exists(x["target"]) or x["kind"] == "url")]
    print(f"\n可写入 {len(rows) - len(missing)} 条，路径缺失 {len(missing)} 条。")

    if args.dry_run:
        print("\n[dry-run] 未写库。")
        return 0

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
    import database  # noqa: E402
    db = database.Database(args.db or None)
    gid_by_name = {g["name"]: g["id"] for g in db.list_groups()}
    written = 0
    for x in rows:
        if not (os.path.exists(x["target"]) or x["kind"] == "url"):
            continue
        if x["group"] not in gid_by_name:
            gid_by_name[x["group"]] = db.add_group(x["group"])
        db.add_link(group_id=gid_by_name[x["group"]], name=x["name"], kind=x["kind"],
                    target=x["target"], args=x["args"], note=x["note"],
                    icon_loc=x["icon_loc"])
        written += 1
    db.close()
    print(f"\n[done] 已写入 {written} 条到 EStart 库。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
