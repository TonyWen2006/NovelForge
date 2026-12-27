"""Web-UI Manual Bridge Prompt Assembler & 0-Token Book Deconstruction Chunker.

Generates ready-to-paste Markdown prompt packets for Gemini Web UI:
1. Chapter Creation Prompt (injects pruned state ledger, evidence tiers, item open/close state,
   active foreshadowings, cinematic beat transitions, and dynamic scene-matched style exemplars).
2. Surgical Patch Prompt (requests unique-anchor JSON patches for `nf patch`, preserving 85%+ prose).
3. Book Deconstruction Batch Prompts (splits `.txt` novels into 5-8 chapter batches for Layer A/B/B').
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..schemas.state import ChapterPlan, ForeshadowingStatus
from .ledger import load_ledger, load_style_profile
from .linter import LintReport, split_body_paragraphs

CHAPTER_SPLIT_RE = re.compile(
    r"(?m)^[ \t]*(?:第[零一二三四五六七八九十百千万0-9]+章[^\n]*)$"
)


def _load_previous_chapter_tail(project_dir: Path, prev_ch: int, tail_chars: int = 220) -> str:
    if prev_ch < 1:
        return "（本章为开篇第一章，无前章结尾）"
    settled_file = project_dir / "chapters" / "settled" / f"ch_{prev_ch:03d}.md"
    if not settled_file.exists():
        return f"（未找到第 {prev_ch} 章已定稿正文）"
    paras = split_body_paragraphs(settled_file.read_text(encoding="utf-8"), exclude_title_line=True)
    joined = "\n\n".join(paras)
    return joined[-tail_chars:] if len(joined) > tail_chars else joined


def assemble_chapter_prompt(project_dir: Path, ch: int) -> Path:
    """Assemble a zero-API-cost Gemini Web UI prompt file for chapter `ch`."""
    ledger = load_ledger(project_dir)
    if ch not in ledger.chapter_plans:
        raise KeyError(f"Chapter {ch} has no ChapterPlan in ledger.")

    plan: ChapterPlan = ledger.chapter_plans[ch]
    if plan.status == "stale":
        raise RuntimeError(
            f"Chapter {ch} plan is marked 'stale' due to an upstream outline change. "
            "Please update or regenerate the ChapterPlan before preparing the prompt."
        )

    orphaned = [
        f for f in ledger.foreshadowings.values() if f.status == ForeshadowingStatus.ORPHANED.value
    ]
    style = load_style_profile(project_dir, ledger.active_style_profile)
    prev_tail = _load_previous_chapter_tail(project_dir, ch - 1)

    prev_hook = ledger.recent_hook_types[-1]["hook_type"] if ledger.recent_hook_types else "无"
    era_line = "、".join(style.era_blacklist[:20]) if style.era_blacklist else "（无特定时代禁词）"
    banned_line = "、".join(style.banned_phrases[:20])

    # Format active characters & item states (NF-STATE-01)
    char_lines = [
        f"- **{c.name}**（{c.role} | 位置:{c.location or '未定'} | 状态:{c.condition}）：目标={c.goal or '无'}；持有资源={', '.join(c.resources) or '无'}"
        for c in ledger.characters.values()
    ] or ["- （暂无已登记角色状态）"]

    item_lines = [
        f"- **{it.name}** [`{it.item_id}`]：持有人={it.holder} | 位置={it.location} | **开合/锁状态={it.open_state}** | 状态={it.condition} {f'({it.notes})' if it.notes else ''}"
        for it in ledger.items.values()
    ] or ["- （暂无关键追踪道具）"]

    # Evidence tier reminders (NF-EVIDENCE-01)
    recent_evidence = sorted(ledger.evidence.values(), key=lambda e: e.chapter, reverse=True)[:8]
    ev_lines = [
        f"- [`{e.id}` | 可信度:**{e.level}** | 来源:{e.source}] {e.claim}"
        for e in recent_evidence
    ] or ["- （暂无历史证据条目）"]

    # Foreshadowing instructions for this chapter
    beat_f_ids = {fid for b in plan.beats for fid in b.foreshadowing_refs}
    f_lines: list[str] = []
    for fid in sorted(beat_f_ids):
        if fid in ledger.foreshadowings:
            f = ledger.foreshadowings[fid]
            f_lines.append(
                f"- **[本章关联伏笔 `{f.id}` | 当前状态:{f.status}]** 核心悬念：{f.question}（回收条件：{f.payoff_condition}）——注意：重复旧线索不算推进，必须提供新观察或影响角色行动！"
            )
    if orphaned:
        for of in orphaned:
            f_lines.append(
                f"- **[孤立伏笔提醒 `{of.id}`]**：因大纲变更处于 `orphaned`（{of.orphan_reason}），禁止按旧计划强行回收。"
            )
    if not f_lines:
        f_lines.append("- （本章无强制绑定伏笔）")

    # Beat sheet formatting
    beat_lines: list[str] = []
    primary_scene_type = "general"
    for b in sorted(plan.beats, key=lambda x: x.order):
        if primary_scene_type == "general" and b.scene_type != "general":
            primary_scene_type = b.scene_type
        f_tag = f" | 关联伏笔:{','.join(b.foreshadowing_refs)}" if b.foreshadowing_refs else ""
        p_tag = f" | 结构功能:{b.pattern_function_id}" if b.pattern_function_id else ""
        beat_lines.append(
            f"- **Beat {b.order}（约 {b.word_budget} 汉字 | 转场：`{b.transition_type}` | 地点：{b.location or '承接前场'}{f_tag}{p_tag}）**：\n"
            f"  {b.summary}"
        )

    exemplar_text = (
        style.exemplars.get(primary_scene_type)
        or next(iter(style.exemplars.values()), "（未配置原文范例，请严格遵循上方文风指南）")
    )

    detail_str = " / ".join(f"{k}:{v}%" for k, v in plan.detail_budget.items())

    prompt_md = f"""你现在是一名起点/番茄头部中文网文职业写手。请严格依据以下【NovelForge v2 创作数据包】撰写 **第 {plan.ch} 章《{plan.title}》** 正文。直接输出正文内容（首行写“第{plan.ch}章 {plan.title}”），不要任何开场白、章节总结或解释。

