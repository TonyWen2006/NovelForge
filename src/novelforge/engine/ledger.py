"""Project workspace initialization, state settlement, and forward-evolution cascade engine."""

from __future__ import annotations

import json
import base64
import sqlite3
import re
from .storage import atomic, put, guard, recover
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..schemas.canon import CanonRule, StyleProfile
from ..schemas.state import (
    CharacterState,
    ChapterPlan,
    EvidenceClaim,
    ForeshadowingEntry,
    ForeshadowingStatus,
    ItemState,
    ProjectLedger,
)
from .index import rebuild_index
from .continuity import append_event, character_updates, record
from .linter import DEFAULT_AI_CLICHES, DEFAULT_PREMODERN_ERA_BLACKLIST


def get_ledger_path(project_dir: Path) -> Path:
    return project_dir / "state" / "ledger.json"


def load_ledger(project_dir: Path) -> ProjectLedger:
    path = get_ledger_path(project_dir)
    if not path.exists():
        raise FileNotFoundError(f"Ledger not found at {path}. Run `nf init` first.")
    if (path.parent / "pending.json").exists():
        with guard(project_dir):
            pass
    data = json.loads(path.read_text(encoding="utf-8"))
    return ProjectLedger.from_dict(data)


def save_ledger(project_dir: Path, ledger: ProjectLedger) -> None:
    path = get_ledger_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with guard(project_dir):
        _commit(path, ledger)


def _commit(path, ledger):
    if path.exists():
        revision = json.loads(path.read_text(encoding="utf8")).get("revision", 0)
        if revision != ledger.revision:
            raise RuntimeError("Ledger changed, reload before saving")
    data = ledger.to_dict()
    data["revision"] += 1
    put(path, data)
    ledger.revision += 1


def load_style_profile(project_dir: Path, profile_id: str) -> StyleProfile:
    path = project_dir / "styles" / "profiles" / f"{profile_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Style profile '{profile_id}' not found at {path}")
    return StyleProfile.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_style_profile(project_dir: Path, profile: StyleProfile) -> Path:
    path = project_dir / "styles" / "profiles" / f"{profile.profile_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def init_project(
    project_dir: Path,
    project_name: str,
    genre: str = "悬疑奇幻",
    era_preset: str = "premodern",
) -> ProjectLedger:
    """Initialize a clean NovelForge v2 novel project workspace."""
    if get_ledger_path(project_dir).exists() or any((project_dir / "chapters/settled").glob("*.md")):
        raise FileExistsError("Existing book: choose a new directory")
    subdirs = [
        "world/stages/early",
        "world/stages/mid",
        "world/stages/late",
        "styles/authors",
        "styles/profiles",
        "outlines/branch_proposals",
        "outlines/.history",
        "deconstruct/layer_ab",
        "deconstruct/layer_b_prime",
        "chapters/drafts",
        "chapters/settled",
        "prompts",
        "state",
    ]
    for rel in subdirs:
        (project_dir / rel).mkdir(parents=True, exist_ok=True)

    era_words = list(DEFAULT_PREMODERN_ERA_BLACKLIST) if era_preset == "premodern" else []
    default_style = StyleProfile(
        profile_id="default",
        name="默认去AI味网文偏好",
        rules_markdown=(
            "1. 贴身第三人称限制视角，严禁全知视角跳戏。\n"
            "2. 允许直叙和沉默，动作要改变局面，避免反复描写生理反应。\n"
            "3. 关键反转与压迫感处善用短句单行留白，日常对白保留人物自己的利害与语气。"
        ),
        banned_phrases=list(DEFAULT_AI_CLICHES),
        era_blacklist=era_words,
    )
    save_style_profile(project_dir, default_style)

    ledger = ProjectLedger(
        project_name=project_name,
        genre=genre,
        current_stage="early",
        active_style_profile="default",
    )
    save_ledger(project_dir, ledger)
    rebuild_index(project_dir, ledger)
    return ledger


