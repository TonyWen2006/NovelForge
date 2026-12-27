# NovelForge (v0.3.0 — Core Engine + Web Studio + Agent Skill)

**NovelForge** 是一个面向超长篇中文网络小说（兼容短中篇与全题材混合）的**确定性创作核心引擎 + 可视化 Web Studio 工作台 + Agent Skill（兼容 Antigravity 与 Codex）**。

## 本地改进版使用说明

1. 在根目录运行 `.\nf.cmd serve`。打开工作台，选择《沈砚当铺》第四章。前三章保留定稿，第四章为可修改的 A 路线示例。
2. 改选分支后，受影响的未定稿计划会失效。用「编辑分镜」更新目标、场景和章末钩子，再保存并生成。旧稿件和已复制到外部的提示词不会自动更新。
3. 用 `pov_id` 指定视角、`cast_ids` 补充在场人物。角色的 `known_evidence_ids` 记录已知证据，章计划的 `evidence_refs` 指定必带证据，`rule_refs` 指定生效规则。未设置视角的旧计划沿用宽松模式，建议先补齐。切换视角时自动隐藏前章原文，分镜中的自由文本仍需编辑检查。
4. 工作台核对证据和分镜后只复制 Markdown 给写手。旁边的 `.context.json` 供编辑查看。按章号体检时，近似表达与相似场景仅供复核。可在 `scene_signature` 填写 method、obstacle、result、cost，相邻历史窗口有两项相同会提示。刻意呼应可以保留。
5. 自动流程为实验性 Python 接口。人工结算仍由作者确认。定稿与账本提交中断时，下一次读取会检查恢复日志。索引可重建，请保留 state、chapters 和 outlines 的完整备份。

本地验证运行 `python -m unittest discover -s tests` 和 `python scripts/audit_snapshot.py`。后者使用演示书副本和模拟模型。真实文风效果需同一分镜多稿盲评，记录读者偏好、改稿量和有证据的连续性错误。

### 长篇证据召回

在伏笔的 plant 或 advance 事件中提供 `"evidence_refs": ["EV-01", "EV-02"]`。分镜关联该伏笔后，先保留章计划指定的证据，再按伏笔轮流召回角色已知的线索，最后用近期证据补足八条。手动指定超过八条时保留全部指定项。角色未获知全部关联证据时隐藏完整问题，避免从问题本身猜出秘密。工作台可核对每条伏笔实际召回的证据。

运行 `python scripts/long_run.py --chapters 100` 可在临时目录测试逐章生成提示、结算、索引和远期召回。使用合成正文，不调用模型，不能据此评价文风。

### 文风画像与审稿

在章节蓝图下展开「文风画像」，载入当前画像，选择本书 1–5 个定稿章节。生成分析任务后，先核对开头、中段、结尾的取样，再手动复制给审稿模型。任务含正文节选，工具本身不联网。返回的数组应由作者逐条核对，尤其检查 cue 没有剧情、专名或原句。保存会替换当前配置的全部观察，保留旧条目时请先合并数组。

- 每条观察包含维度、场景、写法、例外、建议和 1–4 个章号.段号引用。段号按去掉章名后的非空行计数。系统只核验引用存在及原文未变，语义是否成立由作者判断。
- 按章体检可复制「文风复核」给审稿模型，包含原文依据、最近五章以内的统计中位数和待审稿。统计仅用于对照。自动审稿也使用这些材料。
- 生成创作包时，仅使用匹配场景及通用观察中至少跨两章的建议，最多三条。原有文风指南和示例仍按既有配置生效。引用变化、未来章节或缺失来源会使对应观察停用。
- 画像和引用保存在书籍目录的 `styles/portraits.local.json`，按文风配置隔离，默认不进 Git。写手短提示会写入导出的 Markdown，分享前检查内容。画像从本书定稿取样，不能代表作者的全部作品。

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
