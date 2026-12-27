"""Structured plot branch option protocol (`ai_propose_options`), autonomy hierarchy, and genre mixins."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..schemas.canon import AutonomyLevel, PlanningMode
from ..schemas.state import BranchOption, ForeshadowingStatus
from .ledger import load_ledger, cascade_outline_change
from .storage import put


@dataclass
class GenreMixin:
    """Composable genre capability pack loaded on-demand per project or arc."""

    mixin_id: str
    name: str
    mechanic_mode: str  # none | light_state | explicit_mechanics
    writing_directives: list[str] = field(default_factory=list)
    extra_era_blacklist: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GenreMixin:
        return cls(
            mixin_id=str(data["mixin_id"]),
            name=str(data["name"]),
            mechanic_mode=str(data.get("mechanic_mode", "light_state")),
            writing_directives=list(data.get("writing_directives", [])),
            extra_era_blacklist=list(data.get("extra_era_blacklist", [])),
        )


BUILTIN_GENRE_MIXINS: dict[str, GenreMixin] = {
    "mystery_suspense": GenreMixin(
        mixin_id="mystery_suspense",
        name="诡异悬疑/推理调查模块",
        mechanic_mode="light_state",
        writing_directives=[
            "严格分离所见证据与角色猜测，每次调查只允许解开半层谜团并引出新疑点。",
            "压迫感依靠感官反常细节与生活日常的反差营造，严禁廉价惊吓词汇。",
        ],
    ),
    "xianxia_cultivation": GenreMixin(
        mixin_id="xianxia_cultivation",
        name="修仙/玄幻力量进阶模块",
        mechanic_mode="light_state",
        writing_directives=[
            "战斗与破境必须体现资源消耗、代价与信息差博弈，严禁无代价秒杀或机械报境界。",
        ],
        extra_era_blacklist=["银行卡", "手机", "微信", "汽车", "电灯", "塑料", "基因"],
    ),
    "dungeon_instance": GenreMixin(
        mixin_id="dungeon_instance",
        name="无限流/封闭副本连续推进模块",
        mechanic_mode="explicit_mechanics",
        writing_directives=[
            "副本内规则、存活人数、倒计时与持有道具必须在每次阶段转换时保持严密闭环。",
            "出副本回归主世界时，必须触发至少 1 条副本前的铺垫或关系呼应（Callback）。",
        ],
    ),
    "urban_profession": GenreMixin(
        mixin_id="urban_profession",
        name="行业现实/职场制度博弈模块",
        mechanic_mode="light_state",
        writing_directives=[
            "冲突需落回具体业务流程、权责边界与利益交换，避免空喊口号解决制度矛盾。",
        ],
    ),
    "romance_bond": GenreMixin(
        mixin_id="romance_bond",
        name="情感羁绊/双人拉扯模块",
        mechanic_mode="none",
        writing_directives=[
            "感情升温通过共同经历的具体小事、拌嘴停顿与微动作体现，后续重逢或重游旧地需触发自然记忆呼应。",
        ],
    ),
}


def resolve_effective_autonomy(
    project_default: int,
    volume_autonomy: int | None = None,
    arc_autonomy: int | None = None,
    scene_autonomy: int | None = None,
) -> dict[str, Any]:
    """Resolve effective AI autonomy level (1..4) and planning mode at the finest configured granularity."""
    level = scene_autonomy or arc_autonomy or volume_autonomy or project_default
    if level not in {a.value for a in AutonomyLevel}:
        raise ValueError(f"Invalid autonomy level: {level} (must be 1..4)")

    mode_by_level = {
        AutonomyLevel.ASSISTED.value: PlanningMode.USER_GUIDED.value,
        AutonomyLevel.COLLABORATIVE.value: PlanningMode.AI_PROPOSE_OPTIONS.value,
        AutonomyLevel.SEMI_AUTO.value: PlanningMode.AI_PROPOSE_OPTIONS.value,
        AutonomyLevel.FULL_AUTO.value: PlanningMode.AI_AUTONOMOUS.value,
    }
    return {
        "effective_autonomy_level": level,
        "recommended_mode": mode_by_level[level],
        "pause_before_branch": level <= AutonomyLevel.SEMI_AUTO.value,
        "pause_every_chapter": level <= AutonomyLevel.COLLABORATIVE.value,
    }


def load_active_mixins(project_dir: Path, mixin_ids: list[str]) -> list[GenreMixin]:
    loaded: list[GenreMixin] = []
    for mid in mixin_ids:
        custom_path = project_dir / "world" / "mixins" / f"{mid}.json"
        if custom_path.exists():
            loaded.append(GenreMixin.from_dict(json.loads(custom_path.read_text(encoding="utf-8"))))
        elif mid in BUILTIN_GENRE_MIXINS:
            loaded.append(BUILTIN_GENRE_MIXINS[mid])
        else:
            raise KeyError(f"Unknown genre mixin '{mid}'. Available built-ins: {sorted(BUILTIN_GENRE_MIXINS.keys())}")
    return loaded


def assemble_branch_options_prompt(
    project_dir: Path,
    target_ch: int,
    decision_context: str,
    mixin_ids: list[str] | None = None,
) -> Path:
    """Generate a Web-UI prompt requesting 3 differentiated structured plot options + 1 CUSTOM slot."""
    ledger = load_ledger(project_dir)
    open_f = [
        f"- [`{f.id}` | {f.status}] {f.question}（回收条件：{f.payoff_condition}）"
        for f in ledger.foreshadowings.values()
        if f.status
        in {
            ForeshadowingStatus.PLANTED.value,
            ForeshadowingStatus.ADVANCING.value,
            ForeshadowingStatus.PARTIAL_PAYOFF.value,
            ForeshadowingStatus.ORPHANED.value,
        }
    ] or ["- （当前无未闭合伏笔）"]

    chars = [
        f"- **{c.name}**（{c.role}）：当前目标={c.goal or '未定'}，资源={', '.join(c.resources) or '无'}"
        for c in ledger.characters.values()
    ] or ["- （暂无角色状态）"]

    mixins = load_active_mixins(project_dir, mixin_ids or [])
    mixin_lines = [
        f"- **{m.name}**：{' '.join(m.writing_directives)}" for m in mixins
    ] or ["- （通用题材模式）"]

    schema_sample = {
        "decision_id": f"DEC-CH{target_ch:03d}",
        "target_chapter": target_ch,
        "decision_point": decision_context,
        "options": [
            {
                "option_id": "A",
                "archetype": "稳健推进",
                "core_conflict": "顺沿现有线索扎实博弈的核心冲突",
                "foreshadowing_impact": {"payoff": [], "advance": ["F-01"], "plant": []},
                "character_deltas": ["角色关系或资源的具体变化"],
                "estimated_span": "1-2 章",
                "tone_pacing": "中速调查 / 信息差爽点",
            },
            {
                "option_id": "B",
                "archetype": "意外反转/危机升级",
                "core_conflict": "突发外力打破原有计划，迫使主角付出代价破局",
                "foreshadowing_impact": {"payoff": [], "advance": [], "plant": ["新埋伏笔描述"]},
                "character_deltas": ["阵营或处境发生急转"],
                "estimated_span": "2-3 章",
                "tone_pacing": "快节奏 / 高压迫感",
            },
            {
                "option_id": "C",
                "archetype": "人物关系/世界观深挖",
                "core_conflict": "通过关键配角交易或历史旧物揭开更深层规则冰山一角",
                "foreshadowing_impact": {"payoff": [], "advance": ["F-01"], "plant": []},
                "character_deltas": ["核心人物信任度或秘密揭露变化"],
                "estimated_span": "1-2 章",
                "tone_pacing": "情绪张力 / 悬念蓄力",
            },
            {
                "option_id": "CUSTOM",
                "archetype": "作者自定义走向",
                "core_conflict": "保留槽位供作者直接输入自定义情节",
                "foreshadowing_impact": {"payoff": [], "advance": [], "plant": []},
                "character_deltas": [],
                "estimated_span": "按需",
                "tone_pacing": "按需",
            },
        ],
    }

    md = f"""你现在担任 **NovelForge v2 首席剧情策划**。在第 {target_ch} 章（或新副本入口）正式展开分镜前，请为作者提供 **3 个差异化剧情走向选项（A/B/C）+ 1 个作者自定义槽位（CUSTOM）**。

