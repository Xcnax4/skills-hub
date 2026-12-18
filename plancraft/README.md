# PlanCraft — 需求转手工测试计划 (Requirement to Manual Test Plan)

PlanCraft 是一个面向手工测试人员的日常测试设计与规划助手 Skill。输入一段需求说明（无论是全新功能开发，还是在既有成熟特性上修改选项/追加工作流），它通过多阶段人机对齐机制，产出结构严谨、打满三维覆盖标签、包含测试夹具矩阵与通用破坏性切面的高质量 Markdown 手工测试计划。

## 功能特性

1. **分阶段对齐机制**：对齐需求背景 → 划分测试区域 → 展开组合测试点并打标 → 完整输出。每一步停下来等待人工审核确认，杜绝 AI 孤立自嗨与主观脑补。
2. **两类业务演进支持**：
   - **全新特性 (Greenfield Feature)**：从零系统化规划功能与边界。
   - **增量演进与选项增强 (Feature Delta / Option Enhancement)**：针对已有历史基线的特性，强制规划旧基线零破坏回归（Non-regression）、选项交叉组合及历史缺陷回测。
3. **真实用户组合操作流 (Workflow Chaining)**：拒绝干瘪的单点功能验证，紧密结合实际绘图与交互习惯（如直弧混绘、动态输入锁定、中途单点撤销、关联夹点拉伸修改等）。
4. **测试数据与夹具矩阵 (Test Data & Fixture Matrix)**：前置梳理执行用例所需的图纸与数据环境清单（D1, D2...），明确几何特征与准备成本。
5. **通用质量正交切面 (QA Heuristics Checklist)**：内置经典工程级检查切面——非默认坐标系 (UCS)、图纸空间视口跨空间绘制 (Layout/Mspace)、命令中途取消清理、单步撤销栈一致性 (`_U`/`REDO`)、多文档 (MDI) 上下文切换。
6. **提测冒烟子集 (BVT / 10-Min Smoke Pass)**：自动提炼 3~5 个主干核心 P0 用例，专供开发提测自把关或首轮冒烟快速拦截。
7. **强制三维标签与严格反幻觉**：每个测试点必须归入类型、优先级与覆盖状态三组标签；覆盖状态绝不编造（无口供一律标 `未知`），未明确逻辑列入待确认清单。
8. **受控本地归档**：计划输出完毕后主动询问是否保存至本地，确认后将 Markdown 计划输出到指定本地目录并返回完整绝对路径。

---

## 快速安装 (Installation)

### 方式 1：安装到个人 Skills 目录（全局生效，推荐）

将整个 `plancraft` 目录放置在你的 Claude Code 个人 skills 目录：

```bash
# Windows PowerShell
New-Item -ItemType Directory -Force "$HOME\.claude\skills\plancraft"
Copy-Item "SKILL.md" "$HOME\.claude\skills\plancraft\SKILL.md"
```

```bash
# macOS / Linux
mkdir -p ~/.claude/skills/plancraft
cp SKILL.md ~/.claude/skills/plancraft/SKILL.md
```

### 方式 2：放入项目仓库（仅该仓库内生效）

直接将目录放置于当前项目根目录的 `.claude/skills/plancraft/SKILL.md` 即可。

---

## 使用方法 (Usage)

在 Claude Code 会话中直接说出以下任意触发语：

- `/plancraft`
- `帮我根据这个需求做个测试计划`
- `需求转测试计划：<粘贴你的需求描述>`
- `去年测过这个 feature，今年改了一个 option / 加了个流，帮我出测试计划`

然后按照终端提示依次确认阶段 1（需求与变更对齐）、阶段 2（区域划分）、阶段 3（测试点与数据矩阵），最终得到完整的测试计划。在末尾提示保存时确认，即可自动归档到本地并获得完整文件路径。
