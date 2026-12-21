# -*- coding: utf-8 -*-
"""无头 UI 自测：标签二级管理（新建/重名拦截/重命名/删除/归属标签/无游离窗）。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from app import EStartWindow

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

QInputDialog.getText = staticmethod(lambda *a, **k: ("标签甲", True))
QMessageBox.information = staticmethod(lambda *a, **k: None)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

# 1. 新建标签
win.new_tag()
tags = win.db.list_tags(gid)
check("新建标签数量 +1", len(tags) == 1, f"tags={len(tags)}")
check("标签栏新增一项", win.tag_list.count() == 2, f"bar={win.tag_list.count()}")
check("当前选中新标签", win.current_tag_id == tags[0]["id"])

# 2. 重名拦截
QInputDialog.getText = staticmethod(lambda *a, **k: ("标签甲", True))
win.new_tag()
check("重名标签被拦截", len(win.db.list_tags(gid)) == 1)

# 3. 重命名
tid = tags[0]["id"]
QInputDialog.getText = staticmethod(lambda *a, **k: ("标签乙", True))
win.rename_tag(tid, "标签甲")
check("重命名标签生效", win.db.list_tags(gid)[0]["name"] == "标签乙")

# 4. 条目归属标签
lid = win.db.add_link(gid, "记事本", "file", r"C:\Windows\notepad.exe", tag_id=tid)
row = [r for r in win.db.list_links(group_id=gid) if r["id"] == lid][0]
win._move_tag(row, None)
row = [r for r in win.db.list_links(group_id=gid) if r["id"] == lid][0]
check("移到未分组后 tag_id 为空", row["tag_id"] is None)
win._move_tag(row, tid)
row = [r for r in win.db.list_links(group_id=gid) if r["id"] == lid][0]
check("移到标签后 tag_id 归属", row["tag_id"] == tid)

# 5. 删除标签：条目保留，tag_id 置空
win.delete_tag(tid)
check("删除标签数量 -1", len(win.db.list_tags(gid)) == 0)
row = [r for r in win.db.list_links(group_id=gid) if r["id"] == lid][0]
check("删标签后条目保留", row is not None)
check("删标签后条目归入未分组", row["tag_id"] is None)

# 6. 反复切换标签 / 分组 / 视图，无游离顶层窗
for _ in range(6):
    win.tag_list.setCurrentItem(win.tag_list.item(0))
    app.processEvents()
for _ in range(3):
    win._toggle_view()
    app.processEvents()
tops = [w for w in app.topLevelWidgets() if w.parent() is None and w is not win]
stray = [w for w in tops if not any(x in w.__class__.__name__ for x in
         ("Tray", "Observer", "MessageWindow"))]
check("顶层无游离空窗", len(stray) == 0, f"stray={[w.__class__.__name__ for w in stray]}")

win.db.close()
print(f"\n{ok} PASS, {len(fail)} FAIL")
sys.exit(1 if fail else 0)