### 1. 本章确定性门禁红线（违反任一条即判定废稿）
- **精确字数区间（NF-LENGTH-01）**：纯汉字数（不含标点与标题）必须严格落在 **{plan.target_min_cjk} – {plan.target_max_cjk} 字** 之间。
- **去 AI 味与禁词（NF-CLICHE-01）**：严禁出现 `{banned_line}`；严禁替读者做抽象情绪总结，情绪必须转化为生理反应、具体动作或对话停顿；严禁夹杂任何英文单词（NF-LANG-01）。
- **时代与世界观防穿帮（NF-ERA-01）**：严禁出现以下违和现代词：`{era_line}`。
- **道具状态链与证据边界（NF-STATE-01 / NF-EVIDENCE-01）**：严格遵守下方登记的**道具开合/上锁/持有人状态**；隔着封闭空间只允许描写可感知的声音/震动，严禁透视；角色的推理必须区分“亲眼所见（witnessed）、登记记录（recorded）、他人口述（reported）与主观推测（hypothesis）”，不得把记录或口述直接当成既定事实！
- **电影感转场（拒绝“他从A走到了B”机械报幕）**：
  - `continuous_bridge`：仅在移动途中有关键对话、信息增量或情绪拉扯时实写；
  - `hard_cut`：严禁交代赶路过程，直接从新场景的第一个动作、声响或台词切入；
  - `time_skip`：空行后用一句具象时间/环境细节落地结果；
  - `hook_match_cut`：紧接上一幕结尾的物件、声音或疑问直接切入。
- **拒绝工具人打卡**：所有行为与伏笔触发必须符合角色当下的真实利益与风险权衡。

