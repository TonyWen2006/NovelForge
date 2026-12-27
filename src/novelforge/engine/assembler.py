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
from .storage import atomic, put
from .ledger import load_ledger, load_style_profile
from .linter import LintReport, split_body_paragraphs
from .repetition import recommend_due_callbacks
from .portrait import select_notes
from . import voices
from .continuity import known_before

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
    tail = []
    for para in reversed(paras):
        if tail and len("\n\n".join(tail)) + len(para) + 2 > tail_chars:
            break
        tail.insert(0, para)
    return "\n\n".join(tail)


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

    if ch in ledger.settled_chapters or ch != max(ledger.settled_chapters, default=0) + 1:
        raise RuntimeError("仅允许为下一未定稿章生成正式创作包")
    if ch > 1 and not (project_dir / "chapters/settled" / f"ch_{ch-1:03d}.md").exists():
        raise RuntimeError("缺少上一章定稿文件")
    style = load_style_profile(project_dir, ledger.active_style_profile)
    previous = ledger.chapter_plans.get(ch - 1)
    same_view = not plan.pov_id or (previous is not None and previous.pov_id == plan.pov_id)
    prev_tail = (_load_previous_chapter_tail(project_dir, ch - 1) if same_view or ch == 1
                 else "视角已切换或前章视角未知，仅从当前人物可知的事实起笔。")
    decision_lines = []
    for path in sorted((project_dir / "outlines/branch_proposals").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf8"))
        if data["target_chapter"] != ch:
            continue
        choice = next((o for o in data["options"] if o["option_id"] == data.get("selected_option_id")), None)
        if not choice:
            raise RuntimeError("请先选择剧情分支")
        decision_lines.append(f'{data["decision_id"]} / {choice["option_id"]} v{data.get("revision",0)} · '
                              f'{choice["core_conflict"]} {data.get("author_override_note","")}'.rstrip())
    pov = ledger.characters.get(plan.pov_id)
    if plan.pov_id and not pov:
        raise ValueError("未知视角人物")
    cast = set(plan.cast_ids)
    if pov:
        cast.add(pov.char_id)
    if cast - ledger.characters.keys():
        raise ValueError("未知在场角色")
    people = [c for c in ledger.characters.values() if c.last_updated_ch <= max(1,ch-1)
              and (c.char_id in cast or not cast)]
    char_lines = [f"{c.name} · {c.role} · {c.location} · {c.condition}" +
                  (f" · {c.core_trait} · {c.goal} · {', '.join(c.resources)}" if c == pov or not pov else "")
                  for c in people]
    if pov:
        char_lines.extend(f"{pov.name}对{c.name}的看法 · {pov.relations[c.char_id]}"
                          for c in people if c.char_id in pov.relations)
    holders = {c.name for c in people} | cast
    items = [it for it in ledger.items.values() if it.last_updated_ch <= max(1,ch-1)
             and (not cast or it.holder in holders)
             and (it.visible_to is None or (pov and (it.holder in {pov.name,pov.char_id}
                                                     or pov.char_id in it.visible_to)))]
    item_lines = [f"{it.name} · {it.holder} · {it.location} · {it.open_state} · {it.condition}" for it in items]
    known = known_before(ledger, pov, ch) if pov else set(ledger.evidence)
    eligible = {e.id:e for e in ledger.evidence.values() if e.chapter < ch and e.id in known}
    if set(plan.evidence_refs) - eligible.keys():
        raise ValueError("绑定证据尚不可见，检查知情人和时间")
    ids = list(dict.fromkeys(plan.evidence_refs))
    thread_ids = sorted({fid for b in plan.beats for fid in b.foreshadowing_refs})
    active = {fid: f for fid in thread_ids if (f := ledger.foreshadowings.get(fid))
              and f.status in {"planted", "advancing", "partial_payoff"} and f.plant_ch < ch}
    # Round-robin across threads so a long thread cannot crowd out the others.
    sources = {fid: [i for i in f.evidence_refs if i in eligible] for fid, f in active.items()}
    for offset in range(max(map(len, sources.values()), default=0)):
        for refs in sources.values():
            if offset < len(refs) and refs[offset] not in ids:
                ids.append(refs[offset])
        if len(ids) >= 8:
            break
    budget = max(8,len(set(plan.evidence_refs)))
    ids = ids[:budget]
    if len(ids) < budget:
        for e in sorted(eligible.values(), key=lambda e:-e.chapter):
            if e.id not in ids:
                ids.append(e.id)
                if len(ids) == budget:
                    break
    ev_lines = [f"{e.id} · 第{e.chapter}章 · {e.level} · {e.source} · {e.claim}" for e in map(eligible.get,ids)]
    knowledge = []
    for person in people:
        if person != pov and person.char_id in cast and ids:
            prior = known_before(ledger, person, ch)
            shared = [key for key in ids if key in prior]
            knowledge.append(f"{person.name} · 已登记知情 " + ("、".join(shared) or "无"))
    stages = ["early","mid","late"]
    rules = [r for r in ledger.canon_rules.values() if stages.index(r.stage)<=stages.index(ledger.current_stage)
             and (not plan.rule_refs or r.id in plan.rule_refs) and r.certainty != "hypothesis"]
    if set(plan.rule_refs) - {r.id for r in rules}:
        raise ValueError("规则不存在、尚未生效或仅为假说")
    rule_lines = [f"{r.id} · {r.summary}" for r in rules]
    f_lines = []
    for fid in thread_ids:
        if fid in active:
            f = active[fid]
            if set(f.evidence_refs).issubset(eligible):
                f_lines.append(f"{fid} · {f.question}")
        elif fid in ledger.planned_threads and ledger.planned_threads[fid]["plant_ch"] == ch:
            f_lines.append(f"{fid} · 本章新问题 · {ledger.planned_threads[fid]['question']}")
    callbacks = recommend_due_callbacks(project_dir, ledger, plan)
    preview = {"revision":ledger.revision, "pov":pov.name if pov else "未限定（旧版兼容）",
               "cast":[c.name for c in people], "evidence":ids,
               "rules":[r.id for r in rules], "decisions":decision_lines,
               "excluded_count":len(ledger.evidence)-len(ids),
               "editor_only":[cb.trigger_reason for cb in callbacks]}
    # Beat sheet formatting
    beat_lines: list[str] = []
    primary_scene_type = "general"
    for b in sorted(plan.beats, key=lambda x: x.order):
        if primary_scene_type == "general" and b.scene_type != "general":
            primary_scene_type = b.scene_type
        beat_lines.append(f"{b.location or '承接前场'}。{b.summary}")
    preview["beats"] = [b.to_dict() for b in sorted(plan.beats, key=lambda x: x.order)]
    preview["thread_evidence"] = {fid: [i for i in refs if i in ids] for fid, refs in sources.items()}
    preview["scene_signature"] = plan.scene_signature
    if plan.order_checks:
        preview["order_checks"] = plan.order_checks

    exemplar = style.exemplars.get(primary_scene_type, "")
    _, style_cues = select_notes(project_dir, ledger, plan)
    speech = []
    if cast:
        cards = voices.profiles(voices.history_before(project_dir,ledger,ch),
                                [c.name for c in ledger.characters.values()])
        speech = voices.writer_lines(cards,{c.name for c in people})
        if speech:
            preview["voice_cues"] = speech
    # Event summaries may include other characters' private knowledge.
    times = []
    if pov:
        for event in reversed(ledger.timeline):
            if (event.chapter == ch - 1 and event.accessibility == "public"
                    and event.evidence_level == "witnessed" and pov.char_id in event.participant_ids
                    and event.relative_time.strip() and event.location.strip()):
                times.append(event)
                if len(times) == 2:
                    break
        times.reverse()
    if times:
        preview["timeline"] = [t.event_id for t in times]
    sections = [
        (f"第{ch}章 {plan.title}", [f"请只写正文，首行保留章名。目标 {plan.target_min_cjk}–{plan.target_max_cjk} 汉字（不计章名、标点和阿拉伯数字）。",
                                  plan.goal, *decision_lines]),
        ("前章收束", [prev_tail]),
        ("前章亲历时地 · 时间相对前章，换日或入夜需交代过渡，不重演章尾",
         [f"{t.relative_time[:64]} · {t.location[:64]}" for t in times]),
        ("视角与在场人物" if cast else "人物背景（不代表在场）", char_lines),
        ("道具 · 封闭物只写可感知的信息", item_lines),
        ("生效规则", rule_lines),
        ("可用证据 · 区分亲见、记录、口述与猜测", ev_lines),
        ("在场人物 · 仅列本包证据，未登记的知情需交代来源", knowledge),
        ("因果顺序 · 允许换词，先有依据再行动", [f"{a.replace('|','或')} → {b.replace('|','或')}" for a,b in plan.order_checks]),
        ("未解问题 · 不提前揭底", f_lines),
        ("场景意图 · 让前一个选择引出后果，可合并场景，勿逐条复述", beat_lines),
        ("收束", [plan.hook.get("text","")]),
        ("语感", [style.rules_markdown, "写法提示不进入叙述或对白。人物先得到线索，才能据此行动。对白里各人有各人的打算。读者能从动作或答非所问中看出的意思，留给读者。"]),
        ("人物说话习惯 · 结合对方身份和当下目的取舍，不强加口头禅", speech),
        ("本章写法建议 · 按需取舍", style_cues),
        ("同场景参考 · 不复写内容", [exemplar] if exemplar else []),
        ("本书避免使用的时代错位词", ["、".join(style.era_blacklist)] if style.era_blacklist else []),
    ]
    prompt_md = "\n\n".join("### " + title + "\n" + "\n".join(lines) for title,lines in sections if lines)
    out_path = project_dir / "prompts" / f"ch_{ch:03d}_create_prompt.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    atomic(out_path, prompt_md.encode())
    put(out_path.with_suffix(".context.json"), preview)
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

    target = (min_cjk + max_cjk) // 2
    delta_hint = "保持总汉字数基本不变"
    if lint_report.cjk_count < min_cjk:
        delta_hint = f"当前正文仅 {lint_report.cjk_count} 汉字，请通过局部细节扩写净增加约 {target - lint_report.cjk_count} 汉字（目标区间 {min_cjk}–{max_cjk}）"
    elif lint_report.cjk_count > max_cjk:
        delta_hint = f"当前正文 {lint_report.cjk_count} 汉字超限，请通过删减冗余修饰净压缩约 {lint_report.cjk_count - target} 汉字（目标区间 {min_cjk}–{max_cjk}）"

    return f"""你现在执行 **NovelForge v2 手术刀式局部精修（NF-PATCH-01）**。
严禁重写全文！必须保留原文 85% 以上的优秀句子与段落节奏，只针对下方列出的问题输出**精确唯一锚点替换 JSON 数组**。

### 1. 待修复问题清单
{chr(10).join(issues_md) if issues_md else "- （无代码硬伤，请按审稿要求微调）"}

### 2. 字数净增减预算（NF-LENGTH-01）
- {delta_hint}。按所有替换后正文与原文的汉字数之差计算，替换掉的原字数须扣除。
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
