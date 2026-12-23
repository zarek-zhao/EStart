"""EStart 数据层：SQLite3 持久化分组 / 标签 / 链接条目。

数据库文件位于程序目录 data/estart.db（绿色软件，随目录走，不写注册表）。
"""
from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime
from typing import Optional


def app_dir() -> str:
    """程序根目录（兼容 PyInstaller onefile 解包目录）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(here) if os.path.basename(here) == "src" else here


def db_path() -> str:
    data_dir = os.path.join(app_dir(), "data")
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "estart.db")


SCHEMA = """
CREATE TABLE IF NOT EXISTS groups(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sort_order INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS tags(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    sort_order INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS links(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    tag_id INTEGER REFERENCES tags(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,              -- file / folder / url / system
    target TEXT NOT NULL,           -- exe 路径 / 文件夹路径 / url / 系统命令
    args TEXT DEFAULT '',            -- 启动参数
    icon_loc TEXT DEFAULT '',        -- 快捷方式图标位置（dll,index 或 ico 路径）
    broken INTEGER DEFAULT 0,        -- 目标是否已失效（本地文件 / 文件夹不存在）
    note TEXT DEFAULT '',
    is_admin INTEGER DEFAULT 0,       -- 以管理员身份运行
    workdir TEXT DEFAULT '',          -- 工作目录
    color TEXT DEFAULT '',            -- 自定义图标颜色
    hotkey TEXT DEFAULT '',           -- 条目级快捷键（预留）
    hit_count INTEGER DEFAULT 0,
    sort_order INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT DEFAULT ''
);
-- 一键启动方案：方案本体 + 成员关联（成员引用现有条目，不复制条目）
CREATE TABLE IF NOT EXISTS batches(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sort_order INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS batch_items(
    batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    link_id INTEGER NOT NULL REFERENCES links(id) ON DELETE CASCADE,
    PRIMARY KEY(batch_id, link_id)
);
"""


class Database:
    def __init__(self, path: Optional[str] = None):
        self.path = path or db_path()
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        # WAL：写不阻塞读；synchronous=NORMAL：批量提交时减少 fsync 刷盘强度
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self._init_schema()
        self._seed_if_empty()

    # ---------------------------------------------------------------- 基础
    def _init_schema(self):
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(links)")}
        for col, ddl in (
            ("icon_loc", "TEXT DEFAULT ''"),
            ("broken", "INTEGER DEFAULT 0"),
            ("is_admin", "INTEGER DEFAULT 0"),
            ("workdir", "TEXT DEFAULT ''"),
            ("color", "TEXT DEFAULT ''"),
            ("hotkey", "TEXT DEFAULT ''"),
        ):
            if col not in cols:
                self.conn.execute(f"ALTER TABLE links ADD COLUMN {col} {ddl}")
        self.conn.commit()

    def _seed_if_empty(self):
        row = self.conn.execute("SELECT COUNT(*) AS n FROM groups").fetchone()
        if row["n"]:
            return
        # 首次启动：内置一组示例分组与条目，便于首屏看到效果
        cur = self.conn.cursor()
        cur.execute("INSERT INTO groups(name, sort_order) VALUES(?, ?)", ("常用软件", 0))
        gid = cur.lastrowid
        # 「全部」是界面固定项，不向 tags 表插默认标签
        examples = [
            ("文件资源管理器", "system", "shell:MyComputerFolder", "", "此电脑"),
            ("记事本", "system", "notepad.exe", "", "系统自带文本编辑器"),
            ("计算器", "system", "calc.exe", "", ""),
            ("画图", "system", "mspaint.exe", "", ""),
            ("命令行", "system", "cmd.exe", "", ""),
        ]
        for name, kind, target, args, note in examples:
            cur.execute(
                "INSERT INTO links(group_id, tag_id, name, kind, target, args, note, sort_order)"
                " VALUES(?, NULL, ?, ?, ?, ?, ?, ?)",
                (gid, name, kind, target, args, note, 0),
            )
        self.conn.commit()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    # ---------------------------------------------------------------- 分组
    def list_groups(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM groups ORDER BY sort_order, id"
        ).fetchall()

    def add_group(self, name: str) -> int:
        cur = self.conn.execute("INSERT INTO groups(name, sort_order) VALUES(?, ?)",
                                (name, self._next_group_order()))
        self.conn.commit()
        return cur.lastrowid

    def rename_group(self, group_id: int, name: str):
        self.conn.execute("UPDATE groups SET name=? WHERE id=?", (name, group_id))
        self.conn.commit()

    def delete_group(self, group_id: int):
        self.conn.execute("DELETE FROM groups WHERE id=?", (group_id,))
        self.conn.commit()

    def _next_group_order(self) -> int:
        row = self.conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 AS o FROM groups").fetchone()
        return row["o"]

    def reorder_groups(self, ordered_ids: list[int]):
        """按给定顺序写回分组 sort_order（ordered_ids 为完整分组 id 序列）。"""
        for i, gid in enumerate(ordered_ids, start=1):
            self.conn.execute("UPDATE groups SET sort_order=? WHERE id=?", (i, gid))
        self.conn.commit()

    # ---------------------------------------------------------------- 标签
    def list_tags(self, group_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM tags WHERE group_id=? ORDER BY sort_order, id", (group_id,)
        ).fetchall()

    def add_tag(self, group_id: int, name: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO tags(group_id, name, sort_order) VALUES(?, ?, ?)",
            (group_id, name, self._next_tag_order(group_id)),
        )
        self.conn.commit()
        return cur.lastrowid

    def rename_tag(self, tag_id: int, name: str):
        self.conn.execute("UPDATE tags SET name=? WHERE id=?", (name, tag_id))
        self.conn.commit()

    def delete_tag(self, tag_id: int):
        self.conn.execute("DELETE FROM tags WHERE id=?", (tag_id,))
        self.conn.commit()

    def _next_tag_order(self, group_id: int) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(MAX(sort_order),0)+1 AS o FROM tags WHERE group_id=?", (group_id,)
        ).fetchone()
        return row["o"]

    def reorder_tags(self, group_id: int, ordered_ids: list[int]):
        """按给定顺序写回当前分组下标签的 sort_order（ordered_ids 为完整标签 id 序列）。"""
        for i, tid in enumerate(ordered_ids, start=1):
            self.conn.execute(
                "UPDATE tags SET sort_order=? WHERE id=? AND group_id=?", (i, tid, group_id))
        self.conn.commit()

    # ---------------------------------------------------------------- 链接
    def list_links(self, group_id: Optional[int] = None, tag_id: Optional[int] = None,
                   keyword: str = "") -> list[sqlite3.Row]:
        sql = "SELECT * FROM links WHERE 1=1"
        params: list = []
        if group_id is not None:
            sql += " AND group_id=?"
            params.append(group_id)
        if tag_id is not None:
            sql += " AND tag_id=?"
            params.append(tag_id)
        if keyword:
            sql += " AND (name LIKE ? OR note LIKE ? OR target LIKE ?)"
            kw = f"%{keyword}%"
            params += [kw, kw, kw]
        sql += " ORDER BY sort_order, hit_count DESC, id"
        return self.conn.execute(sql, params).fetchall()

    def add_link(self, group_id: int, name: str, kind: str, target: str,
                 args: str = "", tag_id: Optional[int] = None, note: str = "",
                 icon_loc: str = "", broken: int = 0, is_admin: int = 0, workdir: str = "",
                 color: str = "", hotkey: str = "", commit_now: bool = True) -> int:
        cur = self.conn.execute(
            "INSERT INTO links(group_id, tag_id, name, kind, target, args, icon_loc, broken, note,"
            " is_admin, workdir, color, hotkey, sort_order)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (group_id, tag_id, name, kind, target, args, icon_loc, broken, note,
             is_admin, workdir, color, hotkey, self._next_link_order()),
        )
        if commit_now:
            self.conn.commit()
        return cur.lastrowid

    def update_link(self, link_id: int, commit_now: bool = True, **fields):
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.conn.execute(f"UPDATE links SET {cols} WHERE id=?", (*fields.values(), link_id))
        if commit_now:
            self.conn.commit()

    def delete_link(self, link_id: int):
        self.conn.execute("DELETE FROM links WHERE id=?", (link_id,))
        self.conn.commit()

    def clear_links(self):
        """删除全部快捷方式（分组 / 标签 / 方案保留；方案成员由外键级联清理）。"""
        self.conn.execute("DELETE FROM links")
        self.conn.commit()

    def duplicate_link(self, link_id: int) -> int:
        row = self.conn.execute("SELECT * FROM links WHERE id=?", (link_id,)).fetchone()
        if not row:
            return -1
        return self.add_link(
            group_id=row["group_id"], name=row["name"] + " 副本", kind=row["kind"],
            target=row["target"], args=row["args"], tag_id=row["tag_id"],
            note=row["note"], icon_loc=row["icon_loc"], broken=row["broken"],
            is_admin=row["is_admin"], workdir=row["workdir"],
            color=row["color"], hotkey=row["hotkey"],
        )

    def move_link(self, link_id: int, group_id: int, tag_id: Optional[int] = None):
        self.conn.execute("UPDATE links SET group_id=?, tag_id=? WHERE id=?",
                          (group_id, tag_id, link_id))
        self.conn.commit()

    def bump_hit(self, link_id: int):
        self.conn.execute("UPDATE links SET hit_count=hit_count+1 WHERE id=?", (link_id,))
        self.conn.commit()

    def reset_hit(self, link_id: int):
        self.conn.execute("UPDATE links SET hit_count=0 WHERE id=?", (link_id,))
        self.conn.commit()

    def _next_link_order(self) -> int:
        row = self.conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 AS o FROM links").fetchone()
        return row["o"]

    # ---------------------------------------------------------------- 方案（批量启动）
    def list_batches(self) -> list[sqlite3.Row]:
        """返回方案列表，附带成员数 member_count（自动剔除悬空条目）。"""
        self._prune_dangling_batches()
        return self.conn.execute(
            "SELECT b.*, COUNT(bi.link_id) AS member_count "
            "FROM batches b LEFT JOIN batch_items bi ON bi.batch_id=b.id "
            "GROUP BY b.id ORDER BY b.sort_order, b.id"
        ).fetchall()

    def add_batch(self, name: str, link_ids: list[int]) -> int:
        cur = self.conn.execute(
            "INSERT INTO batches(name, sort_order) VALUES(?, ?)",
            (name, self._next_batch_order()))
        bid = cur.lastrowid
        for lid in link_ids:
            self.conn.execute(
                "INSERT OR IGNORE INTO batch_items(batch_id, link_id) VALUES(?, ?)",
                (bid, lid))
        self.conn.commit()
        return bid

    def rename_batch(self, batch_id: int, name: str):
        self.conn.execute("UPDATE batches SET name=? WHERE id=?", (name, batch_id))
        self.conn.commit()

    def delete_batch(self, batch_id: int):
        self.conn.execute("DELETE FROM batches WHERE id=?", (batch_id,))
        self.conn.commit()

    def batch_members(self, batch_id: int) -> list[sqlite3.Row]:
        """方案成员条目（join links），自动跳过已被删除的悬空引用。"""
        return self.conn.execute(
            "SELECT l.* FROM links l JOIN batch_items bi ON bi.link_id=l.id "
            "WHERE bi.batch_id=? ORDER BY l.sort_order, l.id", (batch_id,)).fetchall()

    def set_batch_members(self, batch_id: int, link_ids: list[int]):
        self.conn.execute("DELETE FROM batch_items WHERE batch_id=?", (batch_id,))
        for lid in link_ids:
            self.conn.execute(
                "INSERT OR IGNORE INTO batch_items(batch_id, link_id) VALUES(?, ?)",
                (batch_id, lid))
        self.conn.commit()

    def remove_batch_member(self, batch_id: int, link_id: int):
        self.conn.execute(
            "DELETE FROM batch_items WHERE batch_id=? AND link_id=?",
            (batch_id, link_id))
        self.conn.commit()

    def _prune_dangling_batches(self):
        """清理指向已删除条目的悬空成员；空方案一并删除。"""
        self.conn.execute(
            "DELETE FROM batch_items WHERE link_id NOT IN (SELECT id FROM links)")
        self.conn.execute(
            "DELETE FROM batches WHERE id NOT IN (SELECT DISTINCT batch_id FROM batch_items)")
        self.conn.commit()

    def _next_batch_order(self) -> int:
        row = self.conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 AS o FROM batches").fetchone()
        return row["o"]

    # ---------------------------------------------------------------- 设置
    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str):
        self.conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()

    # ---------------------------------------------------------------- 工具
    @staticmethod
    def now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
