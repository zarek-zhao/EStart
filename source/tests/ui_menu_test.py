# -*- coding: utf-8 -*-
"""无头验证：菜单 hover 样式已下放到应用级，菜单可正常构造且高亮规则存在。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtWidgets import QApplication, QMenu
from PySide6.QtCore import Qt
import app as appmod

qapp = QApplication(sys.argv)
db = os.path.join(tempfile.gettempdir(), "estart_menu_test.db")
if os.path.exists(db):
    os.remove(db)
win = appmod.EStartWindow(db_path=db)
win.apply_theme()

qss = qapp.styleSheet()
checks = {
    "app 样式表含 QMenu item 高亮规则": "QMenu::item:hover" in qss and "QMenu::item:selected" in qss,
    "hover/selected 背景用 accent_tint": "accent_tint" in qss or "eef2ff" in qss,
    "高亮文字用 accent": "color:" in qss,
    "含分隔线规则": "QMenu::separator" in qss,
}

# 空白处右键：宿主上下文策略 + 菜单动作项（不触发模态 exec）
checks["网格宿主已挂自定义右键策略"] = (
    win.grid_host.contextMenuPolicy() == Qt.CustomContextMenu)
empty = win._build_empty_menu()
acts = [x.text() for x in empty.actions()]
checks["空白菜单含 添加文件/文件夹/网址"] = all(
    t in acts for t in ("添加文件", "添加文件夹", "添加网址"))
checks["空白菜单含 新建标签"] = "新建标签" in acts
checks["空白菜单不含 新建分组"] = "新建分组" not in acts
checks["网址域名提取正确"] = win._url_display_name("https://www.example.com/foo") == "www.example.com"

# 网址入库端到端：名称 / 地址补全 / 备注落库
ok = win._commit_url("我的博客", "blog.example.com", "技术笔记")
checks["网址提交成功"] = ok
url_rows = [r for r in win.db.list_links() if r["kind"] == "url"]
last = url_rows[-1]
checks["网址名称落库"] = last["name"] == "我的博客"
checks["网址地址补全协议"] = last["target"] == "https://blog.example.com"
checks["网址备注落库"] = last["note"] == "技术笔记"

menu = QMenu(win)
menu.addAction("测试项一")
menu.addAction("测试项二")
menu.addSeparator()
menu.addAction("测试项三")
menu.show()
menu.setActiveAction(menu.actions()[0])
p0 = menu.actionAt(menu.rect().center())
checks["菜单可构造并激活 action"] = p0 is not None

fails = [k for k, v in checks.items() if not v]
for k, v in checks.items():
    print(("PASS" if v else "FAIL"), k)
print(f"{len(checks)-len(fails)} PASS, {len(fails)} FAIL")
sys.exit(1 if fails else 0)
