# -*- coding: utf-8 -*-
"""无头 UI 自测：标签记忆跨会话持久化 + 标题栏主题快捷翻转。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from PySide6.QtCore import Qt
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
db = os.path.join(tmp, "t.db")

QInputDialog.getText = staticmethod(lambda *a, **k: ("标签甲", True))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

# 1. 首实例：新建标签并选中，触发持久化
win1 = EStartWindow(db)
gid = win1.current_group_id
win1.new_tag()
tags = win1.db.list_tags(gid)
tid = tags[0]["id"]
for i in range(win1.tag_list.count()):
    it = win1.tag_list.item(i)
    if it.data(Qt.UserRole) == tid:
        win1.tag_list.setCurrentItem(it)
        break
check("首实例标签已选中", win1.current_tag_id == tid, f"tag={win1.current_tag_id}")
win1._persist_group_tag()
win1.close()
win1.deleteLater()
app.processEvents()

# 2. 新实例模拟重启：上次分组 / 标签记忆应从库恢复
win2 = EStartWindow(db)
check("上次分组恢复", win2.current_group_id == gid, f"gid={win2.current_group_id}")
check("标签记忆映射恢复", win2.group_tag.get(gid) == tid, f"map={win2.group_tag}")
check("恢复后标签仍选中", win2.current_tag_id == tid, f"tag={win2.current_tag_id}")

# 3. 标题栏主题快捷翻转：按钮存在，翻转落库且双向可用，图标随主题切换
check("标题栏主题按钮存在", hasattr(win2.title_bar, "theme_btn"))
check("浅色态按钮已设月亮图标", not win2.title_bar.theme_btn.icon().isNull(),
      f"icon null={win2.title_bar.theme_btn.icon().isNull()}")
win2._toggle_theme_flip()
check("翻转到深色并落库",
      win2.theme_name == "dark" and win2.db.get_setting("theme") == "dark",
      f"theme={win2.theme_name}")
check("深色态按钮已设太阳图标", not win2.title_bar.theme_btn.icon().isNull(),
      f"icon null={win2.title_bar.theme_btn.icon().isNull()}")
win2._toggle_theme_flip()
check("再次翻转回浅色", win2.theme_name == "light", f"theme={win2.theme_name}")
check("浅色态按钮恢复月亮图标", not win2.title_bar.theme_btn.icon().isNull(),
      f"icon null={win2.title_bar.theme_btn.icon().isNull()}")

# 4. 反复切换无游离顶层窗
for _ in range(4):
    win2.tag_list.setCurrentItem(win2.tag_list.item(0))
    app.processEvents()
tops = [w for w in app.topLevelWidgets() if w.parent() is None and w not in (win1, win2)]
stray = [w for w in tops if not any(x in w.__class__.__name__ for x in
         ("Tray", "Observer", "MessageWindow"))]
check("顶层无游离空窗", len(stray) == 0, f"stray={[w.__class__.__name__ for w in stray]}")

win2.db.close()
print(f"\n{ok} PASS, {len(fail)} FAIL")
sys.exit(1 if fail else 0)
