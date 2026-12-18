# TraceSteps — 提交手测建议与录屏转缺陷单 (TraceSteps)

TraceSteps 是一个专为测试人员打造的智能排查与缺陷草稿助手，支持两大常用工作流：

- **模式 A（Commit 转测试建议）**：粘贴一批脱敏的 commit hash 与提交信息，快速梳理改动影响面，给出按优先级排列的手工测试建议与模糊提交待问清单。
- **模式 B（录屏转缺陷单）**：输入一段 Bug 现场的录屏文件（GIF 或 MP4），自动抽帧还原操作轨迹，按照你个人的 Bug-logging 习惯生成编号复现步骤、缺陷草稿，执行缺陷真伪分析（排查是否 As-Designed / 网络服务背锅），给出团队路由与排查线索。

---

## 核心设计规范

1. **绝对客观与真实（反幻觉）**：仅记录画面中清晰可见的操作与界面反馈；画面之外的动作与未知环境严格标记为 `<待补充>`，绝不脑补虚假步骤。
2. **真伪分析与归因**：提单前主动排查已知问题，分析是否属于网络波动、服务端无响应或已知设计（As-Designed），避免提无效单。
3. **动态归属与排查线索**：结合知识检索推荐 Feature 模块与责任团队，并列出近期嫌疑 PR/提交，一切归属与分析均标明 `(建议)` 或 `(推测)`。
4. **受控归档**：分析完成后主动询问是否保存至本地，确认后将 Markdown 缺陷草稿及关键对比帧截图一并归档，并输出完整文件夹路径。

---

## 快速安装 (Installation)

### 依赖说明
模式 B 抽帧工具基于标准 Python 库运行，请确保本地 Python 环境已安装基础图像/视频处理库：
```bash
pip install pillow opencv-python
```

### 方式 1：安装到个人 Skills 目录（全局生效，推荐）

将整个 `tracesteps` 目录放置在你的 Claude Code 个人 skills 目录：

```bash
# Windows PowerShell
New-Item -ItemType Directory -Force "$HOME\.claude\skills\tracesteps"
Copy-Item -Recurse -Force "tracesteps\*" "$HOME\.claude\skills\tracesteps\"
```

```bash
# macOS / Linux
mkdir -p ~/.claude/skills/tracesteps
cp -r tracesteps/* ~/.claude/skills/tracesteps/
```

### 方式 2：放入项目仓库（仅该仓库内生效）

直接将本目录复制到当前项目根目录的 `.claude/skills/tracesteps/` 即可。

---

## 目录结构说明

```
tracesteps/
├── README.md               # 本使用指南
├── SKILL.md                # 核心 Skill 大纲、反幻觉与工作流规范
├── scripts/
│   └── extract_frames.py   # 录屏抽帧脚本（支持 GIF / MP4，纯通用算法）
└── config/
    ├── bug-style.md        # 个人 Bug 单写作习惯模板（首次使用可贴单自动生成）
    ├── routing.md          # 模块与团队路由表映射模板
    └── pr-sources.md       # 代码仓路径与排查源配置模板
```

---

## 使用方法 (Usage)

### 模式 A 触发：
直接粘贴提交记录：
> "TraceSteps A，帮我看看这几条提交要测什么：
> a1b2c3d Fix crash when attaching large image
> e4f5g6h Refactor layer dialog settings"

### 模式 B 触发：
直接提供录屏路径：
> "TraceSteps B，帮我看看这个录屏 C:\recordings\issue.gif，出个缺陷单"

根据终端给出的复现步骤与真伪分析核对现场；在最后提示询问保存时确认，即可自动将 Markdown 与提取好的关键截图归档到本地文件夹。
