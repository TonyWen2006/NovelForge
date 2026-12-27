# Changelog

All notable changes to **NovelForge** will be documented in this file.
This project adheres to [Semantic Versioning](https://semver.org/lang/zh-CN/).

## [0.3.0] - 2026-12-27

### Added
- **Local HTTP REST Server & Web Studio Visual Workbench (`novelforge.server` + `web/studio.html`)**:
  - Zero-dependency `ThreadingHTTPServer` (`nf serve --projects-root projects --port 8765`) sharing 100% of the deterministic engine core with CLI and Agent Skill.
  - Six-tab dark-mode visual workbench: (1) Chapter Blueprint & 1-click Gemini Prompt export, (2) Character/Item/Evidence Ledger & Foreshadowing Timeline with mid-stream outline cascade, (3) Staged Worldview Editor (`early / mid / late`) & live Soft-Warning Conflict Tickets, (4) `3+1` Plot Branch Option Cards, (5) 0-Token Prose Linter & Unique-Anchor Surgical Patch Diff Previewer, and (6) SQLite FTS5 Memory Search.
- **Outline Migration Importer & Real Bootstrapped Projects (`novelforge.engine.importer`)**:
  - `nf import-migration` converts Layer B' migrated outline JSONs directly into full NovelForge workspaces with progressive Beat word budgets, characters, evidence, and foreshadowings.
  - `scripts/bootstrap_demo_projects.py` & pre-bootstrapped `projects/shenyan_pawnshop` (Ch 1–3 settled + Ch 4 planned) and `projects/quota_less_city` (5-chapter migrated outline).
  - Workspace & global Antigravity/Codex Skill installer (`install_skill_targets`).
- **Privacy & Copyright Hygiene**:
  - Switched GitHub repository to Public while strictly ignoring all analyzed author style preference `.md`/`.json` files (`**/styles/authors/*`, `*写作偏好*.md`, `*文风指南*.md`).

## [0.2.0] - 2026-12-27

### Added
- **Multi-Author Style Lab (`novelforge.engine.style_lab`)**:
  - Single-author style isolation (`register-author` -> `styles/authors/<id>.json` + `.md`) preventing cross-author style pollution.
  - Dimension-slot style fusion (`fuse-style`) across multiple authors (`perspective`, `pacing_syntax`, `dialogue_voice`, `detail_focus`) with strict anti-hallucination budgets (`<= 8` negative rules, `<= 900` chars) and scene-specific exemplar mapping.
  - Non-destructive version snapshots, `diff-style`, `rollback-style`, and continuous style-learning prompt generation from author manuscript edits (`learn-edits --emit-learning-prompt`).
- **Soft-Warning Staged Setting Conflict Engine (`novelforge.engine.conflict`)**:
  - Automatic non-blocking conflict scanning on `add-rule` updates across `referenced_by` foreshadowings/settled chapters, `depends_on` downstream rules, and local SQLite FTS5 prose mentions.
  - `ConflictTicket` lifecycle commands (`list-conflicts`, `resolve-conflict`).
- **Plot Branch Option Protocol & Pluggable Genre Mixins (`novelforge.engine.planner`)**:
  - Built-in composable genre modules (`mystery_suspense`, `xianxia_cultivation`, `dungeon_instance`, `urban_profession`, `romance_bond`) + custom `world/mixins/*.json`.
  - Granular 4-level autonomy resolution (`Project → Volume → Arc → Scene`) and structured `3+1` plot option workflow (`propose-options`, `save-options`, `select-option`).

## [0.1.0] - 2026-12-27

### Added
- **Schemas (`novelforge.schemas`)**:
  - Staged worldview canon (`early / mid / late`, `canon_locked`, `referenced_by` hooks) and four-tier evidence certainty (`witnessed / recorded / reported / hypothesis`).
  - Persistent `ProjectLedger`, item open/lock/holder state chain, relative timeline, cinematic beat plans (`continuous_bridge / hard_cut / time_skip / hook_match_cut`), and foreshadowing lifecycle state machine.
  - Three-layer isolated book deconstruction contracts: Layer A (Source Canon Audit), Layer B (Source Structure), and Layer B' (`portable-structure` generic skeleton).
- **Deterministic Core Engine (`novelforge.engine`)**:
  - `linter.py`: 0-token CJK character counter (`U+3400..U+9FFF`), AI cliché & era-anachronism blacklists, English leak detector, hook-rotation check, and quantitative style fingerprinter.
  - `patcher.py`: Transactional unique-anchor surgical patcher with overlap rejection, unified diff, paragraph preservation ratio metrics, backup snapshots, and 1-command rollback.
  - `ledger.py`: Immutable chapter settlement and forward-evolution outline-change cascade (`stale` unwritten downstream beats + `orphaned` upstream foreshadowings with `repurpose / abandon` resolution).
  - `index.py`: Rebuildable SQLite FTS5 / BM25 local memory search with CJK unigram + bigram segmentation.
  - `assembler.py`: Zero-API Gemini Web UI chapter prompt assembler, surgical patch prompt generator, and 0-token `.txt` novel batch chunker.
  - `validator.py`: 20-check deterministic validator for Layer A/B/B' and zero source proper-noun leakage.
- **CLI & Agent Skill**:
  - `nf` CLI (`nf.cmd` zero-install launcher) with 14 deterministic subcommands.
  - `skills/novelforge/SKILL.md` compatible with Antigravity and OpenAI Codex.
  - Regression test suite (`tests/test_novelforge_phase1.py`) verified against Phase 0 Rounds 1–3 empirical artifacts.
