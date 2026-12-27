"""Exercise real book copies without modifying the source manuscripts."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.audit_snapshot import clone, Fake
from novelforge.engine.assembler import assemble_chapter_prompt
from novelforge.engine.ledger import load_ledger, save_ledger, settle_chapter
from novelforge.engine.patcher import PatchOp, apply_patch_file_transactional, rollback_last_patch
from novelforge.engine.pipeline import run_chapter_pipeline
from novelforge.engine.planner import select_branch_option
from novelforge.engine.repetition import check_cross_chapter_repetition


class Reliability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.book = clone(Path(tmp.name), "test")
        self.last = self.book / "chapters/settled/ch_003.md"
        self.dest = self.last.with_name("ch_004.md")
        self.text = self.last.read_text(encoding="utf8")

    def test_long_range_recall(self):
        from scripts.long_run import exercise
        self.assertEqual(exercise(self.book.parent / "long", 12)["chapters"], 12)

    def test_invalid_thread_link(self):
        with self.assertRaises(ValueError):
            settle_chapter(self.book, 4, self.last, {"foreshadowing_updates":[
                {"id":"F-01", "action":"advance", "new_information":"新线索", "evidence_refs":["unknown"]}]})
        self.assertFalse(self.dest.exists())

    def test_stale_save(self):
        a, b = load_ledger(self.book), load_ledger(self.book)
        save_ledger(self.book, a)
        with self.assertRaises(RuntimeError):
            save_ledger(self.book, b)

    def test_invalid_delta(self):
        with self.assertRaises((KeyError, ValueError)):
            settle_chapter(self.book, 4, self.last, {"foreshadowing_updates": [
                {"id":"missing","action":"advance","new_information":"x"}]})
        self.assertFalse(self.dest.exists())

    def test_failed_commit(self):
        with patch("novelforge.engine.ledger._commit", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                settle_chapter(self.book, 4, self.last, {})
        self.assertFalse(self.dest.exists())
        self.assertNotIn(4, load_ledger(self.book).settled_chapters)

    def test_studio_branch_roundtrip(self):
        from threading import Thread
        from urllib.request import Request, urlopen
        from novelforge.server import create_studio_server

        server = create_studio_server(self.book.parent, port=0)
        self.addCleanup(server.server_close)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.shutdown)

        def post(action, **fields):
            url = f"http://127.0.0.1:{server.server_port}/api/projects/test/{action}"
            request = Request(url, json.dumps(fields).encode(), {"Content-Type":"application/json"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        post("select-option", decision_id="DEC-CH004", option_id="B", note="测试改选")
        ledger = load_ledger(self.book)
        plan = ledger.chapter_plans[4].to_dict()
        plan["goal"] = "先调查房间被翻动的时间"
        plan["beats"][0]["summary"] = "沈砚检查抽屉内的新划痕"
        post("replan", plan=plan, revision=ledger.revision)
        packet = post("prepare", ch=4)
        self.assertIn("测试改选", packet["prompt_markdown"])
        self.assertIn("新划痕", packet["prompt_markdown"])
        self.assertNotIn("hard_cut", packet["prompt_markdown"])
        self.assertEqual(packet["context"]["beats"][0]["word_budget"], plan["beats"][0]["word_budget"])
        self.assertIn("/ B", packet["context"]["decisions"][0])

    def test_replan_required(self):
        select_branch_option(self.book, "DEC-CH004", "B", "new intent")
        with self.assertRaises(RuntimeError):
            assemble_chapter_prompt(self.book, 4)

    def test_visibility(self):
        ledger = load_ledger(self.book)
        ledger.characters["CHAR-SHEN"].known_evidence_ids.remove("EV-01")
        ledger.evidence["EV-01"].claim = "SECRET_UNKNOWN"
        ledger.evidence["EV-02"].claim = "SECRET_FUTURE"
        ledger.evidence["EV-02"].chapter = 9
        save_ledger(self.book, ledger)
        prompt = assemble_chapter_prompt(self.book, 4).read_text(encoding="utf8")
        self.assertNotIn("SECRET_", prompt)
        self.assertIn(ledger.canon_rules["RULE-PAWN-01"].summary, prompt)

    def test_pov_cut(self):
        ledger = load_ledger(self.book)
        ledger.chapter_plans[3].pov_id = "OTHER"
        save_ledger(self.book, ledger)
        self.last.write_text("第三章 测试\n\n绝密收束", encoding="utf8")
        prompt = assemble_chapter_prompt(self.book, 4).read_text(encoding="utf8")
        self.assertNotIn("绝密收束", prompt)

    def test_rebuild_after_index_error(self):
        from novelforge.engine.index import search_project
        with patch("novelforge.engine.ledger.rebuild_index", side_effect=OSError("busy")):
            result = settle_chapter(self.book, 4, self.last, {})
        self.assertTrue(result["index_warning"])
        self.assertIn(4, load_ledger(self.book).settled_chapters)
        self.assertTrue(search_project(self.book, "沈砚"))

    def test_outline_separation(self):
        other = clone(self.book.parent, "other", "quota_less_city")
        ledger = load_ledger(other)
        self.assertTrue(ledger.planned_threads)
        self.assertFalse(ledger.foreshadowings)

    def test_protect_manual_edits(self):
        draft = self.book / "draft.md"
        draft.write_text("甲", encoding="utf8")
        for a, b in [("甲","乙"), ("乙","丙")]:
            self.assertTrue(apply_patch_file_transactional(draft, [PatchOp("p", a, b)]).success)
        draft.write_text("手改", encoding="utf8")
        with self.assertRaises(RuntimeError):
            rollback_last_patch(draft)
        draft.write_text("丙", encoding="utf8")
        rollback_last_patch(draft)
        rollback_last_patch(draft)
        self.assertEqual(draft.read_text(encoding="utf8"), "甲")

    def test_repetition(self):
        issues = check_cross_chapter_repetition(self.text, self.book, current_ch=3).issues
        self.assertTrue(any(i.code == "NF-NEAR" for i in issues))

    def test_review_and_extraction(self):
        approved = json.dumps(dict(approved=True, patches=[]))
        valid = json.dumps(dict(characters=[], items=[], evidence=[], timeline=[],
                                foreshadowing_updates=[], unchanged_reason="无变化"))
        for review, delta, expected in [
            ("invalid", valid, "failed_gate"),
            ('{"approved":false,"patches":[]}', valid, "failed_gate"),
            (approved, "invalid", "failed_gate"),
            (approved, "{}", "failed_gate"),
            (approved, valid, "settled"),
        ]:
            with self.subTest(review=review, delta=delta):
                router = Fake(review, delta, "第四章 测试\n" + self.text.split("\n", 1)[1])
                outcome = run_chapter_pipeline(self.book, 4, router=router,
                                               auto_settle_override=True)["outcomes"][0]
                self.assertEqual(outcome["status"], expected, outcome)
                self.assertEqual(self.dest.exists(), expected == "settled")
