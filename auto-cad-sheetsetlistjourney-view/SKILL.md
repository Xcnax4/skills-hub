---
name: auto-cad-sheetsetlistjourney-view
description: AutoCAD 图纸集全流程自动化旅程 (Sheet Set Manager & View Journey) — 从启动 AutoCAD 开始，逐个示例模板完整执行：新建图纸集向导 → 自动加图纸 → 拖入子集 (嵌套重排) → 兄弟节点同级换位重排 → 开图纸 → 批量建立命名视图 (不等分随机规则引擎) → 视图面板重排 → 关闭图纸集 → 重开 → 校验全树顺序与分类归属真实持久化。每一步的底层驱动机制与边界坑点记录在本文件与 scripts/ssm_lib.py 中。
---

# auto-cad-sheetsetlistjourney-view

一个独立的工业级 Windows 复杂桌面应用自动化工程与技能实现，驱动 AutoCAD 完整执行图纸集（Sheet Set Manager, SSM）与命名视图（View Manager）的全流程用户旅程，并对所有重排操作进行跨会话持久化严密校验。

- **核心脚本**：`scripts/run_journey.py`（编排器）+ `scripts/ssm_lib.py`（混合驱动库）
- **依赖环境**：Windows 10/11, AutoCAD, Python 3.11+, `uiautomation`, `Pillow`
- **定位**：自包含，零外部测试框架私有依赖，可直接作为 Claude Code / Agent Skill，也可直接作为独立自动化项目运行。

---

## 快速运行

```bash
# 安装依赖
pip install -r requirements.txt

# 运行全量模板测试 (5 图纸 / 8 视图默认规则)
python scripts/run_journey.py

# 快速验证单模板
python scripts/run_journey.py --templates "Architectural" --sheets 5 --views 8

# 空白模板特例 (无预设子集)
python scripts/run_journey.py --templates "New Sheet Set" --sheets 3 --views 5
```

---

## 底层机制：四通道混合驱动架构 (The 4-Channel Engine)

复杂的传统 Windows 桌面软件（MFC、自绘控件、WPF 与 Web 混合架构）往往无法通过单一技术实现稳定自动化。本项目采用了四通道协同驱动架构：

```
                ┌──────────────────────────────────────────────┐
                │             run_journey.py (编排层)           │
                └──────────────────────┬───────────────────────┘
                                       │
                                       ▼
                ┌──────────────────────────────────────────────┐
                │               ssm_lib.py (驱动引擎)          │
                └──────┬───────────────┼───────────────┬───────┘
                       │               │               │
        ┌──────────────┴──────┐ ┌──────┴──────┐ ┌──────┴──────┐
        ▼                     ▼ ▼             ▼ ▼             ▼
┌───────────────┐     ┌───────────────┐ ┌───────────────┐ ┌───────────────┐
│  通道 1: UIA   │     │ 通道 2: Win32 │ │ 通道 3: 像素  │ │ 通道 4: 命令行│
│ (UIAutomation)│     │  (ctypes API) │ │(Pillow Vision)│ │  (SendKeys)   │
└───────┬───────┘     └───────┬───────┘ └───────┬───────┘ └───────┬───────┘
        │ 标准控件遍历         │ 平滑拖拽模拟    │ 自绘Tab探测   │ 绕过文件对话框
        ▼                     ▼ ▼             ▼ ▼             ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                      AutoCAD Desktop Application Window                 │
└─────────────────────────────────────────────────────────────────────────┘
```

### 通道 1：UIA（Windows UI Automation）—— 结构遍历与属性读取
- 针对对话框、树状列表、标准按钮，通过 Windows UIA 节点树以 `Name`、`AutomationId`、`ControlType` 定位。
- 利用标准 Pattern 执行轻量化无鼠标交互：`ExpandCollapsePattern.Expand()`（后台免聚焦展开树）、`SelectionItemPattern.IsSelected`（状态验证）、`ValuePattern`（字段读回）。

### 通道 2：Win32 原生 API（ctypes 直调 user32）—— 物理拟真与窗口句柄
- **人手感平滑拖拽**：UIA 自身的 DragDrop 对未声明 UIA 拖拽接口的自绘树控件会抛出 COM 异常，且 AutoCAD 不识别瞬间位移。采用 Win32 `mouse_event` 与 `SetCursorPos` 进行 30 步插值平移（总时长 ~1.5s），确保树控件可靠识别位移事件。
- **物理点击穿透 (`explicit_click`)**：针对部分自绘标题栏或复合控件出现的“UIA 报告点击成功但控件未响应”，使用绝对坐标触发物理鼠标事件。
- **主框架识别**：通过窗口类名 `AfxMDIFrame` 筛选真实的 AutoCAD 主框架句柄，彻底排除后台 20 多个无名辅助窗口与启动闪屏。

