"""Cross-chapter anti-repetition detector and automatic location/overdue callback recommender.

Solves Requirement 4 & Requirement 2:
1. Detects recycled descriptions / repeated 6-gram phrases / consecutive identical payoff tropes
   across the last N settled chapters ("读者觉得这一段之前是不是出现过").
2. Automatically detects when a planned chapter returns to a previously visited location or involves
   characters tied to dormant foreshadowings ("出新手村再回来触发之前铺垫过的剧情 / 感慨 Callback").
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..schemas.state import ChapterPlan, ForeshadowingStatus, ProjectLedger
from .index import search_project
from .linter import LintIssue, split_body_paragraphs

PURE_CJK_SEQ_RE = re.compile(r"[\u3400-\u9fff]{6,}")

COMMON_STOP_NGRAMS: frozenset[str] = frozenset(
    {
        "不知道为什么",
        "就在这个时候",
        "深吸了一口气",
        "看了一眼旁边",
        "并没有说什么",
    }
)


@dataclass
class CallbackSuggestion:
    callback_type: str  # "location_return" | "character_memory" | "overdue_foreshadowing"
    source_chapter: int
    ref_id: str
    trigger_reason: str
    historical_excerpt: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CrossChapterRepetitionReport:
    checked_against_chapters: list[int] = field(default_factory=list)
    repeated_phrases: list[dict[str, Any]] = field(default_factory=list)
    issues: list[LintIssue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "checked_against_chapters": self.checked_against_chapters,
            "repeated_phrases": self.repeated_phrases,
            "issues": [i.to_dict() for i in self.issues],
        }


def _extract_cjk_ngrams(text: str, n: int = 7) -> Counter[str]:
    counts: Counter[str] = Counter()
    for seq_match in PURE_CJK_SEQ_RE.finditer(text):
        chunk = seq_match.group(0)
        if len(chunk) < n:
            continue
        for i in range(len(chunk) - n + 1):
            gram = chunk[i : i + n]
            if gram not in COMMON_STOP_NGRAMS:
                counts[gram] += 1
    return counts


def check_cross_chapter_repetition(
    draft_text: str,
    project_dir: Path,
    current_ch: int | None = None,
    window_chapters: int = 5,
    ngram_size: int = 7,
    max_shared_phrases_warn: int = 3,
) -> CrossChapterRepetitionReport:
    """Compare a new draft against recent settled chapters to catch recycled phrasing & sensory clichés."""
    settled_dir = project_dir / "chapters" / "settled"
    paths = []
    for cf in settled_dir.glob("ch_*.md"):
        m = re.fullmatch(r"ch_(\d+)", cf.stem)
        if m and (current_ch is None or int(m[1]) < current_ch):
            paths.append((int(m[1]),cf))
    recent = [(n, f.read_text(encoding="utf8")) for n,f in sorted(paths)[-window_chapters:]]

    draft_paras = split_body_paragraphs(draft_text, exclude_title_line=True)
    draft_grams = _extract_cjk_ngrams("\n".join(draft_paras), n=ngram_size)

    # Also detect intra-draft heavy repetition of >=7-char CJK expressions (>=3 times in one chapter)
    issues: list[LintIssue] = []
    repeated_records: list[dict[str, Any]] = []

    for gram, cnt in draft_grams.most_common(10):
        if cnt >= 3:
            issues.append(
                LintIssue(
                    code="NF-REPEAT-INTRA",
                    severity="warning",
                    message=f"章内车轱辘话预警：7字短语「{gram}」在本章重复出现 {cnt} 次",
                    excerpt=gram,
                )
            )

    # Compare action clauses after normalizing quantities. Flag for review only.
    def clauses(text):
        for line in split_body_paragraphs(text):
            for phrase in re.split(r"[，。！？；：“”]", line):
                phrase = re.sub(r"[一二两三四五六七八九十几数0-9]+", "某", phrase)
                if 10 <= len(phrase) <= 55:
                    yield phrase

    current = list(clauses(draft_text))
    if current_ch and (project_dir / "state/ledger.json").exists():
        from .ledger import load_ledger
        plans = load_ledger(project_dir).chapter_plans
        if current_ch in plans:
            sig = plans[current_ch].scene_signature
            for n,_ in recent:
                if n not in plans:
                    continue
                old = plans[n].scene_signature
                shared = [k for k in ("method","obstacle","result","cost")
                          if sig.get(k) and sig[k] == old.get(k)]
                if len(shared) >= 2:
                    issues.append(LintIssue("NF-STRUCTURE","warning",
                        f"与第{n}章场景功能相近，核查重复项 " + "、".join(sig[k] for k in shared)))
    for hist_ch, hist_raw in recent:
        prior = list(clauses(hist_raw))
        similar = next(((x,y) for x in current for y in prior
                        if x != y and x[-5:] == y[-5:] and
                        SequenceMatcher(None,x,y).ratio() >= 0.72), None)
        if similar:
            issues.append(LintIssue("NF-NEAR", "warning",
                f"与第{hist_ch}章近似（数量已归一）「{similar[0]}」与「{similar[1]}」，核对是否有意呼应。"))
        def exchange(text):
            return bool(re.search(r"硬币[\s\S]{0,460}(?:册子|薄册|登记簿|副册)", text))
        if exchange(draft_text) and exchange(hist_raw):
            issues.append(LintIssue("NF-SCENE", "warning",
                f"与第{hist_ch}章都出现给钱后查册的线索，考虑换一种获取消息的方式。"))
        hist_grams = _extract_cjk_ngrams(
            "\n".join(split_body_paragraphs(hist_raw, exclude_title_line=True)),
            n=ngram_size,
        )
        shared = [g for g in draft_grams if g in hist_grams]
        # Deduplicate overlapping substrings by keeping non-overlapping representatives
        pruned_shared: list[str] = []
        for g in sorted(shared, key=lambda x: draft_grams[x] + hist_grams[x], reverse=True):
            if not any((g[:5] in p or p[:5] in g) for p in pruned_shared):
                pruned_shared.append(g)
            if len(pruned_shared) >= 10:
                break

        for phrase in pruned_shared[:5]:
            repeated_records.append(
                {
                    "phrase": phrase,
                    "previous_chapter": hist_ch,
                    "draft_occurrences": draft_grams[phrase],
                }
            )

        if len(pruned_shared) >= max_shared_phrases_warn:
            sample_str = "、".join(f"「{p}」" for p in pruned_shared[:4])
            issues.append(
                LintIssue(
                    code="NF-REPEAT-CROSS",
                    severity="warning",
                    message=(
                        f"跨章描写/桥段复读预警：与第 {hist_ch} 章存在 {len(pruned_shared)} 处高重合短语（如 {sample_str}），"
                        "建议变奏句式或更换动作细节，避免读者产生既视感"
                    ),
                    excerpt=sample_str,
                )
            )

    return CrossChapterRepetitionReport(
        checked_against_chapters=[ch for ch, _ in recent],
        repeated_phrases=repeated_records,
        issues=issues,
    )


def recommend_due_callbacks(
    project_dir: Path,
    ledger: ProjectLedger,
    plan: ChapterPlan,
    overdue_gap: int = 3,
    max_suggestions: int = 6,
) -> list[CallbackSuggestion]:
    """Recommend organic callbacks for returning locations and overdue unadvanced foreshadowings."""
    suggestions: list[CallbackSuggestion] = []
    explicit_f_refs = {fid for b in plan.beats for fid in b.foreshadowing_refs}

    # 1. Overdue active foreshadowings not yet bound to this chapter's beats
    open_statuses = {
        ForeshadowingStatus.PLANTED.value,
        ForeshadowingStatus.ADVANCING.value,
        ForeshadowingStatus.PARTIAL_PAYOFF.value,
    }
    for fid, f_entry in sorted(ledger.foreshadowings.items()):
        if f_entry.status not in open_statuses or fid in explicit_f_refs:
            continue
        last_touch_ch = max(
            [f_entry.plant_ch, f_entry.partial_payoff_ch or 0, *(int(a.get("ch", 0)) for a in f_entry.advances)]
        )
        gap = plan.ch - last_touch_ch - 1
        if gap >= overdue_gap:
            suggestions.append(
                CallbackSuggestion(
                    callback_type="overdue_foreshadowing",
                    source_chapter=last_touch_ch,
                    ref_id=fid,
                    trigger_reason=f"伏笔 {fid} 已连续 {gap} 章未记录推进，可在合适时机顺带呼应以防读者遗忘",
                    historical_excerpt=f"{f_entry.question}（上次触及：第 {last_touch_ch} 章）",
                )
            )

    # 2. Returning-location callbacks ("主角故地重游 / 出新手村再回来触发铺垫")
    beat_locations = [b.location.strip() for b in plan.beats if b.location and len(b.location.strip()) >= 2]
    seen_locs: set[str] = set()
    for loc in beat_locations:
        if loc in seen_locs or loc in {"本章主场景", "承接前场"}:
            continue
        seen_locs.add(loc)

        # Check timeline events at this location from >= 2 chapters ago
        for ev in ledger.timeline:
            if ev.location.strip() and ev.chapter <= plan.ch - 2 and (loc in ev.location or ev.location in loc):
                suggestions.append(
                    CallbackSuggestion(
                        callback_type="location_return",
                        source_chapter=ev.chapter,
                        ref_id=ev.event_id,
                        trigger_reason=f"场景重返呼应：主角时隔 {plan.ch - ev.chapter} 章重返「{loc}」，可触发物是人非或旧线索呼应",
                        historical_excerpt=ev.summary,
                    )
                )
                break
        else:
            # Fallback: search settled chapter paragraphs via FTS5 for early mentions (>= 2 chapters ago)
            hits = search_project(project_dir, loc, doc_type="chapter_para", limit=5)
            for hit in hits:
                if 0 < hit.chapter <= plan.ch - 2:
                    suggestions.append(
                        CallbackSuggestion(
                            callback_type="location_return",
                            source_chapter=hit.chapter,
                            ref_id=hit.ref_id,
                            trigger_reason=f"旧地记忆呼应：第 {hit.chapter} 章曾出现场景/线索「{loc}」，可自然带出主角心境变化或细节对比",
                            historical_excerpt=hit.snippet,
                        )
                    )
                    break

        if len(suggestions) >= max_suggestions:
            break

    return suggestions[:max_suggestions]
