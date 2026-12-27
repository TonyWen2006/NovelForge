# NovelForge (v0.3.0 — Core Engine + Web Studio + Agent Skill)

**NovelForge** 是一个面向超长篇中文网络小说（兼容短中篇与全题材混合）的**确定性创作核心引擎 + 可视化 Web Studio 工作台 + Agent Skill（兼容 Antigravity 与 Codex）**。

## 核心特性（v0.1.0 – v0.3.0 已落地）

- **纯 Python 3.11 标准库实现（零第三方依赖、MIT 开源协议）**：无需 `pip install` 任何外部包，自带 `nf.cmd` / `python -m novelforge.cli` 共 25 个确定性子命令与内置 Web 可视化服务器。
- **Web Studio 可视化创作工作台（`nf serve`）**：六合一深色主题单页工作台，涵盖章节蓝图与一键复制 Gemini 创作包、道具/证据/伏笔状态账本、分阶段世界观与实时软警告冲突工单、`3+1` 副本分支卡片、0-Token 体检与手术刀补丁 Unified Diff 预览、SQLite FTS5 毫秒级全文检索。
- **零额外 API 消耗的网页端桥接闭环**：引擎自动裁剪上下文、道具状态链、证据分级、伏笔锚点与同场景文风范例，导出可直接粘贴到 **Gemini 网页端** 的创作、分支选项与局部精修数据包。
- **0 Token 代码体检器（`linter.py`）**：精确统计 CJK 汉字数（`U+3400..U+9FFF`）、AI 套话黑名单、时代穿帮词黑名单、中英混杂泄漏检测、段落密度与连续钩子重复预警，以及文风统计指纹扫描。
- **事务式唯一锚点局部补丁器（`patcher.py`）**：强制全文唯一精确匹配、防重叠校验、Unified Diff、定量段落保留率计算、自动快照备份与 `nf rollback` 一键回滚。
- **状态账本、软警告冲突工单与向前演进级联引擎（`ledger.py` + `conflict.py`）**：
  - 分阶段世界观（`early / mid / late`）非阻塞修改 + 反向引用与 FTS5 软警告 `ConflictTicket`（`list-conflicts` / `resolve-conflict`）；
  - 证据四级可信度（`witnessed / recorded / reported / hypothesis`）与道具开合/位置状态链；
  - 伏笔状态机（防重复线索伪推进）+ 中途改大纲级联失效（已定稿只读、下游未写分镜自动标 `stale`、上游受影响伏笔自动标 `orphaned`）。
- **多作者文风实验室（`style_lab.py`）**：单作者文风隔离、按维度槽位融合（严格限制 `<= 8` 条负向红线防约束退化与幻觉）、版本对比（`diff-style`）、无损回退（`rollback-style`）与人工改稿持续学习（`learn-edits`）。
- **结构化剧情分支协议与可插拔题材模块（`planner.py`）**：内置悬疑/修仙/无限流副本/职场/感情等可自由组合题材 Mixin，支持 `Project → Volume → Arc → Scene` 四级自主权切换与 `3+1` 差异化剧情选项（`propose-options` / `save-options` / `select-option`）。
- **中文分词增强的 SQLite FTS5 本地搜索引擎（`index.py`）** 与 **A / B / B′ 20 项拆书校验器（`validator.py`）**。

## 快速上手

```powershell
# 1. 运行完整回归测试套件（含 Phase 0 三轮真实产物 + HTTP Web Studio 回归校验）
python -m unittest discover -s tests -v

# 2. 一键初始化两部实战样例工程（《沈砚当铺》前3章定稿+第4章蓝图、《无配额之城》5章迁移大纲）
python scripts\bootstrap_demo_projects.py

# 3. 启动本地 Web Studio 可视化工作台（浏览器访问 http://127.0.0.1:8765）
.\nf.cmd serve --projects-root projects --port 8765

# 4. 查看 CLI 全部 25 个子命令
.\nf.cmd --help
```

## Agent Skill 挂载方式

- **Antigravity / Codex**：直接引用或复制 [`skills/novelforge/SKILL.md`](./skills/novelforge/SKILL.md) 到你的全局或工作区 `skills/` 目录即可激活。
