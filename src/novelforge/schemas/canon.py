"""Canon, staged worldview, style profile, and conflict-ticket schemas."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class StageType(str, Enum):
    EARLY = "early"
    MID = "mid"
    LATE = "late"


class EvidenceLevel(str, Enum):
    WITNESSED = "witnessed"
    RECORDED = "recorded"
    REPORTED = "reported"
    HYPOTHESIS = "hypothesis"


class AutonomyLevel(int, Enum):
    ASSISTED = 1        # User decides every chapter; AI expands/polishes/checks
    COLLABORATIVE = 2   # User decides main plot; AI designs beats & interactions, user reviews each chapter
    SEMI_AUTO = 3       # User approves volume/arc outline; AI writes 3-5 chapters until branch/major change
    FULL_AUTO = 4       # User gives premise; AI plans, writes, reviews, and settles autonomously


class PlanningMode(str, Enum):
    AI_PROPOSE_OPTIONS = "ai_propose_options"
    USER_GUIDED = "user_guided"
    AI_AUTONOMOUS = "ai_autonomous"


@dataclass
class CanonRule:
    """Staged worldview / power-system / faction rule with Phase 2 conflict-propagation anchors."""

    id: str
    title: str
    category: str  # 世界观 | 力量体系 | 势力 | 物品 | 规则
    summary: str
    stage: str = StageType.EARLY.value
    canon_locked: bool = False
    version: int = 1
    certainty: str = EvidenceLevel.WITNESSED.value
    evidence_source: str = "author_canon"
    depends_on: list[str] = field(default_factory=list)
    referenced_by: dict[str, list[str]] = field(
        default_factory=lambda: {
            "foreshadowings": [],
            "characters": [],
            "outlines": [],
            "chapters": [],
        }
    )

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.id.strip():
            errors.append("CanonRule.id cannot be empty")
        if self.stage not in {s.value for s in StageType}:
            errors.append(f"Invalid CanonRule.stage: {self.stage}")
        if self.certainty not in {e.value for e in EvidenceLevel}:
            errors.append(f"Invalid CanonRule.certainty: {self.certainty}")
        if self.version < 1:
            errors.append("CanonRule.version must be >= 1")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CanonRule:
        refs = data.get("referenced_by") or {}
        normalized_refs = {
            "foreshadowings": list(refs.get("foreshadowings", [])),
            "characters": list(refs.get("characters", [])),
            "outlines": list(refs.get("outlines", [])),
            "chapters": [str(x) for x in refs.get("chapters", [])],
        }
        return cls(
            id=str(data["id"]),
            title=str(data["title"]),
            category=str(data.get("category", "世界观")),
            summary=str(data["summary"]),
            stage=str(data.get("stage", StageType.EARLY.value)),
            canon_locked=bool(data.get("canon_locked", False)),
            version=int(data.get("version", 1)),
            certainty=str(data.get("certainty", EvidenceLevel.WITNESSED.value)),
            evidence_source=str(data.get("evidence_source", "author_canon")),
            depends_on=list(data.get("depends_on", [])),
            referenced_by=normalized_refs,
        )


@dataclass
class ConflictTicket:
    """Reserved soft-warning conflict ticket schema (mounted in Phase 2/3)."""

    ticket_id: str
    trigger: str
    affected_target: dict[str, Any]
    conflict_reason: str
    suggested_resolutions: list[str] = field(default_factory=list)
    status: str = "open"  # open | resolved | ignored
    severity: str = "warning"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConflictTicket:
        return cls(
            ticket_id=str(data["ticket_id"]),
            trigger=str(data["trigger"]),
            affected_target=dict(data.get("affected_target", {})),
            conflict_reason=str(data["conflict_reason"]),
            suggested_resolutions=list(data.get("suggested_resolutions", [])),
            status=str(data.get("status", "open")),
            severity=str(data.get("severity", "warning")),
        )


@dataclass
class StyleProfile:
    """Isolated single-author or multi-author fused writing preference profile."""

    profile_id: str
    name: str
    rules_markdown: str
    base_authors: list[str] = field(default_factory=list)
    dimension_sources: dict[str, str] = field(default_factory=dict)
    version: int = 1
    exemplars: dict[str, str] = field(default_factory=dict)  # scene_type -> exemplar text
    banned_phrases: list[str] = field(default_factory=list)
    era_blacklist: list[str] = field(default_factory=list)
    fingerprint: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StyleProfile:
        return cls(
            profile_id=str(data["profile_id"]),
            name=str(data["name"]),
            rules_markdown=str(data.get("rules_markdown", "")),
            base_authors=list(data.get("base_authors", [])),
            dimension_sources=dict(data.get("dimension_sources", {})),
            version=int(data.get("version", 1)),
            exemplars=dict(data.get("exemplars", {})),
            banned_phrases=list(data.get("banned_phrases", [])),
            era_blacklist=list(data.get("era_blacklist", [])),
            fingerprint=dict(data.get("fingerprint", {})),
        )
