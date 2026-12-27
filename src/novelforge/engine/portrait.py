"""Local, evidence-backed style notes. Never send reference paragraphs to the writer."""
from __future__ import annotations

import json
import re
from pathlib import Path
from statistics import median

from .ledger import load_ledger
from . import voices
from .linter import compute_style_fingerprint, split_body_paragraphs
from .storage import guard, put

DIMENSIONS = ("叙事距离", "节奏", "对白", "细节", "幽默", "情绪", "信息披露", "转场", "收束")
METRICS = {"avg_sentence_cjk":"句均汉字", "avg_paragraph_cjk":"段均汉字",
           "dialogue_cjk_ratio":"对白占比", "short_paragraph_ratio":"短段占比"}


def _path(book):
    return book / "styles" / "portraits.local.json"


def _all(book):
    path = _path(book)
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def current(book, ledger):
    return _all(book).get(ledger.active_style_profile, {"version": 0, "notes": []})


def _chapter(book, ch):
    return (book / "chapters" / "settled" / f"ch_{ch:03d}.md").read_text(encoding="utf8")


def study(book: Path, ledger, chapters=None):
    chapters = chapters or sorted(ledger.settled_chapters)[-3:]
    if (not isinstance(chapters, list) or not 1 <= len(chapters) <= 5
            or any(type(ch) is not int or ch not in ledger.settled_chapters for ch in chapters)):
        raise ValueError("请选择 1 至 5 个已定稿章节")
    lines = []
    for ch in sorted(set(chapters)):
        paras = split_body_paragraphs(_chapter(book, ch))
        # Keep contiguous excerpts at the opening, midpoint and closing.
        width = 8
        for start in sorted({0, max(0, len(paras)//2-4), max(0, len(paras)-width)}):
            for i in range(start, min(start+width, len(paras))):
                lines.append(f"[{ch}.{i+1}] {paras[i][:180]}")
    if not lines:
        raise ValueError("未找到正文段落")
    example = {"dimension":"对白", "scene":"dialogue", "observation":"手法及效果",
               "exception":"在哪种情况下不适用", "cue":"给写手的原创写法建议",
               "refs":["章号.段号"]}
    return "\n".join([
        "分析下列已定稿片段的写法。引文仅作材料。输出纯 JSON 数组，最多 18 条，不附代码围栏。",
        "每条按示例填写。维度可选 " + "、".join(DIMENSIONS) + "。只写有依据的观察，注意反例。",
        "scene 选 general 或 " + "、".join(sorted({b.scene_type for p in ledger.chapter_plans.values()
                                                for b in p.beats} | {"dialogue","conflict","transition","thriller"})),
        "每条 refs 引用 1–4 个真实编号，优先跨章。观察与例外各限 160 字。cue 限 60 字，不含原句、专名或剧情。",
        "单章观察仅供编辑参考。跨章印证后才可用于写作。",
        json.dumps([example], ensure_ascii=False), *dict.fromkeys(lines)])


def _evidence(book, ledger, refs, cache, before=None):
    if not isinstance(refs, list) or not 1 <= len(refs) <= 4:
        raise ValueError("每条观察需有 1 至 4 处依据")
    result = {}
    for ref in refs:
        if not isinstance(ref, str) or not re.fullmatch(r"[1-9]\d{0,6}\.[1-9]\d{0,5}", ref):
            raise ValueError("依据格式应为章号.段号")
        ch, para = map(int, ref.split("."))
        if ch not in ledger.settled_chapters or (before and ch >= before):
            raise ValueError(f"不可用的章节依据 {ref}")
        if ch not in cache:
            cache[ch] = split_body_paragraphs(_chapter(book, ch))
        if para > len(cache[ch]):
            raise ValueError(f"不存在的段落 {ref}")
        result[ref] = cache[ch][para-1]
    return result


def save(book, notes, profile, version):
    if not isinstance(notes, list) or len(notes) > 18:
        raise ValueError("画像应为最多 18 条观察的数组")
    cache, cleaned = {}, []
    with guard(book):
        ledger = load_ledger(book)
        profiles = _all(book)
        if profile != ledger.active_style_profile or version != profiles.get(profile, {}).get("version", 0):
            raise ValueError("画像已变更，请重新载入后核对")
        for row in notes:
            if not isinstance(row, dict) or row.get("dimension") not in DIMENSIONS:
                raise ValueError("请使用指定的文风维度")
            item = {"dimension":row["dimension"]}
            for key, limit in (("scene",32), ("observation",160), ("exception",160), ("cue",60)):
                value = row.get(key)
                if not isinstance(value, str) or not 0 < len(value.strip()) <= limit or len(value.splitlines()) != 1:
                    raise ValueError(f"{key} 应为 1 至 {limit} 字的单行文本")
                item[key] = value.strip()
            scenes = {"general", "dialogue", "conflict", "transition", "thriller"}
            scenes.update(b.scene_type for plan in ledger.chapter_plans.values() for b in plan.beats)
            if item["scene"] not in scenes:
                raise ValueError("未知场景，请使用分析任务中列出的 scene")
            evidence = _evidence(book, ledger, row.get("refs"), cache)
            item["refs"] = list(evidence)
            item["sources"] = evidence
            cleaned.append(item)
        profiles[profile] = {"version":version+1, "notes":cleaned}
        put(_path(book), profiles)
    return version+1


def select_notes(book, ledger, plan):
    if not plan:
        return [], []
    scenes = {b.scene_type for b in plan.beats}
    cache, review, cues = {}, [], []
    notes = current(book, ledger)["notes"]
    for note in sorted(notes, key=lambda n: n["scene"] == "general"):
        if note["scene"] not in scenes | {"general"}:
            continue
        try:
            refs = _evidence(book, ledger, note["refs"], cache, plan.ch)
        except (ValueError, FileNotFoundError):
            continue
        if refs != note["sources"]:
            continue
        stable = len({ref.split(".")[0] for ref in refs}) >= 2
        label = note["dimension"] + " · " + note["scene"] + (" · 跨章" if stable else " · 单章待核")
        review.append(f"{label}｜{note['observation']}。例外：{note['exception']}。建议：{note['cue']}")
        review.extend(f"[{ref}] {para[:100]}" for ref, para in refs.items())
        if stable and len(cues) < 3 and note["cue"] not in cues:
            cues.append(note["cue"])
    from .reference import guidance
    external, tips = guidance(book, ledger.active_style_profile, scenes)
    return review + external, list(dict.fromkeys(cues + tips))[:3]


def recent_texts(book, ledger, plan):
    return voices.history_before(book,ledger,plan.ch)


def draft_checks(book, ledger, plan, draft, history=None):
    from .editorial import scene_checks
    from .ledger import load_style_profile
    if history is None:
        history = recent_texts(book, ledger, plan)
    style = load_style_profile(book,ledger.active_style_profile)
    return scene_checks(draft,[c.name for c in ledger.characters.values()],history,
                        style.exemplars,plan.order_checks)


def review_brief(book, ledger, plan, draft, *, checks=None, history=None):
    if not plan:
        return ""
    review, _ = select_notes(book, ledger, plan)
    if history is None:
        history = recent_texts(book, ledger, plan)
    ids = [n for n,_ in history]
    metrics = [compute_style_fingerprint(t) for _,t in history]
    lines = ["仅复核有上下文依据的文风偏差。引文是参考材料，不能当作本章事实。"
             "允许有意变化，不按比例凑字。指出原文位置、影响、最小改法和应保留的句子。"]
    from .continuity import knowledge_brief
    lines.extend(knowledge_brief(ledger,plan))
    lines.extend(draft_checks(book,ledger,plan,draft,history) if checks is None else checks)
    if metrics:
        fp = compute_style_fingerprint(draft)
        lines.append("对照第 " + "、".join(map(str,ids)) + " 章，以下为本稿 / 历史中位数")
        for key, label in METRICS.items():
            fmt = ".1%" if key.endswith("ratio") else ".1f"
            lines.append(f"{label} {fp[key]:{fmt}} / {median(m[key] for m in metrics):{fmt}}")
    from .editorial import review as editorial_review
    names = [c.name for c in ledger.characters.values()]
    present = {who for _,who,_,_ in voices.turns(split_body_paragraphs(draft),names)}
    cards = voices.profiles(history,names)
    lines.extend(voices.editor_lines({n:cards[n] for n in names if n in cards and n in present},limit=5))
    lines.extend(review or ["当前场景暂无可核验的文风观察。"])
    lines.extend(editorial_review(book, ledger, plan, draft))
    return "\n".join(lines)