### 2. 上下文、状态账本与记忆锚点
- **上一章结尾原文衔接**：
```text
{prev_tail}
```
- **在场角色当前状态**：
{chr(10).join(char_lines)}
- **关键道具状态链（注意开合与位置！）**：
{chr(10).join(item_lines)}
- **已知证据与可信度边界**：
{chr(10).join(ev_lines)}
- **伏笔推进要求**：
{chr(10).join(f_lines)}

### 3. 本章目标、分镜节拍与节奏预算
- **本章核心剧情目标**：{plan.goal}
- **详略权重预算（合计100%）**：{detail_str}
- **预期情绪波形（-5..+5）**：章首 `{plan.emotion.get('start', 0)}` → 峰值 `{plan.emotion.get('peak', 2)}` → 章末 `{plan.emotion.get('end', 1)}`
- **章末钩子要求**：类型必须为 **`{plan.hook.get('type', 'question')}`**（上一章钩子为 `{prev_hook}`，严禁机械重复同一种收尾姿势！）—— {plan.hook.get('text', '')}

#### 分镜节拍（Beat Sheet）：
{chr(10).join(beat_lines)}

### 4. 动态加载文风指南（`{style.name}` v{style.version}）
{style.rules_markdown}

#### 同场景语感锚点范例（仅对齐句式呼吸与冷幽默语感，严禁照抄原书人物与事件）：
> {exemplar_text.replace(chr(10), chr(10) + "> ")}

现在，请直接开始撰写第 {plan.ch} 章正文：
"""
    out_path = project_dir / "prompts" / f"ch_{ch:03d}_create_prompt.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(prompt_md, encoding="utf-8")
    return out_path


def assemble_surgical_patch_prompt(
    manuscript_text: str,
    lint_report: LintReport,
    editorial_notes: list[str] | None = None,
    min_cjk: int = 2400,
    max_cjk: int = 2850,
) -> str:
    """Generate a Gemini Web UI Surgical Patch Prompt that outputs deterministic JSON unique-anchor patches."""
    issues_md: list[str] = []
    for err in lint_report.hard_errors:
        loc = f"（第 {err.paragraph_index} 段）" if err.paragraph_index else ""
        issues_md.append(f"- **[硬伤 {err.code}]**{loc}{err.message} | 原文片段：`{err.excerpt}`")
    for warn in lint_report.warnings:
        loc = f"（第 {warn.paragraph_index} 段）" if warn.paragraph_index else ""
        issues_md.append(f"- **[警告 {warn.code}]**{loc}{warn.message}")
    for note in editorial_notes or []:
        issues_md.append(f"- **[总编审稿意见]** {note}")

    delta_hint = "保持总汉字数基本不变"
    if lint_report.cjk_count < min_cjk:
        delta_hint = f"当前正文仅 {lint_report.cjk_count} 汉字，请通过局部细节扩写净增加约 {min_cjk - lint_report.cjk_count + 60} 汉字（目标区间 {min_cjk}–{max_cjk}）"
    elif lint_report.cjk_count > max_cjk:
        delta_hint = f"当前正文 {lint_report.cjk_count} 汉字超限，请通过删减冗余修饰净压缩约 {lint_report.cjk_count - max_cjk + 60} 汉字（目标区间 {min_cjk}–{max_cjk}）"

    return f"""你现在执行 **NovelForge v2 手术刀式局部精修（NF-PATCH-01）**。
严禁重写全文！必须保留原文 85% 以上的优秀句子与段落节奏，只针对下方列出的问题输出**精确唯一锚点替换 JSON 数组**。

### 1. 待修复问题清单
{chr(10).join(issues_md) if issues_md else "- （无代码硬伤，请按审稿要求微调）"}

### 2. 字数净增减预算（NF-LENGTH-01）
- {delta_hint}。
- 修复时严禁重新引入禁用 AI 套话、英文单词或时代穿帮词！

