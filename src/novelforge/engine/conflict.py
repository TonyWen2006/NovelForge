"""Soft-warning staged worldview conflict scanner and ConflictTicket manager (Gap 1).

Allows authors to edit unlocked (`mid`/`late`) or existing worldview rules without blocking save,
while deterministically scanning reverse references (`referenced_by`, `depends_on`, and FTS5 hits)
and opening actionable `ConflictTicket`s when existing foreshadowings, characters, or settled chapters
reference the modified rule.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..schemas.canon import CanonRule, ConflictTicket
from .index import rebuild_index, search_project
from .ledger import load_ledger, save_ledger


def _next_ticket_id(existing: list[ConflictTicket]) -> str:
    return f"CF-{len(existing) + 1:04d}"


def update_rule_with_soft_conflict_check(
    project_dir: Path,
    new_rule: CanonRule,
) -> dict[str, Any]:
    """Save a new/modified CanonRule immediately (non-blocking) and open soft-warning ConflictTickets."""
    errs = new_rule.validate()
    if errs:
        raise ValueError("Invalid CanonRule: " + "; ".join(errs))

    ledger = load_ledger(project_dir)
    old_rule = ledger.canon_rules.get(new_rule.id)

    created_tickets: list[ConflictTicket] = []

    if old_rule:
        for key, ids in old_rule.referenced_by.items():
            new_rule.referenced_by[key] = sorted(set(ids + new_rule.referenced_by.get(key, [])))
        new_rule.canon_locked |= old_rule.canon_locked
        new_rule.version = max(old_rule.version, new_rule.version)
    if old_rule and (old_rule.summary.strip(), old_rule.stage, old_rule.depends_on) != (
        new_rule.summary.strip(), new_rule.stage, new_rule.depends_on
    ):
        # Preserve accumulated reverse references while bumping version
        merged_refs = {
            k: sorted(set(old_rule.referenced_by.get(k, [])) | set(new_rule.referenced_by.get(k, [])))
            for k in ("foreshadowings", "characters", "outlines", "chapters")
        }
        new_rule.referenced_by = merged_refs
        new_rule.canon_locked = old_rule.canon_locked or new_rule.canon_locked
        new_rule.version = max(new_rule.version, old_rule.version + 1)

        trigger_desc = (
            f"修改设定 {new_rule.id}《{new_rule.title}》(stage={new_rule.stage}, v{old_rule.version}->v{new_rule.version})"
        )
        default_suggestions = [
            "顺势圆回（推荐）：在后续章节将前期线索解释为信息不全、旧传闻或表层现象，兼容新设定。",
            "微调新设定：在不影响后续主线的前提下，为前期已写伏笔保留特例条款。",
            "完卷后统一微调：保持当前连载不断更，标记至卷末精修清单。",
        ]

        # 1. Check explicitly linked foreshadowings
        for fid in merged_refs.get("foreshadowings", []):
            f_obj = ledger.foreshadowings.get(fid)
            excerpt = f_obj.question if f_obj else fid
            ticket = ConflictTicket(
                ticket_id=_next_ticket_id([*ledger.conflict_tickets, *created_tickets]),
                trigger=trigger_desc,
                affected_target={
                    "type": "foreshadowing",
                    "id": fid,
                    "plant_ch": f_obj.plant_ch if f_obj else None,
                    "excerpt": excerpt,
                },
                conflict_reason=f"设定摘要由「{old_rule.summary}」变更为「{new_rule.summary}」，需核对已埋伏笔 {fid} 是否矛盾。",
                suggested_resolutions=default_suggestions,
            )
            created_tickets.append(ticket)

        # 2. Check explicitly linked settled chapters
        for ch_str in merged_refs.get("chapters", []):
            ticket = ConflictTicket(
                ticket_id=_next_ticket_id([*ledger.conflict_tickets, *created_tickets]),
                trigger=trigger_desc,
                affected_target={
                    "type": "settled_chapter",
                    "id": f"CH-{ch_str}",
                    "source_chapter": int(ch_str) if ch_str.isdigit() else ch_str,
                },
                conflict_reason=f"已定稿第 {ch_str} 章曾引用该设定（旧版：{old_rule.summary}），修改后需确认不吃书。",
                suggested_resolutions=default_suggestions,
                severity="high" if old_rule.canon_locked else "warning",
            )
            created_tickets.append(ticket)

        # 3. Check dependent rules (`depends_on`)
        for other in ledger.canon_rules.values():
            if other.id != new_rule.id and new_rule.id in other.depends_on:
                ticket = ConflictTicket(
                    ticket_id=_next_ticket_id([*ledger.conflict_tickets, *created_tickets]),
                    trigger=trigger_desc,
                    affected_target={"type": "dependent_rule", "id": other.id, "title": other.title},
                    conflict_reason=f"下游设定 {other.id}《{other.title}》显式依赖 {new_rule.id}，上游变更后请复核兼容性。",
                    suggested_resolutions=["同步更新下游设定描述", "确认下游规则仍可自洽后忽略本工单"],
                )
                created_tickets.append(ticket)

        # 4. Lightweight FTS5 scan across settled chapters if title appears in prose not yet in `referenced_by`
        already_flagged_chs = {int(c) for c in merged_refs.get("chapters", []) if str(c).isdigit()}
        fts_hits = search_project(project_dir, new_rule.title, doc_type="chapter_para", limit=5)
        for hit in fts_hits:
            if hit.chapter not in already_flagged_chs:
                already_flagged_chs.add(hit.chapter)
                ticket = ConflictTicket(
                    ticket_id=_next_ticket_id([*ledger.conflict_tickets, *created_tickets]),
                    trigger=trigger_desc,
                    affected_target={
                        "type": "fts_chapter_mention",
                        "id": hit.ref_id,
                        "source_chapter": hit.chapter,
                        "excerpt": hit.snippet,
                    },
                    conflict_reason=f"全文检索发现已定稿第 {hit.chapter} 章提及「{new_rule.title}」，请核对与新设定是否一致。",
                    suggested_resolutions=default_suggestions,
                )
                created_tickets.append(ticket)

    ledger.canon_rules[new_rule.id] = new_rule
    ledger.conflict_tickets.extend(created_tickets)
    save_ledger(project_dir, ledger)
    rebuild_index(project_dir, ledger)

    return {
        "saved_rule": new_rule.to_dict(),
        "new_ticket_count": len(created_tickets),
        "new_tickets": [t.to_dict() for t in created_tickets],
    }


def list_conflict_tickets(project_dir: Path, status: str = "open") -> list[ConflictTicket]:
    ledger = load_ledger(project_dir)
    if status == "all":
        return list(ledger.conflict_tickets)
    return [t for t in ledger.conflict_tickets if t.status == status]


def resolve_conflict_ticket(
    project_dir: Path,
    ticket_id: str,
    status: str = "resolved",  # resolved | ignored
    resolution_note: str = "",
) -> ConflictTicket:
    if status not in {"resolved", "ignored"}:
        raise ValueError("status must be 'resolved' or 'ignored'")
    ledger = load_ledger(project_dir)
    for ticket in ledger.conflict_tickets:
        if ticket.ticket_id == ticket_id:
            ticket.status = status
            if resolution_note:
                ticket.suggested_resolutions.insert(0, f"[作者采纳方案] {resolution_note}")
            save_ledger(project_dir, ledger)
            return ticket
    raise KeyError(f"ConflictTicket '{ticket_id}' not found")
