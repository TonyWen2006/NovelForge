"""Data contracts for NovelForge v2 (zero third-party runtime dependencies)."""

from .canon import (
    AutonomyLevel,
    CanonRule,
    ConflictTicket,
    EvidenceLevel,
    PlanningMode,
    StageType,
    StyleProfile,
)
from .deconstruct import (
    OriginalOutlineMigration,
    PortablePattern,
    PortableStructureSpec,
    SourceDeconstructionBatch,
)
from .state import (
    BeatPlan,
    BranchOption,
    CharacterState,
    ChapterPlan,
    EvidenceClaim,
    ForeshadowingEntry,
    ForeshadowingStatus,
    ItemState,
    ProjectLedger,
    TimelineEvent,
    TransitionType,
)

__all__ = [
    "AutonomyLevel",
    "BeatPlan",
    "BranchOption",
    "CanonRule",
    "CharacterState",
    "ChapterPlan",
    "ConflictTicket",
    "EvidenceClaim",
    "EvidenceLevel",
    "ForeshadowingEntry",
    "ForeshadowingStatus",
    "ItemState",
    "OriginalOutlineMigration",
    "PlanningMode",
    "PortablePattern",
    "PortableStructureSpec",
    "ProjectLedger",
    "SourceDeconstructionBatch",
    "StageType",
    "StyleProfile",
    "TimelineEvent",
    "TransitionType",
]
