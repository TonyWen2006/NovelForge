"""Comprehensive Phase 1 regression suite for NovelForge v2 (stdlib unittest + pytest compatible)."""

from __future__ import annotations

import copy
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
from novelforge.engine.assembler import assemble_chapter_prompt, split_book_for_web_deconstruction
from novelforge.engine.index import search_project
from novelforge.engine.ledger import (
    cascade_outline_change,
    init_project,
    load_ledger,
    resolve_orphaned_foreshadowing,
    settle_chapter,
    upsert_canon_rule,
    upsert_chapter_plan,
)
from novelforge.engine.linter import DEFAULT_PREMODERN_ERA_BLACKLIST, count_cjk_chars, lint_chapter
from novelforge.engine.patcher import (
    PatchOp,
    apply_patch_file_transactional,
    apply_patches_in_memory,
    extract_author_edit_summary,
    rollback_last_patch,
)
from novelforge.engine.validator import run_full_deconstruction_validation
from novelforge.schemas.canon import CanonRule
from novelforge.schemas.state import BeatPlan, ChapterPlan


class TestNovelForgePhase1(unittest.TestCase):
    def test_phase0_settled_chapters_cjk_and_linter(self) -> None:
        """Verify our CJK metric and linter match Phase 0 Round 1 & Round 2 settled manuscripts."""
        ch1 = (ROOT_DIR / "phase0_results" / "round1" / "沈砚当铺_第1章_定稿.md").read_text(encoding="utf-8")
        ch2 = (ROOT_DIR / "phase0_results" / "round2" / "沈砚当铺_第2章_定稿.md").read_text(encoding="utf-8")
        ch3 = (ROOT_DIR / "phase0_results" / "round2" / "沈砚当铺_第3章_定稿.md").read_text(encoding="utf-8")

        self.assertEqual(count_cjk_chars(ch1), 2596)
        self.assertEqual(count_cjk_chars(ch2), 2698)
        self.assertEqual(count_cjk_chars(ch3), 2598)

        for manuscript in (ch1, ch2, ch3):
            report = lint_chapter(
                manuscript,
                min_cjk=2500,
                max_cjk=2800,
                era_blacklist=list(DEFAULT_PREMODERN_ERA_BLACKLIST),
            )
            self.assertTrue(report.passed, f"Unexpected lint failure: {report.hard_errors}")

    def test_linter_catches_all_v0_draft_defects(self) -> None:
        """Verify linter catches V0 draft defects: era anachronism, English leak, AI clichés, and short length."""
        flawed_v0 = (
            "第1章 恒昌当\n\n"
            "算盘珠子的声音就像沈砚此刻的银行卡余额。\n\n"
            "她的声音沙哑得像是两块砂纸在摩擦。\n\n"
            "“两百，”沈砚说，“ dead pawn（死当），概不退换。”\n\n"
            "沈砚的后背瞬间窜起了一层细密的鸡皮疙瘩。\n"
        )
        report = lint_chapter(
            flawed_v0,
            min_cjk=2400,
            max_cjk=2850,
            era_blacklist=list(DEFAULT_PREMODERN_ERA_BLACKLIST),
        )
        self.assertFalse(report.passed)
        codes = {e.code for e in report.hard_errors}
        self.assertIn("NF-LENGTH-01", codes)
        self.assertIn("NF-ERA-01", codes)
        self.assertIn("NF-LANG-01", codes)
        self.assertIn("NF-CLICHE-01", codes)

    def test_phase0_round3_ab_b_prime_20_checks(self) -> None:
        """Verify all 20 deterministic checks pass on Phase 0 Round 3 artifacts and catch injected leaks."""
        r3_dir = ROOT_DIR / "phase0_results" / "round3"
        ab = json.loads((r3_dir / "AB_第1至5章_拆书结果.json").read_text(encoding="utf-8"))
        bp = json.loads((r3_dir / "AB_通用结构复用骨架.json").read_text(encoding="utf-8"))
        mig = json.loads((r3_dir / "AB_原创大纲迁移测试.json").read_text(encoding="utf-8"))

        suite = run_full_deconstruction_validation(ab, bp, mig)
        self.assertEqual(suite.total_checks, 20)
        self.assertEqual(suite.passed_checks, 20, f"Failed checks: {[c for c in suite.checks if not c.passed]}")
        self.assertTrue(suite.passed)

        # Negative test: inject source book proper noun '卡伦' into migrated outline -> Check 20 must fail
        leaked_mig = copy.deepcopy(mig)
        leaked_mig["premise"] += "（测试源书专名泄漏：卡伦）"
        bad_suite = run_full_deconstruction_validation(ab, bp, leaked_mig)
        self.assertFalse(bad_suite.passed)
        chk20 = next(c for c in bad_suite.checks if c.check_id == 20)
        self.assertFalse(chk20.passed)

    def test_transactional_patcher_and_rollback(self) -> None:
        """Verify unique-anchor enforcement, overlap rejection, backup snapshot, and rollback."""
        sample = (
            "第1章 夜雨\n\n"
            "第一段保持原样不动。\n\n"
            "第二段包含银行卡三个穿帮字。\n\n"
            "第三段同样保持原样不动。\n\n"
            "第四段里写了dead pawn英文词。\n"
        )
        # Ambiguous anchor ("保持原样不动") must fail atomically
        ambig = apply_patches_in_memory(
            sample,
            [PatchOp(op_id="P-1", anchor="保持原样不动", replacement="修改")],
        )
        self.assertFalse(ambig.success)
        self.assertTrue(any("AMBIGUOUS_ANCHOR" in e for e in ambig.errors))

        with tempfile.TemporaryDirectory() as tmp:
            draft_file = Path(tmp) / "ch_001.md"
            draft_file.write_text(sample, encoding="utf-8")

            ops = [
                PatchOp(
                    op_id="P-1",
                    anchor="第二段包含银行卡三个穿帮字。",
                    replacement="第二段改成了当铺账册上的赤字。",
                ),
                PatchOp(
                    op_id="P-2",
                    anchor="第四段里写了dead pawn英文词。",
                    replacement="第四段里只写了死当两个汉字。",
                ),
            ]
            res = apply_patch_file_transactional(draft_file, ops)
            self.assertTrue(res.success, res.errors)
            self.assertEqual(res.exact_paragraphs_preserved, 2)
            self.assertEqual(res.paragraphs_before, 4)
            self.assertAlmostEqual(res.paragraph_preservation_ratio, 0.5)
            self.assertNotIn("银行卡", draft_file.read_text(encoding="utf-8"))

            # Rollback restores exact original content
            rollback_last_patch(draft_file)
            self.assertEqual(draft_file.read_text(encoding="utf-8"), sample)

            diff_summary = extract_author_edit_summary(sample, res.patched_text)
            self.assertEqual(diff_summary["change_block_count"], 2)

    def test_end_to_end_ledger_fts5_and_forward_cascade(self) -> None:
        """Verify workspace init, prompt assembly, settlement, FTS5 search, and mid-stream outline cascade."""
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "shenyan_pawnshop"
            init_project(proj, "恒昌当", genre="民国诡异悬疑", era_preset="premodern")

            rule = CanonRule(
                id="RULE-01",
                title="十点后禁收旧钟表",
                category="规则",
                summary="恒昌当老规矩：晚上十点后活物不收，旧钟表不收。",
                stage="early",
            )
            upsert_canon_rule(proj, rule)

            plan1 = ChapterPlan(
                ch=1,
                title="恒昌当",
                goal="收下诡异怀表并埋下白桦街19号伏笔",
                outline_ref="VOL1-ARC1",
                target_min_cjk=2500,
                target_max_cjk=2700,
                beats=[
                    BeatPlan("B1", 1, 500, "hard_cut", "当铺柜台", "盘账吐槽房租与十点店规", scene_type="dialogue"),
                    BeatPlan("B2", 2, 800, "hook_match_cut", "当铺前厅", "雨夜女人典当停秒怀表"),
                    BeatPlan("B3", 3, 1300, "continuous_bridge", "当铺内侧", "锁表入抽屉，阿福点破白桦街已拆平", foreshadowing_refs=["F-01"]),
                ],
                detail_budget={"conflict": 50, "dialogue": 30, "atmosphere": 20},
                emotion={"start": -1, "peak": 2, "end": -3},
                hook={"type": "reversal", "text": "锁死的木抽屉里传出表盖弹开的咔哒声"},
            )
            upsert_chapter_plan(proj, plan1)

            prompt_file = assemble_chapter_prompt(proj, 1)
            self.assertTrue(prompt_file.exists())
            writer = prompt_file.read_text(encoding="utf-8")
            editor = json.loads(prompt_file.with_suffix(".context.json").read_text(encoding="utf8"))
            self.assertNotIn("hard_cut", writer)
            self.assertIn("hard_cut", [beat["transition_type"] for beat in editor["beats"]])
            for beat in plan1.beats:
                self.assertIn(beat.summary, writer)

            ch1_settled_src = ROOT_DIR / "phase0_results" / "round1" / "沈砚当铺_第1章_定稿.md"
            delta1 = {
                "characters": [
                    {
                        "char_id": "CHAR-SHEN",
                        "name": "沈砚",
                        "role": "主角",
                        "core_trait": "前法医，冷静吐槽",
                        "goal": "凑齐房租并查清怀表",
                        "location": "恒昌当",
                        "resources": ["黄铜怀表", "白桦街当票"],
                    }
                ],
                "items": [
                    {
                        "item_id": "ITEM-WATCH",
                        "name": "黄铜怀表",
                        "holder": "沈砚",
                        "location": "柜台底层上锁木抽屉",
                        "open_state": "open",
                        "notes": "锁入前表盖已扣紧，随后传出疑似弹开声",
                    }
                ],
                "evidence": [
                    {
                        "id": "EV-01",
                        "source": "阿福口述",
                        "level": "reported",
                        "claim": "白桦街去年大火后已整条拆平",
                    }
                ],
                "foreshadowing_updates": [
                    {
                        "id": "F-01",
                        "action": "plant",
                        "question": "已拆平的白桦街19号为何出现在当票上，怀表谁在听？",
                        "payoff_condition": "查明原户主与怀表编号来源",
                        "planned_payoff_ref": "VOL1-ARC1-CH03",
                    }
                ],
            }
            settle_chapter(proj, 1, ch1_settled_src, delta=delta1, referenced_rule_ids=["RULE-01"])

            # Canon rule is now locked, and Chapter 1 cannot be overwritten without force=True
            ledger_after = load_ledger(proj)
            self.assertTrue(ledger_after.canon_rules["RULE-01"].canon_locked)
            with self.assertRaises(PermissionError):
                settle_chapter(proj, 1, ch1_settled_src)

            # Duplicate foreshadowing clue advance must raise ValueError
            f01 = ledger_after.foreshadowings["F-01"]
            f01.record_advance(2, "老周记旧账登记过甲字4719与林姓")
            with self.assertRaises(ValueError):
                f01.record_advance(3, "老周记旧账登记过甲字4719与林姓")

            # FTS5 Chinese search hits settled chapter & evidence
            hits = search_project(proj, "白桦街19号")
            self.assertGreater(len(hits), 0)

            # Plan unwritten Chapter 3, then trigger mid-stream outline change at Chapter 3
            plan3 = ChapterPlan(
                ch=3,
                title="旧址",
                goal="原计划第三章揭晓户主",
                outline_ref="VOL1-ARC1",
                beats=[BeatPlan("B3-1", 1, 2500, "hard_cut", "白桦街", "原分镜")],
                detail_budget={"investigation": 60, "dialogue": 40},
                emotion={"start": -1, "peak": 1, "end": 0},
                hook={"type": "question", "text": "旧木牌"},
            )
            upsert_chapter_plan(proj, plan3)

            cascade = cascade_outline_change(proj, from_chapter=3, affected_outline_ref="VOL1-ARC1")
            self.assertEqual(cascade["immutable_settled_chapters"], [1])
            self.assertEqual(cascade["staled_downstream_chapters"], [3])
            self.assertEqual(cascade["orphaned_foreshadowings"], ["F-01"])

            # Preparing a stale chapter plan is blocked until refreshed
            with self.assertRaises(RuntimeError):
                assemble_chapter_prompt(proj, 3)

            # Repurpose orphaned foreshadowing
            repurposed = resolve_orphaned_foreshadowing(
                proj, "F-01", "repurpose", new_payoff_ref="VOL1-ARC2-CH06"
            )
            self.assertEqual(repurposed.status, "planted")
            self.assertEqual(repurposed.planned_payoff_ref, "VOL1-ARC2-CH06")

    def test_book_chunker_and_cli_commands(self) -> None:
        """Verify 0-token novel chunker and CLI entrypoints return exit code 0."""
        r3_dir = ROOT_DIR / "phase0_results" / "round3"
        rc_val = cli_main(
            [
                "validate-ab",
                "--ab",
                str(r3_dir / "AB_第1至5章_拆书结果.json"),
                "--b-prime",
                str(r3_dir / "AB_通用结构复用骨架.json"),
                "--migration",
                str(r3_dir / "AB_原创大纲迁移测试.json"),
            ]
        )
        self.assertEqual(rc_val, 0)

        with tempfile.TemporaryDirectory() as tmp:
            fake_book = Path(tmp) / "sample_book.txt"
            fake_book.write_text(
                "\n\n".join(f"第{i}章 测试标题\n\n这里是第{i}章的正文内容。" for i in range(1, 8)),
                encoding="utf-8",
            )
            batches = split_book_for_web_deconstruction(fake_book, Path(tmp) / "batches", chapters_per_batch=3)
            self.assertEqual(len(batches), 3)


if __name__ == "__main__":
    unittest.main()