### 1. 当前分岔点背景
- **作品**：《{ledger.project_name}》（{ledger.genre} | 当前阶段：`{ledger.current_stage}`）
- **当前抉择节点**：{decision_context}

### 2. 启用题材模块约束
{chr(10).join(mixin_lines)}

### 3. 当前在场人物与未闭合伏笔账本
#### 人物状态：
{chr(10).join(chars)}
#### 待推进/回收伏笔：
{chr(10).join(open_f)}

### 4. 输出格式要求（严格输出 ```json 代码块，供 `nf save-options` 入库）
- A、B、C 三个选项必须在**冲突方向、代价与节奏**上真正拉开差异，严禁换汤不换药！
```json
{json.dumps(schema_sample, ensure_ascii=False, indent=2)}
```
"""
    out_path = project_dir / "prompts" / f"ch_{target_ch:03d}_branch_options_prompt.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    return out_path


def save_branch_proposals(project_dir: Path, proposal_data: dict[str, Any]) -> Path:
    """Validate and persist a structured branch proposal JSON."""
    decision_id = str(proposal_data["decision_id"])
    raw_opts = proposal_data.get("options", [])
    if len(raw_opts) < 3:
        raise ValueError("Branch proposal must provide at least 3 options (e.g. A, B, C)")

    parsed_opts = [BranchOption.from_dict(o) for o in raw_opts]
    opt_ids = [o.option_id for o in parsed_opts]
    if len(opt_ids) != len(set(opt_ids)):
        raise ValueError(f"Duplicate option_id in branch proposals: {opt_ids}")

    normalized = {
        "decision_id": decision_id,
        "target_chapter": int(proposal_data["target_chapter"]),
        "decision_point": str(proposal_data["decision_point"]),
        "selected_option_id": proposal_data.get("selected_option_id"),
        "author_override_note": proposal_data.get("author_override_note", ""),
        "options": [o.to_dict() for o in parsed_opts],
    }
    dest = project_dir / "outlines" / "branch_proposals" / f"{decision_id}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if normalized["selected_option_id"] is not None and normalized["selected_option_id"] not in opt_ids:
        raise ValueError("Unknown selected option")
    if dest.exists():
        raise FileExistsError("Use select-option or a new decision ID")
    put(dest, normalized)
    return dest


def select_branch_option(
    project_dir: Path,
    decision_id: str,
    option_id: str,
    author_override_note: str = "",
) -> dict[str, Any]:
    """Record the author's chosen plot branch option (plus any custom modification note)."""
    path = project_dir / "outlines" / "branch_proposals" / f"{decision_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Branch proposal '{decision_id}' not found at {path}")

    data = json.loads(path.read_text(encoding="utf-8"))
    matched = next((o for o in data["options"] if o["option_id"] == option_id), None)
    if matched is None:
        raise KeyError(f"Option '{option_id}' not in {[o['option_id'] for o in data['options']]}")
    if option_id == "CUSTOM" and not author_override_note.strip():
        raise ValueError("Selecting CUSTOM requires a non-empty author_override_note")

    if (option_id, author_override_note.strip()) != (data.get("selected_option_id"), data.get("author_override_note", "")):
        target = int(data["target_chapter"])
        ledger = load_ledger(project_dir)
        if target in ledger.settled_chapters:
            raise PermissionError("Cannot change settled branch")
        if target in ledger.chapter_plans:
            cascade_outline_change(project_dir, target, reason="剧情选项已更新，请重排后续分镜")
        data["revision"] = data.get("revision", 0) + 1
    data["selected_option_id"] = option_id
    data["author_override_note"] = author_override_note.strip()
    put(path, data)
    return {
        "decision_id": decision_id,
        "target_chapter": data["target_chapter"],
        "selected_option": matched,
        "author_override_note": data["author_override_note"],
    }
