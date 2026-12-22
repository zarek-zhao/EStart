"""真机渲染截图：启动主窗口 → PrintWindow 抓主窗口 → 退出（不打包进成品）。

开发辅助脚本，归类于 scripts/；运行时源码在 ../src。
注意：不用 QWidget.grab()，它会在布局/字体未完成时抓到错位的中间态；
PrintWindow 抓的是已渲染完成的真实窗口。
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, _SRC)
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from PIL import Image

import app as appmod

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "preview.png")

qapp = QApplication(sys.argv)
win = appmod.EStartWindow()
win.show()

# 塞入桌面真实快捷方式，便于预览网格观感
_desktop = os.path.join(os.environ["USERPROFILE"], "Desktop")
_sample_names = [
    "豆包.lnk", "剪映专业版.lnk", "夸克.lnk", "微信开发者工具.lnk",
    "Obsidian.lnk", "uTools.lnk", "PixPin.lnk", "Sourcetree.lnk",
    "Trae CN.lnk", "TT语音.lnk", "MuMu模拟器.lnk", "百度网盘.lnk",
]
_sample = [os.path.join(_desktop, n) for n in _sample_names]
_sample = [p for p in _sample if os.path.exists(p)]
if _sample:
    win.add_links_from_paths(_sample)


def grab():
    qapp.processEvents()
    win.scroll.verticalScrollBar().setValue(0)
    qapp.processEvents()
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    u.FindWindowW.restype = ctypes.c_void_p
    hwnd = u.FindWindowW(None, f"{appmod.APP_NAME}  {appmod.APP_VERSION}")
    if not hwnd:
        print("HWND NOT FOUND")
        qapp.quit()
        return
    u.SetForegroundWindow(ctypes.c_void_p(hwnd))

    r = wt.RECT()
    u.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    hdc = u.GetWindowDC(ctypes.c_void_p(hwnd))
    mem = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mem, bmp)
    u.PrintWindow(ctypes.c_void_p(hwnd), mem, 2)

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                    ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    bi = BIH()
    bi.biSize = ctypes.sizeof(BIH)
    bi.biWidth, bi.biHeight = w, -h
    bi.biPlanes, bi.biBitCount = 1, 32
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB").save(
        os.path.abspath(OUT), "PNG")
    print("shot saved:", os.path.abspath(OUT))
    qapp.quit()


QTimer.singleShot(1500, grab)
qapp.exec()