### 3. 输出格式要求（仅输出一个 ```json 代码块，供 `nf patch` 事务式应用）
- `anchor` 必须从下方【待修原稿】中**逐字原样复制**，且必须在全文中**有且仅有 1 次精确匹配**（严禁截断改写或两个 anchor 互相重叠）。
```json
[
  {{
    "op_id": "P-01",
    "anchor": "从原稿逐字复制的唯一原文片段",
    "replacement": "保持原有文风的局部替换文本",
    "reason": "修复原因简述"
  }}
]
```

---
### 【待修原稿】：
{manuscript_text}
"""


def split_book_for_web_deconstruction(
    book_txt_path: Path,
    output_dir: Path,
    chapters_per_batch: int = 5,
    max_batches: int = 6,
) -> list[Path]:
    """0-Token chunker that splits a `.txt` novel into 5-8 chapter web-UI deconstruction prompt files."""
    raw = book_txt_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    matches = list(CHAPTER_SPLIT_RE.finditer(raw))
    if not matches:
        raise ValueError(f"No standard Chinese chapter headers ('第X章') detected in {book_txt_path}")

    chapters: list[tuple[str, str]] = []
    for idx, m in enumerate(matches):
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw)
        title = m.group(0).strip()
        body = raw[start:end].strip()
        chapters.append((title, body))

    output_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []

    for b_idx in range(0, min(len(chapters), chapters_per_batch * max_batches), chapters_per_batch):
        batch = chapters[b_idx : b_idx + chapters_per_batch]
        ch_start = b_idx + 1
        ch_end = b_idx + len(batch)
        batch_text = "\n\n".join(body for _, body in batch)

        schema_example = {
            "batch_range": f"第{ch_start}章-第{ch_end}章",
            "layer_a_canon": {
                "worldview_and_rules_added": [
                    {
                        "name": "设定名",
                        "category": "世界观|力量体系|势力|物品",
                        "detail": "客观事实描述（严禁把角色主观猜测写成既定规则）",
                        "certainty": "witnessed|recorded|reported|hypothesis",
                        "first_appear_ch": ch_start,
                    }
                ],
                "characters_and_relations": [
                    {"name": "人物名", "role": "主角|配角|反派", "core_trait": "核心特征", "relation_changes": "关系变化"}
                ],
                "chapter_summaries": [{"ch": ch_start, "one_line_plot": "核心事件", "key_turn": "转折点"}],
            },
            "layer_b_structure": {
                "pacing_and_emotion_curve": [
                    {
                        "ch": ch_start,
                        "emotion_score": -2,
                        "emotion_label": "悬念",
                        "payoff_type": "无",
                        "detail_allocation": "详略估算",
                        "ending_hook": "章末钩子手法",
                    }
                ],
                "foreshadowing_events": [
                    {"id_hint": "F-线索代号", "action": "plant", "ch": ch_start, "content": "埋设或推进的新信息"}
                ],
                "reusable_beat_pattern": "脱敏后的通用叙事公式（严禁包含原书人名/地名/专有设定，供 B' 层抽取）",
            },
            "rolling_state_summary": "400字以内汇总主线进度与未闭合伏笔，供下一批次粘贴使用。",
        }

        prompt = (
            f"你是一位顶级中文网文总编兼结构分析师。请对下方【第 {ch_start}–{ch_end} 章原文】执行 A/B 层结构化拆书，"
            "严格输出 ```json 代码块，所有猜测性结论必须标明假设而非确定规则，且 `reusable_beat_pattern` 必须彻底脱敏去专有名词：\n\n"
            f"```json\n{json.dumps(schema_example, ensure_ascii=False, indent=2)}\n```\n\n"
            "【前情累计摘要】（第1批留空，第2批起粘贴上一批的 rolling_state_summary）：\n\n"
            f"【目标小说批次原文（第 {ch_start}–{ch_end} 章）】：\n\n{batch_text}\n"
        )
        out_file = output_dir / f"deconstruct_batch_{ch_start:03d}_{ch_end:03d}.md"
        out_file.write_text(prompt, encoding="utf-8")
        generated.append(out_file)

    return generated
