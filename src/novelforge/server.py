"""Zero-dependency local HTTP REST API & Web Studio server (`nf serve`).

Shares 100% of the deterministic core engine (`novelforge.engine`) with the CLI and Agent Skill.
"""

from __future__ import annotations

import json
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .engine.assembler import assemble_chapter_prompt, assemble_surgical_patch_prompt
from .engine.conflict import resolve_conflict_ticket, update_rule_with_soft_conflict_check
from .engine.index import search_project
from .engine.ledger import (
    cascade_outline_change,
    get_ledger_path,
    load_ledger,
    load_style_profile,
    resolve_orphaned_foreshadowing,
    save_ledger,
)
from .engine.linter import lint_chapter
from .engine.repetition import check_cross_chapter_repetition
from .schemas.state import ChapterPlan
from .engine.ledger import upsert_chapter_plan
from .engine.patcher import PatchOp, apply_patches_in_memory
from .engine.planner import select_branch_option
from .engine import portrait, reference, editorial, workflow
from .schemas.canon import CanonRule

WEB_STUDIO_HTML = Path(__file__).resolve().parent / "web" / "studio.html"


def list_projects(projects_root: Path) -> list[dict[str, Any]]:
    if not projects_root.exists():
        return []
    items: list[dict[str, Any]] = []
    for sub in sorted(projects_root.iterdir()):
        if sub.is_dir() and get_ledger_path(sub).exists():
            ledger = load_ledger(sub)
            open_conflicts = sum(1 for t in ledger.conflict_tickets if t.status == "open")
            items.append(
                {
                    "id": sub.name,
                    "project_name": ledger.project_name,
                    "genre": ledger.genre,
                    "current_stage": ledger.current_stage,
                    "default_autonomy": ledger.default_autonomy,
                    "settled_count": len(ledger.settled_chapters),
                    "planned_count": len(ledger.chapter_plans),
                    "open_conflicts": open_conflicts,
                }
            )
    return items


def _resolve_project_dir(projects_root: Path, project_id: str) -> Path:
    safe_name = Path(project_id).name
    target = (projects_root / safe_name).resolve()
    if target.parent != projects_root.resolve() or not target.exists() or not get_ledger_path(target).exists():
        raise FileNotFoundError(f"Project '{project_id}' not found under {projects_root}")
    return target


def get_project_snapshot(projects_root: Path, project_id: str) -> dict[str, Any]:
    proj_dir = _resolve_project_dir(projects_root, project_id)
    ledger = load_ledger(proj_dir)
    style = load_style_profile(proj_dir, ledger.active_style_profile)

    proposals: list[dict[str, Any]] = []
    prop_dir = proj_dir / "outlines" / "branch_proposals"
    if prop_dir.exists():
        for pf in sorted(prop_dir.glob("*.json")):
            proposals.append(json.loads(pf.read_text(encoding="utf-8")))

    return {
        "project_id": proj_dir.name,
        "ledger": ledger.to_dict(),
        "active_style": style.to_dict(),
        "branch_proposals": proposals,
        "manuscripts_on_demand": True,
    }


