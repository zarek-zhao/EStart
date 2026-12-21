# -*- coding: utf-8 -*-
"""无头自测：无边框窗口边缘判定与拖拽缩放几何计算。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint
from app import EStartWindow, EDGE_LEFT, EDGE_RIGHT, EDGE_TOP, EDGE_BOTTOM

ok, fail = 0, []


def check(name, cond, extra=""):
    global ok
    if cond:
        ok += 1
        print("PASS", name)
    else:
        fail.append(name)
        print("FAIL", name, extra)


app = QApplication(sys.argv)
w = EStartWindow(os.path.join(tempfile.mkdtemp(), "t.db"))
w.resize(400, 600)
w.setMinimumSize(300, 420)
app.processEvents()

W, H = w.width(), w.height()
check("左上角判定", w._edge_at(QPoint(2, 2)) == (EDGE_LEFT | EDGE_TOP))
check("右上角判定", w._edge_at(QPoint(W - 2, 2)) == (EDGE_RIGHT | EDGE_TOP))
check("左下角判定", w._edge_at(QPoint(2, H - 2)) == (EDGE_LEFT | EDGE_BOTTOM))
check("右下角判定", w._edge_at(QPoint(W - 2, H - 2)) == (EDGE_RIGHT | EDGE_BOTTOM))
check("左边中判定", w._edge_at(QPoint(2, H // 2)) == EDGE_LEFT)
check("右边中判定", w._edge_at(QPoint(W - 2, H // 2)) == EDGE_RIGHT)
check("中间非边缘", w._edge_at(QPoint(W // 2, H // 2)) == 0)

# 向右拖 50，向下拖 40
w._resizing = True
w._resize_edge = EDGE_RIGHT | EDGE_BOTTOM
w._resize_geo = w.geometry()
w._resize_mouse = QPoint(w.x(), w.y())
w._do_resize(QPoint(w.x() + 50, w.y() + 40))
check("右下拖拽放大", w.width() == W + 50 and w.height() == H + 40,
      f"{w.width()}x{w.height()}")

# 向左猛拖，宽度不低于最小宽度
w._resize_edge = EDGE_LEFT
w._resize_geo = w.geometry()
w._resize_mouse = QPoint(w.geometry().left(), w.geometry().top())
w._do_resize(QPoint(w.geometry().left() - 300, w.geometry().top()))
check("左拖受最小宽度约束", w.width() >= w.minimumWidth(), f"w={w.width()}")

# 向上猛拖，高度不低于最小高度
w._resize_edge = EDGE_TOP
w._resize_geo = w.geometry()
w._resize_mouse = QPoint(w.geometry().left(), w.geometry().top())
w._do_resize(QPoint(w.geometry().left(), w.geometry().top() - 300))
check("上拖受最小高度约束", w.height() >= w.minimumHeight(), f"h={w.height()}")

w.db.close()
print(f"\n{ok} PASS, {len(fail)} FAIL")
sys.exit(1 if fail else 0)
