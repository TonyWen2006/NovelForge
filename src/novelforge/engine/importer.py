"""Outline migration importer & Agent Skill installer for NovelForge v2 (`v0.3.0`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..schemas.deconstruct import OriginalOutlineMigration
from ..schemas.state import (
    BeatPlan,
    CharacterState,
    ChapterPlan,
    ForeshadowingEntry,
    TransitionType,
)
from .index import rebuild_index
from .ledger import init_project, save_ledger


def import_outline_migration(
    project_dir: Path,
    migration_json_path: Path,
    era_preset: str = "modern",
    target_min_cjk: int = 2400,
    target_max_cjk: int = 2850,
) -> dict[str, Any]:
    """Bootstrap a complete NovelForge project workspace from a Layer B' migrated outline JSON."""
    raw = json.loads(migration_json_path.read_text(encoding="utf-8"))
    mig = OriginalOutlineMigration.from_dict(raw)

    clean_title = mig.title.strip("《》 ")
    ledger = init_project(project_dir, clean_title, genre=mig.genre, era_preset=era_preset)

    # 1. Protagonist & supporting characters
    if mig.protagonist:
        p = mig.protagonist
        ledger.characters["CHAR-PROTAG"] = CharacterState(
            char_id="CHAR-PROTAG",
            name=str(p.get("name", "主角")),
            role=str(p.get("role", "主角")),
            core_trait=f"技能:{p.get('skill', '')} | 弱点:{p.get('weakness', '')}",
            goal=str(p.get("goal", "")),
            condition=str(p.get("initial_state", "normal")),
            resources=list(p.get("resources", [])),
        )
    for idx, ch_card in enumerate(mig.characters, start=1):
        cid = f"CHAR-{idx:02d}"
        ledger.characters[cid] = CharacterState(
            char_id=cid,
            name=str(ch_card.get("name", cid)),
            role=str(ch_card.get("role", "配角")),
            core_trait=str(ch_card.get("role", "")),
            goal=str(ch_card.get("goal", "")),
        )

    # 2. Foreshadowing ledger
    ledger.outline_source = raw
    for f_data in mig.foreshadowing_ledger:
        f_entry = ForeshadowingEntry.from_dict(f_data)
        # Pre-seed initial planted state so chapter-by-chapter writing can advance it naturally
        ledger.planned_threads[f_entry.id] = f_data

    # 3. Chapters & BeatPlans
    transitions = [
        TransitionType.HARD_CUT.value,
        TransitionType.HOOK_MATCH_CUT.value,
        TransitionType.CONTINUOUS_BRIDGE.value,
        TransitionType.TIME_SKIP.value,
    ]
    avg_total = (target_min_cjk + target_max_cjk) // 2

    for ch_raw in mig.chapters:
        ch_num = int(ch_raw["ch"])
        beat_texts: list[str] = list(ch_raw.get("beats", []))
        beat_func_ids: list[str] = list(ch_raw.get("beat_ids", []))
        n_beats = max(len(beat_texts), 1)
        # Weight beats progressively (e.g. 25% / 30% / 45% for 3 beats) so climax isn't rushed
        if n_beats == 3:
            weights = [0.22, 0.30, 0.48]
        elif n_beats == 2:
            weights = [0.40, 0.60]
        else:
            weights = [1.0 / n_beats] * n_beats

        beat_plans: list[BeatPlan] = []
        for b_idx, b_summary in enumerate(beat_texts):
            func_id = beat_func_ids[b_idx] if b_idx < len(beat_func_ids) else (beat_func_ids[-1] if beat_func_ids else "")
            budget = max(300, int(round(avg_total * weights[b_idx] / 50.0) * 50))
            f_refs = [
                fid
                for fid, f_obj in ledger.planned_threads.items()
                if f_obj["plant_ch"] == ch_num or any(int(a.get("ch", 0)) == ch_num for a in f_obj.get("advances", []))
            ]
            beat_plans.append(
                BeatPlan(
                    beat_id=f"CH{ch_num:02d}-B{b_idx + 1}",
                    order=b_idx + 1,
                    word_budget=budget,
                    transition_type=transitions[b_idx % len(transitions)],
                    location="本章主场景",
                    summary=str(b_summary),
                    foreshadowing_refs=f_refs if b_idx == n_beats - 1 else [],
                    pattern_function_id=func_id,
                )
            )

        plan = ChapterPlan(
            ch=ch_num,
            title=str(ch_raw.get("title", f"第{ch_num}章")),
            goal=str(ch_raw.get("goal", "")),
            outline_ref="VOL1-MIGRATED",
            pov_id="CHAR-PROTAG" if mig.protagonist else "",
            target_min_cjk=target_min_cjk,
            target_max_cjk=target_max_cjk,
            beats=beat_plans,
            detail_budget={k: int(v) for k, v in ch_raw.get("detail_budget", {"core": 100}).items()},
            emotion={k: int(v) for k, v in ch_raw.get("emotion", {"start": 0, "peak": 2, "end": 1}).items()},
            hook={k: str(v) for k, v in ch_raw.get("hook", {"type": "question", "text": ""}).items()},
        )
        errs = plan.validate()
        if errs:
            raise ValueError(f"Imported Chapter {ch_num} failed validation: {'; '.join(errs)}")
        ledger.chapter_plans[ch_num] = plan

    save_ledger(project_dir, ledger)
    indexed = rebuild_index(project_dir, ledger)
    return {
        "project_dir": str(project_dir),
        "project_name": ledger.project_name,
        "characters_imported": len(ledger.characters),
        "foreshadowings_imported": len(ledger.planned_threads),
        "chapters_planned": len(ledger.chapter_plans),
        "indexed_documents": indexed,
    }


def install_skill_targets(repo_root: Path, target_dirs: list[Path]) -> list[str]:
    """Install `SKILL.md` into workspace/global skill folders with absolute launcher path hint."""
    src_skill = repo_root / "skills" / "novelforge" / "SKILL.md"
    if not src_skill.exists():
        raise FileNotFoundError(f"Source SKILL.md not found at {src_skill}")

    raw_content = src_skill.read_text(encoding="utf-8")
    nf_cmd_abs = str((repo_root / "nf.cmd").resolve())
    src_abs = str((repo_root / "src").resolve())

    binding_banner = (
        f"\n> **Local Engine Installation Binding**:\n"
        f"> - NovelForge Root: `{repo_root.resolve()}`\n"
        f"> - Windows CLI Launcher: `& \"{nf_cmd_abs}\" <subcommand> ...`\n"
        f"> - Direct Python Invocation: `$env:PYTHONPATH=\"{src_abs}\"; python -m novelforge.cli <subcommand> ...`\n"
        f"> - Web Studio Dashboard: `& \"{nf_cmd_abs}\" serve --projects-root \"{repo_root.resolve() / 'projects'}\"`\n"
    )
    injected = raw_content.replace(
        "# NovelForge v2 Skill (Antigravity & Codex Compatible)\n",
        "# NovelForge v2 Skill (Antigravity & Codex Compatible)\n" + binding_banner,
        1,
    )

    installed: list[str] = []
    repo_resolved = repo_root.resolve()
    for base in target_dirs:
        dest = base / "novelforge" / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Keep workspace-local `.agents/skills` portable (no machine-specific user path)
        try:
            is_inside_repo = dest.resolve().is_relative_to(repo_resolved)
        except Exception:
            is_inside_repo = False
        dest.write_text(raw_content if is_inside_repo else injected, encoding="utf-8")
        installed.append(str(dest))
    return installed