### 通道 3：计算机视觉与像素扫描（Pillow ImageGrab）—— 针对非控件自绘元素
- SSM 面板边缘的三个竖排选项卡（Sheet List / Sheet Views / Model Views）是自绘画布文本，UIA 树中完全不存在对应节点。
- 引擎采用像素采样扫描边框，分析亮度波峰生成文字边界带，自适应计算点击中心点（`_find_ssm_tab_strip`）。

### 通道 4：命令行与键盘注入 —— 状态降维穿透
- 利用 `FILEDIA=0` 将文件选择对话框压缩为命令行提示，再通过 SendKeys 发送带引号的路径，彻底绕过 Windows 文件选择对话框的异步弹窗与路径转义陷阱。

---

## 自动化研究方法论 (Methodology)

1. **从人工真值出发**：通过实际操作或录屏量化手感时序（如拖拽必须持续 ~1.5s，点击后需停留 0.2s，位移必须大于行高）。
2. **控件地图与通道划分**：先遍历控件树，明确哪些在 UIA 中、哪些属性不可信（如自绘 ComboBox 读出乱码）、哪些不在树中，据此指派最优驱动通道。
3. **强制读回断言 (Oracle)**：坚决不信任“点击无报错”，每步操作必须有明确的状态核实（字段读回一致、选项卡处于 IsSelected、对话框确认关闭、树顺序发生改变）。
4. **可靠性阶梯演进**：遇到静默失效时，按照“Pattern 调用 → DoDefaultAction → explicit_click 物理点击 → SetFocus 键盘输入”逐步升级原语。
5. **持久化设计**：捕获操作后的**实际真实结果**，而非理论预测值，关闭重启后进行全量逐项对比。

---

## 16 个阶段实现档案

### 0. 启动 / 挂接 AutoCAD — `attach_or_launch()`
- **实现**：通过 `AfxMDIFrame` 类名锁定主窗口。存在则前台挂接；不存在则启动进程并等待主框架就绪。
- **避坑**：不能用 `EnumWindows[0]`，进程启动时创建的 20 多个隐藏窗口或 Splash 闪屏会导致抓错句柄。

### 1. 窗口激活与最大化 — `ensure_autocad_foreground()`
- **实现**：Win32 `ShowWindow(hwnd, 3)`（最大化）+ `SetForegroundWindow`。
- **避坑**：必须最大化，若以还原（Restore）小窗口运行，Ribbon 和 QAT 控件因响应式折叠无法被寻址。

### 2. 命令行定位 — `click_command_line()`
- **实现**：搜索 `AutomationId="local:AutoCompleteEdit_1"`，调用 `SetFocus()`。
- **避坑**：禁止坐标点击，SSM 悬浮详情面板的 UIA 边界经常与命令行重叠，像素点击会打在错误面板上。

### 3. Start 选项卡开图 — `new_drawing()`
- **实现**：在 Start 页时绘图引擎尚未加载，命令行不存在。通过 `_visible_click` 触发 QAT 上的真实控件 `AcQATNew_RibbonItemControl`（备选 `Ctrl+N`），并自动确认模板。
- **避坑**：禁止随意盲点左上角，若误触应用程序大 A 按钮，弹出的全屏遮罩会吞掉后续所有键盘和鼠标输入。

### 4. 唤出 SSM 面板
- **实现**：命令行输入 `SSM`。

### 5. 新建图纸集向导 — `open_wizard_to_example_page()` + `finish_wizard_for_template()`
- **实现**：输入 `NEWSHEETSET`，选定示例模板，输入落盘目录（输入后需连按两次 Enter：首次进入空目录，再次确认选择），输入随机名称与描述后 Finish。

### 6. 动态模板发现与依次选择 — `discover_templates()` + `click_template_by_name()`
- **实现**：从活的向导实例中遍历列表控件（aid 315）获取真实模板名，按名物理点击，并严格断言 `SelectionItemPattern.IsSelected`。
- **避坑**：通用选择点击常静默失效导致停留在默认项，必须显式重试并断言选中。

### 7. 发现 Subsets 结构 — `discover_subset_names()`
- **实现**：从 Sheet List 树中按当前运行的随机名匹配根节点，提取所有一级可展开子集。

### 8. 创建新图纸 — `create_new_sheet()`
- **实现**：右键根节点选择 "New Sheet..."，填入随机编号与标题（均必填，否则无法创建），读回字段值核对，提交并确认对话框关闭。
- **避坑**：针对空白模板，首次加图纸会提示选 DWT，引擎通过穿透扫描 `UserDataCache/*/Template/SheetSets` 自动寻址填充。

### 9. 面板 Tab 切换 — `switch_to_sheet_list()` / `switch_to_sheet_views()`
- **实现**：基于通道 3 像素亮带扫描定位物理坐标点击，等待目标 Pane 出现。

