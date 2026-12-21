# -*- coding: utf-8 -*-
"""无头验证：批量启动方案的数据层（建方案 / 成员 / 移除 / 悬空清理 / 空方案回收）。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtWidgets import QApplication
import app as appmod

qapp = QApplication(sys.argv)
db = os.path.join(tempfile.gettempdir(), "estart_batch_test.db")
if os.path.exists(db):
    os.remove(db)
win = appmod.EStartWindow(db_path=db)
win.apply_theme()

checks = {}

gid = win.db.add_group("测试组")
ids = []
for i in range(5):
    ids.append(win.db.add_link(gid, f"应用{i+1}", "system", "notepad.exe", "",
                               commit_now=False))
win.db.conn.commit()

# 建方案：成员引用前 3 条
bid = win.db.add_batch("工作套装", ids[:3])
batches = win.db.list_batches()
checks["方案落库且成员数=3"] = len(batches) == 1 and batches[0]["member_count"] == 3

members = win.db.batch_members(bid)
checks["方案成员返回 3 条"] = len(members) == 3

# 移出成员（条目本身保留）
win.db.remove_batch_member(bid, ids[0])
checks["移出成员后剩 2 条"] = len(win.db.batch_members(bid)) == 2

# 编辑器保存：整批替换成员（ids[2], ids[3]）
win.db.set_batch_members(bid, ids[2:4])
checks["替换成员后剩 2 条"] = len(win.db.batch_members(bid)) == 2

# 悬空清理：删除一条被引用的条目后，引用一并清除
win.db.delete_link(ids[2])
win.db._prune_dangling_batches()
checks["删条目后悬空成员被清理"] = len(win.db.batch_members(bid)) == 1

# 成员移空后，空方案自动回收
win.db.remove_batch_member(bid, ids[3])
win.db._prune_dangling_batches()
checks["空方案被自动删除"] = len(win.db.list_batches()) == 0

# 窗口侧方案 / 多选方法齐备，多选默认关闭
checks["窗口具备方案弹窗方法"] = all(hasattr(win, m) for m in (
    "_open_batches_dialog", "_open_batch_detail", "_open_batch_editor",
    "_run_batch", "_delete_batch", "_remove_member", "_run_links"))
checks["多选模式默认关闭"] = win.multi_select is False
checks["方案重命名不冲突校验存在"] = hasattr(win, "_rename_batch")

fails = [k for k, v in checks.items() if not v]
for k, v in checks.items():
    print(("PASS" if v else "FAIL"), k)
print(f"{len(checks)-len(fails)} PASS, {len(fails)} FAIL")
sys.exit(1 if fails else 0)
