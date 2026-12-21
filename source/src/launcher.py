"""条目启动逻辑：按类型打开程序 / 文件夹 / 网址 / 系统入口。"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from typing import Mapping

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication


def _field(link: Mapping, key: str, default: str = "") -> str:
    """兼容 sqlite3.Row 与 dict 的安全取值（Row 没有 .get()）。"""
    try:
        v = link[key]
    except (KeyError, IndexError):
        return default
    return v if v is not None else default


def open_link(link: Mapping, as_admin: bool = False) -> None:
    """启动一个条目。失败抛异常，由 UI 层提示。

    link 需含 kind / target / args / workdir / is_admin 字段。
    """
    kind = link["kind"]
    target = (link["target"] or "").strip()
    args = (link["args"] or "").strip()
    workdir = (_field(link, "workdir") or "").strip()
    if as_admin and not workdir:
        workdir = os.path.dirname(target) or ""

    if not target:
        raise ValueError("条目目标为空")

    if kind == "url":
        # 已知协议（steam:// 等）直达，其余按网址补 https://
        if not target.lower().startswith(("http://", "https://", "steam://")):
            target = "https://" + target
        if not QDesktopServices.openUrl(QUrl(target)):
            raise OSError(f"无法打开网址：{target}")
        return

    # file / folder / system
    if sys.platform == "win32":
        if as_admin:
            # 以管理员身份运行：ShellExecuteW runas 动词
            params = args if args else None
            ctypes.windll.shell32.ShellExecuteW(
                None, "runas", target, params, workdir or None, 1)
        elif args:
            subprocess.Popen([target, *args.split()], cwd=workdir or os.path.dirname(target) or None)
        else:
            os.startfile(target)  # type: ignore[attr-defined]
    else:
        subprocess.Popen([target, *args.split()], cwd=workdir or None)


def open_file_location(target: str) -> None:
    """在资源管理器中定位文件（文件夹则直接打开）。"""
    target = (target or "").strip()
    if not target:
        raise ValueError("目标为空")
    if sys.platform == "win32":
        if os.path.isdir(target):
            os.startfile(target)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["explorer.exe", "/select,", target])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(target)])


def copy_to_clipboard(text: str) -> None:
    """复制文本到剪贴板。"""
    QGuiApplication.clipboard().setText(text)


# ----------------------------------------------------------------- Everything
_EVERYTHING_CANDIDATES = [
    r"C:\Program Files\Everything\Everything.exe",
    r"C:\Program Files (x86)\Everything\Everything.exe",
    r"D:\green_soft\Everything\Everything.exe",
]


def find_everything() -> str:
    """返回 Everything 可执行路径；未安装返回空串。"""
    for name in ("es.exe", "everything.exe"):
        found = shutil.which(name)
        if found:
            return found
    for p in _EVERYTHING_CANDIDATES:
        if os.path.exists(p):
            return p
    return ""


def open_in_everything(keyword: str) -> bool:
    """用 Everything 打开搜索结果；未安装返回 False。"""
    exe = find_everything()
    if not exe:
        return False
    subprocess.Popen([exe, "-search", keyword])
    return True