def settle_chapter(
    project_dir: Path,
    ch: int,
    manuscript_path: Path,
    delta: dict[str, Any] | None = None,
    referenced_rule_ids: list[str] | None = None,
    force: bool = False,
    expected_revision: int | None = None,
    approved_bytes: bytes | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Settle an approved chapter manuscript as immutable canon and apply typed state deltas."""
    ledger = load_ledger(project_dir)
    if ch in ledger.settled_chapters and not force:
        raise PermissionError(
            f"Chapter {ch} is already settled (immutable in forward-evolution mode). Pass force=True to override."
        )

    settled_dest = project_dir / "chapters" / "settled" / f"ch_{ch:03d}.md"
    changes_start = len(ledger.changes)
    timeline_start = len(ledger.timeline)
    if expected_revision is not None and ledger.revision != expected_revision:
        raise RuntimeError("Approval expired")
    if ch < 1 or (ch in ledger.chapter_plans and ledger.chapter_plans[ch].status == "stale"):
        raise ValueError("Invalid or stale chapter")
    manuscript = manuscript_path.read_bytes()
    if approved_bytes is not None and approved_bytes != manuscript:
        raise RuntimeError("Review no longer matches manuscript")
    if not manuscript.decode("utf8").strip():
        raise ValueError("Empty manuscript")

    if ch not in ledger.settled_chapters:
        if ch != max(ledger.settled_chapters, default=0) + 1:
            raise ValueError("Settle chapters in order")
        ledger.settled_chapters.append(ch)
        ledger.settled_chapters.sort()

    # Lock referenced worldview rules (`canon_locked = True`)
    locked_rules: list[str] = []
    for rid in referenced_rule_ids or []:
        if rid not in ledger.canon_rules:
            raise ValueError("Unknown rule reference")
        if rid in ledger.canon_rules:
            rule = ledger.canon_rules[rid]
            rule.canon_locked = True
            ch_tag = str(ch)
            if ch_tag not in rule.referenced_by["chapters"]:
                rule.referenced_by["chapters"].append(ch_tag)
            locked_rules.append(rid)

    # Apply typed state deltas
    payload = {} if delta is None else delta
    if ch < max(ledger.settled_chapters) and force and (payload or referenced_rule_ids):
        raise ValueError("不能将旧章的状态变化追加到最新账本，请先重放后续历史")
    allowed = {"characters", "items", "evidence", "timeline", "foreshadowing_updates"}
    if not isinstance(payload, dict) or payload.keys() - allowed:
        raise ValueError("Invalid delta")
    for key, rows in payload.items():
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"Invalid delta field {key}")
        id_key = {"characters":"char_id", "items":"item_id", "timeline":"event_id"}.get(key, "id")
        seen = set()
        for row in rows:
            ident = row.get(id_key)
            if not isinstance(ident, str) or not ident.strip() or ident in seen:
                raise ValueError(f"Invalid or repeated {id_key}")
            seen.add(ident)
            if row.get("chapter", ch) != ch or row.get("last_updated_ch", ch) != ch:
                raise ValueError("Chapter mismatch")
    cast = set(ledger.characters) | {r["char_id"] for r in payload.get("characters", [])}
    for c_data in payload.get("characters", []):
        previous = ledger.characters.get(c_data["char_id"])
        c_data = character_updates(ledger, ch, c_data, previous, cast)
        c_obj = CharacterState.from_dict(c_data)
        ledger.characters[c_obj.char_id] = c_obj

    for i_data in payload.get("items", []):
        previous = ledger.items.get(i_data["item_id"])
        i_data = {**(previous.to_dict() if previous else {}), **i_data, "last_updated_ch": ch}
        i_obj = ItemState.from_dict(i_data)
        visible = i_obj.visible_to
        if visible is not None and (not isinstance(visible,list) or
                any(not isinstance(cid,str) or cid not in cast for cid in visible)):
            raise ValueError("道具可见范围含未知角色")
        errs = i_obj.validate()
        if errs:
            raise ValueError("; ".join(errs))
        if previous and previous.last_updated_ch > ch:
            raise ValueError("不能用旧章覆盖后续道具状态")
        for key in ("holder","location","open_state","condition","visible_to"):
            record(ledger,ch,"item",i_obj.item_id,key,getattr(previous,key,None),getattr(i_obj,key))
        ledger.items[i_obj.item_id] = i_obj

    for e_data in payload.get("evidence", []):
        if e_data["id"] in ledger.evidence:
            raise ValueError("Duplicate evidence ID")
        e_data = dict(e_data, chapter=ch)
        e_obj = EvidenceClaim.from_dict(e_data)
        errs = e_obj.validate()
        if errs:
            raise ValueError("; ".join(errs))
        ledger.evidence[e_obj.id] = e_obj

    for change in payload.get("characters", []):
        ids = change.get("learned_evidence_ids",change.get("known_evidence_ids", []))
        if any(i not in ledger.evidence or ledger.evidence[i].chapter > ch for i in ids):
            raise ValueError("Unknown evidence in character knowledge")

    for t_data in payload.get("timeline", []):
        append_event(ledger,ch,t_data)

    for f_event in payload.get("foreshadowing_updates", []):
        fid = str(f_event["id"])
        act = str(f_event["action"])
        if act not in {"plant","advance","partial_payoff","payoff","resolved"} or not fid.strip():
            raise ValueError("Invalid thread action or ID")
        old = ledger.foreshadowings.get(fid)
        if old and (act == "plant" or old.status not in {"planted","advancing","partial_payoff"}
                    or ch < max([old.plant_ch, old.partial_payoff_ch or 0] + [a["ch"] for a in old.advances])):
            raise ValueError("Duplicate or inactive thread")
        links = f_event.get("evidence_refs", [])
        if not isinstance(links, list) or any(not isinstance(i, str) or i not in ledger.evidence for i in links):
            raise ValueError("Unknown evidence in thread")
        prior_status = old.status if old else None
        if act == "plant":
            entry = ForeshadowingEntry(
                id=fid,
                question=str(f_event["question"]),
                plant_ch=ch,
                payoff_condition=str(f_event.get("payoff_condition", "")),
                planned_payoff_ref=str(f_event.get("planned_payoff_ref", "")),
                associated_locations=list(f_event.get("associated_locations", [])),
                associated_characters=list(f_event.get("associated_characters", [])),
            )
            ledger.foreshadowings[fid] = entry
        elif act == "advance":
            if fid not in ledger.foreshadowings:
                raise KeyError(f"Cannot advance unknown foreshadowing '{fid}'")
            ledger.foreshadowings[fid].record_advance(ch, str(f_event["new_information"]))
        elif act == "partial_payoff":
            if fid not in ledger.foreshadowings:
                raise KeyError(f"Cannot partial_payoff unknown foreshadowing '{fid}'")
            entry = ledger.foreshadowings[fid]
            if entry.partial_payoff_ch is not None:
                raise ValueError("已部分回收，请用 advance 补充新信息或 payoff 完结")
            entry.partial_payoff_ch = ch
            entry.status = ForeshadowingStatus.PARTIAL_PAYOFF.value
        elif act in {"payoff", "resolved"}:
            if fid not in ledger.foreshadowings:
                raise KeyError(f"Cannot resolve unknown foreshadowing '{fid}'")
            entry = ledger.foreshadowings[fid]
            entry.resolved_ch = ch
            entry.status = ForeshadowingStatus.RESOLVED.value
        thread = ledger.foreshadowings[fid]
        record(ledger,ch,"thread",fid,"status",prior_status,thread.status)
        if act == "advance":
            record(ledger,ch,"thread",fid,"advance",None,thread.advances[-1]["new_information"])
        thread.evidence_refs = list(dict.fromkeys(thread.evidence_refs + links))

    if ch in ledger.chapter_plans:
        plan = ledger.chapter_plans[ch]
        plan.status = "settled"
        for b in plan.beats:
            b.status = "completed"
        hook_type = plan.hook.get("type", "")
        if force and any(h["ch"] == ch for h in ledger.recent_hook_types):
            hook_type = ""
        if hook_type:
            ledger.recent_hook_types.append({"ch": ch, "hook_type": hook_type})

    with guard(project_dir):
        path = get_ledger_path(project_dir)
        if json.loads(path.read_text(encoding="utf8")).get("revision", 0) != ledger.revision:
            raise RuntimeError("Concurrent book change")
        if dry_run:
            return {"dry_run": True, "chapter": ch, "revision": ledger.revision,
                    "changes": ledger.changes[changes_start:],
                    "timeline": [t.to_dict() for t in ledger.timeline[timeline_start:]],
                    "delta": payload, "locked_rules": locked_rules}
        old_bytes = settled_dest.read_bytes() if settled_dest.exists() else None
        log = path.parent / "pending.json"
        put(log, {"revision": ledger.revision + 1, "chapter": ch,
                  "old": base64.b64encode(old_bytes).decode() if old_bytes is not None else None})
        try:
            atomic(settled_dest, manuscript)
            _commit(path, ledger)
        finally:
            recover(project_dir)
        # The index is derived. A failed projection cannot undo an approved chapter.
        index_warning = None
        try:
            indexed_docs = rebuild_index(project_dir, ledger, changed_ch=ch)
        except (OSError, sqlite3.Error) as exc:
            indexed_docs = None
            index_warning = f"定稿已保存，检索索引将在下次查询时重建。{exc}"
    return {
        "settled_chapter": ch,
        "manuscript": str(settled_dest),
        "locked_rules": locked_rules,
        "indexed_documents": indexed_docs,
        "index_warning": index_warning,
    }


def cascade_outline_change(
    project_dir: Path,
    from_chapter: int,
    affected_outline_ref: str = "",
    reason: str = "作者中途调整后续大纲",
) -> dict[str, Any]:
    """Forward-evolution cascade when outline changes mid-stream (Gap 2).

    1. Settled chapters remain strictly read-only / immutable.
    2. Unwritten downstream ChapterPlans (`ch >= from_chapter`) matching `affected_outline_ref`
       (or all downstream if empty) are marked `stale`, archiving backups to `outlines/.history/`.
    3. Active upstream foreshadowings whose `planned_payoff_ref` targets the changed outline
       or any chapter >= `from_chapter` are marked `orphaned` for explicit repurpose/abandon.
    """
    ledger = load_ledger(project_dir)
    immutable_chapters = [c for c in ledger.settled_chapters]
    staled_chapters: list[int] = []
    orphaned_foreshadowings: list[str] = []

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    hist_dir = project_dir / "outlines" / ".history"
    hist_dir.mkdir(parents=True, exist_ok=True)

    for ch_num, plan in sorted(ledger.chapter_plans.items()):
        if ch_num in ledger.settled_chapters or plan.status == "settled":
            continue
        if ch_num >= from_chapter:
            if not affected_outline_ref or plan.outline_ref == affected_outline_ref:
                snap = hist_dir / f"ch_{ch_num:03d}_plan.{ts}.stale.json"
                snap.write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
                plan.status = "stale"
                for beat in plan.beats:
                    beat.status = "stale"
                staled_chapters.append(ch_num)

    open_statuses = {
        ForeshadowingStatus.PLANTED.value,
        ForeshadowingStatus.ADVANCING.value,
        ForeshadowingStatus.PARTIAL_PAYOFF.value,
    }
    staled_ch_tags = {f"CH{c}" for c in staled_chapters} | {f"CH{c:02d}" for c in staled_chapters} | {f"CH{c:03d}" for c in staled_chapters}

    for fid, f_entry in ledger.foreshadowings.items():
        if f_entry.status not in open_statuses:
            continue
        ref = f_entry.planned_payoff_ref.strip()
        if not ref:
            continue
        matches_outline = bool(affected_outline_ref and affected_outline_ref in ref)
        matches_staled_ch = any(int(n) in staled_chapters for n in re.findall(r"CH(\d+)", ref.upper()))
        if matches_outline or matches_staled_ch:
            f_entry.status = ForeshadowingStatus.ORPHANED.value
            f_entry.orphan_reason = f"{reason} (原计划回收锚点: {ref})"
            orphaned_foreshadowings.append(fid)

    save_ledger(project_dir, ledger)
    rebuild_index(project_dir, ledger)
    return {
        "immutable_settled_chapters": immutable_chapters,
        "staled_downstream_chapters": staled_chapters,
        "orphaned_foreshadowings": orphaned_foreshadowings,
        "reason": reason,
    }


def resolve_orphaned_foreshadowing(
    project_dir: Path,
    foreshadow_id: str,
    resolution: str,  # "repurpose" | "abandon"
    new_payoff_ref: str = "",
    new_payoff_condition: str = "",
) -> ForeshadowingEntry:
    """Resolve an `orphaned` foreshadowing by repurposing it to a new outline target or abandoning it."""
    if resolution not in {"repurpose", "abandon"}:
        raise ValueError("resolution must be 'repurpose' or 'abandon'")

    ledger = load_ledger(project_dir)
    if foreshadow_id not in ledger.foreshadowings:
        raise KeyError(f"Foreshadowing '{foreshadow_id}' not found")

    entry = ledger.foreshadowings[foreshadow_id]
    entry.orphan_resolution = resolution
    if resolution == "abandon":
        entry.status = ForeshadowingStatus.ABANDONED.value
    else:
        if new_payoff_ref:
            entry.planned_payoff_ref = new_payoff_ref
        if new_payoff_condition:
            entry.payoff_condition = new_payoff_condition
        entry.status = (
            ForeshadowingStatus.ADVANCING.value if entry.advances else ForeshadowingStatus.PLANTED.value
        )

    save_ledger(project_dir, ledger)
    rebuild_index(project_dir, ledger)
    return entry


def upsert_chapter_plan(project_dir: Path, plan: ChapterPlan, expected_revision: int | None = None) -> None:
    errs = plan.validate()
    if errs:
        raise ValueError("Invalid ChapterPlan: " + "; ".join(errs))
    ledger = load_ledger(project_dir)
    if expected_revision is not None and ledger.revision != expected_revision:
        raise RuntimeError("计划已改变，请刷新")
    if plan.ch in ledger.settled_chapters:
        raise PermissionError(f"Chapter {plan.ch} is already settled and cannot have its plan overwritten.")
    ledger.chapter_plans[plan.ch] = plan
    save_ledger(project_dir, ledger)


def upsert_canon_rule(project_dir: Path, rule: CanonRule) -> None:
    errs = rule.validate()
    if errs:
        raise ValueError("Invalid CanonRule: " + "; ".join(errs))
    ledger = load_ledger(project_dir)
    existing = ledger.canon_rules.get(rule.id)
    if existing and existing.canon_locked and existing.summary != rule.summary:
        # Phase 1: guard locked canon rules unless explicitly bumped; Phase 2 attaches soft ticket scanner here
        rule.version = max(rule.version, existing.version + 1)
    ledger.canon_rules[rule.id] = rule
    save_ledger(project_dir, ledger)