### 10. 嵌套重排 (拖入 Subset) — `drag_sheet_into_subset()`
- **实现**：先点击选中图纸，然后通过 `win32_mouse_drag` 拖拽到目标 Subset 行的**正中心**。
- **避坑**：必须落在目标行正中心；若落在目标行下半部，树控件会将其解析为“成为兄弟节点”而非“嵌套入子集”。

### 11. 同级重排 (兄弟节点换位) — `reorder_sheets_sibling()`
- **实现**：选取最多图纸的层级，拖拽图纸到目标兄弟行上方 4px（x=left+10, y=top-4）。
- **避坑**：拖拽成功后旧 UIA 句柄全部失效，每步移动必须重新走树；增加 `initial_order` 碰撞检测，防止随机换位碰巧还原初始顺序。

### 12. 打开图纸与创建视图 — `open_sheet_by_title()` + `create_views()`
- **实现**：双击图纸，`._PSPACE` 切换纸空间，调用 `VIEW` 打开视图管理器批量建图。
- **规则引擎**：8 视图（或自定义 N 视图），Current display 与 Define window 两种类型各 ≥2，且两者数量必须随机不等分。
- **避坑**：Define window 拾取遇到视口锁定时，自动降级回退到 Current display，防止流程挂死。

### 13. 保存图纸与视图面板重排 — `save_drawing()` + `reorder_random_views()`
- **实现**：`QSAVE`，切换至 Sheet Views 面板，点击 "View by Category"，将视图随机拖移到父分类上方或兄弟分类中。
- **避坑**：根层视图上方无更高节点，必须排除在“above parent”候选之外，防止拖出树有效区域。

### 14. 捕获 → 关闭 → 重开
- **实现**：全树有序结构抓取，右键根节点执行 "Close Sheet Set"，等待 5 秒后通过命令行 `FILEDIA=0 + OPENSHEETSET` 重新加载 `.dst`。
- **避坑**：UIA 根节点 Name 属性可能存在跨会话缓存滞后，校验一律以文件路径和内部树结构为准。

### 15. 持久化双重断言 — `verify_views_order()` + `verify_sheet_list_order()`
- **实现**：自动重新展开树；断言所有重排视图已移出原分类；断言图纸全树顺序、父子层级与关闭前 100% 逐项吻合。

### 16. 迭代清理 — `cleanup_template()`
- **实现**：清理弹窗，强制关闭图纸集，确保下一模板测试启动时树处于空载单根状态。

---

## 16 坑避坑指南速查表

| # | 现象与陷阱 | 工业级工程解法 |
|---|---|---|
| 1 | UIA 操作报告成功但 UI 无响应 | 换用 `explicit_click`（物理移动 + 点击穿透） |
| 2 | 树节点拖拽后所有旧句柄失效 | 每次拖拽前后必须全量重新走树 |
| 3 | 虚拟化行报告 (0,0,0,0) 幽灵边界 | `get_onscreen_rect`：先调用 ScrollIntoView 刷新矩形 |
| 4 | `GetChildren()` 偶发混入滚动条 | 严格通过 `TreeItemControl` 控件类型过滤 |
| 5 | 空子集与真图纸在 UIA 中属性同构 | 上下文菜单探针：真图纸必含有 "Open" 项 |
| 6 | 冷拖拽不触发顺序改变 | 必须先发送单击选中目标项，再发起拖拽 |
| 7 | 瞬间拖拽被应用当作单击 | Win32 30 步插值，平滑拖拽持续 1.5s 且按下后停留 0.2s |
| 8 | 快捷键或按键发送落空 | 先置前主窗口并为命令行直接设置 UIA 焦点 |
| 9 | 子对话框在桌面根下搜不到 | 三层穿透：桌面根 / MDI 框架 / 内部 Pane |
| 10 | 重新打开后 UIA 显示名缓存滞后 | 校验以实际 `.dst` 物理路径和树层级为准 |
| 11 | 通用弹窗选择 No 导致破坏性二级确认 | 按钮关闭优先级严格按照 OK > Close > Cancel > No |
| 12 | 选项卡为画布自绘旋转文字 | 计算机视觉像素扫描，亮带聚类计算中心点 |
| 13 | Start 选项卡无命令行 | `AfxMDIFrame` 识别 + QAT 控件点击 / Ctrl+N + 59648 画布判据 |
| 14 | 空白模板加图纸缺失 DWT 模板 | 穿透扫描 UserDataCache/*/Template/SheetSets 自动绑定 |
| 15 | 同级换位随机移动碰巧还原初始顺序 | 记录 `initial_order`，断言最终顺序产生实质变化 |
| 16 | 根层视图向上拖拽越界 | 仅对有效子分类视图或存在兄弟分类的视图执行重排 |
