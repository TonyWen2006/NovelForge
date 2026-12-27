"""Deterministic 20-check validator for Layer A, Layer B, Layer B', and migrated original outlines.

Replicates and generalizes the 20 programmatic checks established in Phase 0 Round 3.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

VALID_LAYER_A_CATEGORIES = {"世界观", "力量体系", "势力", "物品", "规则"}
VALID_FOESHADOW_ACTIONS = {"plant", "advance", "payoff"}
VALID_EVIDENCE_LEVELS = {"witnessed", "recorded", "reported", "hypothesis"}
VALID_HOOK_TYPES = {"question", "decision", "consequence", "deadline", "reversal", "new_opportunity"}


@dataclass
class CheckItem:
    check_id: int
    name: str
    passed: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationSuiteReport:
    passed: bool
    total_checks: int
    passed_checks: int
    checks: list[CheckItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "total_checks": self.total_checks,
            "passed_checks": self.passed_checks,
            "checks": [c.to_dict() for c in self.checks],
        }


def _parse_batch_range(batch_range: str) -> tuple[int, int] | None:
    nums = [int(n) for n in re.findall(r"\d+", batch_range)]
    if len(nums) >= 2:
        return nums[0], nums[1]
    return None


def validate_ab_source_batch(ab_data: dict[str, Any]) -> list[CheckItem]:
    """Run checks 1..10 against a Layer A/B source deconstruction JSON."""
    results: list[CheckItem] = []

    # 1. Root keys
    expected_root = {"batch_range", "layer_a_canon", "layer_b_structure", "rolling_state_summary"}
    root_ok = expected_root.issubset(set(ab_data.keys()))
    results.append(CheckItem(1, "根对象键集合", root_ok, f"keys={sorted(ab_data.keys())}"))

    layer_a = ab_data.get("layer_a_canon") or {}
    layer_b = ab_data.get("layer_b_structure") or {}

    # 2. Layer A keys
    expected_a = {"worldview_and_rules_added", "characters_and_relations", "chapter_summaries"}
    a_keys_ok = expected_a.issubset(set(layer_a.keys()))
    results.append(CheckItem(2, "A 层键集合", a_keys_ok))

    # 3. Layer B keys
    expected_b = {"pacing_and_emotion_curve", "foreshadowing_events", "reusable_beat_pattern"}
    b_keys_ok = expected_b.issubset(set(layer_b.keys()))
    results.append(CheckItem(3, "B 层键集合", b_keys_ok))

    # 4. Layer A record fields
    rules = layer_a.get("worldview_and_rules_added", [])
    chars = layer_a.get("characters_and_relations", [])
    sums = layer_a.get("chapter_summaries", [])
    a_fields_ok = (
        bool(rules)
        and all({"name", "category", "detail", "first_appear_ch"}.issubset(r.keys()) for r in rules)
        and bool(chars)
        and all({"name", "role", "core_trait", "relation_changes"}.issubset(c.keys()) for c in chars)
        and bool(sums)
        and all({"ch", "one_line_plot", "key_turn"}.issubset(s.keys()) for s in sums)
    )
    results.append(CheckItem(4, "A 层记录字段完整性", a_fields_ok))

    # 5. Layer B record fields
    curves = layer_b.get("pacing_and_emotion_curve", [])
    fevents = layer_b.get("foreshadowing_events", [])
    b_fields_ok = (
        bool(curves)
        and all(
            {"ch", "emotion_score", "emotion_label", "payoff_type", "detail_allocation", "ending_hook"}.issubset(
                c.keys()
            )
            for c in curves
        )
        and bool(fevents)
        and all({"id_hint", "action", "ch", "content"}.issubset(f.keys()) for f in fevents)
        and isinstance(layer_b.get("reusable_beat_pattern"), str)
        and bool(layer_b.get("reusable_beat_pattern", "").strip())
    )
    results.append(CheckItem(5, "B 层记录字段完整性", b_fields_ok))

    # 6. Layer A category enum & chapter range
    ch_bounds = _parse_batch_range(str(ab_data.get("batch_range", "")))
    lo, hi = ch_bounds if ch_bounds else (1, max((int(s.get("ch", 1)) for s in sums), default=1))
    cat_ok = all(
        r.get("category") in VALID_LAYER_A_CATEGORIES and lo <= int(r.get("first_appear_ch", 0)) <= hi for r in rules
    )
    results.append(CheckItem(6, "A 层类别枚举及章节范围", cat_ok, f"range={lo}..{hi}"))

    # 7. Layer B action enum & emotion score range [-5, 5]
    b_enum_ok = all(-5 <= int(c.get("emotion_score", 99)) <= 5 for c in curves) and all(
        str(f.get("action", "")).split("（")[0].strip() in VALID_FOESHADOW_ACTIONS for f in fevents
    )
    results.append(CheckItem(7, "B 层枚举及情绪刻度范围", b_enum_ok))

    # 8. Sequential chapter coverage across Layer A & Layer B
    expected_chs = list(range(lo, hi + 1))
    a_chs = [int(s.get("ch", -1)) for s in sums]
    b_chs = [int(c.get("ch", -1)) for c in curves]
    seq_ok = (a_chs == expected_chs) and (b_chs == expected_chs)
    results.append(CheckItem(8, "A/B 批次章节顺序完整覆盖", seq_ok, f"expected={expected_chs}"))

    # 9. Rolling summary length <= 400 chars
    summary_text = str(ab_data.get("rolling_state_summary", ""))
    sum_ok = 0 < len(summary_text) <= 400
    results.append(CheckItem(9, "滚动摘要长度不超过 400 字符", sum_ok, f"len={len(summary_text)}"))

    # 10. Source foreshadowing lifecycle (plant must appear at or before advance/payoff per id_hint)
    planted_at: dict[str, int] = {}
    lifecycle_ok = True
    lifecycle_err = ""
    for ev in sorted(fevents, key=lambda x: int(x.get("ch", 0))):
        fid = str(ev.get("id_hint", ""))
        act = str(ev.get("action", "")).split("（")[0].strip()
        ch = int(ev.get("ch", 0))
        if act == "plant":
            planted_at.setdefault(fid, ch)
        elif act in {"advance", "payoff"}:
            if fid not in planted_at or ch < planted_at[fid]:
                lifecycle_ok = False
                lifecycle_err = f"{fid} {act}@ch{ch} before plant"
                break
    results.append(CheckItem(10, "原书伏笔事件生命周期顺序", lifecycle_ok, lifecycle_err))

    return results


def validate_b_prime_and_migration(
    b_prime: dict[str, Any],
    migration: dict[str, Any],
    forbidden_source_nouns: list[str] | None = None,
) -> list[CheckItem]:
    """Run checks 11..20 against Layer B' portable skeleton and migrated original outline."""
    results: list[CheckItem] = []

    chapters = migration.get("chapters", [])
    ch_nums = [int(c.get("ch", -1)) for c in chapters]

    # 11. Original outline sequential chapter coverage
    expected_chs = list(range(1, len(chapters) + 1)) if chapters else [-1]
    ch_cov_ok = bool(chapters) and ch_nums == expected_chs
    results.append(CheckItem(11, "原创大纲章节连续覆盖", ch_cov_ok, f"chapters={ch_nums}"))

    # 12. Pattern function IDs complete mapping
    declared_funcs: set[str] = set()
    for pat in b_prime.get("patterns", []):
        pid = pat.get("id", "")
        for beat in pat.get("beats", []):
            if "function" in beat:
                declared_funcs.add(f"{pid}.{beat['function']}")
    used_funcs: set[str] = set()
    for ch in chapters:
        for bid in ch.get("beat_ids", []):
            used_funcs.add(str(bid))
    func_map_ok = bool(declared_funcs) and used_funcs.issubset(declared_funcs) and declared_funcs == used_funcs
    results.append(
        CheckItem(
            12,
            "B' 叙事功能 ID 映射完整",
            func_map_ok,
            f"declared={len(declared_funcs)}, mapped={len(used_funcs)}",
        )
    )

    # 13. Unique evidence IDs across outline
    ev_ids: list[str] = []
    ev_levels: list[str] = []
    for ch in chapters:
        for ev in ch.get("evidence", []):
            ev_ids.append(str(ev.get("id", "")))
            ev_levels.append(str(ev.get("level", "")))
    uniq_ev_ok = bool(ev_ids) and len(ev_ids) == len(set(ev_ids)) and all(bool(eid) for eid in ev_ids)
    results.append(CheckItem(13, "原创证据 ID 全局唯一", uniq_ev_ok, f"count={len(ev_ids)}"))

    # 14. Evidence certainty level enum
    allowed_levels = set(b_prime.get("evidence_levels") or VALID_EVIDENCE_LEVELS)
    ev_level_ok = bool(ev_levels) and all(lvl in allowed_levels for lvl in ev_levels)
    results.append(CheckItem(14, "证据可信度分级枚举合法", ev_level_ok))

    # 15. Chapter state_out handoff completeness
    handoff_ok = bool(chapters) and all(
        isinstance(ch.get("state_out"), dict)
        and {"resource", "knowledge", "next"}.issubset(ch["state_out"].keys())
        and all(bool(str(ch["state_out"][k]).strip()) for k in ("resource", "knowledge", "next"))
        for ch in chapters
    )
    results.append(CheckItem(15, "每章上下文交接字段 (state_out) 完整", handoff_ok))

    # 16. Detail budget sums to 100 per chapter
    budget_ok = bool(chapters) and all(
        isinstance(ch.get("detail_budget"), dict)
        and sum(int(v) for v in ch["detail_budget"].values()) == 100
        and all(int(v) > 0 for v in ch["detail_budget"].values())
        for ch in chapters
    )
    results.append(CheckItem(16, "每章详略预算合计为 100", budget_ok))

    # 17. Emotion start/peak/end within [-5, +5] and peak >= max(start, end) or valid bounds
    e_min = int((b_prime.get("emotion_scale") or {}).get("min", -5))
    e_max = int((b_prime.get("emotion_scale") or {}).get("max", 5))
    emo_ok = bool(chapters) and all(
        isinstance(ch.get("emotion"), dict)
        and {"start", "peak", "end"}.issubset(ch["emotion"].keys())
        and all(e_min <= int(ch["emotion"][k]) <= e_max for k in ("start", "peak", "end"))
        for ch in chapters
    )
    results.append(CheckItem(17, "每章情绪三值 (start/peak/end) 刻度合法", emo_ok))

    # 18. Ending hook type validity & rotation diversity (no adjacent duplicate hook types)
    allowed_hooks = set(b_prime.get("hook_types") or VALID_HOOK_TYPES)
    hook_types = [str((ch.get("hook") or {}).get("type", "")) for ch in chapters]
    no_adj_dup = all(hook_types[i] != hook_types[i - 1] for i in range(1, len(hook_types)))
    hook_ok = bool(hook_types) and all(h in allowed_hooks for h in hook_types) and no_adj_dup
    results.append(CheckItem(18, "章末钩子类型合法且相邻不重复", hook_ok, f"hooks={hook_types}"))

    # 19. Original foreshadowing ledger lifecycle & non-duplicate advance info
    f_ledger = migration.get("foreshadowing_ledger", [])
    f_ok = bool(f_ledger)
    f_detail = ""
    for item in f_ledger:
        p_ch = int(item.get("plant_ch", 0))
        if p_ch < 1 or not str(item.get("payoff_condition", "")).strip():
            f_ok = False
            f_detail = f"Invalid plant_ch or payoff_condition on {item.get('id')}"
            break
        seen_info: set[str] = set()
        prev_ch = p_ch
        for adv in item.get("advances", []):
            ach = int(adv.get("ch", 0))
            info = str(adv.get("new_information", "")).strip()
            if ach <= p_ch or ach < prev_ch or not info or info in seen_info:
                f_ok = False
                f_detail = f"Invalid advance on {item.get('id')} at ch {ach}"
                break
            seen_info.add(info)
            prev_ch = ach
        part_ch = item.get("partial_payoff_ch")
        if part_ch is not None and int(part_ch) < prev_ch:
            f_ok = False
            f_detail = f"partial_payoff_ch < last advance on {item.get('id')}"
            break
    results.append(CheckItem(19, "原创伏笔台账生命周期与增量推进有效", f_ok, f_detail))

    # 20. Source proper-noun isolation check across B' and migrated outline
    nouns = [n.strip() for n in (forbidden_source_nouns or []) if len(n.strip()) >= 2]
    combined_serialized = json.dumps({"b_prime": b_prime, "migration": migration}, ensure_ascii=False)
    leaked = [n for n in nouns if n in combined_serialized]
    iso_ok = len(leaked) == 0
    results.append(
        CheckItem(
            20,
            "B' 骨架与原创大纲零源书专名泄漏",
            iso_ok,
            f"checked={len(nouns)} nouns, leaked={leaked}",
        )
    )

    return results


