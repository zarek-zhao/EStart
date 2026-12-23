"""EStart —— Windows 桌面快捷启动工具（PySide6 + SQLite3）。

首版：主窗口 / 分组 / 标签 / 链接网格 / 拖拽添加 / 双击启动 / 右键菜单。
跑起来：  python src/app.py
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import sys

from PySide6.QtCore import Qt, QSize, QRect, Signal, QPoint, QTimer, QUrl, QEvent, QMimeData, QByteArray
from PySide6.QtGui import (
    QAction, QIcon, QDragEnterEvent, QDropEvent, QDragMoveEvent, QMouseEvent,
    QCursor, QDrag, QPixmap, QImageReader,
)
from PySide6 import QtSvg  # noqa: F401  显式加载 SVG 渲染插件（内联 SVG 图标）
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QGridLayout, QWidget, QScrollArea,
    QTabBar, QToolButton, QHBoxLayout, QVBoxLayout, QMessageBox, QSizePolicy,
    QLayout, QWidgetItem, QSystemTrayIcon, QDialog, QFormLayout, QCheckBox,
    QColorDialog, QFrame, QRubberBand,
)

from database import Database
import icons
import launcher
from theme import THEME_LIGHT, THEME_DARK

APP_NAME = "EStart"
APP_VERSION = "v0.3.4"
ICON_SIZE = 28
ITEM_WIDTH = 60   # 条目固定基准宽度，流式布局按此宽度折行（对齐 Lucy 4 列）
H_GAP = 4          # 水平间距
V_GAP = 6          # 垂直间距
GROUP_WIDTH = 88  # 左侧标签二级竖栏宽度
RESIZE_EDGE = 8   # 无边框窗口边缘缩放判定宽度（像素）
ITEM_MIME = "application/x-estart-item"  # 内部条目拖拽自定义 MIME
GROUP_MIME = "application/x-estart-group"  # 分组横条左右排序拖拽
TAG_MIME = "application/x-estart-tag"      # 标签竖栏上下排序拖拽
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
    clicked = Signal(object)
    toggled = Signal(object)
    contextMenu = Signal(object, QPoint)

    def __init__(self, row, parent=None, mode: str = "grid", show_count: bool = False,
                 multi: bool = False, open_mode: str = "double"):
        super().__init__(parent)
        # 自定义 QWidget 需开启 styled background，样式表的底色/边框才会绘制
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.row = row
        self.mode = mode
        self.show_count = show_count
        self.multi = multi
        self.open_mode = open_mode
        self.checked = False
        self.setToolTip(self._tip())

        self.btn = QToolButton()
        self.btn.setObjectName("itemIcon")
        self.btn.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.btn.setAutoRaise(False)
        self.btn.setFixedSize(ICON_SIZE + 8, ICON_SIZE + 8)
        self.btn.setIcon(self._load_icon())
        # 单击打开模式下，点图标即打开；双击模式下图标单击不触发，交给双击事件
        self.btn.clicked.connect(
            lambda: self.clicked.emit(self.row) if self.open_mode == "single" else None)

        self.name = QLabel(row["name"])
        self.name.setObjectName("itemNameBroken" if row["broken"] else "itemName")
        self.name.setWordWrap(True)

        if mode == "list":
            self.setObjectName("listRow")
            self.setMinimumHeight(40)
            lay = QHBoxLayout(self)
            lay.setContentsMargins(8, 4, 8, 4)
            lay.setSpacing(8)
            lay.addWidget(self.btn, alignment=Qt.AlignVCenter)
            self.name.setWordWrap(True)
            self.name.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.name.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.MinimumExpanding)
            lay.addWidget(self.name, 1)
            if show_count:
                self.count = QLabel(f"已启动 {row['hit_count']} 次")
                self.count.setObjectName("itemCount")
                self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                lay.addWidget(self.count, alignment=Qt.AlignVCenter)
        else:
            self.setFixedWidth(ITEM_WIDTH)
            self.setMinimumHeight(68)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(3)
            self.name.setAlignment(Qt.AlignCenter | Qt.AlignTop)
            # 名称宽度与卡片内宽对齐（卡片宽 - 左右边距），避免溢出被压缩；
            # 垂直方向允许扩展，长名称换行后卡片随之长高，不裁切底部文字。
            self.name.setFixedWidth(ITEM_WIDTH - 8)
            self.name.setMinimumHeight(24)
            self.name.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.MinimumExpanding)
            lay.addWidget(self.btn, alignment=Qt.AlignCenter)
            lay.addWidget(self.name, alignment=Qt.AlignCenter)
            if show_count:
                self.count = QLabel(f"{row['hit_count']} 次")
                self.count.setObjectName("itemCount")
                self.count.setAlignment(Qt.AlignCenter)
                lay.addWidget(self.count)

        # 多选态勾选角标：未选空心框，选中填强调色底 + 白勾；退出多选后隐藏
        self.check_badge = QLabel("", self)
        self.check_badge.setObjectName("checkBadge")
        self.check_badge.setAlignment(Qt.AlignCenter)
        self.check_badge.setFixedSize(16, 16)
        self.check_badge.hide()

        for child in (self.btn, self.name, getattr(self, "count", None)):
            if child is not None:
                child.installEventFilter(self)

    def _tip(self) -> str:
        tip = self.row["name"]
        if self.row["broken"]:
            tip += "\n目标已失效，请重新添加或检查路径"
        if self.row["note"]:
            tip += f"\n{self.row['note']}"
        if self.show_count:
            tip += f"\n已启动 {self.row['hit_count']} 次"
        if self.row["args"]:
            tip += f"\n参数：{self.row['args']}"
        return tip

    def _load_icon(self) -> QIcon:
        return icons.icon_for(self.row["target"], self.row["kind"], self.row["icon_loc"],
                              broken=bool(self.row["broken"]))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.multi:
            self._drag_start = event.position().toPoint()
            self._dragged = False
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.multi and event.button() == Qt.LeftButton:
            self.toggled.emit(self.row)
            return
        # 单击打开模式：左键单击卡片空白处（非拖拽）即打开；双击模式不响应单击
        if event.button() == Qt.LeftButton and self.open_mode == "single" \
                and not getattr(self, "_dragged", False):
            self.clicked.emit(self.row)
            return
        super().mouseReleaseEvent(event)

    def set_multi(self, on: bool):
        self.multi = on
        self.check_badge.setVisible(on)
        self.set_checked(self.checked)

    def set_checked(self, on: bool):
        self.checked = on
        self.setProperty("checked", "true" if on else "false")
        if self.mode == "list":
            self.setObjectName("listRowChecked" if on else "listRow")
        else:
            self.setObjectName("checkedItem" if on else "itemWidget")
        # 勾选角标：选中填强调色底白勾，未选空心框
        self.check_badge.setObjectName("checkBadgeOn" if on else "checkBadge")
        self.check_badge.setText("✓" if on else "")
        # 动态属性 / 对象名变化需刷新样式表
        self.style().unpolish(self)
        self.style().polish(self)
        self.check_badge.style().unpolish(self.check_badge)
        self.check_badge.style().polish(self.check_badge)
        self.update()

    def resizeEvent(self, event):
        if self.mode == "list":
            self.check_badge.move(self.width() - 22, (self.height() - 16) // 2)
        else:
            self.check_badge.move(6, 6)
        super().resizeEvent(event)

    def mouseMoveEvent(self, event):
        if self.multi:
            return
        if not (event.buttons() & Qt.LeftButton) or not getattr(self, "_drag_start", None):
            return
        if (event.position().toPoint() - self._drag_start).manhattanLength() < QApplication.startDragDistance():
            return
        self._start_drag()

    def eventFilter(self, obj, event):
        # 子控件（图标按钮 / 名称 / 次数）会吃掉鼠标事件，这里拦截按下与移动，达到阈值即发起拖拽
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton:
            self._drag_start = obj.mapTo(self, event.position().toPoint())
        elif self.multi and event.type() == QEvent.Type.MouseButtonRelease \
                and event.button() == Qt.LeftButton:
            # 多选态：单击卡片任意位置即切换勾选（不再拖拽 / 双击启动）
            self.toggled.emit(self.row)
            return True
        elif event.type() == QEvent.Type.MouseMove and (event.buttons() & Qt.LeftButton) \
                and getattr(self, "_drag_start", None):
            cur = obj.mapTo(self, event.position().toPoint())
            if (cur - self._drag_start).manhattanLength() >= QApplication.startDragDistance():
                self._start_drag()
        return False

    def _start_drag(self):
        self._dragged = True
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
        if not self.multi:
            self.doubleClicked.emit(self.row)

    def contextMenuEvent(self, event):
        self.contextMenu.emit(self.row, event.globalPos())


# ---------------------------------------------------------------- 条目容器（拉框多选）
class SelectionHost(QWidget):
    """条目网格容器：空白处左键拖出选框，松开后按矩形相交命中条目卡片。

    网格子容器 / 空态标签会铺满并挡住宿主，鼠标事件不冒泡，因此用事件过滤器
    递归挂到所有子控件上捕获空白拖框；卡片及其子控件一律放行，交卡片自身处理。
    """
    selection_finished = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._origin = QPoint()
        self._rubber: QRubberBand | None = None
        self._rubbing = False

    # ---- 过滤器挂接：条目每次重建后调用，把过滤器装到新子控件上 ----
    def _attach_filters(self):
        for ch in self.findChildren(QWidget):
            ch.installEventFilter(self)

    def _is_card_family(self, obj) -> bool:
        p = obj
        while p is not None:
            if isinstance(p, ItemWidget):
                return True
            p = p.parentWidget()
        return False

    def _host_pos(self, obj, pos: QPoint) -> QPoint:
        return self.mapFromGlobal(obj.mapToGlobal(pos))

    def _hit_rect(self, card: ItemWidget) -> QRect:
        top = self.mapFromGlobal(card.mapToGlobal(card.rect().topLeft()))
        return QRect(top, card.size())

    # ---- 选框生命周期 ----
    def _begin_rect(self, pos: QPoint):
        self._origin = pos
        self._rubbing = True
        self._rubber = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self._rubber.setStyleSheet(
            "QRubberBand{background:rgba(99,102,241,0.12);"
            "border:1px dashed #6366f1;border-radius:4px;}")
        self._rubber.setGeometry(QRect(self._origin, QSize(1, 1)))
        self._rubber.show()

    def _update_rect(self, pos: QPoint):
        if self._rubber is not None:
            self._rubber.setGeometry(QRect(self._origin, pos).normalized())

    def _finish_rect(self, pos: QPoint):
        self._rubbing = False
        rect = QRect(self._origin, pos).normalized()
        if self._rubber is not None:
            self._rubber.hide()
            self._rubber.deleteLater()
            self._rubber = None
        # 单击（位移 <4px）不视为框选
        if rect.width() < 4 and rect.height() < 4:
            return
        hits = [c.row["id"] for c in self.findChildren(ItemWidget)
                if rect.intersects(self._hit_rect(c))]
        self.selection_finished.emit(hits)

    # ---- 子控件过滤器（网格子 host / 空态标签等遮挡层）----
    def eventFilter(self, obj, event):
        et = event.type()
        if et in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove,
                  QEvent.Type.MouseButtonRelease) and isinstance(obj, QWidget):
            # 框选进行中：拖动即便越过卡片，move / release 也由框选接管，
            # 否则 release 落在卡片上被放行会导致收尾不执行。
            if self._rubbing:
                if et == QEvent.Type.MouseMove:
                    self._update_rect(self._host_pos(obj, event.position().toPoint()))
                    return False
                if et == QEvent.Type.MouseButtonRelease and event.button() == Qt.LeftButton:
                    self._finish_rect(self._host_pos(obj, event.position().toPoint()))
                    return False
            # 未在框选：press 落在卡片及其子控件上放行，交卡片处理拖拽 / 单击
            if et == QEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton:
                if self._is_card_family(obj):
                    return super().eventFilter(obj, event)
                self._begin_rect(self._host_pos(obj, event.position().toPoint()))
                return False
        return super().eventFilter(obj, event)

    # ---- 直接落在宿主自身的情况（列表底部空白 / 边缘）----
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._begin_rect(event.position().toPoint())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._rubbing:
            self._update_rect(event.position().toPoint())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._rubbing and event.button() == Qt.LeftButton:
            self._finish_rect(event.position().toPoint())
        super().mouseReleaseEvent(event)


# 线性主题图标（内联 SVG，颜色随主题 fg 填入；与插件端同一套路径）
_MOON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
    '<circle cx="18.2" cy="5.6" r="0.9" fill="{c}" stroke="none"/></svg>'
)
_SUN_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="4"/>'
    '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
)


# ---------------------------------------------------------------- 标题栏
class TitleBar(QWidget):
    """无边框窗口的自绘标题栏：背景与主题同色，支持拖动 + 最小化/关闭。"""

    minimizeRequested = Signal()
    closeRequested = Signal()
    themeToggleRequested = Signal()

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

        self.theme_btn = QToolButton()
        self.theme_btn.setObjectName("titleBtn")
        self.theme_btn.setFixedSize(30, 26)
        self.theme_btn.setIconSize(QSize(20, 20))
        self.theme_btn.setToolTip("切换浅色 / 深色外观")
        self.theme_btn.clicked.connect(self.themeToggleRequested)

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

        layout.addWidget(self.theme_btn)
        layout.addWidget(self.min_btn)
        layout.addWidget(self.close_btn)

    def set_theme_dark(self, dark: bool):
        """浅色态显示月亮（点进去切深色），深色态显示太阳（点进去切浅色）。"""
        color = THEME_DARK["fg"] if dark else THEME_LIGHT["fg"]
        self.theme_btn.setIcon(self._theme_icon(dark, color))
        self.theme_btn.setText("")
        self.theme_btn.setToolTip("切换浅色 / 深色外观")

    @staticmethod
    def _theme_icon(dark: bool, color: str) -> QIcon:
        svg = (_SUN_SVG if dark else _MOON_SVG).format(c=color)
        pm = QPixmap()
        pm.loadFromData(QByteArray(svg.encode("utf-8")), "svg")
        return QIcon(pm)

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
    """顶部分组横条：条目拖入归属分组；分组自身可左右拖拽排序。"""

    def __init__(self, on_drop, on_reorder, parent=None):
        super().__init__(parent)
        self._on_drop = on_drop
        self._on_reorder = on_reorder
        self.setAcceptDrops(True)
        self._press_tab = -1
        self._press_pos: QPoint | None = None

    @staticmethod
    def _mime(event):
        if event.mimeData().hasFormat(ITEM_MIME):
            return ITEM_MIME
        if event.mimeData().hasFormat(GROUP_MIME):
            return GROUP_MIME
        return None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press_pos = event.position().toPoint()
            self._press_tab = self.tabAt(self._press_pos)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.LeftButton) or self._press_tab < 0 \
                or self._press_pos is None:
            return
        if (event.position().toPoint() - self._press_pos).manhattanLength() \
                < QApplication.startDragDistance():
            return
        gid = self.tabData(self._press_tab)
        if gid is None:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(GROUP_MIME, str(gid).encode())
        drag.setMimeData(mime)
        drag.exec(Qt.MoveAction)

    def dragEnterEvent(self, event):
        if self._mime(event):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if self._mime(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        kind = self._mime(event)
        if kind == GROUP_MIME:
            self._on_reorder(self, event)
            event.acceptProposedAction()
        elif kind == ITEM_MIME:
            self._on_drop(self, event)
            event.acceptProposedAction()


class DropList(QListWidget):
    """左侧标签竖栏：条目拖入归属标签；标签自身可上下拖拽排序（「全部」不参与）。
    QListWidget 的拖放事件投递到 viewport，这里同时覆盖本体与 viewport。"""

    def __init__(self, on_drop, on_reorder, parent=None):
        super().__init__(parent)
        self._on_drop = on_drop
        self._on_reorder = on_reorder
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.viewport().installEventFilter(self)
        self._press_pos: QPoint | None = None
        self._press_tid = None

    @staticmethod
    def _kind(event):
        if event.mimeData().hasFormat(ITEM_MIME):
            return ITEM_MIME
        if event.mimeData().hasFormat(TAG_MIME):
            return TAG_MIME
        return None

    def _press_tid_at(self, pos):
        item = self.itemAt(pos)
        return item.data(Qt.UserRole) if item is not None else None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press_pos = event.position().toPoint()
            self._press_tid = self._press_tid_at(self._press_pos)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        self._maybe_start_tag_drag(event)

    def _maybe_start_tag_drag(self, event, local_pos=None):
        if not (event.buttons() & Qt.LeftButton) or self._press_tid is None \
                or self._press_pos is None:
            return
        pos = local_pos or event.position().toPoint()
        if (pos - self._press_pos).manhattanLength() < QApplication.startDragDistance():
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(TAG_MIME, str(self._press_tid).encode())
        drag.setMimeData(mime)
        drag.exec(Qt.MoveAction)

    def _accept(self, event):
        kind = self._kind(event)
        if not kind:
            return False
        if event.type() == QEvent.Type.Drop:
            if kind == TAG_MIME:
                self._on_reorder(self, event)
            else:
                self._on_drop(self, event)
        event.acceptProposedAction()
        return True

    def eventFilter(self, obj, event):
        if obj is self.viewport() and event.type() in (
                QEvent.Type.MouseButtonPress,):
            self._press_pos = event.position().toPoint()
            self._press_tid = self._press_tid_at(self._press_pos)
        elif obj is self.viewport() and event.type() in (
                QEvent.Type.MouseMove,) and (event.buttons() & Qt.LeftButton):
            self._maybe_start_tag_drag(event, event.position().toPoint())
        elif obj is self.viewport() and event.type() in (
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
        self.group_tag: dict[int, int | None] = {}  # 分组级标签记忆：{ 分组id: 标签id(None=全部) }
        # 标签记忆跨会话持久化：settings 存 JSON 映射 + 上次所在分组
        _raw_tag = self.db.get_setting("group_tag", "")
        if _raw_tag:
            try:
                self.group_tag = {
                    int(k): (None if v is None else int(v))
                    for k, v in json.loads(_raw_tag).items()
                }
            except Exception:
                self.group_tag = {}
        self.last_group_id: int | None = None
        _raw_gid = self.db.get_setting("last_group_id", "")
        if _raw_gid:
            try:
                self.last_group_id = int(_raw_gid)
            except ValueError:
                self.last_group_id = None
        self.keyword = ""
        self.multi_select = False
        self.selected: set[int] = set()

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
        self.open_mode = self.db.get_setting("open_mode", "single")
        if self.open_mode not in ("single", "double"):
            self.open_mode = "single"
        # 一次性迁移：上一版默认写入的双击打开升级为单击；标记后保留用户手动选择
        if not self.db.get_setting("open_mode_migrated"):
            if self.open_mode == "double":
                self.open_mode = "single"
                self.db.set_setting("open_mode", self.open_mode)
            self.db.set_setting("open_mode_migrated", "1")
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
        self._restore_tag(self.current_group_id)
        self._migrate_legacy_links()
        self.refresh_groups()
        self.refresh_tags()

    # ------------------------------------------------------------ 界面
    def apply_theme(self):
        self.T = THEME_DARK if self.theme_name == "dark" else THEME_LIGHT
        qss = self._qss()
        self.setStyleSheet(qss)
        # 应用级同步一份，保证弹出的右键菜单 / 子菜单也能继承悬浮高亮样式
        QApplication.instance().setStyleSheet(qss)
        if hasattr(self, "title_bar"):
            self.title_bar.set_theme_dark(self.theme_name == "dark")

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
        self.title_bar.themeToggleRequested.connect(self._toggle_theme_flip)
        self.title_bar.set_theme_dark(self.theme_name == "dark")
        root.addWidget(self.title_bar)

        # 顶部工具条：第一行搜索 + 设置；第二行常规操作居左，「多选 / 方案」联动居右成组
        toolbar_host = QWidget()
        col = QVBoxLayout(toolbar_host)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索应用、文件、网址")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(150)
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
        self.multi_btn = QToolButton()
        self.multi_btn.setText("☑ 多选")
        self.multi_btn.setObjectName("ghostBtn")
        self.multi_btn.setToolTip("勾选条目，一键启动或存为方案")
        self.multi_btn.clicked.connect(self._toggle_multi)
        self.batch_btn = QToolButton()
        self.batch_btn.setText("▶ 方案")
        self.batch_btn.setObjectName("ghostBtn")
        self.batch_btn.setToolTip("一键启动方案")
        self.batch_btn.clicked.connect(self._open_batches_dialog)
        self.gear_btn = QToolButton()
        self.gear_btn.setText("⚙")
        self.gear_btn.setObjectName("ghostBtn")
        self.gear_btn.clicked.connect(self._open_gear_menu)
        # 带文字的按钮不允许被压缩到文字宽度以下
        for b in (self.group_btn, self.multi_btn, self.batch_btn, self.add_btn):
            b.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            b.setMinimumWidth(58)
        row1 = QHBoxLayout(); row1.setSpacing(8)
        row1.addWidget(self.search, 1)
        row1.addWidget(self.gear_btn)
        row2 = QHBoxLayout(); row2.setSpacing(8)
        row2.addWidget(self.group_btn)
        row2.addWidget(self.add_btn)
        row2.addWidget(self.view_btn)
        row2.addStretch(1)
        row2.addWidget(self.multi_btn)
        row2.addWidget(self.batch_btn)
        col.addLayout(row1)
        col.addLayout(row2)
        root.addWidget(toolbar_host)

        # 多选底部操作条（默认隐藏）
        self.batch_bar = QWidget()
        bar = QHBoxLayout(self.batch_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.batch_count = QLabel("已选 0 项")
        self.batch_run = QToolButton()
        self.batch_run.setText("启动全部")
        self.batch_run.setObjectName("primaryBtn")
        self.batch_run.clicked.connect(self._run_selected)
        self.batch_save = QToolButton()
        self.batch_save.setText("存为方案")
        self.batch_save.setObjectName("ghostBtn")
        self.batch_save.clicked.connect(self._save_selection_as_batch)
        self.batch_del = QToolButton()
        self.batch_del.setText("删除")
        self.batch_del.setObjectName("dangerBtn")
        self.batch_del.clicked.connect(self._delete_selected)
        self.batch_cancel = QToolButton()
        self.batch_cancel.setText("取消")
        self.batch_cancel.setObjectName("ghostBtn")
        self.batch_cancel.clicked.connect(self._exit_multi)
        bar.addWidget(self.batch_count)
        bar.addStretch(1)
        bar.addWidget(self.batch_run)
        bar.addWidget(self.batch_save)
        bar.addWidget(self.batch_del)
        bar.addWidget(self.batch_cancel)
        self.batch_bar.hide()

        # 主体：纵向 —— 顶部分组一级横条，下方标签二级竖栏 + 条目网格（层级：分组 → 标签 → 条目）
        body = QVBoxLayout()
        body.setSpacing(6)

        # 分组一级（顶部横向条）
        self.group_bar = DropTabBar(self._accept_item_drop, self._accept_group_reorder)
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
        self.tag_list = DropList(self._accept_item_drop, self._accept_tag_reorder)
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
        self.grid_host = SelectionHost()
        self.main_layout = QVBoxLayout(self.grid_host)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        self.grid = None
        self.grid_host.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid_host.customContextMenuRequested.connect(self._empty_menu)
        self.grid_host.selection_finished.connect(self._on_box_select)
        scroll.setWidget(self.grid_host)
        right.addWidget(scroll, 1)
        main.addLayout(right, 1)
        body.addLayout(main, 1)
        root.addLayout(body, 1)

        # 多选操作条（置于条目区底部、状态栏之上，与插件端一致，不挤占工具栏下方）
        root.addWidget(self.batch_bar)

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
        #itemName {{ color:{t['fg']}; font-size:10px; background:transparent; }}
        #itemNameBroken {{ color:{t['fg_dim']}; font-size:10px; background:transparent; }}
        QToolButton#itemIcon {{ background:{t['card']}; border:1px solid {t['line']};
            border-radius:10px; }}
        QToolButton#itemIcon:hover {{ background:{t['nav_hover']}; }}
        #itemCount {{ color:{t['fg_dim']}; font-size:10px; background:transparent; }}
        QWidget#itemWidget {{ background:transparent; border:1.5px solid transparent;
            border-radius:10px; }}
        QWidget#itemWidget:hover {{ background:{t['nav_hover']}; }}
        QWidget#listRow {{ background:transparent; border:1.5px solid transparent;
            border-radius:10px; }}
        QWidget#listRow:hover {{ background:{t['nav_hover']}; }}
        #statusLabel {{ color:{t['fg_dim']}; font-size:11px; }}
        #emptyHint {{ color:{t['fg_dim']}; font-size:12px; line-height:1.6; }}
        QMenu {{ background:{t['card']}; border:1px solid {t['border']}; border-radius:9px; padding:5px; }}
        QMenu::item {{ padding:8px 22px 8px 12px; border-radius:6px; font-size:12.5px; color:{t['fg']}; }}
        QMenu::item:hover, QMenu::item:selected {{ background:{t['accent_tint']}; color:{t['accent']}; }}
        QMenu::item:disabled {{ color:{t['fg_dim']}; }}
        QMenu::separator {{ height:1px; background:{t['line']}; margin:5px 8px; }}
        QToolButton#dangerBtn {{ background:transparent; color:{t['err']}; border:0;
            border-radius:7px; padding:7px 9px; font-size:12px; }}
        QToolButton#dangerBtn:hover {{ background:{t['accent_tint']}; }}
        QWidget#batchCard {{ background:{t['card']}; border:1px solid {t['line']}; border-radius:10px; }}
        QWidget#batchCard:hover {{ border-color:{t['border']}; }}
        QLabel#batchName {{ color:{t['fg']}; font-size:12px; font-weight:600; }}
        QLabel#batchMeta {{ color:{t['fg_dim']}; font-size:11px; }}
        QWidget#checkedItem, QWidget#listRowChecked {{ background:{t['checked_tint']};
            border:1.5px solid {t['accent']}; border-radius:10px; }}
        QLabel#checkBadge {{ background:{t['card']}; border:1.5px solid {t['border']};
            border-radius:5px; font-size:11px; }}
        QLabel#checkBadgeOn {{ background:{t['accent']}; border:1.5px solid {t['accent']};
            border-radius:5px; color:#ffffff; font-size:11px; font-weight:700; }}
        QListWidget#batchDetail {{ background:{t['panel']}; border:1px solid {t['line']};
            border-radius:8px; outline:0; }}
        """

    # ------------------------------------------------------------ 数据刷新
    def _seed_default_group(self):
        groups = self.db.list_groups()
        if groups:
            valid = [g for g in groups if g["id"] == self.last_group_id]
            self.current_group_id = valid[0]["id"] if valid else groups[0]["id"]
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
        active_item = all_item
        if self.current_group_id is not None:
            for t in self.db.list_tags(self.current_group_id):
                item = QListWidgetItem(t["name"])
                item.setData(Qt.UserRole, t["id"])
                self.tag_list.addItem(item)
                if t["id"] == self.current_tag_id:
                    active_item = item
        # 当前标签已不属于该分组（切组/标签被删）时兜底回「全部」
        if not self._tag_valid_in_group(self.current_tag_id, self.current_group_id):
            self.current_tag_id = None
            active_item = all_item
        self.tag_list.setCurrentItem(active_item)
        self.tag_list.blockSignals(False)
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
            self.grid_host._attach_filters()
            self.status.setText(f"就绪 · 共 {len(rows)} 项")
            return

        if self.view_mode == "list":
            for r in rows:
                w = self._make_item(r, parent=self.grid_host, mode="list")
                w.show()
                self.main_layout.addWidget(w)
            self.main_layout.addStretch(1)
            self.grid = None
        else:
            # 容器直接挂到 grid_host，避免成为顶层游离空窗；不再提前 show()
            host = QWidget(self.grid_host)
            flow = FlowLayout(host, margin=6)
            for r in rows:
                w = self._make_item(r, parent=host, mode="grid")
                flow.addWidget(w)
            self.main_layout.addWidget(host, 1)
            self.grid = flow

        self.grid_host.updateGeometry()
        self.grid_host.update()
        self.grid_host._attach_filters()
        self.status.setText(f"就绪 · 共 {len(rows)} 项")

    def _make_item(self, row, parent, mode: str) -> ItemWidget:
        w = ItemWidget(row, parent=parent, mode=mode, show_count=self.show_count,
                       open_mode=self.open_mode)
        w.set_multi(self.multi_select)
        if self.multi_select:
            w.toggled.connect(self._toggle_select)
            w.set_checked(row["id"] in self.selected)
        elif self.open_mode == "single":
            w.clicked.connect(self.open_item)
        else:
            w.doubleClicked.connect(self.open_item)
        w.contextMenu.connect(self._item_menu)
        return w

    # ------------------------------------------------------------ 多选 / 批量启动
    def _toggle_multi(self):
        if self.multi_select:
            self._exit_multi()
        else:
            self.multi_select = True
            self.selected.clear()
            self.multi_btn.setText("✓ 退出多选")
            self._sync_batch_bar()
            self.refresh_links()
            self.status.setText("勾选要批量启动的条目，可一键启动或存为方案")

    def _exit_multi(self):
        self.multi_select = False
        self.selected.clear()
        self.multi_btn.setText("☑ 多选")
        self._sync_batch_bar()
        self.refresh_links()

    def _toggle_select(self, row):
        lid = row["id"]
        if lid in self.selected:
            self.selected.discard(lid)
        else:
            self.selected.add(lid)
        self._sync_batch_bar()
        self.refresh_links()

    def _sync_batch_bar(self):
        self.batch_bar.setVisible(self.multi_select)
        self.batch_count.setText(f"已选 {len(self.selected)} 项")
        self.batch_run.setEnabled(bool(self.selected))
        self.batch_save.setEnabled(bool(self.selected))
        self.batch_del.setEnabled(bool(self.selected))

    def _run_selected(self):
        self._run_links(list(self.selected))

    def _run_links(self, ids: list[int]):
        rows = [r for r in self.db.list_links() if r["id"] in ids]
        if not rows:
            self.status.setText("没有可启动的条目")
            return
        ok = fail = skipped = 0
        for r in rows:
            if r["broken"]:
                skipped += 1
                continue
            try:
                launcher.open_link(r)
                self.db.bump_hit(r["id"])
                ok += 1
            except Exception:
                fail += 1
        self.refresh_links()
        msg = f"已启动 {ok} 个"
        if fail:
            msg += f"，失败 {fail} 个"
        if skipped:
            msg += f"，跳过失效 {skipped} 个"
        self.status.setText(msg)

    def _save_selection_as_batch(self):
        if not self.selected:
            self.status.setText("请先勾选条目")
            return
        self._open_batch_editor(None, preselect=list(self.selected))

    def _delete_selected(self):
        if not self.selected:
            return
        ret = QMessageBox.question(
            self, APP_NAME,
            f"删除选中的 {len(self.selected)} 个快捷方式？",
            QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        for lid in list(self.selected):
            self.db.delete_link(lid)
        self.selected.clear()
        self._exit_multi()
        self.status.setText("已删除所选快捷方式")

    def _on_box_select(self, ids: list[int]):
        if not ids:
            return
        self.multi_select = True
        self.selected = set(ids)
        self.multi_btn.setText("✓ 退出多选")
        self._sync_batch_bar()
        self.refresh_links()
        self.status.setText(f"已框选 {len(ids)} 项")

    def _clear_all_links(self):
        total = len(self.db.list_links())
        if total == 0:
            self.status.setText("当前没有快捷方式")
            return
        ret = QMessageBox.question(
            self, APP_NAME,
            f"清空全部 {total} 个快捷方式？\n（分组、标签与方案保留）",
            QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self.db.clear_links()
        self.selected.clear()
        self.multi_select = False
        self.multi_btn.setText("☑ 多选")
        self._sync_batch_bar()
        self.refresh_links()
        self.status.setText("已清空全部快捷方式")

    # ------------------------------------------------------------ 方案（批量启动组）
    def _group_name(self, gid) -> str:
        if gid is None:
            return "未分组"
        g = self.db.conn.execute("SELECT name FROM groups WHERE id=?", (gid,)).fetchone()
        return g["name"] if g else "未分组"

    def _open_batches_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("启动方案")
        dlg.setMinimumWidth(400)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("scroll")
        host = QWidget()
        vbox = QVBoxLayout(host)
        vbox.setSpacing(8)

        def reload():
            while vbox.count():
                it = vbox.takeAt(0)
                w = it.widget()
                if w:
                    w.deleteLater()
            batches = self.db.list_batches()
            if not batches:
                hint = QLabel("还没有方案\n勾选多条条目后「存为方案」，下次一键启动")
                hint.setObjectName("emptyHint")
                hint.setAlignment(Qt.AlignCenter)
                vbox.addWidget(hint)
            for b in batches:
                vbox.addWidget(self._batch_card(b, host, reload))
            vbox.addStretch(1)

        reload()
        scroll.setWidget(host)
        lay.addWidget(scroll, 1)

        bar = QHBoxLayout()
        bar.addStretch(1)
        close_btn = QToolButton()
        close_btn.setText("关闭")
        close_btn.setObjectName("ghostBtn")
        new_btn = QToolButton()
        new_btn.setText("新建方案")
        new_btn.setObjectName("primaryBtn")
        close_btn.clicked.connect(dlg.reject)

        def _open_new():
            dlg.accept()
            self._open_batch_editor(None)

        new_btn.clicked.connect(_open_new)
        bar.addWidget(close_btn)
        bar.addWidget(new_btn)
        lay.addLayout(bar)
        dlg.exec()

    def _batch_card(self, b, parent, reload) -> QWidget:
        card = QWidget(parent)
        card.setObjectName("batchCard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(card)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(6)
        info = QVBoxLayout()
        info.setSpacing(2)
        name = QLabel(b["name"])
        name.setObjectName("batchName")
        meta = QLabel(f"{b['member_count']} 个快捷方式")
        meta.setObjectName("batchMeta")
        info.addWidget(name)
        info.addWidget(meta)
        row.addLayout(info, 1)

        def _btn(text, obj, slot):
            btn = QToolButton()
            btn.setText(text)
            btn.setObjectName(obj)
            btn.clicked.connect(slot)
            return btn

        row.addWidget(_btn("启动", "ghostBtn", lambda: self._run_batch(b)))
        row.addWidget(_btn("详情", "ghostBtn", lambda: self._open_batch_detail(b)))
        row.addWidget(_btn("编辑", "ghostBtn", lambda: self._open_batch_editor(b)))
        row.addWidget(_btn("删除", "dangerBtn", lambda: self._delete_batch(b, reload)))
        return card

    def _run_batch(self, b):
        members = self.db.batch_members(b["id"])
        if not members:
            self.status.setText("该方案没有可用条目")
            return
        self._run_links([m["id"] for m in members])
        self.status.setText(f"已启动方案「{b['name']}」")

    def _delete_batch(self, b, reload):
        ret = QMessageBox.question(self, APP_NAME, f"删除方案「{b['name']}」？\n（不删除其中的快捷方式）",
                                 QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self.db.delete_batch(b["id"])
        self.status.setText(f"已删除方案「{b['name']}」")
        reload()

    def _rename_batch(self, b, after=None):
        name, ok = QInputDialog.getText(self, "重命名方案", "方案名：", text=b["name"])
        if not ok or not name.strip():
            return
        name = name.strip()
        if any(x["name"] == name and x["id"] != b["id"] for x in self.db.list_batches()):
            QMessageBox.information(self, APP_NAME, "已存在同名方案")
            return
        self.db.rename_batch(b["id"], name)
        self.status.setText(f"方案已重命名为「{name}」")
        if after:
            after()

    def _open_batch_detail(self, b):
        dlg = QDialog(self)
        dlg.setWindowTitle(b["name"])
        dlg.setMinimumWidth(400)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        members = self.db.batch_members(b["id"])
        meta = QLabel(f"{len(members)} 个快捷方式")
        meta.setObjectName("batchMeta")
        lay.addWidget(meta)

        pick = QListWidget()
        pick.setObjectName("batchDetail")

        def refresh_rows():
            pick.clear()
            for m in self.db.batch_members(b["id"]):
                item = QListWidgetItem()
                roww = QWidget()
                rl = QHBoxLayout(roww)
                rl.setContentsMargins(6, 2, 6, 2)
                rl.setSpacing(6)
                icon = QLabel()
                icon.setPixmap(icons.icon_for(m["target"], m["kind"], m["icon_loc"]).pixmap(20, 20))
                lbl = QLabel(m["name"])
                lbl.setObjectName("batchName")
                grp = QLabel(self._group_name(m["group_id"]))
                grp.setObjectName("batchMeta")
                xb = QToolButton()
                xb.setText("×")
                xb.setObjectName("dangerBtn")
                xb.setFixedWidth(26)
                xb.clicked.connect(lambda _=False, mid=m["id"], it=item:
                                   self._remove_member(b, mid, pick, it, dlg))
                rl.addWidget(icon)
                rl.addWidget(lbl, 1)
                rl.addWidget(grp)
                rl.addWidget(xb)
                pick.addItem(item)
                pick.setItemWidget(item, roww)
            if pick.count() == 0:
                dlg.accept()

        refresh_rows()
        pick.setMinimumHeight(180)
        lay.addWidget(pick, 1)

        bar = QHBoxLayout()
        close_btn = QToolButton()
        close_btn.setText("关闭")
        close_btn.setObjectName("ghostBtn")
        rename_btn = QToolButton()
        rename_btn.setText("重命名")
        rename_btn.setObjectName("ghostBtn")
        bar.addWidget(close_btn)
        bar.addWidget(rename_btn)
        bar.addStretch(1)
        run_btn = QToolButton()
        run_btn.setText("启动")
        run_btn.setObjectName("ghostBtn")
        edit_btn = QToolButton()
        edit_btn.setText("编辑")
        edit_btn.setObjectName("primaryBtn")
        bar.addWidget(run_btn)
        bar.addWidget(edit_btn)
        lay.addLayout(bar)

        close_btn.clicked.connect(dlg.reject)
        rename_btn.clicked.connect(lambda: self._rename_batch(b, refresh_rows))
        run_btn.clicked.connect(lambda: self._run_batch(b))
        edit_btn.clicked.connect(lambda: (dlg.accept(), self._open_batch_editor(b)))
        dlg.exec()

    def _remove_member(self, b, link_id: int, pick: QListWidget, item, dlg):
        self.db.remove_batch_member(b["id"], link_id)
        row = pick.row(item)
        if row >= 0:
            pick.takeItem(row)
        self.status.setText("已移出方案（快捷方式本身保留）")
        if pick.count() == 0:
            dlg.accept()

    def _open_batch_editor(self, batch, preselect: list[int] | None = None):
        editing = batch is not None
        dlg = QDialog(self)
        dlg.setWindowTitle("编辑方案" if editing else "新建方案")
        dlg.setMinimumWidth(400)
        dlg.setMinimumHeight(420)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        name = QLineEdit(batch["name"] if editing else "")
        name.setPlaceholderText("如：工作套装")
        lay.addWidget(QLabel("方案名"))
        lay.addWidget(name)

        search = QLineEdit()
        search.setPlaceholderText("搜索名称 / 分组…")
        lay.addWidget(QLabel("选择条目（跨分组）"))
        lay.addWidget(search)

        pick = QListWidget()
        chosen: set[int] = set(preselect or (
            [m["id"] for m in self.db.batch_members(batch["id"])] if editing else []))
        all_rows = self.db.list_links()

        def repopulate(kw: str = ""):
            pick.blockSignals(True)
            pick.clear()
            kw = kw.lower()
            for r in all_rows:
                g = self._group_name(r["group_id"])
                if kw and not (kw in r["name"].lower() or kw in g.lower()
                               or kw in (r["note"] or "").lower()):
                    continue
                item = QListWidgetItem(f"{r['name']}　·　{g}")
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if r["id"] in chosen else Qt.Unchecked)
                item.setData(Qt.UserRole, r["id"])
                pick.addItem(item)
            pick.blockSignals(False)

        search.textChanged.connect(lambda t: repopulate(t.strip()))
        repopulate()

        def on_check(item):
            lid = item.data(Qt.UserRole)
            if item.checkState() == Qt.Checked:
                chosen.add(lid)
            else:
                chosen.discard(lid)

        pick.itemChanged.connect(on_check)

        def _toggle_on_click(item):
            item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

        pick.itemClicked.connect(_toggle_on_click)
        pick.setMinimumHeight(180)
        lay.addWidget(pick, 1)

        bar = QHBoxLayout()
        bar.addStretch(1)
        cancel_btn = QToolButton()
        cancel_btn.setText("取消")
        cancel_btn.setObjectName("ghostBtn")
        ok_btn = QToolButton()
        ok_btn.setText("保存")
        ok_btn.setObjectName("primaryBtn")
        bar.addWidget(cancel_btn)
        bar.addWidget(ok_btn)
        lay.addLayout(bar)

        cancel_btn.clicked.connect(dlg.reject)

        def _save():
            nm = name.text().strip()
            ids = [it.data(Qt.UserRole) for it in
                   (pick.item(i) for i in range(pick.count()))
                   if it.checkState() == Qt.Checked]
            if not nm:
                self.status.setText("方案名不能为空")
                return
            if not ids:
                self.status.setText("请至少选择一个条目")
                return
            if any(x["name"] == nm and (not editing or x["id"] != batch["id"])
                   for x in self.db.list_batches()):
                self.status.setText("已存在同名方案")
                return
            if editing:
                self.db.rename_batch(batch["id"], nm)
                self.db.set_batch_members(batch["id"], ids)
                dlg.accept()
                self._open_batches_dialog()
            else:
                self.db.add_batch(nm, ids)
                dlg.accept()
                self._exit_multi()
            self.status.setText(f"已保存方案「{nm}」")

        ok_btn.clicked.connect(_save)
        dlg.exec()

    # ------------------------------------------------------------ 事件
    def _on_search(self, text: str):
        self.keyword = text.strip()
        self.refresh_links()

    def _tag_valid_in_group(self, tag_id, group_id) -> bool:
        return tag_id is not None and group_id is not None and any(
            t["id"] == tag_id for t in self.db.list_tags(group_id))

    def _remember_tag(self):
        """记录当前分组选中的标签（None = 全部）。"""
        if self.current_group_id is not None:
            self.group_tag[self.current_group_id] = self.current_tag_id
            self._persist_group_tag()

    def _persist_group_tag(self):
        """落库标签记忆映射与上次所在分组（跨会话恢复）。"""
        self.db.set_setting("group_tag", json.dumps(
            {str(k): v for k, v in self.group_tag.items()}))
        self.db.set_setting(
            "last_group_id",
            str(self.current_group_id) if self.current_group_id is not None else "")

    def _restore_tag(self, group_id):
        """切到分组时恢复其上次选中的标签，无效则回到「全部」。"""
        saved = self.group_tag.get(group_id)
        self.current_tag_id = saved if self._tag_valid_in_group(saved, group_id) else None

    def _on_group_changed(self, index: int):
        if index < 0:
            return
        self.current_group_id = self.group_bar.tabData(index)
        self._restore_tag(self.current_group_id)
        self._persist_group_tag()
        self.refresh_tags()

    def _on_tag_changed(self, current, _previous):
        if current is None:
            self.current_tag_id = None
        else:
            self.current_tag_id = current.data(Qt.UserRole)
        self._remember_tag()
        self.refresh_links()

    def _toggle_view(self):
        self.view_mode = "list" if self.view_mode == "grid" else "grid"
        self.db.set_setting("view_mode", self.view_mode)
        self.view_btn.setText("▦" if self.view_mode == "list" else "☰")
        self.refresh_links()

    def _toggle_open_mode(self, checked: bool):
        self.open_mode = "single" if checked else "double"
        self.db.set_setting("open_mode", self.open_mode)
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
        self._remember_tag()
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

    def _migrate_legacy_links(self):
        """启动批量体检：历史 .lnk/.url 条目展开到真实目标；本地条目校验失效状态。"""
        try:
            for row in self.db.list_links():
                target = (row["target"] or "").strip()
                ext = os.path.splitext(target)[1].lower()
                fields: dict = {}
                if ext == ".lnk":
                    t, args, icon_loc, desc = icons.resolve_shortcut(target)
                    fields["target"] = t
                    fields["args"] = args
                    fields["icon_loc"] = icon_loc
                    fields["kind"] = icons.guess_kind(t) if t else row["kind"]
                    if desc:
                        fields["note"] = desc
                    fields["broken"] = int(icons.is_broken(fields["kind"], t))
                elif ext == ".url":
                    t, _ = icons.resolve_url_file(target)
                    if t:
                        fields["target"] = t
                        fields["kind"] = "url"
                        fields["broken"] = 0
                else:
                    broken = int(icons.is_broken(row["kind"], target))
                    if broken != int(row["broken"]):
                        fields["broken"] = broken
                if fields:
                    self.db.update_link(row["id"], commit_now=False, **fields)
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()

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
                elif ext == ".url":
                    target, _desc = icons.resolve_url_file(path)
                    kind = "url"
                    name = os.path.splitext(os.path.basename(path))[0]
                    if not target:
                        target, kind = path, "file"
                elif path.lower().startswith(("http://", "https://")):
                    kind, target, args, name = "url", path, "", self._url_display_name(path)
                elif os.path.isdir(path):
                    kind, target, args, name = "folder", path, "", os.path.basename(path)
                else:
                    kind, target, args = "file", path, ""
                    name = os.path.splitext(os.path.basename(path))[0]

                broken = int(icons.is_broken(kind, target))
                self.db.add_link(self.current_group_id, name, kind, target, args,
                                 tag_id=self.current_tag_id, note=note,
                                 icon_loc=icon_loc, broken=broken, commit_now=False)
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
        if row["broken"]:
            self.status.setText(f"「{row['name']}」目标已失效，请重新添加或检查路径")
            return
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

        act_open = menu.addAction("单击打开快捷方式")
        act_open.setCheckable(True)
        act_open.setChecked(self.open_mode == "single")
        act_open.triggered.connect(self._toggle_open_mode)

        act_tray = menu.addAction("最小化到托盘")
        act_tray.setCheckable(True)
        act_tray.setChecked(self.minimize_to_tray)
        act_tray.triggered.connect(self._toggle_tray)

        menu.addSeparator()
        act_clear = menu.addAction("清空全部快捷方式")
        act_clear.triggered.connect(self._clear_all_links)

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

    def _toggle_theme_flip(self):
        """标题栏快捷按钮：在浅色 / 深色之间直接翻转。"""
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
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
        self.group_tag.pop(gid, None)
        self._persist_group_tag()
        groups = self.db.list_groups()
        self.current_group_id = groups[0]["id"] if groups else None
        self._restore_tag(self.current_group_id)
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
        for k in [k for k, v in self.group_tag.items() if v == tid]:
            self.group_tag.pop(k, None)
        self._persist_group_tag()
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
        new_target = target.text().strip() or row["target"]
        new_broken = int(icons.is_broken(row["kind"], new_target))
        self.db.update_link(
            row["id"],
            name=name.text().strip() or row["name"],
            target=new_target,
            args=args.text().strip(),
            workdir=workdir.text().strip(),
            note=note.text().strip(),
            broken=new_broken,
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

    # ------------------------------------------------- 分组 / 标签拖拽排序
    def _group_before_id(self, pos):
        """横条按左右半区：左半区归到命中分组之前，右半区归到下一个分组之前；末尾返回 None。"""
        idx = self.group_bar.tabAt(pos)
        count = self.group_bar.count()
        if idx < 0:
            return None
        gid = self.group_bar.tabData(idx)
        if idx + 1 >= count:
            return None
        rect = self.group_bar.tabRect(idx)
        if pos.x() > rect.center().x():
            return self.group_bar.tabData(idx + 1)
        return gid

    def _accept_group_reorder(self, obj, event):
        drag_id = bytes(event.mimeData().data(GROUP_MIME)).decode()
        before_id = self._group_before_id(event.position().toPoint())
        self._reorder_group(int(drag_id), before_id)

    def _reorder_group(self, drag_id: int, before_id):
        ids = [g["id"] for g in self.db.list_groups()]
        if drag_id not in ids:
            return
        ids.remove(drag_id)
        if before_id is None:
            ids.append(drag_id)
        else:
            before_id = int(before_id)
            ids.insert(ids.index(before_id), drag_id) if before_id in ids else ids.append(drag_id)
        self.db.reorder_groups(ids)
        self.refresh_groups()

    def _tag_before_id(self, pos):
        """竖栏按上下半区：上半区归到命中标签之前，下半区归到下一个标签之前；末尾返回 None。"""
        item = self.tag_list.itemAt(pos)
        if item is None:
            return None
        tid = item.data(Qt.UserRole)
        if tid is None:  # 固定「全部」项，不作为排序落点
            return None
        row = self.tag_list.row(item)
        if row + 1 >= self.tag_list.count():
            return None
        rect = self.tag_list.visualItemRect(item)
        if pos.y() > rect.center().y():
            return self.tag_list.item(row + 1).data(Qt.UserRole)
        return tid

    def _accept_tag_reorder(self, obj, event):
        drag_id = bytes(event.mimeData().data(TAG_MIME)).decode()
        before_id = self._tag_before_id(event.position().toPoint())
        self._reorder_tag(int(drag_id), before_id)

    def _reorder_tag(self, drag_id: int, before_id):
        if self.current_group_id is None:
            return
        ids = [t["id"] for t in self.db.list_tags(self.current_group_id)]
        if drag_id not in ids:
            return
        ids.remove(drag_id)
        if before_id is None:
            ids.append(drag_id)
        else:
            before_id = int(before_id)
            ids.insert(ids.index(before_id), drag_id) if before_id in ids else ids.append(drag_id)
        self.db.reorder_tags(self.current_group_id, ids)
        self.refresh_tags()

    def _move(self, row, gid: int):
        self.db.move_link(row["id"], gid)
        self.current_group_id = gid
        self._restore_tag(gid)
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
