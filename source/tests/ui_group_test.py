"""无头 UI 自测：分组（场景）新建 / 重名拦截 / 重命名 / 删除 / 右侧刷新 / 无游离窗。

跑：python source/build/ui_group_test.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, os.path.abspath(SRC))

from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from app import EStartWindow

ok, fail = 0, []


def check(name: str, cond: bool, extra: str = ""):
    global ok
    if cond:
        ok += 1
        print("PASS", name)
    else:
        fail.append(name)
        print("FAIL", name, extra)


app = QApplication(sys.argv)
tmp = tempfile.mkdtemp()
win = EStartWindow(os.path.join(tmp, "test.db"))
win.show()

before = len(win.db.list_groups())

# 1. 新建分组：输入对话框返回新名
QInputDialog.getText = staticmethod(lambda *a, **k: ("场景甲", True))
win.new_group()
after = len(win.db.list_groups())
check("新建分组数量 +1", after == before + 1, f"{before}->{after}")
new_row = [g for g in win.db.list_groups() if g["name"] == "场景甲"]
check("新组已落库", len(new_row) == 1)
check("当前选中新组", win.current_group_id == new_row[0]["id"])
hint_found = any(w.objectName() == "emptyHint" for w in win.grid_host.findChildren(type(win.grid_host)))
check("空分组显示占位提示", hint_found)

# 2. 重名拦截：再输入同名，数量不应增加
QInputDialog.getText = staticmethod(lambda *a, **k: ("场景甲", True))
QMessageBox.information = staticmethod(lambda *a, **k: None)
win.new_group()
check("重名分组被拦截", len(win.db.list_groups()) == after)

# 3. 重命名
gid = new_row[0]["id"]
QInputDialog.getText = staticmethod(lambda *a, **k: ("场景乙", True))
win.rename_group(gid, "场景甲")
check("重命名生效", win.db.list_groups() and [g for g in win.db.list_groups() if g["id"] == gid][0]["name"] == "场景乙")

# 4. 删除分组：question 返回 Yes
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
win.delete_group(gid)
check("删除分组数量 -1", len(win.db.list_groups()) == before)
check("删除后当前组回退有效", win.current_group_id is None or
      any(g["id"] == win.current_group_id for g in win.db.list_groups()))

# 5. 无游离顶层空窗
tops = [w for w in app.topLevelWidgets() if not w.parent()]
check("顶层窗口数量稳定", len(tops) <= 3, f"tops={len(tops)}")

win.db.close()
print(f"\n{ok} PASS, {len(fail)} FAIL")
sys.exit(1 if fail else 0)
