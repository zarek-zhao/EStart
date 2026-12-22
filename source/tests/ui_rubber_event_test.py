# -*- coding: utf-8 -*-
"""无头验证：真实鼠标事件经网格遮挡层触发拉框多选（事件链路，非直接调回调）。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtCore import Qt, QPoint, QPointF, QEvent
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication
import app as appmod

qapp = QApplication(sys.argv)
db = os.path.join(tempfile.gettempdir(), "estart_rubber_test.db")
if os.path.exists(db):
    os.remove(db)
win = appmod.EStartWindow(db_path=db)
win.apply_theme()

win.db.clear_links()
gid = win.current_group_id
ids = [win.db.add_link(gid, f"应用{i+1}", "system", "notepad.exe", "", commit_now=False)
       for i in range(3)]
win.db.conn.commit()
win.refresh_links()

win.show()
qapp.processEvents()
qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
qapp.processEvents()

cards = win.grid_host.findChildren(appmod.ItemWidget)
checks = {}
checks["布局后存在 3 张卡片"] = len(cards) == 3

host = cards[0].parentWidget()
checks["卡片挂在网格子遮挡容器上"] = host is not win.grid_host

def send(widget, etype, pos, pressed):
    btn = Qt.LeftButton if pressed else Qt.NoButton
    ev = QMouseEvent(etype, QPointF(pos), Qt.LeftButton, btn, Qt.NoModifier)
    qapp.sendEvent(widget, ev)

# 覆盖前两张卡片的外接矩形（host 坐标），起点取矩形外的空白处
r0, r1 = cards[0].geometry(), cards[1].geometry()
union = r0.united(r1)
start = union.topLeft() - QPoint(8, 8)
end = union.bottomRight()

send(host, QEvent.Type.MouseButtonPress, start, True)
send(host, QEvent.Type.MouseMove, end, True)
# 真机拖拽越过卡片：release 落在第二张卡片上，框选仍应收尾命中
send(cards[1], QEvent.Type.MouseButtonRelease, cards[1].rect().center(), False)
qapp.processEvents()

checks["拖框后进入多选态"] = win.multi_select is True
checks["框选命中前两张卡片"] = {ids[0], ids[1]} <= win.selected
checks["未框到第三张"] = ids[2] not in win.selected

# 落在卡片上的事件必须放行（不被过滤器吞掉）：退出框选多选，进入多选态后重新取最新卡片
win._exit_multi()
qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
qapp.processEvents()
win._toggle_multi()
qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
qapp.processEvents()
cards2 = win.grid_host.findChildren(appmod.ItemWidget)
card0 = cards2[0]
toggled = []
card0.toggled.connect(lambda row: toggled.append(row["id"]))
send(card0, QEvent.Type.MouseButtonPress, card0.rect().center(), True)
send(card0, QEvent.Type.MouseButtonRelease, card0.rect().center(), False)
checks["卡片单击勾选未被过滤器拦截"] = ids[0] in toggled

fails = [k for k, v in checks.items() if not v]
for k, v in checks.items():
    print(("PASS" if v else "FAIL"), k)
print(f"{len(checks)-len(fails)} PASS, {len(fails)} FAIL")
sys.exit(1 if fails else 0)
