# auto-cad-sheetsetlistjourney-view

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/Python-3.11%2B-brightgreen.svg)](https://www.python.org/)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-lightgrey.svg)]()

> **工业级 Windows 复杂桌面应用 UI 自动化标杆工程**  
> 驱动 AutoCAD 完成图纸集（Sheet Set Manager, SSM）全生命周期与命名视图（View Manager）的端到端自动化旅程，集成双重拖拽算法与跨会话持久化严密校验。

---

## 项目亮点 (Key Highlights)

- **四通道协同驱动架构 (4-Channel Engine)**：针对 Windows 传统 C++ / MFC / WPF / 自绘画布 / Web 混合型顽固桌面应用，融合 UIA 结构遍历、Win32 物理级消息穿透、计算机视觉像素扫描与命令行通道。
- **双重重排算法实现**：
  - **嵌套拖拽**：精确落点于子集中心行，实现图纸从根层向层级子集（Subset）的树结构归属重排。
  - **兄弟节点同级换位**：利用目标节点顶部边缘偏移量精确实现同级顺序洗牌，并引入碰撞检测确保状态发生实质改变。
- **8 视图规则引擎**：参数化批量建立命名视图，强制执行 `Current display` 与 `Define window` 两种类型各 $\ge 2$ 且**数量随机不等分**的业务约束，带视口锁定自适应回退。
- **闭环持久化断言**：全树有序结构状态机捕获 $\to$ 安全关闭图纸集 $\to$ 延迟重新加载 $\to$ 全树有序结构逐项比对 + 视图分类变更验证。
- **16 坑工程避坑指南**：完整记录并解决了窗口句柄污染、UIA 虚假成功、树虚拟化幽灵边界、UIA 同构节点歧义等 Windows 桌面自动化经典陷阱。

---

## 系统架构 (Architecture)

```text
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

### 四通道分工机制

| 通道 | 核心技术 | 适用场景 | 解决的典型问题 |
|---|---|---|---|
| **通道 1: UIA** | `uiautomation` | 标准对话框、树状控件、编辑框 | 属性读取、`Expand()` 后台免聚焦展开、状态断言 |
| **通道 2: Win32** | `ctypes` (`user32.dll`) | 鼠标事件、主窗口定位、物理穿透 | 30 步插值拟真平滑拖拽（防瞬间位移被吞）、`AfxMDIFrame` 窗口句柄精准提取 |
| **通道 3: 像素视觉** | `Pillow` (`ImageGrab`) | 非 UIA 控件自绘元素 | SSM 竖排 Tab 条为画布旋转文本，通过亮度波峰扫描自适应计算点击中心 |
| **通道 4: 命令行** | `SendKeys` | 绘图引擎核心命令交互 | `FILEDIA=0` 将文件弹窗降维为命令行输入，绕过异步弹窗陷阱 |

---

## 快速上手 (Getting Started)

### 1. 环境准备

- Windows 10 / 11
- 已安装 AutoCAD (支持 2021 ~ 2027+，推荐英文版界面)
- Python 3.11+

```bash
git clone https://github.com/<your-username>/auto-cad-sheetsetlistjourney-view.git
cd auto-cad-sheetsetlistjourney-view

# 安装轻量依赖
pip install -r requirements.txt
```

### 2. 执行测试

```bash
# 1. 快速验证单模板 (推荐首跑)
python scripts/run_journey.py --templates "Architectural" --sheets 5 --views 8

# 2. 验证空白模板特例 (无预设子集，验证 DWT 自动解析与根层同级重排)
python scripts/run_journey.py --templates "New Sheet Set" --sheets 3 --views 5

# 3. 全量测试所有动态发现的模板
python scripts/run_journey.py
```

执行期间脚本会自动拉起或挂接 AutoCAD 并全屏前台运行，运行完毕后在控制台打印测试总结，并在 `%LOCALAPPDATA%/autocad-sheetset-journey/scratch/journey_report.json` 输出运行日志报告。

---

## 核心技术点与实现细节

### 1. 拟真平滑拖拽实现 (`win32_mouse_drag`)
传统桌面自绘树控件对瞬间坐标移动不响应（会被识别为没有移动的单击事件），且直接调用 UIA DragDrop 接口常遇到 COM 错误。本项目采用 30 步插值物理移动：
```python
user32.SetCursorPos(int(x1), int(y1))
time.sleep(0.1)
user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
time.sleep(down_dwell_s) # 停顿确认进入拖拽状态
for i in range(1, steps + 1):
    nx = int(x1 + (x2 - x1) * i / steps)
    ny = int(y1 + (y2 - y1) * i / steps)
    user32.SetCursorPos(nx, ny)
    time.sleep(step_delay_s)
time.sleep(up_dwell_s)   # 释放前悬停确保落点确认
user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
```

### 2. 上下文菜单探针解决 UIA 节点同构歧义 (`_is_real_leaf_via_context_menu`)
在 SSM 树中，**空子集（Empty Subset）** 与 **真实图纸（Sheet Leaf）** 的 UIA 属性完全同构：`ExpandCollapseState` 均为 `LeafNode (3)`，Class 与 ControlType 完全一致。
项目通过发送右键激发菜单探针：
- 真图纸菜单中必定出现 `"Open"` 命令；
- 空子集菜单中为 `"Rename Subset..."`。  
以此在自动化层面实现了 100% 可靠的结构区分。

### 3. Start 选项卡零文档状态开图 (`new_drawing`)
AutoCAD 刚启动处于 Start 选项卡时，**绘图引擎未加载，命令行控件完全不存在**。直接发送按键会被 Start 选项卡的 Web 容器丢弃，若盲点坐标误触大 A 应用菜单会弹起全屏模态遮罩。
项目通过：
1. 双重 Escape 清除潜在悬浮菜单；
2. 寻址 QAT 真实控件 `AcQATNew_RibbonItemControl` 派发移动点击；
3. 检查画布 Pane `59648`（大小 $>100\times 100$）且标题脱离 `[Start]` 状态作为严格就绪判据。

---

## 避坑指南速查表 (The 16-Pitfall Handbook)

详细技术背景与复现原因见 [`SKILL.md`](SKILL.md)。

| # | 陷阱现象 | 工业级工程解法 |
|---|---|---|
| 1 | UIA 操作报告成功但界面未响应 | 换用 `explicit_click` 进行物理光标移动 + 点击穿透 |
| 2 | 树节点拖拽后所有旧句柄失效 | 每次拖拽前后必须全量重新走树重建节点映射 |
| 3 | 树虚拟化行报告 `(0,0,0,0)` 边界 | 调用 `ScrollIntoView` 强制将不可见节点滚动回视口 |
| 4 | `GetChildren()` 偶发混入滚动条 | 严格按 `TreeItemControl` 控件类型过滤 |
| 5 | 空子集与真图纸在 UIA 中同构 | 上下文菜单探针：通过右键菜单是否含 `"Open"` 区分 |
| 6 | 冷拖拽不触发顺序变更 | 拖拽前必须先发送显式单击选中目标节点 |
| 7 | 瞬时拖拽被应用当作普通单击 | 采用 Win32 30 步插值模拟人手平滑拖拽（总耗时 ~1.5s） |
| 8 | 快捷键或按键发送落空 | 先置前激活主窗口，并为命令行编辑框直接设置 UIA 焦点 |
| 9 | 子对话框在桌面根节点搜不到 | 三层穿透：桌面根 / MDI 框架 / 内部 Pane 联合搜索 |
| 10 | 重新打开后 UIA 显示名缓存滞后 | 断言校验以实际物理文件路径和全树有序层级为准 |
| 11 | 通用弹窗选择 No 引发破坏性二级确认 | 对话框关闭优先级严格按照 `OK > Close > Cancel > No` |
| 12 | 选项卡为画布自绘旋转文字 | 计算机视觉像素扫描，亮度波峰聚类自适应定位 |
| 13 | Start 页无命令行且有遮罩风险 | `AfxMDIFrame` 识别 + QAT 控件点击 + 画布 `59648` 严格判据 |
| 14 | 空白模板加图纸缺失 DWT 路径 | 递归扫描 `UserDataCache/*/Template/SheetSets` 自动匹配绑定 |
| 15 | 同级换位多次移动碰巧还原初始顺序 | 跟踪 `initial_order`，断言最终顺序产生实质位移 |
| 16 | 根层视图向上拖拽越界 | 仅对有效子分类视图或存在兄弟分类的视图执行重排 |

---

## 贡献与反馈 (Contributing)

欢迎提交 Issue 与 PR 扩充更多模板或自动化功能！

## 开源协议 (License)

本项目遵循 [MIT License](LICENSE) 开源。
