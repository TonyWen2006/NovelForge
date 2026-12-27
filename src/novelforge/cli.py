"""Command-line interface (`nf`) for NovelForge v2 deterministic engine."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .engine.assembler import (
    assemble_chapter_prompt,
    assemble_surgical_patch_prompt,
    split_book_for_web_deconstruction,
)
from .engine.conflict import (
    list_conflict_tickets,
    resolve_conflict_ticket,
    update_rule_with_soft_conflict_check,
)
from .engine.importer import import_outline_migration
from .engine.index import search_project
from .engine.ledger import (
    cascade_outline_change,
    init_project,
    load_ledger,
    load_style_profile,
    resolve_orphaned_foreshadowing,
    settle_chapter,
    upsert_chapter_plan,
)
from .engine.linter import DEFAULT_PREMODERN_ERA_BLACKLIST, lint_chapter
from .engine.patcher import (
    PatchOp,
    apply_patch_file_transactional,
    extract_author_edit_summary,
    rollback_last_patch,
)
from .engine.planner import (
    assemble_branch_options_prompt,
    save_branch_proposals,
    select_branch_option,
)
from .engine.style_lab import (
    AuthorStyleCard,
    assemble_style_learning_prompt,
    diff_style_versions,
    fuse_author_styles,
    register_author_style,
    rollback_style_version,
)
from .engine.validator import run_full_deconstruction_validation
from .schemas.canon import CanonRule
from .schemas.state import ChapterPlan


def _emit(payload: dict[str, Any]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    else:
        print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nf",
        description="NovelForge v2: Deterministic Chinese web-novel creation engine & Web-UI bridge",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. init
    p_init = sub.add_parser("init", help="Initialize a new NovelForge v2 novel project directory")
    p_init.add_argument("project_dir", type=Path)
    p_init.add_argument("--name", required=True, help="Novel project title")
    p_init.add_argument("--genre", default="悬疑奇幻", help="Genre tag(s)")
    p_init.add_argument("--era", choices=["premodern", "modern"], default="premodern")

    # 2. add-rule (now with v0.2.0 soft-warning conflict scanning!)
    p_rule = sub.add_parser("add-rule", help="Add or update a staged worldview rule with soft conflict scanning")
    p_rule.add_argument("project_dir", type=Path)
    p_rule.add_argument("--rule-json", type=Path, required=True)

    # 3. list-conflicts & resolve-conflict (v0.2.0)
    p_lc = sub.add_parser("list-conflicts", help="List soft-warning worldview conflict tickets")
    p_lc.add_argument("project_dir", type=Path)
    p_lc.add_argument("--status", choices=["open", "resolved", "ignored", "all"], default="open")

    p_rc = sub.add_parser("resolve-conflict", help="Resolve or ignore a worldview conflict ticket")
    p_rc.add_argument("project_dir", type=Path)
    p_rc.add_argument("--ticket-id", required=True)
    p_rc.add_argument("--status", choices=["resolved", "ignored"], default="resolved")
    p_rc.add_argument("--note", default="")

    # 4. plan-chapter
    p_plan = sub.add_parser("plan-chapter", help="Validate and save a ChapterPlan JSON into the ledger")
    p_plan.add_argument("project_dir", type=Path)
    p_plan.add_argument("--plan-json", type=Path, required=True)

    # 5. propose-options / save-options / select-option (v0.2.0)
    p_prop = sub.add_parser("propose-options", help="Export Web-UI prompt for 3+1 structured plot branch options")
    p_prop.add_argument("project_dir", type=Path)
    p_prop.add_argument("--ch", type=int, required=True)
    p_prop.add_argument("--context", required=True, help="Decision point summary")
    p_prop.add_argument("--mixins", default="", help="Comma-separated genre mixin IDs")

    p_sopt = sub.add_parser("save-options", help="Validate and save structured branch proposal JSON")
    p_sopt.add_argument("project_dir", type=Path)
    p_sopt.add_argument("--proposal-json", type=Path, required=True)

    p_sel = sub.add_parser("select-option", help="Lock author's chosen plot branch option (A/B/C/CUSTOM)")
    p_sel.add_argument("project_dir", type=Path)
    p_sel.add_argument("--decision-id", required=True)
    p_sel.add_argument("--option", required=True)
    p_sel.add_argument("--note", default="")

    # 6. prepare
    p_prep = sub.add_parser("prepare", help="Assemble a zero-API Gemini Web UI Creation Prompt for chapter N")
    p_prep.add_argument("project_dir", type=Path)
    p_prep.add_argument("--ch", type=int, required=True)

    # 7. lint
    p_lint = sub.add_parser("lint", help="Run 0-token deterministic prose linter and style fingerprinter")
    p_lint.add_argument("manuscript", type=Path)
    p_lint.add_argument("--ch", type=int)
    p_lint.add_argument("--project", type=Path, default=None)
    p_lint.add_argument("--min-cjk", type=int, default=2400)
    p_lint.add_argument("--max-cjk", type=int, default=2850)
    p_lint.add_argument("--era", choices=["none", "premodern"], default="none")
    p_lint.add_argument("--note", action="append", default=[], help="Editorial review note to attach to patch prompt")
    p_lint.add_argument("--emit-patch-prompt", type=Path, default=None)

    # 8. patch & rollback
    p_patch = sub.add_parser("patch", help="Apply transactional unique-anchor JSON patches with backup & diff")
    p_patch.add_argument("manuscript", type=Path)
    p_patch.add_argument("--patches-json", type=Path, required=True)
    p_patch.add_argument("--min-cjk", type=int, default=None)
    p_patch.add_argument("--max-cjk", type=int, default=None)

    p_rb = sub.add_parser("rollback", help="Roll back a manuscript to its most recent pre-patch backup")
    p_rb.add_argument("manuscript", type=Path)

    # 9. settle
    p_settle = sub.add_parser("settle", help="Settle an approved chapter as immutable canon & update ledger/FTS5")
    p_settle.add_argument("project_dir", type=Path)
    p_settle.add_argument("--ch", type=int, required=True)
    p_settle.add_argument("--manuscript", type=Path, required=True)
    p_settle.add_argument("--delta-json", type=Path, default=None)
    p_settle.add_argument("--lock-rules", default="", help="Comma-separated CanonRule IDs referenced in this chapter")
    p_settle.add_argument("--force", action="store_true")
    p_settle.add_argument("--dry-run", action="store_true", help="Validate and preview without committing")
    p_settle.add_argument("--expected-revision", type=int, help="Require the previewed ledger revision")

    # 10. outline-change & resolve-orphan
    p_oc = sub.add_parser("outline-change", help="Forward-evolution cascade: stale unwritten beats & orphan foreshadowings")
    p_oc.add_argument("project_dir", type=Path)
    p_oc.add_argument("--from-ch", type=int, required=True)
    p_oc.add_argument("--outline-ref", default="")
    p_oc.add_argument("--reason", default="作者中途修改后续大纲")

    p_ro = sub.add_parser("resolve-orphan", help="Repurpose or abandon an orphaned foreshadowing")
    p_ro.add_argument("project_dir", type=Path)
    p_ro.add_argument("--id", required=True)
    p_ro.add_argument("--action", choices=["repurpose", "abandon"], required=True)
    p_ro.add_argument("--new-ref", default="")
    p_ro.add_argument("--new-condition", default="")

    # 11. search
    p_search = sub.add_parser("search", help="Query local SQLite FTS5 story memory & evidence index")
    p_search.add_argument("project_dir", type=Path)
    p_search.add_argument("query")
    p_search.add_argument("--type", choices=["chapter_para", "foreshadowing", "evidence", "canon_rule"], default=None)
    p_search.add_argument("--limit", type=int, default=10)

    # 12. validate-ab & split-book
    p_val = sub.add_parser("validate-ab", help="Run 10-check or 20-check A/B/B' deconstruction & migration validator")
    p_val.add_argument("--ab", type=Path, required=True)
    p_val.add_argument("--b-prime", type=Path, default=None)
    p_val.add_argument("--migration", type=Path, default=None)

    p_split = sub.add_parser("split-book", help="0-token novel chunker for Gemini Web UI A/B deconstruction")
    p_split.add_argument("book_txt", type=Path)
    p_split.add_argument("--out-dir", type=Path, required=True)
    p_split.add_argument("--batch-size", type=int, default=5)
    p_split.add_argument("--max-batches", type=int, default=6)

    # 13. Style Lab: register-author / fuse-style / diff-style / rollback-style / learn-edits (v0.2.0)
    p_ra = sub.add_parser("register-author", help="Register an isolated single-author style card")
    p_ra.add_argument("project_dir", type=Path)
    p_ra.add_argument("--author-json", type=Path, required=True)
    p_ra.add_argument("--sample-txt", type=Path, default=None)

    p_fs = sub.add_parser("fuse-style", help="Fuse dimensions across isolated authors into a versioned StyleProfile")
    p_fs.add_argument("project_dir", type=Path)
    p_fs.add_argument("--fusion-json", type=Path, required=True)

    p_ds = sub.add_parser("diff-style", help="Show unified diff between two versions of a StyleProfile")
    p_ds.add_argument("project_dir", type=Path)
    p_ds.add_argument("--profile-id", required=True)
    p_ds.add_argument("--v-from", type=int, required=True)
    p_ds.add_argument("--v-to", type=int, required=True)

    p_rs = sub.add_parser("rollback-style", help="Non-destructively roll back a StyleProfile to a prior version")
    p_rs.add_argument("project_dir", type=Path)
    p_rs.add_argument("--profile-id", required=True)
    p_rs.add_argument("--to-version", type=int, required=True)

    p_learn = sub.add_parser("learn-edits", help="Extract author revision diffs & optional style-learning prompt")
    p_learn.add_argument("--draft", type=Path, required=True)
    p_learn.add_argument("--edited", type=Path, required=True)
    p_learn.add_argument("--project", type=Path, default=None)
    p_learn.add_argument("--profile-id", default="default")
    p_learn.add_argument("--emit-learning-prompt", type=Path, default=None)

    # 14. import-migration & serve (v0.3.0)
    p_imp = sub.add_parser("import-migration", help="Bootstrap a project workspace from a Layer B' migrated outline JSON")
    p_imp.add_argument("project_dir", type=Path)
    p_imp.add_argument("--migration-json", type=Path, required=True)
    p_imp.add_argument("--era", choices=["premodern", "modern"], default="modern")

    p_srv = sub.add_parser("serve", help="Start the local NovelForge Web Studio visual workbench")
    p_srv.add_argument("--projects-root", type=Path, default=Path("projects"))
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8765)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            ledger = init_project(args.project_dir, args.name, genre=args.genre, era_preset=args.era)
            _emit({"ok": True, "project_dir": str(args.project_dir), "project_name": ledger.project_name})
            return 0

        if args.command == "add-rule":
            rule_data = json.loads(args.rule_json.read_text(encoding="utf-8"))
            rule = CanonRule.from_dict(rule_data)
            res = update_rule_with_soft_conflict_check(args.project_dir, rule)
            _emit({"ok": True, **res})
            return 0

        if args.command == "list-conflicts":
            tickets = list_conflict_tickets(args.project_dir, status=args.status)
            _emit({"ok": True, "count": len(tickets), "tickets": [t.to_dict() for t in tickets]})
            return 0

        if args.command == "resolve-conflict":
            t = resolve_conflict_ticket(args.project_dir, args.ticket_id, status=args.status, resolution_note=args.note)
            _emit({"ok": True, "ticket": t.to_dict()})
            return 0

        if args.command == "plan-chapter":
            plan_data = json.loads(args.plan_json.read_text(encoding="utf-8"))
            plan = ChapterPlan.from_dict(plan_data)
            upsert_chapter_plan(args.project_dir, plan)
            _emit({"ok": True, "chapter": plan.ch, "title": plan.title, "beats": len(plan.beats)})
            return 0

        if args.command == "propose-options":
            mixins = [m.strip() for m in args.mixins.split(",") if m.strip()]
            out_path = assemble_branch_options_prompt(args.project_dir, args.ch, args.context, mixin_ids=mixins)
            _emit({"ok": True, "chapter": args.ch, "prompt_file": str(out_path)})
            return 0

        if args.command == "save-options":
            pdata = json.loads(args.proposal_json.read_text(encoding="utf-8"))
            saved = save_branch_proposals(args.project_dir, pdata)
            _emit({"ok": True, "saved_file": str(saved)})
            return 0

        if args.command == "select-option":
            outcome = select_branch_option(args.project_dir, args.decision_id, args.option, args.note)
            _emit({"ok": True, **outcome})
            return 0

        if args.command == "prepare":
            out_path = assemble_chapter_prompt(args.project_dir, args.ch)
            _emit({"ok": True, "chapter": args.ch, "prompt_file": str(out_path)})
            return 0

        if args.command == "lint":
            text = args.manuscript.read_text(encoding="utf-8")
            banned: list[str] | None = None
            era_words: list[str] = list(DEFAULT_PREMODERN_ERA_BLACKLIST) if args.era == "premodern" else []
            prev_hook: str | None = None
            if args.project is not None:
                ledger = load_ledger(args.project)
                style = load_style_profile(args.project, ledger.active_style_profile)
                banned = style.banned_phrases
                era_words = list(dict.fromkeys([*era_words, *style.era_blacklist]))
                if ledger.recent_hook_types:
                    prev_hook = ledger.recent_hook_types[-1].get("hook_type")

            plan = None
            if args.project and args.ch:
                plan = ledger.chapter_plans.get(args.ch)
                if plan:
                    args.min_cjk, args.max_cjk = plan.target_min_cjk, plan.target_max_cjk
                prev_hook = next((h["hook_type"] for h in ledger.recent_hook_types if h["ch"] == args.ch-1),None)
            report = lint_chapter(
                text,
                min_cjk=args.min_cjk,
                max_cjk=args.max_cjk,
                banned_phrases=banned,
                era_blacklist=era_words,
                previous_hook_type=prev_hook,
                current_hook_type=plan.hook.get("type") if plan else None,
            )
            if args.project:
                from .engine.repetition import check_cross_chapter_repetition
                report.warnings.extend(check_cross_chapter_repetition(text,args.project,args.ch).issues)
            out_payload = report.to_dict()
            from .engine.editorial import inspect_draft
            names = [c.name for c in ledger.characters.values()] if args.project else []
            out_payload["editorial"] = inspect_draft(text, names)
            if args.emit_patch_prompt is not None:
                patch_md = assemble_surgical_patch_prompt(
                    text,
                    report,
                    editorial_notes=args.note,
                    min_cjk=args.min_cjk,
                    max_cjk=args.max_cjk,
                )
                args.emit_patch_prompt.parent.mkdir(parents=True, exist_ok=True)
                args.emit_patch_prompt.write_text(patch_md, encoding="utf-8")
                out_payload["emitted_patch_prompt"] = str(args.emit_patch_prompt)

            _emit(out_payload)
            return 0 if report.passed else 2

        if args.command == "patch":
            raw_ops = json.loads(args.patches_json.read_text(encoding="utf-8"))
            ops = [PatchOp.from_dict(item, idx + 1) for idx, item in enumerate(raw_ops)]
            res = apply_patch_file_transactional(
                args.manuscript,
                ops,
                min_cjk=args.min_cjk,
                max_cjk=args.max_cjk,
            )
            _emit(res.to_dict())
            return 0 if res.success else 2

        if args.command == "rollback":
            restored = rollback_last_patch(args.manuscript)
            _emit({"ok": True, "restored_from": str(restored), "target": str(args.manuscript)})
            return 0

        if args.command == "settle":
            delta = json.loads(args.delta_json.read_text(encoding="utf-8")) if args.delta_json else None
            rule_ids = [r.strip() for r in args.lock_rules.split(",") if r.strip()]
            summary = settle_chapter(
                args.project_dir,
                args.ch,
                args.manuscript,
                delta=delta,
                referenced_rule_ids=rule_ids,
                force=args.force,
                dry_run=args.dry_run,
                expected_revision=args.expected_revision,
            )
            _emit({"ok": True, **summary})
            return 0

        if args.command == "outline-change":
            report = cascade_outline_change(
                args.project_dir,
                from_chapter=args.from_ch,
                affected_outline_ref=args.outline_ref,
                reason=args.reason,
            )
            _emit({"ok": True, **report})
            return 0

        if args.command == "resolve-orphan":
            entry = resolve_orphaned_foreshadowing(
                args.project_dir,
                foreshadow_id=args.id,
                resolution=args.action,
                new_payoff_ref=args.new_ref,
                new_payoff_condition=args.new_condition,
            )
            _emit({"ok": True, "foreshadowing": entry.to_dict()})
            return 0

        if args.command == "search":
            hits = search_project(args.project_dir, args.query, doc_type=args.type, limit=args.limit)
            _emit({"ok": True, "hit_count": len(hits), "hits": [h.to_dict() for h in hits]})
            return 0

        if args.command == "validate-ab":
            ab_data = json.loads(args.ab.read_text(encoding="utf-8"))
            bp_data = json.loads(args.b_prime.read_text(encoding="utf-8")) if args.b_prime else None
            mig_data = json.loads(args.migration.read_text(encoding="utf-8")) if args.migration else None
            suite = run_full_deconstruction_validation(ab_data, bp_data, mig_data)
            _emit(suite.to_dict())
            return 0 if suite.passed else 2

        if args.command == "split-book":
            files = split_book_for_web_deconstruction(
                args.book_txt,
                args.out_dir,
                chapters_per_batch=args.batch_size,
                max_batches=args.max_batches,
            )
            _emit({"ok": True, "batch_count": len(files), "files": [str(f) for f in files]})
            return 0

        if args.command == "register-author":
            card = AuthorStyleCard.from_dict(json.loads(args.author_json.read_text(encoding="utf-8")))
            sample = args.sample_txt.read_text(encoding="utf-8") if args.sample_txt else ""
            saved = register_author_style(args.project_dir, card, sample_text=sample)
            _emit({"ok": True, "author_id": card.author_id, "saved_file": str(saved)})
            return 0

        if args.command == "fuse-style":
            spec = json.loads(args.fusion_json.read_text(encoding="utf-8"))
            prof = fuse_author_styles(
                args.project_dir,
                profile_id=str(spec["profile_id"]),
                name=str(spec["name"]),
                slot_mapping=dict(spec["slot_mapping"]),
                exemplar_mapping=dict(spec.get("exemplar_mapping", {})),
                max_negative_rules=int(spec.get("max_negative_rules", 8)),
                extra_banned_phrases=list(spec.get("extra_banned_phrases", [])),
                era_blacklist=list(spec.get("era_blacklist", [])),
            )
            _emit({"ok": True, "profile_id": prof.profile_id, "version": prof.version})
            return 0

        if args.command == "diff-style":
            diff_txt = diff_style_versions(args.project_dir, args.profile_id, args.v_from, args.v_to)
            _emit({"ok": True, "profile_id": args.profile_id, "diff": diff_txt})
            return 0

        if args.command == "rollback-style":
            prof = rollback_style_version(args.project_dir, args.profile_id, args.to_version)
            _emit({"ok": True, "profile_id": prof.profile_id, "new_version": prof.version})
            return 0

        if args.command == "learn-edits":
            summary = extract_author_edit_summary(
                args.draft.read_text(encoding="utf-8"),
                args.edited.read_text(encoding="utf-8"),
            )
            if args.emit_learning_prompt and args.project:
                prof = load_style_profile(args.project, args.profile_id)
                l_md = assemble_style_learning_prompt(prof, summary)
                args.emit_learning_prompt.parent.mkdir(parents=True, exist_ok=True)
                args.emit_learning_prompt.write_text(l_md, encoding="utf-8")
                summary["emitted_learning_prompt"] = str(args.emit_learning_prompt)
            _emit({"ok": True, **summary})
            return 0

        if args.command == "import-migration":
            res = import_outline_migration(args.project_dir, args.migration_json, era_preset=args.era)
            _emit({"ok": True, **res})
            return 0

        if args.command == "serve":
            from .server import run_studio_server

            run_studio_server(args.projects_root, host=args.host, port=args.port)
            return 0

    except Exception as exc:
        _emit({"ok": False, "error_type": type(exc).__name__, "error": str(exc)})
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
