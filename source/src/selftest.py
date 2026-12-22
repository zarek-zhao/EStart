"""无头自测：数据层 CRUD 与类型判定，不弹窗、不启动外部程序。

跑：python src/selftest.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database import Database
import icons

ok, fail = 0, []


def check(name: str, cond: bool, extra: str = ""):
    global ok
    if cond:
        ok += 1
        print("PASS", name)
    else:
        fail.append(name)
        print("FAIL", name, extra)


tmp = tempfile.mkdtemp()
db = Database(os.path.join(tmp, "test.db"))

# 分组
gid = db.add_group("测试分组")
check("新增分组", gid > 0)
db.rename_group(gid, "分组改名")
renamed = [r for r in db.list_groups() if r["id"] == gid][0]
check("重命名分组", renamed["name"] == "分组改名")

# 链接
lid = db.add_link(gid, "记事本", "file", r"C:\Windows\notepad.exe", note="备注A")
check("新增链接", lid > 0)
rows = db.list_links(group_id=gid)
check("按分组查询到 1 条", len(rows) == 1 and rows[0]["name"] == "记事本")

db.update_link(lid, name="记事本2", note="备注B")
check("更新链接", db.list_links(group_id=gid)[0]["note"] == "备注B")

db.bump_hit(lid)
check("启动次数 +1", db.list_links(group_id=gid)[0]["hit_count"] == 1)

# 搜索过滤
check("关键字命中", len(db.list_links(group_id=gid, keyword="记事")) == 1)
check("关键字不命中", len(db.list_links(group_id=gid, keyword="不存在")) == 0)

# 复制 / 移动
gid2 = db.add_group("第二组")
dup = db.duplicate_link(lid)
check("复制条目", dup > 0)
db.move_link(dup, gid2)
check("移动到目标分组", len(db.list_links(group_id=gid2)) == 1)

# 标签（场景内二级分类）
tid = db.add_tag(gid, "办公")
check("新增标签", tid > 0)
db.rename_tag(tid, "日常办公")
check("重命名标签", [t for t in db.list_tags(gid) if t["id"] == tid][0]["name"] == "日常办公")
db.delete_tag(tid)
check("删除标签", len(db.list_tags(gid)) == 0)

# 删除
db.delete_link(lid)
check("删除条目", len(db.list_links(group_id=gid)) == 0)

# 清空全部条目（分组保留）
g_before = len(db.list_groups())
db.clear_links()
check("清空全部条目", len(db.list_links()) == 0)
check("清空后分组保留", len(db.list_groups()) == g_before)

# 分组排序：把当前分组序列反转后写回，验证顺序落库
gids = [g["id"] for g in db.list_groups()]
if len(gids) >= 2:
    db.reorder_groups(list(reversed(gids)))
    check("分组重排落库", [g["id"] for g in db.list_groups()] == list(reversed(gids)))
else:
    check("分组重排落库", True)

# 标签排序：当前组建三个标签，把第三个移到最前
t1 = db.add_tag(gid, "标签一")
t2 = db.add_tag(gid, "标签二")
t3 = db.add_tag(gid, "标签三")
db.reorder_tags(gid, [t3, t1, t2])
check("标签重排落库", [t["id"] for t in db.list_tags(gid)] == [t3, t1, t2])

# 类型判定
check("判定文件夹", icons.guess_kind(r"C:\Windows") == "folder")
check("判定文件", icons.guess_kind(r"C:\Windows\notepad.exe") == "file")
check("判定网址", icons.guess_kind("https://example.com") == "url")

db.close()
print(f"\n{ok} PASS, {len(fail)} FAIL")
sys.exit(1 if fail else 0)