def run_full_deconstruction_validation(
    ab_data: dict[str, Any],
    b_prime: dict[str, Any] | None = None,
    migration: dict[str, Any] | None = None,
    extra_forbidden_nouns: list[str] | None = None,
) -> ValidationSuiteReport:
    """Execute 10-check (AB only) or full 20-check (AB + B' + Migration) deterministic validation suite."""
    checks = validate_ab_source_batch(ab_data)

    if b_prime is not None and migration is not None:
        auto_nouns: list[str] = []
        for ch in (ab_data.get("layer_a_canon") or {}).get("characters_and_relations", []):
            raw = str(ch.get("name", ""))
            for part in re.split(r"[／/、,，]", raw):
                cleaned = part.strip()
                if len(cleaned) >= 2 and cleaned not in {"广播男声与异常女性形象"}:
                    auto_nouns.append(cleaned)
        if extra_forbidden_nouns:
            auto_nouns.extend(extra_forbidden_nouns)
        checks.extend(validate_b_prime_and_migration(b_prime, migration, sorted(set(auto_nouns))))

    passed_count = sum(1 for c in checks if c.passed)
    return ValidationSuiteReport(
        passed=(passed_count == len(checks)),
        total_checks=len(checks),
        passed_checks=passed_count,
        checks=checks,
    )
