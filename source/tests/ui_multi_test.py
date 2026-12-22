# -*- coding: utf-8 -*-
"""无头验证：拉框多选 / 批量删除 / 清空全部快捷方式（双端对齐插件端本轮功能）。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import Qt
import app as appmod

qapp = QApplication(sys.argv)
db = os.path.join(tempfile.gettempdir(), "estart_multi_test.db")
if os.path.exists(db):
    os.remove(db)
win = appmod.EStartWindow(db_path=db)
win.apply_theme()

checks = {}

gid = win.current_group_id
ids = [win.db.add_link(gid, f"应用{i+1}", "system", "notepad.exe", "", commit_now=False)
       for i in range(3)]
win.db.conn.commit()

# 结构齐备：拉框宿主、删除/清空方法、操作条删除按钮、数据层 clear_links
checks["条目宿主为拉框选择容器"] = isinstance(win.grid_host, appmod.SelectionHost)
checks["宿主具备框选完成信号"] = hasattr(win.grid_host, "selection_finished")
checks["窗口具备批量删除/框选/清空方法"] = all(hasattr(win, m) for m in (
    "_delete_selected", "_on_box_select", "_clear_all_links"))
checks["操作条含批量删除按钮"] = hasattr(win, "batch_del")
checks["数据层具备 clear_links"] = hasattr(win.db, "clear_links")

# 框选回调：进入多选态并填充选中项
win._on_box_select([ids[0], ids[1]])
checks["框选后进入多选态"] = win.multi_select is True
checks["框选填充两条选中"] = win.selected == {ids[0], ids[1]}
checks["操作条可见且删除按钮启用"] = (
    win.batch_bar.isVisible() and win.batch_del.isEnabled())

# 勾选角标：多选态全部可见；选中填色白勾，未选空心空框
cards = {c.row["id"]: c for c in win.findChildren(appmod.ItemWidget)}
sel_cards = [cards[i] for i in (ids[0], ids[1])]
checks["多选态角标全部可见"] = all(not c.check_badge.isHidden() for c in cards.values())
checks["卡片开启样式背景填充"] = all(
    c.testAttribute(Qt.WA_StyledBackground) for c in cards.values())
checks["选中卡片角标为填色白勾"] = all(
    c.check_badge.objectName() == "checkBadgeOn" and c.check_badge.text() == "✓"
    for c in sel_cards)
checks["未选卡片角标为空心空框"] = (
    cards[ids[2]].check_badge.objectName() == "checkBadge"
    and cards[ids[2]].check_badge.text() == "")

# 批量删除：拦截确认框为 Yes，删除所选后退出多选
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
win._delete_selected()
left = {r["id"] for r in win.db.list_links()}
checks["批量删除所选两条已移除"] = ids[0] not in left and ids[1] not in left
checks["未选中条目保留"] = ids[2] in left
checks["批量删除后退出多选"] = win.multi_select is False and len(win.selected) == 0

# 建方案引用剩余条目，清空全部：links 清空，分组保留，悬空方案成员被清理
group_before = len(win.db.list_groups())
win.db.add_batch("套装", [ids[2]])
win._clear_all_links()
dangling = win.db.conn.execute(
    "SELECT COUNT(*) AS n FROM batch_items WHERE link_id NOT IN (SELECT id FROM links)"
).fetchone()["n"]
checks["清空后无快捷方式"] = len(win.db.list_links()) == 0
checks["清空后分组保留"] = len(win.db.list_groups()) == group_before
checks["清空后无悬空方案成员"] = dangling == 0

fails = [k for k, v in checks.items() if not v]
for k, v in checks.items():
    print(("PASS" if v else "FAIL"), k)
print(f"{len(checks)-len(fails)} PASS, {len(fails)} FAIL")
sys.exit(1 if fails else 0)
