# -*- coding: utf-8 -*-
"""无头 UI 自测：条目拖拽到分组横条 / 标签竖栏的入口接线。

原生拖拽的鼠标命中位置需真机验证；这里覆盖：目标控件接受拖放、按 id 取条目，
以及拖拽复用的底层移动方法 _move / _move_tag 归属正确。
"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from PySide6.QtWidgets import QApplication
from app import EStartWindow, ItemWidget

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
tmp = tempfile.mkdtemp()
win = EStartWindow(os.path.join(tmp, "t.db"))
win.show()

gid = win.current_group_id
gid2 = win.db.add_group("开发")
tid2 = win.db.add_tag(gid2, "前端")
lid = win.db.add_link(gid, "记事本", "file", r"C:\Windows\notepad.exe", tag_id=None)

check("分组横条接受拖放", win.group_bar.acceptDrops())
check("标签竖栏接受拖放", win.tag_list.acceptDrops())

row = win._row_by_id(lid)
check("按 id 查到条目", row is not None and row["id"] == lid)

# 拖拽复用底层 _move：归属目标分组
win._move(row, gid2)
row = [r for r in win.db.list_links() if r["id"] == lid][0]
check("拖到分组后归属「开发」", row["group_id"] == gid2)

# 拖拽复用底层 _move_tag：归属目标标签
win._move_tag(row, tid2)
row = [r for r in win.db.list_links() if r["id"] == lid][0]
check("拖到标签后归属「前端」", row["tag_id"] == tid2)

win.db.close()
print(f"\n{ok} PASS, {len(fail)} FAIL")
sys.exit(1 if fail else 0)
