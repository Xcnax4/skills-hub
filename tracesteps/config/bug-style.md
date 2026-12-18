# 缺陷习惯配置模板 (Bug Style Template)

> 此文件定义了「按我的习惯写 bug 单」的风格约定。
> 首次使用 TraceSteps 模式 B 时，如果此文件为空或未配置，你可以直接把平时写的 1~2 份历史缺陷单贴给 Claude，让它为你自动提炼并填入本文件。

## 总体要求 (General)
- **语言**：正文建议统一使用英文（便于跨国团队流转与系统检索）。
- **Summary / 标题**：一句话概括，格式为 `触发条件 + 故障现象`。
- **正文三段式结构**（顺序严格固定）：
  1. **`Reproducible Steps:`** (复现步骤)
  2. **`Actual Result`** (实际结果)
  3. **`Expected Result`** (预期结果)
  *(注：实际结果置于预期结果之前)*

## 复现步骤规范 (Reproducible Steps Guidelines)
- **编号与动词**：使用数字编号（1. 2. 3. ...），动词使用标准祈使句（如 `Click ...`, `Open ...`, `Run command ...`）。
- **环境信息内嵌**：版本号与环境信息推荐写在第 1 步之内，避免臃肿单独列块。
  - *示例*：`1. On Product v3.2 (env: staging)>Open a sample document`
- **关键操作强调**：关键动作或特定数值请使用加粗标记。
  - *示例*：`Click the **Apply** button`, `Change angle to **-15**`
- **分支/子级操作**：使用 `> ` 缩进作为所属步骤的连带动作。
- **复现避坑提示**：若操作容易漏掉触发点，在括号内给出明确提示。
  - *示例*：`(Please click rather than hover, otherwise it won't repro)`

## 实际与预期结果规范 (Actual & Expected Guidelines)
- **Actual Result**：按编号列出，并通过引用步骤号精准定位现象（如 `In Step 4 > The button disappears`）。若有截图，置于对应条目下方。
- **Expected Result**：先用一句话给出宏观行为级收口（如 `The UI should be stable while operating`），随后列出与正常对照行为完全一致的预期细项。

## 严重性口径 (Severity)
- 遵循团队标准 Priority 口径（如 1. Blocker / 2. Critical / 3. Major / 4. Minor）。
