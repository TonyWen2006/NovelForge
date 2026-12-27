"""Regression tests for NovelForge v0.2.0: Style Lab, Soft Conflict Tickets, and Branch Planner."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from novelforge.cli import main as cli_main
from novelforge.engine.conflict import (
    list_conflict_tickets,
    resolve_conflict_ticket,
    update_rule_with_soft_conflict_check,
)
from novelforge.engine.ledger import init_project, settle_chapter
from novelforge.engine.planner import (
    assemble_branch_options_prompt,
    resolve_effective_autonomy,
    save_branch_proposals,
    select_branch_option,
)
from novelforge.engine.style_lab import (
    AuthorStyleCard,
    assemble_style_learning_prompt,
    diff_style_versions,
    fuse_author_styles,
    list_style_versions,
    register_author_style,
    rollback_style_version,
)
from novelforge.schemas.canon import CanonRule


class TestNovelForgeV020(unittest.TestCase):
    def test_style_lab_isolation_fusion_versioning_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "style_proj"
            init_project(proj, "文风融合测试")

            author_a = AuthorStyleCard(
                author_id="xiaolong",
                author_name="纯洁滴小龙风格样本",
                source_works=["样本A"],
                dimensions={
                    "perspective": "贴身第三人称限制视角，生理失控反应代替抽象恐惧词。",
                    "pacing_syntax": "悬疑反转处强制单句成段制造呼吸停顿。",
                    "dialogue_voice": "轻度译制腔夹杂市井冷吐槽。",
                    "detail_focus": "重墨写心理微表情与荒诞反差。",
                },
                negative_rules=[f"红线A-{i}" for i in range(1, 7)],
                exemplars={"thriller": "他的身形，\n忽然僵住了。"},
            )
            author_b = AuthorStyleCard(
                author_id="乌贼风",
                author_name="诡秘考据风样本",
                source_works=["样本B"],
                dimensions={
                    "perspective": "克制冷静的观察者视角。",
                    "detail_focus": "重墨写物价账单、蒸汽生活细节与仪式规则。",
                },
                negative_rules=[f"红线B-{i}" for i in range(1, 7)],
                exemplars={"investigation": "他核对着煤气费账单上的每一笔细目。"},
            )
            register_author_style(proj, author_a, sample_text="“……”沈砚。\n\n他僵住了。")
            register_author_style(proj, author_b)

            # v1 fusion: 6 + 6 = 12 negative rules must be capped to max_negative_rules=8
            v1 = fuse_author_styles(
                proj,
                profile_id="dark_victorian_humor",
                name="冷幽默+考据融合风",
                slot_mapping={
                    "perspective": "xiaolong",
                    "pacing_syntax": "xiaolong",
                    "dialogue_voice": "xiaolong",
                    "detail_focus": "乌贼风",
                },
                exemplar_mapping={"thriller": "xiaolong", "investigation": "乌贼风"},
                max_negative_rules=8,
            )
            self.assertEqual(v1.version, 1)
            self.assertEqual(v1.rules_markdown.count("- 红线"), 8)
            self.assertIn("thriller", v1.exemplars)
            self.assertIn("investigation", v1.exemplars)

            # v2 update with tighter cap -> diff & rollback
            v2 = fuse_author_styles(
                proj,
                profile_id="dark_victorian_humor",
                name="冷幽默+考据融合风（精简版）",
                slot_mapping={"perspective": "乌贼风", "pacing_syntax": "xiaolong"},
                max_negative_rules=5,
            )
            self.assertEqual(v2.version, 2)
            self.assertEqual(list_style_versions(proj, "dark_victorian_humor"), [1, 2])

            diff_txt = diff_style_versions(proj, "dark_victorian_humor", 1, 2)
            self.assertIn("dark_victorian_humor.v1", diff_txt)

            v3_rolled = rollback_style_version(proj, "dark_victorian_humor", target_version=1)
            self.assertEqual(v3_rolled.version, 3)
            self.assertEqual(v3_rolled.rules_markdown.count("- 红线"), 8)

            learn_md = assemble_style_learning_prompt(
                v3_rolled,
                {"net_cjk_delta": -42, "sample_changes": [{"op": "replace", "before": ["他感到害怕"], "after": ["他手背青筋暴起"]}]},
            )
            self.assertIn("<= 800 字", learn_md)

    def test_soft_warning_staged_conflict_tickets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "conflict_proj"
            init_project(proj, "冲突工单测试")

            # Register mid-stage rule & dependent late-stage rule
            r_mid = CanonRule(
                id="RULE-MID-01",
                title="白桦街封印阵",
                category="力量体系",
                stage="mid",
                summary="碎丹或破阵失败者十死无生。",
                referenced_by={"foreshadowings": ["F-01"], "characters": [], "outlines": [], "chapters": []},
            )
            r_late = CanonRule(
                id="RULE-LATE-01",
                title="高阶破封代价",
                category="力量体系",
                stage="late",
                summary="建立在白桦街封印阵必死法则之上。",
                depends_on=["RULE-MID-01"],
            )
            res0 = update_rule_with_soft_conflict_check(proj, r_mid)
            self.assertEqual(res0["new_ticket_count"], 0)
            update_rule_with_soft_conflict_check(proj, r_late)

            # Settle Chapter 1 referencing RULE-MID-01 & planting F-01
            ch1_src = ROOT_DIR / "phase0_results" / "round1" / "沈砚当铺_第1章_定稿.md"
            settle_chapter(
                proj,
                1,
                ch1_src,
                delta={
                    "foreshadowing_updates": [
                        {
                            "id": "F-01",
                            "action": "plant",
                            "question": "白桦街19号为何被大火抹平？",
                            "payoff_condition": "揭晓封印真相",
                        }
                    ]
                },
                referenced_rule_ids=["RULE-MID-01"],
            )

            # Now modify RULE-MID-01 -> must save immediately AND emit soft conflict tickets!
            r_mid_v2 = CanonRule(
                id="RULE-MID-01",
                title="白桦街封印阵",
                category="力量体系",
                stage="mid",
                summary="破阵失败不会死，只会失去三年记忆。",
            )
            res_mod = update_rule_with_soft_conflict_check(proj, r_mid_v2)
            self.assertEqual(res_mod["saved_rule"]["version"], 2)
            self.assertGreaterEqual(res_mod["new_ticket_count"], 3)  # foreshadowing + settled_chapter + dependent_rule

            open_tickets = list_conflict_tickets(proj, status="open")
            self.assertEqual(len(open_tickets), res_mod["new_ticket_count"])

            resolved = resolve_conflict_ticket(
                proj, open_tickets[0].ticket_id, status="resolved", resolution_note="前期说法定性为残缺古籍误传"
            )
            self.assertEqual(resolved.status, "resolved")
            self.assertEqual(len(list_conflict_tickets(proj, status="open")), res_mod["new_ticket_count"] - 1)

    def test_branch_option_protocol_mixins_and_autonomy(self) -> None:
        auto = resolve_effective_autonomy(project_default=2, volume_autonomy=3, arc_autonomy=4, scene_autonomy=1)
        self.assertEqual(auto["effective_autonomy_level"], 1)
        self.assertTrue(auto["pause_every_chapter"])

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "planner_proj"
            init_project(proj, "副本分支测试")

            p_file = assemble_branch_options_prompt(
                proj,
                target_ch=4,
                decision_context="主角潜入南湾街旧货巷，发现神秘木牌与当铺旧暗记吻合",
                mixin_ids=["mystery_suspense", "dungeon_instance"],
            )
            self.assertTrue(p_file.exists())
            self.assertIn("无限流/封闭副本连续推进模块", p_file.read_text(encoding="utf-8"))

            proposal_file = Path(tmp) / "prop.json"
            proposal_file.write_text(
                json.dumps(
                    {
                        "decision_id": "DEC-CH004",
                        "target_chapter": 4,
                        "decision_point": "南湾街暗记抉择",
                        "options": [
                            {"option_id": "A", "archetype": "稳健调查", "core_conflict": "暗中摸排"},
                            {"option_id": "B", "archetype": "意外反转", "core_conflict": "当场撞见同伙"},
                            {"option_id": "C", "archetype": "关系深挖", "core_conflict": "回当铺盘问阿福"},
                            {"option_id": "CUSTOM", "archetype": "自定义", "core_conflict": "自定义"},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(cli_main(["save-options", str(proj), "--proposal-json", str(proposal_file)]), 0)
            outcome = select_branch_option(proj, "DEC-CH004", "B", author_override_note="把同伙改成老周记学徒")
            self.assertEqual(outcome["selected_option"]["option_id"], "B")
            self.assertIn("老周记学徒", outcome["author_override_note"])


if __name__ == "__main__":
    unittest.main()
