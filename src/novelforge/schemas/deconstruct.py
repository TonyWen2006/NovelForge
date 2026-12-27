"""A / B / B' three-layer book deconstruction and original-outline migration schemas."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class SourceDeconstructionBatch:
    """Layer A (Source Canon Audit) + Layer B (Source Narrative Structure) batch output.

    Strictly isolated from original creative prompts so source proper nouns never leak.
    """

    batch_range: str
    layer_a_canon: dict[str, Any]
    layer_b_structure: dict[str, Any]
    rolling_state_summary: str

    def extract_source_proper_nouns(self) -> list[str]:
        """Collect character and rule names from Layer A for B' leakage scanning."""
        names: list[str] = []
        for ch in self.layer_a_canon.get("characters_and_relations", []):
            raw = str(ch.get("name", "")).strip()
            for part in raw.replace("／", "/").replace("、", "/").split("/"):
                cleaned = part.strip()
                if len(cleaned) >= 2:
                    names.append(cleaned)
        return sorted(set(names))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SourceDeconstructionBatch:
        return cls(
            batch_range=str(data["batch_range"]),
            layer_a_canon=dict(data["layer_a_canon"]),
            layer_b_structure=dict(data["layer_b_structure"]),
            rolling_state_summary=str(data["rolling_state_summary"]),
        )


@dataclass
class PortablePattern:
    """Single reusable abstract narrative formula inside Layer B'."""

    id: str
    name: str
    inputs: list[str]
    beats: list[dict[str, str]]
    allowed_reorder: str = ""
    anti_pattern: str = ""

    def function_ids(self) -> list[str]:
        return [f"{self.id}.{b['function']}" for b in self.beats if "function" in b]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PortablePattern:
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            inputs=list(data.get("inputs", [])),
            beats=list(data.get("beats", [])),
            allowed_reorder=str(data.get("allowed_reorder", "")),
            anti_pattern=str(data.get("anti_pattern", "")),
        )


@dataclass
class PortableStructureSpec:
    """Layer B' (`portable-structure`): sanitized, source-agnostic narrative contract."""

    schema_version: str
    source_type: str
    scope: str
    patterns: list[PortablePattern] = field(default_factory=list)
    emotion_scale: dict[str, Any] = field(default_factory=dict)
    hook_types: list[str] = field(default_factory=list)
    evidence_levels: list[str] = field(default_factory=list)
    continuity_contract: list[str] = field(default_factory=list)

    def all_function_ids(self) -> set[str]:
        funcs: set[str] = set()
        for pat in self.patterns:
            funcs.update(pat.function_ids())
        return funcs

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "source_type": self.source_type,
            "scope": self.scope,
            "patterns": [p.to_dict() for p in self.patterns],
            "emotion_scale": self.emotion_scale,
            "hook_types": self.hook_types,
            "evidence_levels": self.evidence_levels,
            "continuity_contract": self.continuity_contract,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PortableStructureSpec:
        return cls(
            schema_version=str(data["schema_version"]),
            source_type=str(data.get("source_type", "")),
            scope=str(data.get("scope", "")),
            patterns=[PortablePattern.from_dict(p) for p in data.get("patterns", [])],
            emotion_scale=dict(data.get("emotion_scale", {})),
            hook_types=list(data.get("hook_types", [])),
            evidence_levels=list(data.get("evidence_levels", [])),
            continuity_contract=list(data.get("continuity_contract", [])),
        )


@dataclass
class OriginalOutlineMigration:
    """Original novel outline mapped strictly from Layer B' portable functions."""

    title: str
    genre: str
    premise: str
    protagonist: dict[str, Any]
    characters: list[dict[str, Any]]
    foreshadowing_ledger: list[dict[str, Any]]
    chapters: list[dict[str, Any]]
    scope_notes: str = ""
    validation_notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OriginalOutlineMigration:
        return cls(
            title=str(data["title"]),
            genre=str(data["genre"]),
            premise=str(data["premise"]),
            protagonist=dict(data.get("protagonist", {})),
            characters=list(data.get("characters", [])),
            foreshadowing_ledger=list(data.get("foreshadowing_ledger", [])),
            chapters=list(data.get("chapters", [])),
            scope_notes=str(data.get("scope_notes", "")),
            validation_notes=str(data.get("validation_notes", "")),
        )
