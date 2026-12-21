# EStart · Windows 桌面快捷启动工具

PySide6 + SQLite3 实现的本地快捷启动器：把常用程序、文件夹、网址收进分组/标签，拖入即存，双击启动。不联网、不写注册表，数据库随程序目录走。

## 运行

### 源码方式（开发）

```bash
pip install -r source/requirements.txt
python source/src/app.py
```

- Python 3.10+，Windows 环境
- 无头自测：`python source/src/selftest.py`（数据层 CRUD / 判定校验）；UI 自测在 `source/tests/`（`ui_menu_test.py` 等，需 offscreen 环境）

### 打包产物（交付）

```powershell
powershell -ExecutionPolicy Bypass -File source\scripts\build.ps1
```

产物为单文件 `release\EStart.exe`（onefile / windowed），双击即用；首次运行在 exe 同级自动生成 `release\data\` 数据库。

## 目录结构（源码 / 产物分离）

```
EStart/
├─ .gitignore
├─ source/                    # 【源码区】开发与打包用，入库
│  ├─ src/                    # Python 源码
│  │  ├─ app.py               # 主窗口、网格、拖拽、右键菜单
│  │  ├─ database.py          # SQLite 数据层：groups / tags / links
│  │  ├─ icons.py             # .lnk 解析、exe/文件夹图标提取
│  │  ├─ launcher.py          # 按类型启动程序 / 文件夹 / 网址
│  │  ├─ theme.py             # 配色表（浅色 / 深色）
│  │  ├─ selftest.py          # 数据层无头自测
│  │  └─ capture_preview.py   # 开发用界面截图工具（不打包）
│  ├─ tests/                  # 无头 UI 自测（ui_group / menu / tag / resize）
│  ├─ scripts/
│  │  └─ build.ps1            # 打包脚本：source\src -> release\EStart.exe
│  ├─ assets/                 # 版本信息 + 界面预览图
│  │  ├─ version_info.txt
│  │  └─ preview*.png
│  ├─ docs/
│  └─ requirements.txt
├─ release/                   # 【产物区】打包输出，双击即用（不入库）
│  ├─ EStart.exe
│  └─ data/                   # 运行时数据库 estart.db（首启生成，不入库）
└─ （uTools 版插件已拆到独立仓库 UTools_plugins，本仓库仅桌面版源码）
```

> 产物区只认 `release/`；`source/` 为唯一源码目录。`source/build/`、`source/data/`、`source/assets/icons/` 为本地生成内容，已在 `.gitignore` 中排除。

## 首版已实现

- **主窗口**：搜索框、添加按钮、顶部分组横条、左侧标签竖栏、图标网格、状态栏；无边框自绘标题栏，四边 / 四角可拖拽缩放（受最小尺寸约束），标题栏拖动移动窗口
- **分组（场景）**：新建 / 重命名 / 删除 / 点击切换，重名拦截，条目数量提示，空分组占位提示
- **标签（场景内二级分类）**：每个分组下可建多个标签，标签内放对应快捷方式；「全部」固定页汇总；标签新建 / 重命名 / 删除、重名拦截，删标签后条目保留并归入未分组；可选悬停切换标签
- **条目类型**：程序 exe、文件夹、网址、系统功能项
- **拖拽添加**：把 `.lnk` 快捷方式 / `.exe` / 文件夹拖进窗口即可入库
  - 自动解析 `.lnk` 的目标路径、启动参数、备注、图标位置
  - 从 exe 提取真实图标并缓存到 `assets/icons/`
- **双击启动**：程序带参数拉起，文件夹 / 网址对应打开；启动次数 +1
- **右键菜单**：打开、重命名、移动到分组、复制到分组、移到标签、删除；悬浮项淡蓝高亮 + 强调文字色，分组 / 标签 / 齿轮 / 子菜单样式统一
- **搜索**：按名称 / 备注 / 目标路径关键字过滤
- **持久化**：分组、标签、条目、图标路径、备注、启动次数全部存入 SQLite

## 操作说明

| 操作 | 方式 |
| --- | --- |
| 添加程序/文件 | 拖入 `.lnk` / `.exe`，或点右上角「添加」，或在条目旁空白处右键 → 添加文件 |
| 添加文件夹 | 直接拖入文件夹，或空白处右键 → 添加文件夹 |
| 添加网址 | 空白处右键 → 添加网址，填名称 / 地址 / 备注（名称留空取域名）；也可走齿轮菜单 |
| 启动条目 | 双击图标 |
| 管理条目 | 右键图标：重命名 / 移动 / 复制 / 删除 |
| 拖拽移动 | 按住条目拖到顶部分组横条或左侧标签竖栏，松手即移动归属 |
| 管理分组 | 工具条「＋分组」新建；顶部分组横条右键：重命名 / 删除 |
| 管理标签 | 左侧标签竖栏右键：新建 / 重命名 / 删除标签；条目旁空白处右键 → 新建标签；右键条目 → 移到标签 |

## 已知限制

- 命令行（cmd）等个别系统图标取到的是深色低清原图，后续可换自定义图标
- 未做：失焦隐藏、图标大小切换、条目级全局快捷键注册（字段已预留）
- 单文件 exe 已打包到 `release\EStart.exe`；Inno Setup 安装包 / 绿色版 zip 尚未出

## 后续规划

1. 失焦隐藏、图标大小切换、条目级全局快捷键
2. 备份 / 恢复、首字母排序
3. Inno Setup 中文安装包 + 绿色版 zip（单文件 exe 已出）
