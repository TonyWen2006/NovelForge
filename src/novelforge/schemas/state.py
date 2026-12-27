"""State ledger, evidence tiers, foreshadowing lifecycle, and beat/chapter schemas."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from .canon import AutonomyLevel, CanonRule, ConflictTicket, EvidenceLevel, PlanningMode


class ForeshadowingStatus(str, Enum):
    PLANTED = "planted"
    ADVANCING = "advancing"
    PARTIAL_PAYOFF = "partial_payoff"
    RESOLVED = "resolved"
    ORPHANED = "orphaned"
    ABANDONED = "abandoned"


class TransitionType(str, Enum):
    CONTINUOUS_BRIDGE = "continuous_bridge"
    HARD_CUT = "hard_cut"
    TIME_SKIP = "time_skip"
    HOOK_MATCH_CUT = "hook_match_cut"


VALID_HOOK_TYPES = {
    "question",
    "decision",
    "consequence",
    "deadline",
    "reversal",
    "new_opportunity",
}

VALID_OPEN_STATES = {"open", "closed", "locked", "n/a"}


@dataclass
class EvidenceClaim:
    """Fact attached to an explicit evidence source & certainty tier (NF-EVIDENCE-01)."""

    id: str
    source: str
    level: str  # witnessed | recorded | reported | hypothesis
    claim: str
    chapter: int = 1

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.id.strip():
            errors.append("EvidenceClaim.id cannot be empty")
        if self.level not in {e.value for e in EvidenceLevel}:
            errors.append(f"Invalid EvidenceClaim.level '{self.level}' in {self.id}")
        if not self.claim.strip():
            errors.append(f"EvidenceClaim.claim cannot be empty in {self.id}")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvidenceClaim:
        return cls(
            id=str(data["id"]),
            source=str(data["source"]),
            level=str(data["level"]),
            claim=str(data["claim"]),
            chapter=int(data.get("chapter", 1)),
        )


@dataclass
class ItemState:
    """Object state tracking to prevent intra/cross-chapter amnesia (NF-STATE-01)."""

    item_id: str
    name: str
    holder: str
    location: str
    open_state: str = "n/a"  # open | closed | locked | n/a
    condition: str = "normal"
    notes: str = ""
    last_updated_ch: int = 1
    visible_to: list[str] | None = None

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.open_state not in VALID_OPEN_STATES:
            errors.append(f"Invalid open_state '{self.open_state}' for item {self.item_id}")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ItemState:
        return cls(
            item_id=str(data["item_id"]),
            name=str(data["name"]),
            holder=str(data.get("holder", "")),
            location=str(data.get("location", "")),
            open_state=str(data.get("open_state", "n/a")),
            condition=str(data.get("condition", "normal")),
            notes=str(data.get("notes", "")),
            visible_to=data.get("visible_to"),
            last_updated_ch=int(data.get("last_updated_ch", 1)),
        )


@dataclass
class CharacterState:
    """Character state card with goals, resources, and evidence-backed knowledge."""

    char_id: str
    name: str
    role: str
    core_trait: str
    goal: str = ""
    faction: str = ""
    location: str = ""
    condition: str = "normal"
    resources: list[str] = field(default_factory=list)
    known_evidence_ids: list[str] = field(default_factory=list)
    relations: dict[str, str] = field(default_factory=dict)
    last_updated_ch: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CharacterState:
        return cls(
            char_id=str(data["char_id"]),
            name=str(data["name"]),
            role=str(data.get("role", "配角")),
            core_trait=str(data.get("core_trait", "")),
            goal=str(data.get("goal", "")),
            faction=str(data.get("faction", "")),
            location=str(data.get("location", "")),
            condition=str(data.get("condition", "normal")),
            resources=list(data.get("resources", [])),
            known_evidence_ids=list(data.get("known_evidence_ids", [])),
            relations=dict(data.get("relations", {})),
            last_updated_ch=int(data.get("last_updated_ch", 1)),
        )


@dataclass
class TimelineEvent:
    """Relative timeline & scene accessibility entry (NF-TIME-01)."""

    event_id: str
    chapter: int
    relative_time: str
    location: str
    summary: str
    accessibility: str = "public"  # public | restricted | locked_exterior_only | heard_only
    evidence_level: str = EvidenceLevel.WITNESSED.value
    participant_ids: list[str] = field(default_factory=list)
    start_minute: int | None = None
    end_minute: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimelineEvent:
        return cls(
            event_id=str(data["event_id"]),
            chapter=int(data["chapter"]),
            relative_time=str(data["relative_time"]),
            location=str(data["location"]),
            summary=str(data["summary"]),
            accessibility=str(data.get("accessibility", "public")),
            evidence_level=str(data.get("evidence_level", EvidenceLevel.WITNESSED.value)),
            participant_ids=list(data.get("participant_ids", [])),
            start_minute=data.get("start_minute"),
            end_minute=data.get("end_minute"),
        )


@dataclass
class ForeshadowingEntry:
    """Structured foreshadowing lifecycle with anti-duplicate advance & cascade orphan support."""

    id: str
    question: str
    plant_ch: int
    payoff_condition: str
    status: str = ForeshadowingStatus.PLANTED.value
    advances: list[dict[str, Any]] = field(default_factory=list)
    partial_payoff_ch: int | None = None
    resolved_ch: int | None = None
    planned_payoff_ref: str = ""  # e.g. "VOL1-ARC1-CH15" for outline-change cascade detection
    associated_locations: list[str] = field(default_factory=list)
    associated_characters: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    orphan_reason: str = ""
    orphan_resolution: str = ""  # "" | "repurpose" | "abandon"

    def record_advance(self, ch: int, new_information: str) -> None:
        if self.status not in {"planted", "advancing", "partial_payoff"}:
            raise ValueError("Inactive thread")
        if self.advances and ch < self.advances[-1]["ch"]:
            raise ValueError("Out of order advance")
        if ch < self.plant_ch:
            raise ValueError(f"Cannot advance foreshadowing {self.id} at ch {ch} before plant_ch {self.plant_ch}")
        cleaned = new_information.strip()
        if not cleaned:
            raise ValueError("Foreshadowing advance requires non-empty new_information")
        for existing in self.advances:
            if existing.get("new_information", "").strip() == cleaned:
                raise ValueError(
                    f"Duplicate advance information for {self.id}: repeating the same clue does not count as progress"
                )
        self.advances.append({"ch": ch, "new_information": cleaned})
        if self.status == ForeshadowingStatus.PLANTED.value:
            self.status = ForeshadowingStatus.ADVANCING.value

    def validate(self) -> list[str]:
        errors: list[str] = []
        valid_statuses = {s.value for s in ForeshadowingStatus}
        if self.status not in valid_statuses:
            errors.append(f"Invalid foreshadowing status '{self.status}' on {self.id}")
        if self.plant_ch < 1:
            errors.append(f"plant_ch must be >= 1 on {self.id}")
        seen_infos: set[str] = set()
        for adv in self.advances:
            ch = int(adv.get("ch", 0))
            info = str(adv.get("new_information", "")).strip()
            if ch < self.plant_ch:
                errors.append(f"Foreshadowing {self.id} advanced at ch {ch} before plant_ch {self.plant_ch}")
            if not info:
                errors.append(f"Foreshadowing {self.id} has empty new_information at ch {ch}")
            elif info in seen_infos:
                errors.append(f"Foreshadowing {self.id} has duplicate advance info: '{info}'")
            seen_infos.add(info)
        if self.partial_payoff_ch is not None and self.partial_payoff_ch < self.plant_ch:
            errors.append(f"Foreshadowing {self.id} partial_payoff_ch < plant_ch")
        if self.resolved_ch is not None and self.resolved_ch < self.plant_ch:
            errors.append(f"Foreshadowing {self.id} resolved_ch < plant_ch")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ForeshadowingEntry:
        raw_status = str(data.get("status") or data.get("status_at_ch5") or ForeshadowingStatus.PLANTED.value).lower()
        status_map = {
            "open": ForeshadowingStatus.ADVANCING.value if data.get("advances") else ForeshadowingStatus.PLANTED.value,
            "partial_payoff": ForeshadowingStatus.PARTIAL_PAYOFF.value,
            "resolved": ForeshadowingStatus.RESOLVED.value,
            "payoff": ForeshadowingStatus.RESOLVED.value,
        }
        norm_status = status_map.get(raw_status, raw_status)
        return cls(
            id=str(data["id"]),
            question=str(data["question"]),
            plant_ch=int(data["plant_ch"]),
            payoff_condition=str(data.get("payoff_condition", "")),
            status=norm_status,
            advances=list(data.get("advances", [])),
            partial_payoff_ch=int(data["partial_payoff_ch"]) if data.get("partial_payoff_ch") is not None else None,
            resolved_ch=int(data["resolved_ch"]) if data.get("resolved_ch") is not None else None,
            planned_payoff_ref=str(data.get("planned_payoff_ref", "")),
            associated_locations=list(data.get("associated_locations", [])),
            associated_characters=list(data.get("associated_characters", [])),
            evidence_refs=list(data.get("evidence_refs", [])),
            orphan_reason=str(data.get("orphan_reason", "")),
            orphan_resolution=str(data.get("orphan_resolution", "")),
        )


@dataclass
class BranchOption:
    """Structured option card for `ai_propose_options` protocol."""

    option_id: str  # A | B | C | D | CUSTOM
    archetype: str
    core_conflict: str
    foreshadowing_impact: dict[str, list[str]] = field(
        default_factory=lambda: {"payoff": [], "advance": [], "plant": []}
    )
    character_deltas: list[str] = field(default_factory=list)
    estimated_span: str = "1-2 章"
    tone_pacing: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BranchOption:
        return cls(
            option_id=str(data["option_id"]),
            archetype=str(data["archetype"]),
            core_conflict=str(data["core_conflict"]),
            foreshadowing_impact=dict(data.get("foreshadowing_impact", {})),
            character_deltas=list(data.get("character_deltas", [])),
            estimated_span=str(data.get("estimated_span", "1-2 章")),
            tone_pacing=str(data.get("tone_pacing", "")),
        )


@dataclass
class BeatPlan:
    """Single cinematic beat inside a chapter with word quota & transition type."""

    beat_id: str
    order: int
    word_budget: int
    transition_type: str
    location: str
    summary: str
    scene_type: str = "general"  # thriller | dialogue | conflict | transition | general
    foreshadowing_refs: list[str] = field(default_factory=list)
    pattern_function_id: str = ""  # e.g. "P-01.establish_discrepancy"
    status: str = "active"  # active | stale | completed

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.transition_type not in {t.value for t in TransitionType}:
            errors.append(f"Invalid transition_type '{self.transition_type}' in beat {self.beat_id}")
        if self.word_budget <= 0:
            errors.append(f"Beat {self.beat_id} word_budget must be > 0")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BeatPlan:
        return cls(
            beat_id=str(data["beat_id"]),
            order=int(data.get("order", 1)),
            word_budget=int(data.get("word_budget", 800)),
            transition_type=str(data.get("transition_type", TransitionType.HARD_CUT.value)),
            location=str(data.get("location", "")),
            summary=str(data["summary"]),
            scene_type=str(data.get("scene_type", "general")),
            foreshadowing_refs=list(data.get("foreshadowing_refs", [])),
            pattern_function_id=str(data.get("pattern_function_id", "")),
            status=str(data.get("status", "active")),
        )


@dataclass
class ChapterPlan:
    """Chapter blueprint with autonomy settings, emotion curve, detail budget, and hook type."""

    ch: int
    title: str
    goal: str
    outline_ref: str = "VOL1-ARC1"
    autonomy_level: int | None = None
    mode: str = PlanningMode.USER_GUIDED.value
    target_min_cjk: int = 2400
    target_max_cjk: int = 2850
    beats: list[BeatPlan] = field(default_factory=list)
    detail_budget: dict[str, int] = field(default_factory=lambda: {"core": 60, "interaction": 25, "context": 15})
    emotion: dict[str, int] = field(default_factory=lambda: {"start": 0, "peak": 2, "end": 1})
    hook: dict[str, str] = field(default_factory=lambda: {"type": "question", "text": ""})
    pov_id: str = ""
    cast_ids: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    rule_refs: list[str] = field(default_factory=list)
    scene_signature: dict[str, str] = field(default_factory=dict)
    status: str = "planned"  # planned | drafted | settled | stale

    order_checks: list[list[str]] = field(default_factory=list)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not isinstance(self.order_checks,list) or len(self.order_checks)>12:
            errors.append("因果顺序最多 12 组")
        else:
            for pair in self.order_checks:
                if (not isinstance(pair,list) or len(pair)!=2 or
                        not all(isinstance(x,str) and len(x.split("|"))<=5 for x in pair)):
                    errors.append("每组应为两个事件，每个事件最多五种写法")
                    continue
                first,second = (x.split("|") for x in pair)
                if (any(not 2<=len(x)<=40 or x!=x.strip() or len(x.splitlines())!=1
                        for x in first+second)
                        or any(a in b or b in a for a in first for b in second)):
                    errors.append("每种写法应为 2–40 字，前后事件的短语不能互相包含")
        if self.autonomy_level is not None and self.autonomy_level not in range(1, 5):
            errors.append("Invalid autonomy level")
        if self.ch < 1:
            errors.append("ChapterPlan.ch must be >= 1")
        if self.target_min_cjk <= 0 or self.target_max_cjk < self.target_min_cjk:
            errors.append(f"Invalid target CJK range [{self.target_min_cjk}, {self.target_max_cjk}]")
        if sum(self.detail_budget.values()) != 100:
            errors.append(f"Chapter {self.ch} detail_budget must sum to 100, got {sum(self.detail_budget.values())}")
        for k in ("start", "peak", "end"):
            if k not in self.emotion:
                errors.append(f"Chapter {self.ch} emotion missing key '{k}'")
            elif not (-5 <= int(self.emotion[k]) <= 5):
                errors.append(f"Chapter {self.ch} emotion['{k}']={self.emotion[k]} out of [-5, 5]")
        hook_type = self.hook.get("type", "")
        if hook_type not in VALID_HOOK_TYPES:
            errors.append(f"Chapter {self.ch} invalid hook type '{hook_type}'")
        for beat in self.beats:
            errors.extend(beat.validate())
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChapterPlan:
        beats = [BeatPlan.from_dict(b) for b in data.get("beats", [])]
        return cls(
            ch=int(data["ch"]),
            title=str(data["title"]),
            goal=str(data["goal"]),
            outline_ref=str(data.get("outline_ref", "VOL1-ARC1")),
            autonomy_level=int(data["autonomy_level"]) if data.get("autonomy_level") is not None else None,
            pov_id=str(data.get("pov_id", "")),
            cast_ids=list(data.get("cast_ids", [])),
            evidence_refs=list(data.get("evidence_refs", [])),
            rule_refs=list(data.get("rule_refs", [])),
            scene_signature=dict(data.get("scene_signature", {})),
            order_checks=data.get("order_checks", []),
            mode=str(data.get("mode", PlanningMode.USER_GUIDED.value)),
            target_min_cjk=int(data.get("target_min_cjk", 2400)),
            target_max_cjk=int(data.get("target_max_cjk", 2850)),
            beats=beats,
            detail_budget={k: int(v) for k, v in data.get("detail_budget", {"core": 60, "interaction": 25, "context": 15}).items()},
            emotion={k: int(v) for k, v in data.get("emotion", {"start": 0, "peak": 2, "end": 1}).items()},
            hook={k: str(v) for k, v in data.get("hook", {"type": "question", "text": ""}).items()},
            status=str(data.get("status", "planned")),
        )


@dataclass
class ProjectLedger:
    """Master state ledger persisted per novel project."""

    project_name: str
    genre: str
    revision: int = 0
    planned_threads: dict[str, dict] = field(default_factory=dict)
    outline_source: dict = field(default_factory=dict)
    current_stage: str = "early"
    default_autonomy: int = AutonomyLevel.COLLABORATIVE.value
    active_style_profile: str = "default"
    settled_chapters: list[int] = field(default_factory=list)
    recent_hook_types: list[dict[str, Any]] = field(default_factory=list)
    canon_rules: dict[str, CanonRule] = field(default_factory=dict)
    characters: dict[str, CharacterState] = field(default_factory=dict)
    items: dict[str, ItemState] = field(default_factory=dict)
    evidence: dict[str, EvidenceClaim] = field(default_factory=dict)
    timeline: list[TimelineEvent] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    foreshadowings: dict[str, ForeshadowingEntry] = field(default_factory=dict)
    chapter_plans: dict[int, ChapterPlan] = field(default_factory=dict)
    conflict_tickets: list[ConflictTicket] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "genre": self.genre,
            "revision": self.revision,
            "planned_threads": self.planned_threads,
            "outline_source": self.outline_source,
            "current_stage": self.current_stage,
            "default_autonomy": self.default_autonomy,
            "active_style_profile": self.active_style_profile,
            "settled_chapters": sorted(set(self.settled_chapters)),
            "recent_hook_types": self.recent_hook_types,
            "canon_rules": {k: v.to_dict() for k, v in self.canon_rules.items()},
            "characters": {k: v.to_dict() for k, v in self.characters.items()},
            "items": {k: v.to_dict() for k, v in self.items.items()},
            "evidence": {k: v.to_dict() for k, v in self.evidence.items()},
            "timeline": [t.to_dict() for t in self.timeline],
            "changes": self.changes,
            "foreshadowings": {k: v.to_dict() for k, v in self.foreshadowings.items()},
            "chapter_plans": {str(k): v.to_dict() for k, v in self.chapter_plans.items()},
            "conflict_tickets": [c.to_dict() for c in self.conflict_tickets],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectLedger:
        return cls(
            project_name=str(data["project_name"]),
            genre=str(data.get("genre", "通用")),
            revision=int(data.get("revision", 0)),
            planned_threads=dict(data.get("planned_threads", {})),
            outline_source=dict(data.get("outline_source", {})),
            current_stage=str(data.get("current_stage", "early")),
            default_autonomy=int(data.get("default_autonomy", AutonomyLevel.COLLABORATIVE.value)),
            active_style_profile=str(data.get("active_style_profile", "default")),
            settled_chapters=[int(x) for x in data.get("settled_chapters", [])],
            recent_hook_types=list(data.get("recent_hook_types", [])),
            canon_rules={k: CanonRule.from_dict(v) for k, v in data.get("canon_rules", {}).items()},
            characters={k: CharacterState.from_dict(v) for k, v in data.get("characters", {}).items()},
            items={k: ItemState.from_dict(v) for k, v in data.get("items", {}).items()},
            evidence={k: EvidenceClaim.from_dict(v) for k, v in data.get("evidence", {}).items()},
            timeline=[TimelineEvent.from_dict(t) for t in data.get("timeline", [])],
            changes=list(data.get("changes", [])),
            foreshadowings={k: ForeshadowingEntry.from_dict(v) for k, v in data.get("foreshadowings", {}).items()},
            chapter_plans={int(k): ChapterPlan.from_dict(v) for k, v in data.get("chapter_plans", {}).items()},
            conflict_tickets=[ConflictTicket.from_dict(c) for c in data.get("conflict_tickets", [])],
        )
