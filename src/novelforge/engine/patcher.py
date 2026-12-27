"""Transactional unique-anchor patch engine with diff, backup, rollback, and preservation metrics.

Implements Phase 0 battle-tested rule NF-PATCH-01:
- Exact single-match anchor verification (`match_count == 1`).
- Rejects missing anchors, ambiguous multi-match anchors, and overlapping anchor spans.
- Atomic all-or-nothing execution with automatic backup snapshots and 1-command rollback.
- Quantifies CJK net delta and exact paragraph preservation ratio.
"""

from __future__ import annotations

import difflib
import json
import hashlib
from uuid import uuid4
from .storage import atomic, put
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .linter import count_cjk_chars, split_body_paragraphs


@dataclass
class PatchOp:
    op_id: str
    anchor: str
    replacement: str
    reason: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any], default_index: int = 1) -> PatchOp:
        return cls(
            op_id=str(data.get("op_id", f"P-{default_index:02d}")),
            anchor=str(data["anchor"]),
            replacement=str(data["replacement"]),
            reason=str(data.get("reason", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PatchResult:
    success: bool
    patched_text: str
    errors: list[str] = field(default_factory=list)
    applied_count: int = 0
    cjk_before: int = 0
    cjk_after: int = 0
    net_cjk_delta: int = 0
    paragraphs_before: int = 0
    paragraphs_after: int = 0
    exact_paragraphs_preserved: int = 0
    paragraph_preservation_ratio: float = 1.0
    char_similarity_ratio: float = 1.0
    unified_diff: str = ""
    backup_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("patched_text", None)
        return data


def apply_patches_in_memory(original_text: str, patches: list[PatchOp]) -> PatchResult:
    """Validate all unique anchors atomically and apply patches in memory."""
    norm_original = original_text.replace("\r\n", "\n")
    cjk_before = count_cjk_chars(norm_original)
    orig_paras = split_body_paragraphs(norm_original)

    if not patches:
        return PatchResult(
            success=False,
            patched_text=norm_original,
            errors=["Patch list is empty"],
            cjk_before=cjk_before,
            cjk_after=cjk_before,
            paragraphs_before=len(orig_paras),
            paragraphs_after=len(orig_paras),
            exact_paragraphs_preserved=len(orig_paras),
        )

    errors: list[str] = []
    matched_spans: list[tuple[int, int, PatchOp]] = []

    for op in patches:
        norm_anchor = op.anchor.replace("\r\n", "\n")
        if not norm_anchor.strip():
            errors.append(f"[{op.op_id}] EMPTY_ANCHOR: anchor cannot be empty")
            continue

        # Count all occurrences (including potential overlaps)
        starts: list[int] = []
        pos = 0
        while True:
            idx = norm_original.find(norm_anchor, pos)
            if idx == -1:
                break
            starts.append(idx)
            pos = idx + 1

        if len(starts) == 0:
            preview = norm_anchor[:40].replace("\n", "\\n")
            errors.append(f"[{op.op_id}] ANCHOR_NOT_FOUND: '{preview}...' did not match original text")
        elif len(starts) > 1:
            preview = norm_anchor[:40].replace("\n", "\\n")
            errors.append(
                f"[{op.op_id}] AMBIGUOUS_ANCHOR: '{preview}...' matched {len(starts)} times (must match exactly once)"
            )
        else:
            start = starts[0]
            end = start + len(norm_anchor)
            matched_spans.append((start, end, op))

    # Check overlapping spans
    matched_spans.sort(key=lambda item: item[0])
    for i in range(1, len(matched_spans)):
        prev_start, prev_end, prev_op = matched_spans[i - 1]
        curr_start, curr_end, curr_op = matched_spans[i]
        if curr_start < prev_end:
            errors.append(
                f"[{curr_op.op_id}] OVERLAPPING_ANCHORS: span [{curr_start}, {curr_end}) overlaps with "
                f"[{prev_op.op_id}] span [{prev_start}, {prev_end})"
            )

    if errors:
        return PatchResult(
            success=False,
            patched_text=norm_original,
            errors=errors,
            cjk_before=cjk_before,
            cjk_after=cjk_before,
            paragraphs_before=len(orig_paras),
            paragraphs_after=len(orig_paras),
            exact_paragraphs_preserved=len(orig_paras),
        )

    # Apply replacements from right to left so character indices remain valid
    patched = norm_original
    for start, end, op in reversed(matched_spans):
        norm_rep = op.replacement.replace("\r\n", "\n")
        patched = patched[:start] + norm_rep + patched[end:]

    cjk_after = count_cjk_chars(patched)
    new_paras = split_body_paragraphs(patched)

    # Multiset intersection for exact paragraph preservation count
    remaining_new = list(new_paras)
    preserved = 0
    for p in orig_paras:
        if p in remaining_new:
            preserved += 1
            remaining_new.remove(p)

    para_ratio = round(preserved / max(len(orig_paras), 1), 4)
    char_ratio = round(difflib.SequenceMatcher(None, norm_original, patched).ratio(), 4)
    diff_lines = difflib.unified_diff(
        norm_original.splitlines(keepends=True),
        patched.splitlines(keepends=True),
        fromfile="before_patch.md",
        tofile="after_patch.md",
    )

    return PatchResult(
        success=True,
        patched_text=patched,
        applied_count=len(matched_spans),
        cjk_before=cjk_before,
        cjk_after=cjk_after,
        net_cjk_delta=cjk_after - cjk_before,
        paragraphs_before=len(orig_paras),
        paragraphs_after=len(new_paras),
        exact_paragraphs_preserved=preserved,
        paragraph_preservation_ratio=para_ratio,
        char_similarity_ratio=char_ratio,
        unified_diff="".join(diff_lines),
    )


def apply_patch_file_transactional(
    manuscript_path: Path,
    patches: list[PatchOp],
    backup_dir: Path | None = None,
    min_cjk: int | None = None,
    max_cjk: int | None = None,
) -> PatchResult:
    """Apply unique-anchor patches to a file on disk with backup snapshot and optional CJK bounds gate."""
    original_text = manuscript_path.read_text(encoding="utf-8")
    result = apply_patches_in_memory(original_text, patches)
    if not result.success:
        return result

    if min_cjk is not None and result.cjk_after < min_cjk:
        result.success = False
        result.errors.append(
            f"[NF-LENGTH-01] Post-patch CJK count {result.cjk_after} dropped below min_cjk {min_cjk} (aborted)"
        )
        return result
    if max_cjk is not None and result.cjk_after > max_cjk:
        result.success = False
        result.errors.append(
            f"[NF-LENGTH-01] Post-patch CJK count {result.cjk_after} exceeded max_cjk {max_cjk} (aborted)"
        )
        return result

    target_backup_dir = backup_dir or (manuscript_path.parent / ".nf_backups")
    target_backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_file = target_backup_dir / f"{manuscript_path.stem}.{ts}.{uuid4().hex}.bak{manuscript_path.suffix}"
    atomic(backup_file, manuscript_path.read_bytes())

    manifest_path = target_backup_dir / f"{manuscript_path.name}.history.json"
    history: list[dict[str, Any]] = []
    if manifest_path.exists():
        history = json.loads(manifest_path.read_text(encoding="utf-8"))
    history.append(
        {
            "timestamp": ts,
            "after_hash": hashlib.sha256(result.patched_text.encode()).hexdigest(),
            "target": str(manuscript_path.name),
            "backup_file": str(backup_file.name),
            "applied_count": result.applied_count,
            "cjk_before": result.cjk_before,
            "cjk_after": result.cjk_after,
            "paragraph_preservation_ratio": result.paragraph_preservation_ratio,
        }
    )
    put(manifest_path, history)

    atomic(manuscript_path, result.patched_text.encode())
    result.backup_path = str(backup_file)
    return result


def rollback_last_patch(manuscript_path: Path, backup_dir: Path | None = None) -> Path:
    """Restore a manuscript from its most recent transactional backup snapshot."""
    target_backup_dir = backup_dir or (manuscript_path.parent / ".nf_backups")
    manifest_path = target_backup_dir / f"{manuscript_path.name}.history.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"No patch history found at {manifest_path}")

    history: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not history:
        raise ValueError(f"Patch history is empty for {manuscript_path.name}")

    last_entry = history.pop()
    backup_file = target_backup_dir / last_entry["backup_file"]
    if not backup_file.exists():
        raise FileNotFoundError(f"Backup file missing: {backup_file}")

    if last_entry.get("after_hash") and hashlib.sha256(manuscript_path.read_bytes()).hexdigest() != last_entry["after_hash"]:
        raise RuntimeError("Manuscript changed outside the patch history")
    atomic(manuscript_path, backup_file.read_bytes())
    put(manifest_path, history)
    return backup_file


def extract_author_edit_summary(ai_draft: str, human_edited: str) -> dict[str, Any]:
    """Compare AI draft vs author's manual edit to power continuous personal-style learning."""
    draft_paras = split_body_paragraphs(ai_draft)
    edited_paras = split_body_paragraphs(human_edited)
    matcher = difflib.SequenceMatcher(None, draft_paras, edited_paras)

    modifications: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        modifications.append(
            {
                "op": tag,
                "before": draft_paras[i1:i2],
                "after": edited_paras[j1:j2],
            }
        )

    return {
        "cjk_before": count_cjk_chars(ai_draft),
        "cjk_after": count_cjk_chars(human_edited),
        "net_cjk_delta": count_cjk_chars(human_edited) - count_cjk_chars(ai_draft),
        "change_block_count": len(modifications),
        "sample_changes": modifications[:15],
    }
