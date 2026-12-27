# NovelForge v2 (Phase 1 Core Engine + Web-UI Bridge + Agent Skill)

**NovelForge v2** 是一个面向超长篇中文网络小说（兼容短中篇与全题材混合）的**确定性创作核心引擎 + Agent Skill（兼容 Antigravity 与 Codex）**。

## 核心特性（Phase 1 已落地）

- **纯 Python 3.11 标准库实现（零第三方依赖、MIT 商业友好）**：开箱即用，自带 `nf.cmd` / `python -m novelforge.cli`。
- **零额外 API 消耗的网页端桥接闭环**：引擎自动裁剪上下文、道具状态链、证据分级、伏笔锚点与同场景文风范例，导出可直接粘贴到 **Gemini 网页端** 的创作与局部精修数据包。
- **0 Token 代码体检器（`linter.py`）**：精确统计 CJK 汉字数（`U+3400..U+9FFF`）、AI 套话黑名单、时代穿帮词黑名单、中英混杂泄漏检测、段落密度与连续钩子重复预警，以及文风统计指纹扫描。
- **事务式唯一锚点局部补丁器（`patcher.py`）**：强制全文唯一精确匹配、防重叠校验、Unified Diff、定量段落保留率计算、自动快照备份与 `nf rollback` 一键回滚。
- **状态账本与向前演进级联引擎（`ledger.py`）**：
  - 分阶段世界观（`early / mid / late`）与 `canon_locked / referenced_by` 冲突工单预留锚点；
  - 证据四级可信度（`witnessed / recorded / reported / hypothesis`）与道具开合/位置状态链；
  - 伏笔状态机（防重复线索伪推进）+ 中途改大纲级联失效（已定稿只读、下游未写分镜自动标 `stale`、上游受影响伏笔自动标 `orphaned` 支持改写用途或放弃）。
- **中文分词增强的 SQLite FTS5 本地搜索引擎（`index.py`）**：基于单字+双字切分的 BM25 毫秒级原文证据与伏笔检索。
- **A / B / B′ 三层隔离拆书契约与 20 项校验器（`validator.py`）**：彻底隔离源书事实库（A 层）与可复用通用叙事骨架（B′ 层），自动检测源书专名零泄漏。

## 快速上手

```powershell
# 1. 运行完整回归测试套件（含 Phase 0 三轮真实产物回归校验）
python -m unittest discover -s tests -v

# 2. 查看 CLI 全部子命令
.\nf.cmd --help
```

## Agent Skill 挂载方式

- **Antigravity / Codex**：直接引用或复制 [`skills/novelforge/SKILL.md`](./skills/novelforge/SKILL.md) 到你的全局或工作区 `skills/` 目录即可激活。
