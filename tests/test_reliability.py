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

    def test_reference_batches(self):
        from novelforge.engine.reference import batches
        text = "序言\n第一章 开始\n" + "甲"*29000 + "\n第二章 结束\n乙"
        parts = list(batches(text))
        self.assertEqual(len(parts), 3)
        self.assertEqual("".join(v for part in parts for v in part.values()), "甲"*29000+"乙")
        for part in parts:
            self.assertLessEqual(sum(len(k)+len(v)+4 for k,v in part.items()),12000)
        for raw in ["无标题", "第一章\n第二章\n乙"]:
            with self.assertRaises(ValueError):
                list(batches(raw))

    def test_reference_resume_and_activation(self):
        from novelforge.engine.reference import request, guidance
        source = {"op":"import", "name":"示例", "text":"第一章\n"+"甲"*13000+"\n第二章\n参考正文"}
        state = request(self.book, source)
        self.assertEqual(state["total"], 2)
        note = dict(dimension="对白", scene="dialogue", observation="隐藏诉求",
                    exception="命令", cue="用反问回避报价", refs=["1.1.1"])
        def apply(op, **kw):
            return request(self.book, {**state,"op":op,**kw})
        with self.assertRaises(ValueError):
            apply("save",notes=[dict(note,refs=["2.1.1"])])
        first = apply("save",notes=[note])
        with self.assertRaises(ValueError):
            apply("save",notes=[])
        state = request(self.book, source)
        self.assertEqual(state["batch"],2)
        self.assertEqual(state["done"],[1])
        self.assertEqual(state["id"],first["id"])
        state = apply("save",notes=[dict(note,refs=["1.1.27"])])
        self.assertEqual(state["groups"][0]["chapters"],1)
        state = apply("activate",picks=[0])
        self.assertFalse(guidance(self.book,state["profile"],{"dialogue"})[1])
        state = apply("save",notes=[dict(note,refs=["2.1.1"])])
        self.assertTrue(state["pending"])
        self.assertEqual(state["groups"][0]["chapters"],2)
        self.assertFalse(guidance(self.book,state["profile"],{"dialogue"})[1])
        state = apply("activate",picks=[0])
        prompt = assemble_chapter_prompt(self.book,4).read_text(encoding="utf8")
        self.assertIn(note["cue"],prompt)
        self.assertNotIn("参考正文",prompt)
        self.assertNotIn("隐藏诉求",prompt)
        self.assertFalse(guidance(self.book,"other",{"dialogue"})[1])
        self.assertFalse(guidance(self.book,state["profile"],{"conflict"})[1])
        apply("disable")
        self.assertNotIn(note["cue"],assemble_chapter_prompt(self.book,4).read_text(encoding="utf8"))

    def test_reference_rejects_invalid_notes(self):
        from novelforge.engine.reference import request
        data = request(self.book, dict(op="import",name="样本",text="第一章\n门后有人"))
        note = dict(dimension="对白", scene="general", observation="言外之意",
                    exception="独白",cue="直接询问",refs=["1.1.1"])
        for change in ({"cue":"门后有人"}, {"scene":"invalid"}, {"cue":"长"*61}, {"refs":[]}):
            with self.assertRaises(ValueError):
                request(self.book, {**data,"op":"save","notes":[{**note,**change}]})
        with self.assertRaises(ValueError):
            request(self.book, dict(op="open", id="../other"))

    def test_literary_evidence(self):
        from novelforge.engine.editorial import inspect_draft
        draft = ("第四章 核验\n\n🌧雨\n他攥紧了拳头。\n显然，他很紧张。\n就在这时，他攥紧拳头。\n"
                 "紧接着，他攥紧了拳头。\n下一刻，又响了一声。\n"
                 "沈砚问：“您先别急，这是谁的？”\n“您先别急，再查查。”阿福说。\n"
                 "阿福低声道：“我倒觉得还能再等等。”\n沈砚：“我倒觉得不用了。”")
        hits = inspect_draft(draft,["沈砚","阿福"])
        self.assertEqual({h["code"] for h in hits},{"explain","reaction","bridge","voice"})
        for hit in hits:
            for e in hit["evidence"]:
                suffix = draft.encode("utf-16-le")[e["start"]*2:].decode("utf-16-le")
                self.assertTrue(suffix.startswith(e["quote"]))
        self.assertNotIn("voice",[h["code"] for h in inspect_draft(draft,["沈砚"])])
        self.assertEqual(inspect_draft("“我攥紧拳头。”\n"*4),[])
        self.assertEqual(inspect_draft("就在这时，风停了。\n下一刻，雨来了。"),[])

    def test_voice_examples(self):
        from novelforge.engine.editorial import voice_examples
        lines = voice_examples("“几时来的？”沈砚问。",["沈砚","阿福"],
                               [(1,"沈砚问：“旧问法？”"),(2,"阿福：“隔壁。”\n沈砚说：“先拿当票。”")])
        self.assertIn("先拿当票",lines[-1])
        self.assertNotIn("阿福","".join(lines))
        self.assertNotIn("旧问法","".join(lines))

    def test_personal_review(self):
        from novelforge.engine import editorial, portrait
        ledger = load_ledger(self.book)
        text = "就在这时，门开了。\n与此同时，他起身。\n下一刻，灯灭了。"
        payload = dict(profile=ledger.active_style_profile, codes=["bridge"], before=text,
                       after="门开了。他刚站起来，灯就灭了。", version=0, ch=1)
        def brief(ch):
            return portrait.review_brief(self.book,ledger,ledger.chapter_plans[ch],text)
        editorial.confirm(self.book,payload)
        with self.assertRaises(ValueError):
            editorial.confirm(self.book,payload)
        editorial.confirm(self.book,dict(payload,version=1))
        self.assertNotIn("作者在此前",brief(4))
        with self.assertRaises(ValueError):
            editorial.confirm(self.book,dict(payload,version=2,codes=["voice"]))
        editorial.confirm(self.book,dict(payload,version=2,ch=2))
        self.assertIn("此前 2 个定稿章",brief(4))
        self.assertNotIn("作者在此前",brief(2))
        self.assertNotIn("门开了", (self.book/"styles/editorial.local.json").read_text(encoding="utf8"))
        editorial.confirm(self.book,dict(payload,version=3,ch=2,codes=[]))
        self.assertNotIn("作者在此前",brief(4))

    def test_long_range_recall(self):
        from scripts.long_run import exercise
        self.assertEqual(exercise(self.book.parent / "long", 12)["chapters"], 12)

    def test_invalid_thread_link(self):
        with self.assertRaises(ValueError):
            settle_chapter(self.book, 4, self.last, {"foreshadowing_updates":[
                {"id":"F-01", "action":"advance", "new_information":"新线索", "evidence_refs":["unknown"]}]})
        self.assertFalse(self.dest.exists())

    def test_portrait_visibility_and_invalidation(self):
        from novelforge.engine import portrait
        ledger = load_ledger(self.book)
        profile = ledger.active_style_profile
        note = dict(dimension="对白", scene="dialogue", observation="编辑私有分析",
                    exception="紧急时直说", cue="跨章提示", refs=["1.1","2.1"])
        notes = [note, dict(note, refs=["1.1","1.2"], cue="单章提示"),
                 dict(note, scene="conflict", cue="冲突提示")]
        portrait.save(self.book, notes, profile, 0)
        packet = assemble_chapter_prompt(self.book, 4)
        writer = packet.read_text(encoding="utf8")
        self.assertIn("跨章提示", writer)
        for phrase in ("单章提示","冲突提示","编辑私有分析","紧急时直说"):
            self.assertNotIn(phrase, writer)
        self.assertNotIn("编辑私有分析",packet.with_suffix(".context.json").read_text(encoding="utf8"))
        brief = portrait.review_brief(self.book, ledger, ledger.chapter_plans[4], self.text)
        self.assertIn("单章待核", brief)
        self.assertIn("紧急时直说", brief)
        self.assertNotIn("冲突提示", brief)
        self.assertNotIn("跨章提示", portrait.review_brief(self.book, ledger, ledger.chapter_plans[1], self.text))
        self.last.with_name("ch_002.md").write_text("第二章 新\n\n已改", encoding="utf8")
        self.assertNotIn("跨章提示", assemble_chapter_prompt(self.book, 4).read_text(encoding="utf8"))

    def test_portrait_validation(self):
        from novelforge.engine import portrait
        ledger = load_ledger(self.book)
        profile = ledger.active_style_profile
        note = dict(dimension="节奏", scene="general", observation="略写",
                    exception="开篇", cue="保留停顿", refs=["1.1","2.1"])
        portrait.save(self.book, [note], profile, 0)
        for change in ({"refs":["1.99999"]}, {"refs":["4.1"]}, {"cue":"长"*61}, {"scene":"bad"}):
            with self.assertRaises(ValueError):
                portrait.save(self.book, [{**note, **change}], profile, 1)
        with self.assertRaises(ValueError):
            portrait.save(self.book, [], profile, 0)
        self.assertEqual(portrait.current(self.book, ledger)["version"], 1)
        with self.assertRaises(ValueError):
            portrait.study(self.book, ledger, [4])

    def test_portrait_router(self):
        from novelforge.engine import portrait
        ledger = load_ledger(self.book)
        note = dict(dimension="幽默", scene="general", observation="审稿专属线索",
                    exception="遇险", cue="写手短句", refs=["1.1","2.1"])
        portrait.save(self.book, [note], ledger.active_style_profile, 0)
        capture = {}
        class Router(Fake):
            def complete(self, role, prompt):
                capture[role] = prompt
                return super().complete(role, prompt)
        router = Router('{"approved":false,"patches":[]}', "{}", self.text)
        run_chapter_pipeline(self.book, 4, router=router)
        self.assertIn("审稿专属线索", capture["planner_reviewer"])
        self.assertNotIn("审稿专属线索", capture["prose_writer"])
        self.assertIn("写手短句", capture["prose_writer"])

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

        ref = post("reference", op="import", name="参考", text="第一章\n先问价\n第二章\n再取物")
        self.assertIn("[2.1.1]", ref["prompt"])
        self.assertEqual(post("reference", op="list")["books"][0]["chapters"], 2)
        pair = dict(ch=2,before="他攥紧拳头。\n显然，他很紧张。",after="他攥紧拳头。")
        diff = post("edit-preferences",**pair)
        self.assertEqual(diff["choices"][0]["code"],"explain")
        post("edit-preferences",**pair,op="save",profile=diff["profile"],version=0,codes=["explain"])
        self.assertEqual(post("edit-preferences",**pair)["saved"],["explain"])
        probe = post("lint",ch=4,text=pair["before"])
        self.assertIn("重复解释",probe["style_review"])
        self.assertNotIn("重复解释",probe["surgical_patch_prompt"])
        data = post("portrait", study=True, chapters=[1,2])
        self.assertIn("[1.1]", data["study"])
        self.assertNotIn("[3.1]", data["study"])
        note = dict(dimension="对白", scene="general", observation="对答生意经",
                    exception="遇险", cue="只谈筹码", refs=["1.1","2.1"])
        post("save-portrait", profile=data["profile"], version=data["version"], notes=[note])
        self.assertEqual(post("portrait")["notes"], [note])
        review = post("lint", ch=4, text=self.text)
        self.assertIn("对答生意经", review["style_review"])
        self.assertNotIn("对答生意经", review["surgical_patch_prompt"])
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
