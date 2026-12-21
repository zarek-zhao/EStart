"""图标与快捷方式解析。

- 解析 .lnk：拿到目标 exe、启动参数、图标位置、备注
- 从 exe / dll / 文件夹提取真实图标，缓存为 PNG 供复用
"""
from __future__ import annotations

import os
import re
import shutil
from typing import Optional, Tuple

from PySide6.QtCore import QFileInfo, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QFileIconProvider

_provider = QFileIconProvider()
_shell = None


def _get_shell():
    """复用 WScript.Shell 单例，避免每条 lnk 都重新 Dispatch（COM 开销）。"""
    global _shell
    if _shell is None:
        import win32com.client  # 延迟导入，非 Windows 环境也能 import 本模块
        _shell = win32com.client.Dispatch("WScript.Shell")
    return _shell


# ------------------------------------------------------------------ lnk 解析
def resolve_shortcut(lnk_path: str) -> Tuple[str, str, str, str]:
    """解析 .lnk 快捷方式。

    返回 (target_path, arguments, icon_location, description)。
    解析失败时 target 退回 lnk 自身路径。
    """
    target, args, icon_loc, desc = "", "", "", ""
    try:
        shell = _get_shell()
        sc = shell.CreateShortcut(os.path.abspath(lnk_path))
        target = (sc.TargetPath or "").strip()
        args = (sc.Arguments or "").strip()
        icon_loc = (sc.IconLocation or "").strip()
        desc = (sc.Description or "").strip()
    except Exception:
        pass
    if not target:
        target = lnk_path
    return target, args, icon_loc, desc


def split_icon_location(icon_location: str) -> Tuple[str, int]:
    """IconLocation 形如 'C:\\xxx.dll,0' → (路径, 索引)。"""
    if not icon_location:
        return "", 0
    m = re.match(r"^(.*?),(\d+)\s*$", icon_location)
    if m:
        return m.group(1).strip(), int(m.group(2))
    return icon_location.strip(), 0


# ------------------------------------------------------------------ 类型判定
def guess_kind(path: str) -> str:
    """根据拖入路径判定类型：file / folder / url。"""
    if path.lower().startswith(("http://", "https://", "ftp://", "mailto://")):
        return "url"
    if os.path.isdir(path):
        return "folder"
    return "file"


# ------------------------------------------------------------------ 图标
def _fallback_icon(kind: str) -> QIcon:
    """内置兜底图标（取不到真实图标时用）。"""
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    from PySide6.QtGui import QPainter, QColor, QFont

    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    color = {"file": "#2b6cf6", "folder": "#f6a23b", "url": "#37c871",
             "system": "#5b6c8c"}.get(kind, "#8a93a3")
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(6, 6, 36, 36, 10, 10)
    p.setPen(QColor("#ffffff"))
    p.setFont(QFont("Microsoft YaHei UI", 16, QFont.Bold))
    letter = {"file": "F", "folder": "D", "url": "W", "system": "S"}.get(kind, "?")
    p.drawText(pix.rect(), Qt.AlignCenter, letter)
    p.end()
    return QIcon(pix)


def _resolve_target(target: str) -> str:
    """裸 exe 名（如 notepad.exe）定位到全路径；找不到原样返回。"""
    if not target:
        return ""
    if os.path.exists(target):
        return target
    found = shutil.which(target)
    return found or target


def icon_for(target: str, kind: str, icon_location: str = "") -> QIcon:
    """取条目图标。优先本地 ico / 真实文件图标，取不到用兜底。"""
    # shell: 虚拟文件夹（此电脑/控制面板等）用系统计算机图标
    if target.lower().startswith("shell:"):
        return _provider.icon(QFileIconProvider.IconType.Computer)

    # 快捷方式自带的图标位置（dll,index 或本地 ico）
    loc_path, _idx = split_icon_location(icon_location)
    if loc_path and os.path.exists(loc_path):
        candidate = loc_path
    elif kind == "url":
        return _fallback_icon("url")
    else:
        candidate = _resolve_target(target)

    icon = QIcon()
    if candidate and os.path.exists(candidate):
        if os.path.isdir(candidate):
            icon = _provider.icon(QFileInfo(candidate))
        else:
            icon = QIcon(candidate)
            if icon.isNull():
                icon = _provider.icon(QFileInfo(candidate))

    if icon.isNull():
        icon = _fallback_icon(kind)
    return icon


