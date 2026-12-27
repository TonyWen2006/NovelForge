"""Multi-author style library, slot-based style fusion, version history, and continuous edit learning.

Prevents Constraint Degradation by enforcing concise rule budgets (<= 8 negative rules, <= 900 chars)
and dynamically loading scene-matched exemplars rather than concatenating bloated author `.md` files.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..schemas.canon import StyleProfile
from .ledger import load_style_profile, save_style_profile
from .linter import DEFAULT_AI_CLICHES, compute_style_fingerprint

VALID_STYLE_SLOTS = ("perspective", "pacing_syntax", "dialogue_voice", "detail_focus")

SLOT_LABELS = {
    "perspective": "1. 叙事视角与距离感",
    "pacing_syntax": "2. 句式、分段与节奏",
    "dialogue_voice": "3. 对话声线特征",
    "detail_focus": "4. 描写偏好与留白（详略习惯）",
}


@dataclass
class AuthorStyleCard:
    """Isolated single-author style card stored under `styles/authors/<author_id>.json`."""

    author_id: str
    author_name: str
    source_works: list[str] = field(default_factory=list)
    dimensions: dict[str, str] = field(default_factory=dict)  # slot -> concise directive
    negative_rules: list[str] = field(default_factory=list)
    exemplars: dict[str, str] = field(default_factory=dict)  # scene_type -> exemplar prose
    fingerprint: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.author_id.strip():
            errors.append("author_id cannot be empty")
        unknown_slots = set(self.dimensions.keys()) - set(VALID_STYLE_SLOTS)
        if unknown_slots:
            errors.append(f"Unknown style dimension slots: {sorted(unknown_slots)}")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuthorStyleCard:
        return cls(
            author_id=str(data["author_id"]),
            author_name=str(data["author_name"]),
            source_works=list(data.get("source_works", [])),
            dimensions={k: str(v) for k, v in data.get("dimensions", {}).items()},
            negative_rules=[str(r) for r in data.get("negative_rules", [])],
            exemplars={k: str(v) for k, v in data.get("exemplars", {}).items()},
            fingerprint=dict(data.get("fingerprint", {})),
        )


def get_author_card_path(project_dir: Path, author_id: str) -> Path:
    return project_dir / "styles" / "authors" / f"{author_id}.json"


def register_author_style(
    project_dir: Path,
    card: AuthorStyleCard,
    sample_text: str = "",
) -> Path:
    """Save an isolated single-author style card (plus human-readable `.md` view)."""
    errs = card.validate()
    if errs:
        raise ValueError("; ".join(errs))

    if sample_text.strip() and not card.fingerprint:
        card.fingerprint = compute_style_fingerprint(sample_text, exclude_title_line=True)

    json_path = get_author_card_path(project_dir, card.author_id)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(card.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    # Also render a clean `.md` companion for easy human reading/editing
    md_lines = [f"# 作者文风档案：{card.author_name} (`{card.author_id}`)\n"]
    if card.source_works:
        md_lines.append(f"- 代表样本作品：{', '.join(card.source_works)}\n")
    for slot in VALID_STYLE_SLOTS:
        if slot in card.dimensions:
            md_lines.append(f"## {SLOT_LABELS[slot]}\n{card.dimensions[slot]}\n")
    if card.negative_rules:
        md_lines.append("## 5. 风格负向红线（Don'ts）")
        for r in card.negative_rules:
            md_lines.append(f"- {r}")
        md_lines.append("")
    md_path = project_dir / "styles" / "authors" / f"{card.author_id}.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    return json_path


def load_author_style(project_dir: Path, author_id: str) -> AuthorStyleCard:
    path = get_author_card_path(project_dir, author_id)
    if not path.exists():
        raise FileNotFoundError(f"Author style '{author_id}' not found at {path}")
    return AuthorStyleCard.from_dict(json.loads(path.read_text(encoding="utf-8")))


def _profile_history_dir(project_dir: Path) -> Path:
    d = project_dir / "styles" / "profiles" / ".history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def snapshot_style_profile(project_dir: Path, profile: StyleProfile) -> Path:
    """Persist a versioned snapshot `styles/profiles/.history/<profile_id>.v<version>.json`."""
    snap_path = _profile_history_dir(project_dir) / f"{profile.profile_id}.v{profile.version}.json"
    snap_path.write_text(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return snap_path


def fuse_author_styles(
    project_dir: Path,
    profile_id: str,
    name: str,
    slot_mapping: dict[str, str],  # slot -> author_id
    exemplar_mapping: dict[str, str] | None = None,  # scene_type -> author_id
    max_negative_rules: int = 8,
    max_rules_chars: int = 900,
    extra_banned_phrases: list[str] | None = None,
    era_blacklist: list[str] | None = None,
) -> StyleProfile:
    """Synthesize a new StyleProfile by selecting specific dimensions across isolated authors.

    Enforces strict anti-hallucination rule caps (`max_negative_rules` & `max_rules_chars`).
    """
    unknown = set(slot_mapping.keys()) - set(VALID_STYLE_SLOTS)
    if unknown:
        raise ValueError(f"Invalid fusion slots: {sorted(unknown)}")

    referenced_ids = sorted(set(slot_mapping.values()) | set((exemplar_mapping or {}).values()))
    cards = {aid: load_author_style(project_dir, aid) for aid in referenced_ids}

    sections: list[str] = []
    for slot in VALID_STYLE_SLOTS:
        aid = slot_mapping.get(slot)
        if aid and slot in cards[aid].dimensions:
            directive = cards[aid].dimensions[slot].strip()
            sections.append(f"#### {SLOT_LABELS[slot]}\n{directive}")

    # Merge & deduplicate negative rules across contributing authors, capped at max_negative_rules
    merged_donts: list[str] = []
    for aid in slot_mapping.values():
        for rule in cards[aid].negative_rules:
            cleaned = rule.strip()
            if cleaned and cleaned not in merged_donts:
                merged_donts.append(cleaned)
    capped_donts = merged_donts[:max_negative_rules]
    if capped_donts:
        dont_block = "#### 5. 风格负向红线（Don'ts）\n" + "\n".join(f"- {r}" for r in capped_donts)
        sections.append(dont_block)

    rules_md = "\n\n".join(sections)
    if len(rules_md) > max_rules_chars:
        rules_md = rules_md[: max_rules_chars - 3].rstrip() + "..."

    # Assemble scene-specific exemplars without mixing authors within the same scene exemplar
    fused_exemplars: dict[str, str] = {}
    if exemplar_mapping:
        for scene_type, aid in exemplar_mapping.items():
            if scene_type in cards[aid].exemplars:
                fused_exemplars[scene_type] = cards[aid].exemplars[scene_type]
    else:
        for aid in referenced_ids:
            for stype, ex in cards[aid].exemplars.items():
                fused_exemplars.setdefault(stype, ex)

    # Determine next version number if profile already exists
    next_version = 1
    existing_path = project_dir / "styles" / "profiles" / f"{profile_id}.json"
    if existing_path.exists():
        old_prof = load_style_profile(project_dir, profile_id)
        next_version = old_prof.version + 1

    profile = StyleProfile(
        profile_id=profile_id,
        name=name,
        rules_markdown=rules_md,
        base_authors=referenced_ids,
        dimension_sources=dict(slot_mapping),
        version=next_version,
        exemplars=fused_exemplars,
        banned_phrases=list(dict.fromkeys([*DEFAULT_AI_CLICHES, *(extra_banned_phrases or [])])),
        era_blacklist=list(era_blacklist or []),
    )
    save_style_profile(project_dir, profile)
    snapshot_style_profile(project_dir, profile)
    return profile


def list_style_versions(project_dir: Path, profile_id: str) -> list[int]:
    hist_dir = _profile_history_dir(project_dir)
    versions: list[int] = []
    prefix = f"{profile_id}.v"
    for f in hist_dir.glob(f"{profile_id}.v*.json"):
        num_str = f.stem[len(prefix) :]
        if num_str.isdigit():
            versions.append(int(num_str))
    return sorted(versions)


def diff_style_versions(project_dir: Path, profile_id: str, v_from: int, v_to: int) -> str:
    hist_dir = _profile_history_dir(project_dir)
    p1 = hist_dir / f"{profile_id}.v{v_from}.json"
    p2 = hist_dir / f"{profile_id}.v{v_to}.json"
    if not p1.exists() or not p2.exists():
        raise FileNotFoundError(f"Snapshot missing for {profile_id} v{v_from} or v{v_to}")
    t1 = p1.read_text(encoding="utf-8").splitlines(keepends=True)
    t2 = p2.read_text(encoding="utf-8").splitlines(keepends=True)
    return "".join(difflib.unified_diff(t1, t2, fromfile=f"{profile_id}.v{v_from}", tofile=f"{profile_id}.v{v_to}"))


def rollback_style_version(project_dir: Path, profile_id: str, target_version: int) -> StyleProfile:
    """Restore an earlier style profile version as a new head version snapshot (non-destructive rollback)."""
    snap_path = _profile_history_dir(project_dir) / f"{profile_id}.v{target_version}.json"
    if not snap_path.exists():
        raise FileNotFoundError(f"Style snapshot v{target_version} not found at {snap_path}")

    restored = StyleProfile.from_dict(json.loads(snap_path.read_text(encoding="utf-8")))
    current_versions = list_style_versions(project_dir, profile_id)
    restored.version = (max(current_versions) + 1) if current_versions else (target_version + 1)
    save_style_profile(project_dir, restored)
    snapshot_style_profile(project_dir, restored)
    return restored


def assemble_style_learning_prompt(
    current_profile: StyleProfile,
    edit_summary: dict[str, Any],
) -> str:
    """Generate a Web-UI prompt that learns personal writing preferences from author revision diffs."""
    changes_json = json.dumps(edit_summary.get("sample_changes", [])[:10], ensure_ascii=False, indent=2)
    return f"""你是一位中文网文文风校准专家。请对比下方【AI 初稿 vs 作者亲手修改稿的差异块】，提炼作者个人的真实语感与删改偏好，用于迭代现有的《{current_profile.name}》(v{current_profile.version})。

【防约束退化硬指标】：
1. 更新后的文风指南总字数仍必须 **<= 800 字**，负向红线总数 **<= 8 条**（如有新增红线，请合并或替换旧的低价值条目，严禁无限累加导致模型僵硬！）。
2. 只提炼具有跨章普适性的用词、句长、对话停顿或留白习惯，忽略仅针对本章具体剧情的事实修改。

### 当前文风指南（v{current_profile.version}）：
{current_profile.rules_markdown}

### 本次作者亲手删改样本（净字数变化：{edit_summary.get('net_cjk_delta', 0)} 字）：
```json
{changes_json}
```

请输出：
1. **作者改稿习惯诊断（3 条以内）**；
2. **可直接替换入库的最新版 `rules_markdown`（<= 800 字）与建议新增的 `banned_phrases`（词表 JSON 数组）**。
"""
