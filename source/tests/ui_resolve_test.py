# -*- coding: utf-8 -*-
"""无头验证：快捷方式解析、失效判定、存量体检与默认单击打开。"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtWidgets import QApplication
import app as appmod
import icons

qapp = QApplication(sys.argv)

checks = {}

# ---- 失效判定：本地文件 / 文件夹不存在才标失效；网址 / 系统入口不校验 ----
checks["不存在的文件判为失效"] = icons.is_broken("file", "C:/no/such/app.exe") is True
checks["空目标判为失效"] = icons.is_broken("file", "") is True
checks["网址不做本地失效校验"] = icons.is_broken("url", "https://example.com") is False
checks["系统入口不做本地失效校验"] = icons.is_broken("system", "shell:MyComputerFolder") is False

real_file = os.path.join(tempfile.gettempdir(), "estart_real_target.txt")
with open(real_file, "w", encoding="utf-8") as f:
    f.write("ok")
checks["存在的文件不失效"] = icons.is_broken("file", real_file) is False
checks["存在的文件夹不失效"] = icons.is_broken("folder", tempfile.gettempdir()) is False

# ---- .url 网页快捷方式解析 ----
url_file = os.path.join(tempfile.gettempdir(), "estart_test.url")
with open(url_file, "w", encoding="utf-8") as f:
    f.write("[InternetShortcut]\nURL=https://www.bing.com\n")
u_target, _ = icons.resolve_url_file(url_file)
checks[".url 解析出网址"] = u_target == "https://www.bing.com"
os.remove(url_file)

# ---- 数据层：broken 字段可写入并读回 ----
db = os.path.join(tempfile.gettempdir(), "estart_resolve_test.db")
if os.path.exists(db):
    os.remove(db)
win = appmod.EStartWindow(db_path=db)
win.apply_theme()
gid = win.db.add_group("测试组")
healthy_id = win.db.add_link(gid, "健康程序", "file", real_file, "", broken=0)
broken_id = win.db.add_link(gid, "丢失程序", "file", "C:/no/such/gone.exe", "", broken=0)
win.db.conn.commit()

# 体检：普通本地条目按存在性刷新 broken；缺失条目被标失效
win._migrate_legacy_links()
rows = {r["id"]: r for r in win.db.list_links()}
checks["体检后丢失条目标记失效"] = rows[broken_id]["broken"] == 1
checks["体检后健康条目保持有效"] = rows[healthy_id]["broken"] == 0

# ---- 默认打开方式为单击 ----
checks["默认打开方式为单击"] = win.open_mode == "single"

# ---- 失效条目返回失败图标，且不抛异常 ----
broken_row = win.db.list_links()[1]
icon = icons.icon_for(broken_row["target"], broken_row["kind"], "", broken=bool(broken_row["broken"]))
checks["失效条目可取失败图标"] = not icon.isNull()

fails = [k for k, v in checks.items() if not v]
for k, v in checks.items():
    print(("PASS" if v else "FAIL"), k)
print(f"{len(checks)-len(fails)} PASS, {len(fails)} FAIL")
sys.exit(1 if fails else 0)