def make_studio_handler(projects_root: Path) -> type[BaseHTTPRequestHandler]:
    class StudioRequestHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            # Keep server stdout clean during normal UI polling/tests
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html_text: str) -> None:
            body = html_text.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            try:
                if path in {"/", "/index.html"}:
                    self._send_html(WEB_STUDIO_HTML.read_text(encoding="utf-8"))
                    return

                if path == "/api/health":
                    self._send_json(HTTPStatus.OK, {"ok": True, "service": "NovelForge Studio", "version": "0.3.0"})
                    return

                if path == "/api/projects":
                    self._send_json(HTTPStatus.OK, {"ok": True, "projects": list_projects(projects_root)})
                    return

                parts = [p for p in path.split("/") if p]
                # /api/projects/<id>
                if len(parts) == 3 and parts[0] == "api" and parts[1] == "projects":
                    snap = get_project_snapshot(projects_root, parts[2])
                    self._send_json(HTTPStatus.OK, {"ok": True, **snap})
                    return

                if len(parts) == 4 and parts[:2] == ["api", "projects"] and parts[3] == "manuscript":
                    proj_dir = _resolve_project_dir(projects_root, parts[2])
                    ch = int(qs["ch"][0])
                    if ch not in load_ledger(proj_dir).settled_chapters:
                        raise ValueError("只能读取已结算章节")
                    source = proj_dir / "chapters/settled" / f"ch_{ch:03d}.md"
                    self._send_json(HTTPStatus.OK, {"ok": True, "ch":ch, "text":source.read_text("utf8")})
                    return

                # /api/projects/<id>/search?q=...
                if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects" and parts[3] == "search":
                    proj_dir = _resolve_project_dir(projects_root, parts[2])
                    q = qs.get("q", [""])[0]
                    dtype = qs.get("type", [None])[0] or None
                    hits = search_project(proj_dir, q, doc_type=dtype, limit=15)
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "query": q, "hits": [h.to_dict() for h in hits]},
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {path}"})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]

            try:
                body = self._read_json_body()
                if parts == ["api","projects"]:
                    self._send_json(HTTPStatus.CREATED, {"ok": True, **workflow.create(projects_root,body)})
                    return

                if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
                    proj_dir = _resolve_project_dir(projects_root, parts[2])
                    action = parts[3]

                    if action == "edit-preferences":
                        if body.get("op") == "save":
                            version = editorial.confirm(proj_dir, body)
                            self._send_json(HTTPStatus.OK, {"ok":True, "version":version})
                            return
                        ledger = load_ledger(proj_dir)
                        if body["ch"] not in ledger.chapter_plans:
                            raise ValueError("请指定已有分镜的章号")
                        state = editorial.preference(proj_dir, ledger)
                        saved = state["chapters"].get(str(body["ch"]), [])
                        choices = editorial.compare(body["before"], body["after"],
                                                    [c.name for c in ledger.characters.values()])
                        self._send_json(HTTPStatus.OK, {"ok":True,"version":state["version"],
                            "profile":ledger.active_style_profile,"choices":choices,"saved":saved,
                            "labels":[editorial.CHECKS[k][0] for k in saved]})
                        return

                    if action == "workflow":
                        self._send_json(HTTPStatus.OK, {"ok":True, **workflow.handle(proj_dir,body)})
                        return

                    if action == "reference":
                        self._send_json(HTTPStatus.OK, {"ok": True, **reference.request(proj_dir, body)})
                        return

                    if action == "portrait":
                        ledger = load_ledger(proj_dir)
                        data = portrait.current(proj_dir, ledger)
                        notes = [{k:v for k,v in n.items() if k != "sources"} for n in data["notes"]]
                        study = portrait.study(proj_dir, ledger, body.get("chapters")) if body.get("study") else ""
                        self._send_json(HTTPStatus.OK, {"ok":True, "notes":notes, "study":study,
                            "profile":ledger.active_style_profile, "version":data["version"]})
                        return

                    if action == "save-portrait":
                        version = portrait.save(proj_dir, body["notes"], body["profile"], body["version"])
                        self._send_json(HTTPStatus.OK, {"ok":True, "version":version})
                        return

                    if action == "replan":
                        plan = ChapterPlan.from_dict(body["plan"])
                        current = load_ledger(proj_dir).chapter_plans[plan.ch]
                        if current.status == "stale" and current.goal == plan.goal and current.beats == plan.beats:
                            raise ValueError("请更新失效分镜")
                        if not plan.beats or not plan.goal.strip():
                            raise ValueError("请补全目标和分镜")
                        plan.status = "planned"
                        for beat in plan.beats:
                            beat.status = "active"
                        upsert_chapter_plan(proj_dir, plan, expected_revision=int(body["revision"]))
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return

                    if action == "prepare":
                        ch = int(body["ch"])
                        out_path = assemble_chapter_prompt(proj_dir, ch)
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "ok": True,
                                "chapter": ch,
                                "context": json.loads(out_path.with_suffix(".context.json").read_text(encoding="utf8")),
                                "prompt_file": str(out_path),
                                "prompt_markdown": out_path.read_text(encoding="utf-8"),
                            },
                        )
                        return

                    if action == "autonomy":
                        ledger = load_ledger(proj_dir)
                        if "default_autonomy" in body:
                            ledger.default_autonomy = int(body["default_autonomy"])
                        if "ch" in body and int(body["ch"]) in ledger.chapter_plans:
                            ledger.chapter_plans[int(body["ch"])].autonomy_level = int(body["autonomy_level"])
                        save_ledger(proj_dir, ledger)
                        self._send_json(HTTPStatus.OK, {"ok": True, "default_autonomy": ledger.default_autonomy})
                        return

                    if action == "rule":
                        rule = CanonRule.from_dict(body)
                        res = update_rule_with_soft_conflict_check(proj_dir, rule)
                        self._send_json(HTTPStatus.OK, {"ok": True, **res})
                        return

                    if action == "resolve-conflict":
                        ticket = resolve_conflict_ticket(
                            proj_dir,
                            ticket_id=str(body["ticket_id"]),
                            status=str(body.get("status", "resolved")),
                            resolution_note=str(body.get("note", "")),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "ticket": ticket.to_dict()})
                        return

                    if action == "lint":
                        ledger = load_ledger(proj_dir)
                        style = load_style_profile(proj_dir, ledger.active_style_profile)
                        text = str(body.get("text", ""))
                        min_cjk = int(body.get("min_cjk", 2400))
                        max_cjk = int(body.get("max_cjk", 2850))
                        prev_hook = ledger.recent_hook_types[-1]["hook_type"] if ledger.recent_hook_types else None
                        ch = int(body.get("ch") or 0)
                        plan = ledger.chapter_plans.get(ch)
                        if ch:
                            prev_hook = next((h["hook_type"] for h in ledger.recent_hook_types if h["ch"] == ch-1),None)
                        if plan:
                            min_cjk,max_cjk = plan.target_min_cjk,plan.target_max_cjk
                        rep = lint_chapter(
                            text=text,
                            current_hook_type=plan.hook.get("type") if plan else None,
                            min_cjk=min_cjk,
                            max_cjk=max_cjk,
                            banned_phrases=style.banned_phrases,
                            era_blacklist=style.era_blacklist,
                            previous_hook_type=prev_hook,
                        )
                        rep.warnings.extend(check_cross_chapter_repetition(text,proj_dir,ch or None).issues)
                        notes = [n.strip() for n in body.get("notes", []) if str(n).strip()]
                        patch_prompt = assemble_surgical_patch_prompt(
                            text, rep, editorial_notes=notes, min_cjk=min_cjk, max_cjk=max_cjk
                        )
                        self._send_json(
                            HTTPStatus.OK,
                            {"ok": True, "report": rep.to_dict(), "surgical_patch_prompt": patch_prompt,
                             "editorial": editorial.inspect_draft(text, [c.name for c in ledger.characters.values()]),
                             "style_review": (portrait.review_brief(proj_dir, ledger, plan, text)
                                              + "\n\n### 待审正文\n" + text) if plan else ""},
                        )
                        return

                    if action == "preview-patch":
                        text = str(body.get("text", ""))
                        raw_ops = list(body.get("patches", []))
                        ops = [PatchOp.from_dict(item, idx + 1) for idx, item in enumerate(raw_ops)]
                        res = apply_patches_in_memory(text, ops)
                        self._send_json(
                            HTTPStatus.OK,
                            {"ok": res.success, "patched_text": res.patched_text, **res.to_dict()},
                        )
                        return

                    if action == "select-option":
                        outcome = select_branch_option(
                            proj_dir,
                            decision_id=str(body["decision_id"]),
                            option_id=str(body["option_id"]),
                            author_override_note=str(body.get("note", "")),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, **outcome})
                        return

                    if action == "outline-change":
                        rep_oc = cascade_outline_change(
                            proj_dir,
                            from_chapter=int(body["from_chapter"]),
                            affected_outline_ref=str(body.get("outline_ref", "")),
                            reason=str(body.get("reason", "Web 工作台修改大纲")),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, **rep_oc})
                        return

                    if action == "resolve-orphan":
                        entry = resolve_orphaned_foreshadowing(
                            proj_dir,
                            foreshadow_id=str(body["id"]),
                            resolution=str(body["action"]),
                            new_payoff_ref=str(body.get("new_ref", "")),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "foreshadowing": entry.to_dict()})
                        return

                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown POST route: {parsed.path}"})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})

    return StudioRequestHandler


def create_studio_server(projects_root: Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    handler_cls = make_studio_handler(projects_root.resolve())
    return ThreadingHTTPServer((host, port), handler_cls)


def run_studio_server(projects_root: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    srv = create_studio_server(projects_root, host=host, port=port)
    actual_host, actual_port = srv.server_address[:2]
    print(f"NovelForge Web Studio running at http://{actual_host}:{actual_port} (projects: {projects_root.resolve()})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
