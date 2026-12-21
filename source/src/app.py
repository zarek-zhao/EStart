"""EStart —— Windows 桌面快捷启动工具（PySide6 + SQLite3）。

首版：主窗口 / 分组 / 标签 / 链接网格 / 拖拽添加 / 双击启动 / 右键菜单。
跑起来：  python src/app.py
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import os
import sys

from PySide6.QtCore import Qt, QSize, QRect, Signal, QPoint, QTimer, QUrl, QEvent, QMimeData
from PySide6.QtGui import (
    QAction, QIcon, QDragEnterEvent, QDropEvent, QDragMoveEvent, QMouseEvent,
    QCursor, QDrag,
)
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QGridLayout, QWidget, QScrollArea,
    QTabBar, QToolButton, QHBoxLayout, QVBoxLayout, QMessageBox, QSizePolicy,
    QLayout, QWidgetItem, QSystemTrayIcon, QDialog, QFormLayout, QCheckBox,
    QColorDialog, QFrame,
)

from database import Database
import icons
import launcher
from theme import THEME_LIGHT, THEME_DARK

APP_NAME = "EStart"
APP_VERSION = "v0.2.9"
ICON_SIZE = 28
ITEM_WIDTH = 60   # 条目固定基准宽度，流式布局按此宽度折行（对齐 Lucy 4 列）
H_GAP = 4          # 水平间距
V_GAP = 6          # 垂直间距
GROUP_WIDTH = 88  # 左侧标签二级竖栏宽度
RESIZE_EDGE = 8   # 无边框窗口边缘缩放判定宽度（像素）
ITEM_MIME = "application/x-estart-item"  # 内部条目拖拽自定义 MIME
EDGE_LEFT, EDGE_RIGHT, EDGE_TOP, EDGE_BOTTOM = 1, 2, 4, 8

# 全局热键：默认 Ctrl+Alt+Space
DEFAULT_HOTKEY = "Ctrl+Alt+Space"

# Win32 全局热键常量
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
WM_HOTKEY = 0x0312
_HOTKEY_ID = 9001

# 自启动注册表路径
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


# ---------------------------------------------------------------- 流式布局
class FlowLayout(QLayout):
    """按可用宽度自动折行的流式布局：宽度够就并排，不够就换到下一行。"""

    def __init__(self, parent=None, margin=0, h_gap=H_GAP, v_gap=V_GAP):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_gap = h_gap
        self._v_gap = v_gap
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def addWidget(self, widget):
        # 显式把控件挂到本布局的父容器，避免游离成顶层空窗
        widget.setParent(self.parentWidget())
        self.addItem(QWidgetItem(widget))
        widget.show()  # 顶层窗口已显示，后加入的子控件需显式可见
        self.invalidate()  # 通知布局重排，避免新控件停留 0,0 且不可见

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        w = h = 0
        for it in self._items:
            w = max(w, it.sizeHint().width())
            h = max(h, it.sizeHint().height())
        m = self.contentsMargins()
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test=False)

    def _do_layout(self, rect, test):
        m = self.contentsMargins()
        x = rect.x() + m.left()
        y = rect.y() + m.top()
        line_h = 0
        right = rect.right() - m.right()
        for it in self._items:
            w = it.sizeHint().width()
            h = it.sizeHint().height()
            if x + w > right and x > rect.x() + m.left():
                x = rect.x() + m.left()
                y += line_h + self._v_gap
                line_h = 0
            if not test:
                it.setGeometry(QRect(x, y, w, h))
            x += w + self._h_gap
            line_h = max(line_h, h)
        return y + line_h - rect.y()


# ---------------------------------------------------------------- 条目卡片
class ItemWidget(QWidget):
    doubleClicked = Signal(object)
    contextMenu = Signal(object, QPoint)

    def __init__(self, row, parent=None, mode: str = "grid", show_count: bool = False):
        super().__init__(parent)
        self.row = row
        self.mode = mode
        self.show_count = show_count
        self.setToolTip(self._tip())

        self.btn = QToolButton()
        self.btn.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.btn.setAutoRaise(True)
        self.btn.setFixedSize(ICON_SIZE + 4, ICON_SIZE + 4)
        self.btn.setIcon(self._load_icon())
        self.btn.clicked.connect(lambda: self.doubleClicked.emit(self.row))

        self.name = QLabel(row["name"])
        self.name.setObjectName("itemName")
        self.name.setWordWrap(True)

        if mode == "list":
            self.setObjectName("listRow")
            self.setFixedHeight(40)
            lay = QHBoxLayout(self)
            lay.setContentsMargins(8, 4, 8, 4)
            lay.setSpacing(8)
            lay.addWidget(self.btn)
            self.name.setWordWrap(False)
            self.name.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            lay.addWidget(self.name, 1)
            if show_count:
                self.count = QLabel(f"已启动 {row['hit_count']} 次")
                self.count.setObjectName("itemCount")
                self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                lay.addWidget(self.count)
        else:
            self.setFixedWidth(ITEM_WIDTH)
            self.setMinimumHeight(68)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(3)
            self.name.setAlignment(Qt.AlignCenter | Qt.AlignTop)
            self.name.setFixedWidth(54)
            self.name.setMinimumHeight(24)
            lay.addWidget(self.btn, alignment=Qt.AlignCenter)
            lay.addWidget(self.name, alignment=Qt.AlignCenter)
            if show_count:
                self.count = QLabel(f"{row['hit_count']} 次")
                self.count.setObjectName("itemCount")
                self.count.setAlignment(Qt.AlignCenter)
                lay.addWidget(self.count)

        for child in (self.btn, self.name, getattr(self, "count", None)):
            if child is not None:
                child.installEventFilter(self)

    def _tip(self) -> str:
        tip = self.row["name"]
        if self.row["note"]:
            tip += f"\n{self.row['note']}"
        if self.show_count:
            tip += f"\n已启动 {self.row['hit_count']} 次"
        if self.row["args"]:
            tip += f"\n参数：{self.row['args']}"
        return tip

    def _load_icon(self) -> QIcon:
        return icons.icon_for(self.row["target"], self.row["kind"], self.row["icon_loc"])

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.LeftButton) or not getattr(self, "_drag_start", None):
            return
        if (event.position().toPoint() - self._drag_start).manhattanLength() < QApplication.startDragDistance():
            return
        self._start_drag()

    def eventFilter(self, obj, event):
        # 子控件（图标按钮 / 名称 / 次数）会吃掉鼠标事件，这里拦截按下与移动，达到阈值即发起拖拽
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton:
            self._drag_start = obj.mapTo(self, event.position().toPoint())
        elif event.type() == QEvent.Type.MouseMove and (event.buttons() & Qt.LeftButton) \
                and getattr(self, "_drag_start", None):
            cur = obj.mapTo(self, event.position().toPoint())
            if (cur - self._drag_start).manhattanLength() >= QApplication.startDragDistance():
                self._start_drag()
        return False

    def _start_drag(self):
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(ITEM_MIME, str(self.row["id"]).encode())
        drag.setMimeData(mime)
        # 拖拽预览：整卡快照跟随鼠标，热点对准按下处
        pix = self.grab()
        drag.setPixmap(pix)
        hotspot = getattr(self, "_drag_start", None) or QPoint(pix.width() // 2, pix.height() // 2)
        drag.setHotSpot(hotspot)
        drag.exec(Qt.MoveAction)

    def mouseDoubleClickEvent(self, event):
        self.doubleClicked.emit(self.row)

    def contextMenuEvent(self, event):
        self.contextMenu.emit(self.row, event.globalPos())


# ---------------------------------------------------------------- 标题栏
class TitleBar(QWidget):
    """无边框窗口的自绘标题栏：背景与主题同色，支持拖动 + 最小化/关闭。"""

    minimizeRequested = Signal()
    closeRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("titleBar")
        self._drag_pos: QPoint | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 6, 6)
        layout.setSpacing(8)

        self.title = QLabel(f"{APP_NAME}  {APP_VERSION}")
        self.title.setObjectName("titleText")
        layout.addWidget(self.title)
        layout.addStretch(1)

        self.min_btn = QToolButton()
        self.min_btn.setObjectName("titleBtn")
        self.min_btn.setText("—")
        self.min_btn.setFixedSize(30, 26)
        self.min_btn.clicked.connect(self.minimizeRequested)

        self.close_btn = QToolButton()
        self.close_btn.setObjectName("titleCloseBtn")
        self.close_btn.setText("✕")
        self.close_btn.setFixedSize(30, 26)
        self.close_btn.clicked.connect(self.closeRequested)

        layout.addWidget(self.min_btn)
        layout.addWidget(self.close_btn)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def mouseDoubleClickEvent(self, event):
        # 双击标题栏：还原 / 最大化切换
        if self.window().isMaximized():
            self.window().showNormal()
        else:
            self.window().showMaximized()


# ---------------------------------------------------------------- 拖放目标
class DropTabBar(QTabBar):
    """顶部分组横条：接受内部条目拖放，松手即移动到命中分组。"""

    def __init__(self, on_drop, parent=None):
        super().__init__(parent)
        self._on_drop = on_drop
        self.setAcceptDrops(True)

    @staticmethod
    def _is_item(event):
        return event.mimeData().hasFormat(ITEM_MIME)

    def dragEnterEvent(self, event):
        if self._is_item(event):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if self._is_item(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self._is_item(event):
            self._on_drop(self, event)
            event.acceptProposedAction()


class DropList(QListWidget):
    """左侧标签竖栏：接受内部条目拖放，松手即移动到命中标签。
    QListWidget 的拖放事件投递到 viewport，这里同时覆盖本体与 viewport。"""

    def __init__(self, on_drop, parent=None):
        super().__init__(parent)
        self._on_drop = on_drop
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.viewport().installEventFilter(self)

    @staticmethod
    def _is_item(event):
        return event.mimeData().hasFormat(ITEM_MIME)

    def _accept(self, event):
        if not self._is_item(event):
            return False
        if event.type() == QEvent.Type.Drop:
            self._on_drop(self, event)
        event.acceptProposedAction()
        return True

    def eventFilter(self, obj, event):
        if obj is self.viewport() and event.type() in (
                QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            if self._accept(event):
                return True
        return super().eventFilter(obj, event)

    def dragEnterEvent(self, event):
        self._accept(event)

    def dragMoveEvent(self, event):
        self._accept(event)

    def dropEvent(self, event):
        self._accept(event)


# ---------------------------------------------------------------- 主窗口
class EStartWindow(QMainWindow):
    def __init__(self, db_path: str | None = None):
        super().__init__()
        self.db = Database(db_path)
        self.current_group_id: int | None = None
        self.current_tag_id: int | None = None
        self.keyword = ""

        self.theme_name = self.db.get_setting("theme", "light")
        self.T = THEME_DARK if self.theme_name == "dark" else THEME_LIGHT

        # 功能开关持久化
        self.view_mode = self.db.get_setting("view_mode", "grid")
        self.show_count = self.db.get_setting("show_count", "0") == "1"
        self.hover_tag = self.db.get_setting("hover_tag", self.db.get_setting("hover_group", "0")) == "1"
        self.autohide = self.db.get_setting("autohide", "0") == "1"
        self.topmost = self.db.get_setting("topmost", "0") == "1"
        self.autostart = self.db.get_setting("autostart", "0") == "1"
        self.minimize_to_tray = self.db.get_setting("minimize_to_tray", "1") == "1"
        self.hotkey = self.db.get_setting("hotkey", DEFAULT_HOTKEY)

        self._hidden_by_autohide = False
        self._resizing = False
        self._resize_edge = 0
        self._resize_geo = None
        self._resize_mouse = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._activate_hover_tag)
        self._autohide_timer = QTimer(self)
        self._autohide_timer.setInterval(160)

        self.setWindowTitle(f"{APP_NAME}  {APP_VERSION}")
        self.setWindowFlags(Qt.FramelessWindowHint)
        self.resize(388, 640)
        self.setMinimumSize(300, 420)
        self.setAcceptDrops(True)

        # 初始定位到主屏可用区居中，避免无边框窗落到副屏/屏外
        _screen = QApplication.primaryScreen().availableGeometry()
        self.move(_screen.center().x() - self.width() // 2,
                  _screen.center().y() - self.height() // 2)

        self._build_ui()
        self._setup_tray()
        self._setup_hotkey()
        self._apply_topmost()
        self._apply_autostart(self.autostart)
        self._autohide_timer.timeout.connect(self._autohide_tick)
        self._autohide_timer.start()

        self._seed_default_group()
        self.refresh_groups()
        self.refresh_tags()

    # ------------------------------------------------------------ 界面
    def apply_theme(self):
        self.T = THEME_DARK if self.theme_name == "dark" else THEME_LIGHT
        qss = self._qss()
        self.setStyleSheet(qss)
        # 应用级同步一份，保证弹出的右键菜单 / 子菜单也能继承悬浮高亮样式
        QApplication.instance().setStyleSheet(qss)

    def _build_ui(self):
        self.apply_theme()
        central = QWidget()
        central.setMouseTracking(True)
        self._central = central
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(6, 6, 6, 4)
        root.setSpacing(6)

        # 自绘标题栏（与主题同色）
        self.title_bar = TitleBar()
        self.title_bar.minimizeRequested.connect(self.showMinimized)
        self.title_bar.closeRequested.connect(self.close)
        root.addWidget(self.title_bar)

        # 顶部工具条
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索应用 / 文件 / 网址…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.search.returnPressed.connect(self._on_search_enter)
        self.add_btn = QToolButton()
        self.add_btn.setText("添加")
        self.add_btn.setObjectName("primaryBtn")
        self.add_btn.clicked.connect(self.pick_file)
        self.view_btn = QToolButton()
        self.view_btn.setText("▦" if self.view_mode == "list" else "☰")
        self.view_btn.setObjectName("ghostBtn")
        self.view_btn.setToolTip("切换列表 / 网格视图")
        self.view_btn.clicked.connect(self._toggle_view)
        self.group_btn = QToolButton()
        self.group_btn.setText("＋分组")
        self.group_btn.setObjectName("ghostBtn")
        self.group_btn.setToolTip("新建分组（场景）")
        self.group_btn.clicked.connect(self.new_group)
        self.gear_btn = QToolButton()
        self.gear_btn.setText("⚙")
        self.gear_btn.setObjectName("ghostBtn")
        self.gear_btn.clicked.connect(self._open_gear_menu)
        toolbar.addWidget(self.search, 1)
        toolbar.addWidget(self.group_btn)
        toolbar.addWidget(self.view_btn)
        toolbar.addWidget(self.add_btn)
        toolbar.addWidget(self.gear_btn)
        root.addLayout(toolbar)

        # 主体：纵向 —— 顶部分组一级横条，下方标签二级竖栏 + 条目网格（层级：分组 → 标签 → 条目）
        body = QVBoxLayout()
        body.setSpacing(6)

        # 分组一级（顶部横向条）
        self.group_bar = DropTabBar(self._accept_item_drop)
        self.group_bar.setObjectName("groupBar")
        self.group_bar.setExpanding(False)
        self.group_bar.setMouseTracking(True)
        self.group_bar.currentChanged.connect(self._on_group_changed)
        self.group_bar.setContextMenuPolicy(Qt.CustomContextMenu)
        self.group_bar.customContextMenuRequested.connect(self._group_menu)
        body.addWidget(self.group_bar)

        main = QHBoxLayout()
        main.setSpacing(6)

        # 标签二级（左侧竖向栏）
        self.tag_list = DropList(self._accept_item_drop)
        self.tag_list.setObjectName("tagList")
        self.tag_list.setFixedWidth(GROUP_WIDTH)
        self.tag_list.setMouseTracking(True)
        self.tag_list.viewport().setMouseTracking(True)
        self.tag_list.currentItemChanged.connect(self._on_tag_changed)
        self.tag_list.itemEntered.connect(self._on_tag_list_hover)
        self.tag_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tag_list.customContextMenuRequested.connect(self._tag_menu)
        main.addWidget(self.tag_list)

        right = QVBoxLayout()
        right.setSpacing(6)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("scroll")
        self.scroll = scroll
        self.grid_host = QWidget()
        self.main_layout = QVBoxLayout(self.grid_host)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        self.grid = None
        self.grid_host.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid_host.customContextMenuRequested.connect(self._empty_menu)
        scroll.setWidget(self.grid_host)
        right.addWidget(scroll, 1)
        main.addLayout(right, 1)
        body.addLayout(main, 1)
        root.addLayout(body, 1)

        # 状态栏
        self.status = QLabel("就绪")
        self.status.setObjectName("statusLabel")
        root.addWidget(self.status)

        self._install_resize_filter(central)

    def _install_resize_filter(self, widget: QWidget):
        widget.setMouseTracking(True)
        if widget is not self.title_bar:
            widget.installEventFilter(self)
        for ch in widget.children():
            if isinstance(ch, QWidget):
                self._install_resize_filter(ch)

    def _qss(self) -> str:
        t = self.T
        return f"""
        QMainWindow, QWidget {{ background:{t['win']}; color:{t['fg']}; }}
        #titleBar {{ background:{t['win']}; border:0; }}
        #titleText {{ color:{t['fg']}; font-size:12px; font-weight:600; }}
        #titleBtn {{ background:transparent; color:{t['fg_soft']}; border:0; border-radius:6px; }}
        #titleBtn:hover {{ background:{t['btn_hover']}; }}
        #titleCloseBtn {{ background:transparent; color:{t['fg_soft']}; border:0; border-radius:6px; }}
        #titleCloseBtn:hover {{ background:#e5484d; color:#ffffff; }}
        QLineEdit {{ background:{t['card']}; border:1px solid {t['border']}; border-radius:7px;
            padding:6px 10px; font-size:12px; }}
        QLineEdit:focus {{ border-color:{t['accent']}; }}
        QToolButton#primaryBtn {{ background:{t['accent']}; color:{t['accent_text']}; border:0;
            border-radius:7px; padding:7px 14px; font-weight:700; font-size:12px; }}
        QToolButton#primaryBtn:hover {{ background:{t['accent_hover']}; }}
        QToolButton#ghostBtn {{ background:{t['btn']}; color:{t['icon']}; border:0; border-radius:7px;
            padding:7px 9px; font-size:13px; }}
        QToolButton#ghostBtn:hover {{ background:{t['btn_hover']}; }}
        QListWidget#tagList {{ background:{t['panel']}; border:1px solid {t['line']}; border-radius:8px;
            padding:4px; outline:0; }}
        QListWidget#tagList::item {{ padding:5px 7px; border-radius:6px; color:{t['fg_sub']}; }}
        QListWidget#tagList::item:hover {{ background:{t['nav_hover']}; }}
        QListWidget#tagList::item:selected {{ background:{t['accent']}; color:{t['accent_text']}; font-weight:600; }}
        QTabBar#groupBar {{ background:transparent; }}
        QTabBar#groupBar::tab {{ padding:7px 12px; color:{t['fg_soft']}; font-size:12px; border:0; }}
        QTabBar#groupBar::tab:selected {{ color:{t['accent']}; font-weight:700; }}
        QTabBar {{ background:transparent; }}
        QTabBar::tab {{ padding:7px 12px; color:{t['fg_soft']}; font-size:12px; border:0; }}
        QTabBar::tab:selected {{ color:{t['accent']}; font-weight:700; }}
        QScrollArea {{ border:1px solid {t['line']}; border-radius:10px; background:{t['card']}; }}
        QScrollBar:vertical {{ background:transparent; width:8px; margin:3px 2px 3px 0; border:0; }}
        QScrollBar::handle:vertical {{ background:{t['scroll']}; border-radius:4px; min-height:32px; }}
        QScrollBar::handle:vertical:hover {{ background:{t['scroll_hover']}; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; border:0; background:transparent; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
        QScrollBar:horizontal {{ background:transparent; height:8px; margin:0 2px 3px 2px; border:0; }}
        QScrollBar::handle:horizontal {{ background:{t['scroll']}; border-radius:4px; min-width:32px; }}
        QScrollBar::handle:horizontal:hover {{ background:{t['scroll_hover']}; }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width:0; border:0; background:transparent; }}
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background:transparent; }}
        QToolButton {{ color:{t['fg']}; }}
        #itemName {{ color:{t['fg']}; font-size:10px; }}
        #itemCount {{ color:{t['fg_dim']}; font-size:10px; }}
        QWidget#listRow {{ background:transparent; border-radius:6px; }}
        QWidget#listRow:hover {{ background:{t['nav_hover']}; }}
        #statusLabel {{ color:{t['fg_dim']}; font-size:11px; }}
        #emptyHint {{ color:{t['fg_dim']}; font-size:12px; line-height:1.6; }}
        QMenu {{ background:{t['card']}; border:1px solid {t['border']}; border-radius:9px; padding:5px; }}
        QMenu::item {{ padding:8px 22px 8px 12px; border-radius:6px; font-size:12.5px; color:{t['fg']}; }}
        QMenu::item:hover, QMenu::item:selected {{ background:{t['accent_tint']}; color:{t['accent']}; }}
        QMenu::item:disabled {{ color:{t['fg_dim']}; }}
        QMenu::separator {{ height:1px; background:{t['line']}; margin:5px 8px; }}
        """

    # ------------------------------------------------------------ 数据刷新
    def _seed_default_group(self):
        groups = self.db.list_groups()
        if groups:
            self.current_group_id = groups[0]["id"]
        else:
            self.current_group_id = self.db.add_group("常用软件")

    def refresh_groups(self):
        self.group_bar.blockSignals(True)
        while self.group_bar.count():
            self.group_bar.removeTab(0)
        for g in self.db.list_groups():
            idx = self.group_bar.addTab(g["name"])
            self.group_bar.setTabData(idx, g["id"])
            count = len(self.db.list_links(group_id=g["id"]))
            self.group_bar.setTabToolTip(idx, f"{count} 项")
            if g["id"] == self.current_group_id:
                self.group_bar.setCurrentIndex(idx)
        self.group_bar.blockSignals(False)
        if self.group_bar.currentIndex() < 0 and self.group_bar.count():
            self.group_bar.setCurrentIndex(0)
            self.current_group_id = self.group_bar.tabData(0)

    def refresh_tags(self):
        self.tag_list.blockSignals(True)
        self.tag_list.clear()
        all_item = QListWidgetItem("全部")
        all_item.setData(Qt.UserRole, None)
        self.tag_list.addItem(all_item)
        if self.current_group_id is not None:
            for t in self.db.list_tags(self.current_group_id):
                item = QListWidgetItem(t["name"])
                item.setData(Qt.UserRole, t["id"])
                self.tag_list.addItem(item)
        self.tag_list.blockSignals(False)
        self.current_tag_id = None
        self.refresh_links()

    def refresh_links(self):
        # 清空主布局全部子项（控件 + 子布局）。只排队销毁，不剥离父级，
        # 否则旧控件会短暂成为顶层游离空窗（切换分组时一闪弹出）。
        while self.main_layout.count():
            item = self.main_layout.takeAt(0)
            w = item.widget()
            sub = item.layout()
            if w:
                w.deleteLater()
            elif sub is not None:
                while sub.count():
                    s = sub.takeAt(0)
                    sw = s.widget()
                    if sw:
                        sw.deleteLater()
                sub.deleteLater()

        rows = self.db.list_links(group_id=self.current_group_id,
                                  tag_id=self.current_tag_id, keyword=self.keyword)

        if not rows:
            hint = QLabel("这个分组还是空的\n把应用 / 网址拖到这里，或点上方「添加」")
            hint.setObjectName("emptyHint")
            hint.setAlignment(Qt.AlignCenter)
            self.main_layout.addWidget(hint, 1)
            self.grid = None
            self.grid_host.updateGeometry()
            self.grid_host.update()
            self.status.setText(f"就绪 · 共 {len(rows)} 项")
            return

        if self.view_mode == "list":
            for r in rows:
                w = ItemWidget(r, parent=self.grid_host, mode="list",
                               show_count=self.show_count)
                w.doubleClicked.connect(self.open_item)
                w.contextMenu.connect(self._item_menu)
                w.show()
                self.main_layout.addWidget(w)
            self.main_layout.addStretch(1)
            self.grid = None
        else:
            # 容器直接挂到 grid_host，避免成为顶层游离空窗；不再提前 show()
            host = QWidget(self.grid_host)
            flow = FlowLayout(host, margin=6)
            for r in rows:
                w = ItemWidget(r, parent=host, mode="grid",
                               show_count=self.show_count)
                w.doubleClicked.connect(self.open_item)
                w.contextMenu.connect(self._item_menu)
                flow.addWidget(w)
            self.main_layout.addWidget(host, 1)
            self.grid = flow

        self.grid_host.updateGeometry()
        self.grid_host.update()
        self.status.setText(f"就绪 · 共 {len(rows)} 项")

    # ------------------------------------------------------------ 事件
    def _on_search(self, text: str):
        self.keyword = text.strip()
        self.refresh_links()

    def _on_group_changed(self, index: int):
        if index < 0:
            return
        self.current_group_id = self.group_bar.tabData(index)
        self.refresh_tags()

    def _on_tag_changed(self, current, _previous):
        if current is None:
            self.current_tag_id = None
        else:
            self.current_tag_id = current.data(Qt.UserRole)
        self.refresh_links()

    def _toggle_view(self):
        self.view_mode = "list" if self.view_mode == "grid" else "grid"
        self.db.set_setting("view_mode", self.view_mode)
        self.view_btn.setText("▦" if self.view_mode == "list" else "☰")
        self.refresh_links()

    def _on_search_enter(self):
        kw = self.keyword
        if not kw:
            return
        if launcher.open_in_everything(kw):
            self.status.setText(f"已用 Everything 搜索：{kw}")
        else:
            self.status.setText("未检测到 Everything，已过滤内置条目")

    def _on_tag_list_hover(self, item):
        if not self.hover_tag or item is None:
            return
        self._hover_target = item.data(Qt.UserRole)
        self._hover_timer.start(200)

    def _activate_hover_tag(self):
        tid = getattr(self, "_hover_target", None)
        if tid is None or tid == self.current_tag_id:
            return
        self.current_tag_id = tid
        for i in range(self.tag_list.count()):
            it = self.tag_list.item(i)
            if it.data(Qt.UserRole) == tid:
                self.tag_list.setCurrentItem(it)
                break
        self.refresh_links()

    # ------------------------------------------------------------ 拖拽
    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add_links_from_paths(paths)
            event.acceptProposedAction()

    def add_links_from_paths(self, paths: list[str]):
        if self.current_group_id is None:
            self.current_group_id = self.db.add_group("常用软件")
        added = 0
        # 整批条目纳入同一个事务，循环内不再逐条 commit 刷盘
        self.db.conn.execute("BEGIN")
        try:
            for path in paths:
                if not path:
                    continue
                if not path.lower().startswith(("http://", "https://")) and not os.path.exists(path):
                    continue
                ext = os.path.splitext(path)[1].lower()
                note = ""
                icon_loc = ""
                if ext == ".lnk":
                    target, args, icon_loc, desc = icons.resolve_shortcut(path)
                    kind = icons.guess_kind(target) if target else "file"
                    name = os.path.splitext(os.path.basename(path))[0]
                    note = desc
                elif path.lower().startswith(("http://", "https://")):
                    kind, target, args, name = "url", path, "", self._url_display_name(path)
                elif os.path.isdir(path):
                    kind, target, args, name = "folder", path, "", os.path.basename(path)
                else:
                    kind, target, args = "file", path, ""
                    name = os.path.splitext(os.path.basename(path))[0]

                self.db.add_link(self.current_group_id, name, kind, target, args,
                                 tag_id=self.current_tag_id, note=note,
                                 icon_loc=icon_loc, commit_now=False)
                added += 1
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        if added:
            self.status.setText(f"已添加 {added} 个条目")
            self.refresh_groups()
            self.refresh_tags()
            self.refresh_links()

    # ------------------------------------------------------------ 启动
    def open_item(self, row):
        try:
            launcher.open_link(row)
            self.db.bump_hit(row["id"])
            self.refresh_links()
            self.status.setText(f"已启动：{row['name']}")
        except Exception as e:
            self.status.setText(f"启动失败：{e}")
            QMessageBox.warning(self, APP_NAME, f"无法启动「{row['name']}」：\n{e}")

    def open_item_as_admin(self, row):
        try:
            launcher.open_link(row, as_admin=True)
            self.db.bump_hit(row["id"])
            self.refresh_links()
            self.status.setText(f"以管理员身份启动：{row['name']}")
        except Exception as e:
            self.status.setText(f"启动失败：{e}")
            QMessageBox.warning(self, APP_NAME, f"无法启动「{row['name']}」：\n{e}")

    # ------------------------------------------------------------ 边缘缩放
    def _edge_at(self, pos: QPoint) -> int:
        edge = 0
        if pos.x() <= RESIZE_EDGE:
            edge |= EDGE_LEFT
        elif pos.x() >= self.width() - RESIZE_EDGE:
            edge |= EDGE_RIGHT
        if pos.y() <= RESIZE_EDGE:
            edge |= EDGE_TOP
        elif pos.y() >= self.height() - RESIZE_EDGE:
            edge |= EDGE_BOTTOM
        return edge

    def _cursor_for(self, edge: int) -> Qt.CursorShape:
        if (edge & EDGE_LEFT and edge & EDGE_TOP) or \
           (edge & EDGE_RIGHT and edge & EDGE_BOTTOM):
            return Qt.SizeFDiagCursor
        if (edge & EDGE_RIGHT and edge & EDGE_TOP) or \
           (edge & EDGE_LEFT and edge & EDGE_BOTTOM):
            return Qt.SizeBDiagCursor
        if edge & (EDGE_LEFT | EDGE_RIGHT):
            return Qt.SizeHorCursor
        if edge & (EDGE_TOP | EDGE_BOTTOM):
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def _do_resize(self, global_mouse: QPoint):
        g = QRect(self._resize_geo)
        dm = global_mouse - self._resize_mouse
        min_w, min_h = self.minimumWidth(), self.minimumHeight()
        if self._resize_edge & EDGE_LEFT:
            new_x = self._resize_geo.left() + dm.x()
            new_w = self._resize_geo.right() - new_x
            if new_w >= min_w:
                g.setLeft(new_x)
                g.setWidth(new_w)
        if self._resize_edge & EDGE_RIGHT:
            new_w = self._resize_geo.width() + dm.x()
            if new_w >= min_w:
                g.setWidth(new_w)
        if self._resize_edge & EDGE_TOP:
            new_y = self._resize_geo.top() + dm.y()
            new_h = self._resize_geo.bottom() - new_y
            if new_h >= min_h:
                g.setTop(new_y)
                g.setHeight(new_h)
        if self._resize_edge & EDGE_BOTTOM:
            new_h = self._resize_geo.height() + dm.y()
            if new_h >= min_h:
                g.setHeight(new_h)
        self.setGeometry(g)

    def eventFilter(self, obj, event):
        if not isinstance(obj, QWidget):
            return super().eventFilter(obj, event)
        et = event.type()
        if et in (QMouseEvent.Type.MouseMove, QMouseEvent.Type.MouseButtonPress,
                  QMouseEvent.Type.MouseButtonRelease):
            pos = obj.mapTo(self, event.position().toPoint())
            if self._resizing:
                if et == QMouseEvent.Type.MouseMove:
                    self._do_resize(event.globalPosition().toPoint())
                elif et == QMouseEvent.Type.MouseButtonRelease:
                    self._resizing = False
                    self._resize_edge = 0
                    self.unsetCursor()
                return super().eventFilter(obj, event)
            edge = self._edge_at(pos)
            if et == QMouseEvent.Type.MouseMove:
                self.setCursor(self._cursor_for(edge))
            elif et == QMouseEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton and edge:
                self._resizing = True
                self._resize_edge = edge
                self._resize_geo = self.geometry()
                self._resize_mouse = event.globalPosition().toPoint()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------ 置顶
    def _apply_topmost(self):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, self.topmost)
        self.show()

    def _toggle_topmost(self, checked: bool):
        self.topmost = checked
        self.db.set_setting("topmost", "1" if checked else "0")
        self._apply_topmost()

    # ------------------------------------------------------------ 开机自启
    def _apply_autostart(self, on: bool):
        self.autostart = on
        self.db.set_setting("autostart", "1" if on else "0")
        if sys.platform != "win32":
            return
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE)
            if on:
                if getattr(sys, "frozen", False):
                    val = f'"{sys.executable}"'
                else:
                    val = f'"{sys.executable}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, val)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except OSError:
                    pass
            winreg.CloseKey(key)
        except Exception as e:
            self.status.setText(f"自启设置失败：{e}")

    # ------------------------------------------------------------ 托盘
    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(QIcon.fromTheme("computer", QIcon()))
        self.tray.setToolTip(f"{APP_NAME}  {APP_VERSION}")

        menu = QMenu(self)
        act_show = menu.addAction("显示 / 隐藏")
        act_show.triggered.connect(self._toggle_visible)
        act_top = menu.addAction("窗口置顶")
        act_top.setCheckable(True)
        act_top.setChecked(self.topmost)
        act_top.triggered.connect(self._toggle_topmost)
        act_auto = menu.addAction("开机自启")
        act_auto.setCheckable(True)
        act_auto.setChecked(self.autostart)
        act_auto.triggered.connect(self._apply_autostart)
        menu.addSeparator()
        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self._quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self._toggle_visible()

    def _toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    # ------------------------------------------------------------ 全局热键
    def _setup_hotkey(self):
        self._hotkey_registered = False
        self._mods, self._vk = self._parse_hotkey(self.hotkey)
        if self._vk is None:
            return
        try:
            hwnd = int(self.winId())
            ok = ctypes.windll.user32.RegisterHotKey(hwnd, _HOTKEY_ID, self._mods, self._vk)
            self._hotkey_registered = bool(ok)
        except Exception:
            self._hotkey_registered = False

    @staticmethod
    def _parse_hotkey(text: str):
        mods = 0
        parts = [p.strip() for p in text.split("+") if p.strip()]
        for p in parts[:-1]:
            l = p.lower()
            if l in ("ctrl", "control"):
                mods |= MOD_CONTROL
            elif l == "alt":
                mods |= MOD_ALT
            elif l == "shift":
                mods |= MOD_SHIFT
            elif l in ("win", "meta"):
                mods |= MOD_WIN
        last = parts[-1] if parts else ""
        if len(last) == 1:
            key = ord(last.upper())
        else:
            key = {"space": 0x20, "esc": 0x1B, "enter": 0x0D,
                   "tab": 0x09}.get(last.lower())
        return (mods, key) if key is not None else (None, None)

    def nativeEvent(self, event_type, message):
        handled = False
        if sys.platform == "win32":
            try:
                m = wintypes.MSG.from_address(int(message))
                if m.message == WM_HOTKEY:
                    self._toggle_visible()
                    handled = True
            except Exception:
                pass
        return handled, 0

    # ------------------------------------------------------------ 贴边自动隐藏
    def _autohide_tick(self):
        if not self.autohide or not self.isVisible():
            return
        cursor = self.cursor().pos()
        screen = self.screen().availableGeometry()
        geo = self.geometry()
        edge = 10
        if geo.contains(cursor):
            return
        near_left = geo.left() <= screen.left() + edge
        near_right = geo.right() >= screen.right() - edge
        near_top = geo.top() <= screen.top() + edge
        if not (near_left or near_right or near_top):
            return
        bar = 6
        on_bar = ((near_left and cursor.x() <= screen.left() + bar) or
                  (near_right and cursor.x() >= screen.right() - bar) or
                  (near_top and cursor.y() <= screen.top() + bar))
        if on_bar:
            if self._hidden_by_autohide:
                self._restore_from_autohide()
            return
        if not self._hidden_by_autohide:
            self._geo = geo
            self._hide_to_edge(near_left, near_right, near_top)

    def _hide_to_edge(self, left: bool, right: bool, top: bool):
        screen = self.screen().availableGeometry()
        g = self.geometry()
        if left:
            g.moveLeft(screen.left() - (g.width() - 6))
        elif right:
            g.moveRight(screen.right() - 6)
        elif top:
            g.moveTop(screen.top() - (g.height() - 6))
        self.setGeometry(g)
        self._hidden_by_autohide = True

    def _restore_from_autohide(self):
        if hasattr(self, "_geo"):
            self.setGeometry(self._geo)
        self._hidden_by_autohide = False

    # ------------------------------------------------------------ 关闭 / 退出
    def closeEvent(self, event):
        if self.minimize_to_tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.showMessage(APP_NAME, "已最小化到托盘，点托盘图标恢复")
        else:
            self._quit_app()

    def _quit_app(self):
        try:
            if sys.platform == "win32" and getattr(self, "_hotkey_registered", False):
                ctypes.windll.user32.UnregisterHotKey(int(self.winId()), _HOTKEY_ID)
        except Exception:
            pass
        if hasattr(self, "tray"):
            self.tray.hide()
        self.db.close()
        QApplication.quit()

    # ------------------------------------------------------------ 对话框添加
    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择程序或文件", "",
            "程序 (*.exe *.com *.bat *.cmd *.lnk);;所有文件 (*.*)")
        if path:
            self.add_links_from_paths([path])

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if path:
            self.add_links_from_paths([path])

    def _build_url_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("添加网址")
        form = QFormLayout(dlg)

        name = QLineEdit()
        name.setPlaceholderText("留空则自动取域名")
        url = QLineEdit()
        url.setPlaceholderText("https://example.com")
        note = QLineEdit()
        note.setPlaceholderText("备注（可选）")

        form.addRow("名称", name)
        form.addRow("网址", url)
        form.addRow("备注", note)

        buttons = QHBoxLayout()
        ok_btn = QToolButton()
        ok_btn.setText("保存")
        ok_btn.setObjectName("primaryBtn")
        cancel_btn = QToolButton()
        cancel_btn.setText("取消")
        buttons.addStretch(1)
        buttons.addWidget(ok_btn)
        buttons.addWidget(cancel_btn)
        form.addRow(buttons)

        ok_btn.clicked.connect(dlg.accept)
        cancel_btn.clicked.connect(dlg.reject)
        return dlg, name, url, note

    def _commit_url(self, name_text: str, url_text: str, note_text: str) -> bool:
        target = url_text.strip()
        if not target:
            return False
        if not target.lower().startswith(("http://", "https://", "steam://", "mailto:")):
            target = "https://" + target
        nm = name_text.strip() or self._url_display_name(target)
        note_txt = note_text.strip()

        if self.current_group_id is None:
            self.current_group_id = self.db.add_group("常用软件")
        self.db.add_link(self.current_group_id, nm, "url", target, "",
                         tag_id=self.current_tag_id, note=note_txt, commit_now=True)
        self.refresh_groups()
        self.refresh_tags()
        self.refresh_links()
        self.status.setText(f"已添加网址「{nm}」")
        return True

    def pick_url(self):
        dlg, name, url, note = self._build_url_dialog()
        if dlg.exec() != QDialog.Accepted:
            return
        self._commit_url(name.text(), url.text(), note.text())

    @staticmethod
    def _url_display_name(target: str) -> str:
        q = QUrl(target)
        return q.host() or target

    def _build_empty_menu(self) -> QMenu:
        """空白处右键菜单：快速添加文件、文件夹、网址，或在当前分组下新建标签。"""
        menu = QMenu(self)
        menu.addAction("添加文件", self.pick_file)
        menu.addAction("添加文件夹", self.pick_folder)
        menu.addAction("添加网址", self.pick_url)
        menu.addSeparator()
        menu.addAction("新建标签", self.new_tag)
        return menu

    def _empty_menu(self, pos: QPoint):
        self._build_empty_menu().exec(self.grid_host.mapToGlobal(pos))

    # ------------------------------------------------------------ 菜单
    def _open_gear_menu(self):
        menu = QMenu(self)
        act_add_file = menu.addAction("添加文件")
        act_add_folder = menu.addAction("添加文件夹")
        act_add_url = menu.addAction("添加网址")
        menu.addSeparator()
        act_new_group = menu.addAction("新建分组")
        menu.addSeparator()

        act_top = menu.addAction("窗口置顶")
        act_top.setCheckable(True)
        act_top.setChecked(self.topmost)
        act_top.triggered.connect(self._toggle_topmost)

        act_autohide = menu.addAction("贴边自动隐藏")
        act_autohide.setCheckable(True)
        act_autohide.setChecked(self.autohide)
        act_autohide.triggered.connect(self._toggle_autohide)

        act_auto = menu.addAction("开机自启")
        act_auto.setCheckable(True)
        act_auto.setChecked(self.autostart)
        act_auto.triggered.connect(self._apply_autostart)

        act_hover = menu.addAction("悬停切换标签")
        act_hover.setCheckable(True)
        act_hover.setChecked(self.hover_tag)
        act_hover.triggered.connect(self._toggle_hover)

        act_count = menu.addAction("显示运行次数")
        act_count.setCheckable(True)
        act_count.setChecked(self.show_count)
        act_count.triggered.connect(self._toggle_show_count)

        act_view = menu.addAction("列表视图")
        act_view.setCheckable(True)
        act_view.setChecked(self.view_mode == "list")
        act_view.triggered.connect(self._toggle_view)

        act_tray = menu.addAction("最小化到托盘")
        act_tray.setCheckable(True)
        act_tray.setChecked(self.minimize_to_tray)
        act_tray.triggered.connect(self._toggle_tray)

        menu.addSeparator()
        act_dark = menu.addAction("深色外观")
        act_dark.setCheckable(True)
        act_dark.setChecked(self.theme_name == "dark")
        act_dark.triggered.connect(self._toggle_theme)

        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self._quit_app)
        act_add_file.triggered.connect(self.pick_file)
        act_add_folder.triggered.connect(self.pick_folder)
        act_add_url.triggered.connect(self.pick_url)
        act_new_group.triggered.connect(self.new_group)
        menu.exec(self.gear_btn.mapToGlobal(QPoint(0, self.gear_btn.height())))

    def _toggle_autohide(self, checked: bool):
        self.autohide = checked
        self.db.set_setting("autohide", "1" if checked else "0")

    def _toggle_hover(self, checked: bool):
        self.hover_tag = checked
        self.db.set_setting("hover_tag", "1" if checked else "0")

    def _toggle_show_count(self, checked: bool):
        self.show_count = checked
        self.db.set_setting("show_count", "1" if checked else "0")
        self.refresh_links()

    def _toggle_tray(self, checked: bool):
        self.minimize_to_tray = checked
        self.db.set_setting("minimize_to_tray", "1" if checked else "0")

    def _toggle_theme(self, checked: bool):
        self.theme_name = "dark" if checked else "light"
        self.db.set_setting("theme", self.theme_name)
        self.apply_theme()

    def _group_menu(self, pos: QPoint):
        tab = self.group_bar.tabAt(pos)
        menu = QMenu(self)
        act_new = menu.addAction("新建分组")
        act_rename = menu.addAction("重命名分组")
        act_delete = menu.addAction("删除分组")
        act_rename.setEnabled(tab >= 0)
        act_delete.setEnabled(tab >= 0)
        act_new.triggered.connect(self.new_group)
        if tab >= 0:
            gid = self.group_bar.tabData(tab)
            gname = self.group_bar.tabText(tab)
            act_rename.triggered.connect(lambda: self.rename_group(gid, gname))
            act_delete.triggered.connect(lambda: self.delete_group(gid))
        menu.exec(self.group_bar.mapToGlobal(pos))

    def new_group(self):
        name, ok = QInputDialog.getText(self, "新建分组", "分组名（场景名）：")
        if not ok or not name.strip():
            return
        name = name.strip()
        if any(g["name"] == name for g in self.db.list_groups()):
            QMessageBox.information(self, APP_NAME, f"已存在同名分组「{name}」")
            return
        gid = self.db.add_group(name)
        self.current_group_id = gid
        self.current_tag_id = None
        self.refresh_groups()
        self.refresh_tags()
        self.refresh_links()
        self.status.setText(f"已新建分组「{name}」，可把应用拖到这里")

    def rename_group(self, gid: int, old: str):
        name, ok = QInputDialog.getText(self, "重命名分组", "分组名：", text=old)
        if ok and name.strip():
            name = name.strip()
            if any(g["name"] == name and g["id"] != gid for g in self.db.list_groups()):
                QMessageBox.information(self, APP_NAME, f"已存在同名分组「{name}」")
                return
            self.db.rename_group(gid, name)
            self.refresh_groups()
            self.refresh_tags()
            self.refresh_links()

    def delete_group(self, gid: int):
        ret = QMessageBox.question(self, APP_NAME, "删除该分组及其全部条目？",
                                  QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self.db.delete_group(gid)
        groups = self.db.list_groups()
        self.current_group_id = groups[0]["id"] if groups else None
        self.current_tag_id = None
        self.refresh_groups()
        self.refresh_tags()
        self.refresh_links()

    # ------------------------------------------------------------ 标签（场景内二级分类）
    def _tag_menu(self, pos: QPoint):
        item = self.tag_list.itemAt(pos)
        menu = QMenu(self)
        act_new = menu.addAction("新建标签")
        act_new.triggered.connect(self.new_tag)
        if item is not None and item.data(Qt.UserRole) is not None:
            tid = item.data(Qt.UserRole)
            tname = item.text()
            menu.addSeparator()
            act_ren = menu.addAction("重命名标签")
            act_ren.triggered.connect(lambda: self.rename_tag(tid, tname))
            act_del = menu.addAction("删除标签")
            act_del.triggered.connect(lambda: self.delete_tag(tid))
        menu.exec(self.tag_list.mapToGlobal(pos))

    def new_tag(self):
        if self.current_group_id is None:
            return
        name, ok = QInputDialog.getText(self, "新建标签", "标签名：")
        if not ok or not name.strip():
            return
        name = name.strip()
        if any(t["name"] == name for t in self.db.list_tags(self.current_group_id)):
            QMessageBox.information(self, APP_NAME, f"已存在同名标签「{name}」")
            return
        tid = self.db.add_tag(self.current_group_id, name)
        self.refresh_tags()
        for i in range(self.tag_list.count()):
            it = self.tag_list.item(i)
            if it.data(Qt.UserRole) == tid:
                self.tag_list.setCurrentItem(it)
                break
        self.status.setText(f"已新建标签「{name}」，可把应用拖到这里")

    def rename_tag(self, tid: int, old: str):
        name, ok = QInputDialog.getText(self, "重命名标签", "标签名：", text=old)
        if not ok or not name.strip():
            return
        name = name.strip()
        if any(t["name"] == name and t["id"] != tid
               for t in self.db.list_tags(self.current_group_id)):
            QMessageBox.information(self, APP_NAME, f"已存在同名标签「{name}」")
            return
        self.db.rename_tag(tid, name)
        self.refresh_tags()
        self.refresh_links()

    def delete_tag(self, tid: int):
        ret = QMessageBox.question(
            self, APP_NAME,
            "删除该标签？标签内条目会保留，并归入「未分组」。",
            QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self.db.delete_tag(tid)
        self.current_tag_id = None
        self.refresh_tags()
        self.refresh_links()

    def _item_menu(self, row, global_pos: QPoint):
        menu = QMenu(self)
        act_open = menu.addAction("打开")
        act_admin = menu.addAction("以管理员身份运行")
        act_loc = menu.addAction("打开文件位置")
        act_copy_url = menu.addAction("复制网址")
        act_copy_url.setVisible(row["kind"] == "url")
        act_props = menu.addAction("编辑属性…")
        menu.addSeparator()

        move_menu = menu.addMenu("移动到分组")
        copy_menu = menu.addMenu("复制到分组")
        for g in self.db.list_groups():
            m1 = move_menu.addAction(g["name"])
            m1.triggered.connect(lambda _=False, gid=g["id"]: self._move(row, gid))
            m2 = copy_menu.addAction(g["name"])
            m2.triggered.connect(lambda _=False, gid=g["id"]: self._copy(row, gid))

        tag_menu = menu.addMenu("移到标签")
        act_untag = tag_menu.addAction("未分组")
        act_untag.triggered.connect(lambda: self._move_tag(row, None))
        for t in self.db.list_tags(row["group_id"]):
            a = tag_menu.addAction(t["name"])
            a.triggered.connect(lambda _=False, tid=t["id"]: self._move_tag(row, tid))

        menu.addSeparator()
        act_count = menu.addAction(f"已启动 {row['hit_count']} 次")
        act_count.setEnabled(False)
        act_reset = menu.addAction("重置启动次数")
        act_rename = menu.addAction("重命名")
        menu.addSeparator()
        act_delete = menu.addAction("删除")

        act_open.triggered.connect(lambda: self.open_item(row))
        act_admin.triggered.connect(lambda: self.open_item_as_admin(row))
        act_loc.triggered.connect(lambda: self._open_location(row))
        act_copy_url.triggered.connect(lambda: self._copy_url(row))
        act_props.triggered.connect(lambda: self._edit_props(row))
        act_reset.triggered.connect(lambda: self._reset_hit(row))
        act_rename.triggered.connect(lambda: self._rename_item(row))
        act_delete.triggered.connect(lambda: self._delete_item(row))
        menu.exec(global_pos)

    def _open_location(self, row):
        try:
            launcher.open_file_location(row["target"])
            self.status.setText(f"已定位：{row['name']}")
        except Exception as e:
            self.status.setText(f"定位失败：{e}")

    def _copy_url(self, row):
        target = row["target"]
        if row["kind"] == "url" and not target.lower().startswith(("http://", "https://")):
            target = "https://" + target
        launcher.copy_to_clipboard(target)
        self.status.setText("网址已复制到剪贴板")

    def _reset_hit(self, row):
        self.db.reset_hit(row["id"])
        self.refresh_links()
        self.status.setText(f"已重置「{row['name']}」的启动次数")

    def _edit_props(self, row):
        dlg = QDialog(self)
        dlg.setWindowTitle("编辑属性")
        form = QFormLayout(dlg)

        name = QLineEdit(row["name"])
        target = QLineEdit(row["target"])
        args = QLineEdit(row["args"])
        workdir = QLineEdit(row["workdir"])
        note = QLineEdit(row["note"])
        admin = QCheckBox("以管理员身份运行")
        admin.setChecked(bool(row["is_admin"]))
        hotkey = QLineEdit(row["hotkey"])
        hotkey.setPlaceholderText("如 Ctrl+Alt+1（预留）")

        btn_color = QToolButton()
        btn_color.setText("选择颜色…")
        current_color = row["color"]
        btn_color.clicked.connect(lambda: self._pick_color(dlg, btn_color))

        form.addRow("名称", name)
        form.addRow("目标 / 地址", target)
        form.addRow("启动参数", args)
        form.addRow("工作目录", workdir)
        form.addRow("备注", note)
        form.addRow("快捷键", hotkey)
        form.addRow("自定义颜色", btn_color)
        form.addRow(admin)

        buttons = QHBoxLayout()
        ok_btn = QToolButton()
        ok_btn.setText("保存")
        ok_btn.setObjectName("primaryBtn")
        cancel_btn = QToolButton()
        cancel_btn.setText("取消")
        buttons.addStretch(1)
        buttons.addWidget(ok_btn)
        buttons.addWidget(cancel_btn)
        form.addRow(buttons)

        ok_btn.clicked.connect(dlg.accept)
        cancel_btn.clicked.connect(dlg.reject)

        if dlg.exec() != QDialog.Accepted:
            return
        self.db.update_link(
            row["id"],
            name=name.text().strip() or row["name"],
            target=target.text().strip() or row["target"],
            args=args.text().strip(),
            workdir=workdir.text().strip(),
            note=note.text().strip(),
            is_admin=1 if admin.isChecked() else 0,
            hotkey=hotkey.text().strip(),
            color=getattr(dlg, "_picked_color", current_color),
        )
        self.refresh_links()
        self.status.setText(f"已保存「{name.text().strip()}」的属性")

    @staticmethod
    def _pick_color(dlg, btn):
        from PySide6.QtWidgets import QColorDialog
        color = QColorDialog.getColor(parent=dlg)
        if color.isValid():
            dlg._picked_color = color.name()
            btn.setText(color.name())

    def _rename_item(self, row):
        name, ok = QInputDialog.getText(self, "重命名", "名称：", text=row["name"])
        if ok and name.strip():
            self.db.update_link(row["id"], name=name.strip())
            self.refresh_links()

    def _row_by_id(self, link_id):
        for r in self.db.list_links():
            if str(r["id"]) == str(link_id):
                return r
        return None

    def _accept_item_drop(self, obj, event):
        link_id = bytes(event.mimeData().data(ITEM_MIME)).decode()
        row = self._row_by_id(link_id)
        if row is None:
            return
        if obj is self.group_bar:
            idx = self.group_bar.tabAt(event.position().toPoint())
            gid = self.group_bar.tabData(idx)
            if gid is not None:
                self._move(row, gid)
        else:
            item = self.tag_list.itemAt(event.position().toPoint())
            tid = item.data(Qt.UserRole) if item is not None else None
            self._move_tag(row, tid)

    def _move(self, row, gid: int):
        self.db.move_link(row["id"], gid)
        self.current_group_id = gid
        self.current_tag_id = None
        self.refresh_groups()
        self.refresh_tags()
        self.refresh_links()

    def _move_tag(self, row, tag_id):
        self.db.move_link(row["id"], row["group_id"], tag_id)
        self.refresh_links()

    def _copy(self, row, gid: int):
        # 复制一份副本，再把副本挪到目标分组
        new_id = self.db.duplicate_link(row["id"])
        if new_id > 0:
            self.db.move_link(new_id, gid)
        self.refresh_groups()
        self.refresh_links()

    def _delete_item(self, row):
        ret = QMessageBox.question(self, APP_NAME, f"删除「{row['name']}」？",
                                  QMessageBox.Yes | QMessageBox.No)
        if ret == QMessageBox.Yes:
            self.db.delete_link(row["id"])
            self.refresh_groups()
            self.refresh_links()


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    win = EStartWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
