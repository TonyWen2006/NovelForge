---
name: novelforge
description: Orchestrate long-form Chinese web novel creation, A/B/B' book deconstruction, anti-AI-flavor quality gates, unique-anchor surgical patching, and state/foreshadowing settlement using the local NovelForge v2 deterministic engine (`nf` CLI) + zero-API Gemini Web UI bridge. Compatible with Antigravity and OpenAI Codex.
---

# NovelForge v2 Skill (Antigravity & Codex Compatible)

Use this skill whenever the user wants to initialize a novel project, deconstruct a reference novel (Layer A/B/B' + Layer C style distillation), plan volume/arc options or chapter beats, export creation prompts for Gemini Web UI, review/patch generated drafts without degrading prose style, or update the persistent state & foreshadowing ledger.

## Core Design Principles (Mandatory)

1. **Zero Extra API Burn (Manual Web-UI Bridge)**:
   - **You (Antigravity / Codex)** act as the **Chief Editor, Plot Architect, and Deterministic Ledger Operator**.
   - **Gemini Web UI** acts as the **Literary Prose Writer & Deconstruction Worker**.
   - Never rewrite an entire Gemini chapter draft yourself! Always run `nf lint` first, perform logic/evidence/motivation review, and emit **unique-anchor surgical patches (`nf patch`)** or a targeted Gemini Surgical Patch Prompt so 85%+ of Gemini's literary cadence is preserved.
2. **A / B / B′ Strict Isolation**:
   - Never inject Layer A (source book characters/settings/events) into an original novel's outline or chapter prompt. Only inject **Layer B′ (`portable-structure`)** patterns and **Layer C (`StyleProfile`)** rules + 1 scene-matched exemplar.
3. **Evidence & Object-State Discipline (`NF-EVIDENCE-01` / `NF-STATE-01`)**:
   - Distinguish `witnessed`, `recorded`, `reported`, and `hypothesis`. Characters cannot treat hearsay or registry records as witnessed truth.
   - Always check item `open_state` (`open | closed | locked`) and room accessibility before approving prose.
4. **Forward-Evolution Outline Changes**:
   - Settled chapters (`chapters/settled/`) are **immutable by default**. When the author modifies downstream outlines mid-stream, run `nf outline-change` to mark unwritten downstream plans `stale` and mark affected upstream foreshadowings `orphaned`, then ask the author whether to `repurpose` or `abandon` each orphaned foreshadowing.

---

## CLI Invocation (`nf`)

From the `NovelForge_v2` root directory:
- Windows: `.\nf.cmd <subcommand> ...` (or `$env:PYTHONPATH="src"; python -m novelforge.cli <subcommand> ...`)
- macOS/Linux: `PYTHONPATH=src python3 -m novelforge.cli <subcommand> ...`

All subcommands return structured UTF-8 JSON on stdout.

---

## Standard Operating Workflows

### Workflow 1: Initialize Novel & Register Staged Canon
1. Run `.\nf.cmd init <project_dir> --name "<书名>" --genre "<题材>" --era premodern|modern`.
2. Write staged worldview rules (`stage: early | mid | late`, `canon_locked: false`) as JSON and register via `.\nf.cmd add-rule <project_dir> --rule-json <rule.json>`.
3. Configure `styles/profiles/<profile_id>.json` with concise negative rules (<500 chars) and 1–2 scene-categorized exemplars (`thriller`, `dialogue`, `conflict`).

### Workflow 2: Propose Plot Options (`ai_propose_options`) & Plan Chapter Beats
1. Before a new arc or key branch point (when autonomy level is 2 or 3), present **3 differentiated structured options + 1 `CUSTOM` slot**:
   - **Option A (稳健推进)** / **Option B (意外反转)** / **Option C (人物/设定深挖)** / **CUSTOM (作者自定义)**
   - Include `core_conflict`, `foreshadowing_impact` (`payoff / advance / plant`), `character_deltas`, `estimated_span`, and `tone_pacing`.
2. Once the author selects an option, build a `ChapterPlan` JSON:
   - `detail_budget` values MUST sum to `100`.
   - `emotion` (`start`, `peak`, `end`) MUST be in `[-5, 5]`.
   - `hook.type` MUST rotate across `question | decision | consequence | deadline | reversal | new_opportunity` (do not repeat the previous chapter's hook type).
   - Split into 3–4 `beats`, each with explicit `word_budget` and cinematic `transition_type` (`continuous_bridge` | `hard_cut` | `time_skip` | `hook_match_cut` — never narrate empty travel!).
3. Save & validate via:
   ```powershell
   .\nf.cmd plan-chapter <project_dir> --plan-json <plan.json>
   .\nf.cmd prepare <project_dir> --ch <N>
   ```
4. Hand the generated `prompts/ch_00N_create_prompt.md` to the user to paste into **Gemini Web UI**.

### Workflow 3: Deterministic Gate, Surgical Patch & Settlement
1. Save Gemini's returned draft to `<project_dir>/chapters/drafts/ch_00N_v0.md`.
2. Run 0-token deterministic checks first (`NF-AUDIT-01`):
   ```powershell
   .\nf.cmd lint <project_dir>/chapters/drafts/ch_00N_v0.md --project <project_dir> --min-cjk 2400 --max-cjk 2850
   ```
3. Perform Chief Editor logic audit against `state/ledger.json` (item open/lock state, evidence tier boundaries, character motivation, foreshadowing non-duplicate advance).
4. If issues exist:
   - Re-run `lint` with `--note "..." --emit-patch-prompt <project_dir>/prompts/ch_00N_patch_prompt.md` so Gemini outputs unique-anchor JSON patches, OR construct precise unique-anchor `patches.json` for localized deterministic fixes.
   - Apply transactionally:
     ```powershell
     .\nf.cmd patch <project_dir>/chapters/drafts/ch_00N_v0.md --patches-json <patches.json> --min-cjk 2400 --max-cjk 2850
     ```
   - Re-run `.\nf.cmd lint` to ensure zero error regression (`禁止同类错误回流`). If a patch degraded prose or length, run `.\nf.cmd rollback <manuscript>`.
5. Once `lint` passes (`hard_error_count == 0`) and logic audit passes, extract the chapter's state delta JSON (`characters`, `items`, `evidence`, `timeline`, `foreshadowing_updates`) and settle:
   ```powershell
   .\nf.cmd settle <project_dir> --ch <N> --manuscript <draft.md> --delta-json <delta.json> --lock-rules "<RULE_IDS>"
   ```

### Workflow 4: Mid-Stream Outline Change & Memory Search
- To query historical paragraphs, foreshadowings, or evidence before planning callbacks:
  ```powershell
  .\nf.cmd search <project_dir> "<关键词>"
  ```
- When the author alters future outlines at chapter `K`:
  ```powershell
  .\nf.cmd outline-change <project_dir> --from-ch <K> --outline-ref "<ARC_ID>" --reason "<修改原因>"
  .\nf.cmd resolve-orphan <project_dir> --id "<F_ID>" --action repurpose|abandon --new-ref "<NEW_REF>"
  ```

### Workflow 5: Reference Book Deconstruction (Layer A / B / B′)
1. Chunk a local `.txt` reference novel (0 tokens) into 5-chapter web-UI prompt batches:
   ```powershell
   .\nf.cmd split-book <book.txt> --out-dir <out_dir> --batch-size 5 --max-batches 6
   ```
2. After running batches in Gemini Web UI and abstracting Layer B′ (`portable-structure`), verify all 20 deterministic contract & zero-proper-noun-leakage checks:
   ```powershell
   .\nf.cmd validate-ab --ab <ab.json> --b-prime <b_prime.json> --migration <migration.json>
   ```

### Workflow 6: Style Lab (Multi-Author Fusion, Versioning & Continuous Learning)
1. Register isolated single-author style cards:
   ```powershell
   .\nf.cmd register-author <project_dir> --author-json <author.json> [--sample-txt <sample.txt>]
   ```
2. Fuse dimensions across authors into a versioned `StyleProfile` (capped at `<= 8` negative rules to prevent Constraint Degradation):
   ```powershell
   .\nf.cmd fuse-style <project_dir> --fusion-json <fusion.json>
   .\nf.cmd diff-style <project_dir> --profile-id <id> --v-from 1 --v-to 2
   .\nf.cmd rollback-style <project_dir> --profile-id <id> --to-version 1
   ```
3. Learn from the author's manual edits to AI drafts:
   ```powershell
   .\nf.cmd learn-edits --draft <ai.md> --edited <human.md> --project <project_dir> --profile-id <id> --emit-learning-prompt <out.md>
   ```

### Workflow 7: Structured Plot Options & Staged Conflict Tickets
- Generate `3+1` plot branch options (`A/B/C/CUSTOM`) with genre mixins (`mystery_suspense`, `xianxia_cultivation`, `dungeon_instance`, `urban_profession`, `romance_bond`):
  ```powershell
  .\nf.cmd propose-options <project_dir> --ch <N> --context "<抉择点>" --mixins mystery_suspense,dungeon_instance
  .\nf.cmd save-options <project_dir> --proposal-json <proposals.json>
  .\nf.cmd select-option <project_dir> --decision-id DEC-CH00N --option B --note "<作者微调要求>"
  ```
- Review and resolve soft-warning worldview conflict tickets generated when editing staged `CanonRule`s:
  ```powershell
  .\nf.cmd list-conflicts <project_dir> --status open
  .\nf.cmd resolve-conflict <project_dir> --ticket-id CF-0001 --status resolved --note "顺势圆回为旧传言"
  ```
