"""Continuity checks use temporary copies of a pre-history-format book."""
import tempfile
import unittest
from pathlib import Path

from scripts.audit_snapshot import clone
from novelforge.engine.assembler import assemble_chapter_prompt
from novelforge.engine.ledger import settle_chapter, load_ledger, save_ledger
from novelforge.engine.repetition import recommend_due_callbacks
from novelforge.schemas.state import ChapterPlan


class Continuity(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.book = clone(Path(directory.name), "test")
        self.path = self.book / "state/ledger.json"
        self.draft = self.book / "draft.md"
        self.draft.write_text("第四章 过手\n\n沈砚把表交给阿福。", encoding="utf8")

    def commit(self,ch=4,**delta):
        return settle_chapter(self.book,ch,self.draft,delta)

    def test_preview_and_history(self):
        before = self.path.read_bytes()
        data = dict(items=[dict(item_id="ITEM-WATCH",holder="阿福",open_state="locked")],
                    characters=[dict(char_id="CHAR-AFU",learned_evidence_ids=["E9"],
                                     relations={"CHAR-SHEN":"存疑"})],
                    evidence=[dict(id="E9",claim="亲眼看见",source="当场",level="witnessed")],
                    foreshadowing_updates=[dict(id="F-01",action="partial_payoff")])
        preview = settle_chapter(self.book,4,self.draft,data,dry_run=True)
        self.assertEqual(before,self.path.read_bytes())
        self.assertFalse((self.book/"chapters/settled/ch_004.md").exists())
        settle_chapter(self.book,4,self.draft,data,expected_revision=preview["revision"])
        ledger = load_ledger(self.book)
        self.assertEqual(preview["changes"],ledger.changes)
        self.assertEqual({"knowledge","relation","item","thread"},{r["kind"] for r in ledger.changes})
        holder = next(r for r in ledger.changes if r["field"]=="holder")
        self.assertEqual((holder["before"],holder["after"]),("沈砚","阿福"))
        self.assertEqual(ledger.items["ITEM-WATCH"].name,"黄铜怀表")
        self.assertEqual(ledger.characters["CHAR-SHEN"].relations,{})
        with self.assertRaises(ValueError):
            self.commit(5,foreshadowing_updates=[dict(id="F-01",action="partial_payoff")])
        self.commit(5,foreshadowing_updates=[dict(id="F-01",action="payoff")])
        self.assertEqual(load_ledger(self.book).foreshadowings["F-01"].resolved_ch,5)

    def test_direction_and_visibility(self):
        self.commit(characters=[
            dict(char_id="CHAR-AFU",relations={"CHAR-SHEN":"不可泄露的怀疑"}),
            dict(char_id="CHAR-SHEN",relations={"CHAR-AFU":"信任","X":"陌生人"}),
            dict(char_id="X",name="路人")],
            items=[dict(item_id="H",name="暗袋钥匙",holder="阿福",visible_to=[])])
        self.commit(5,characters=[dict(char_id="CHAR-SHEN",relations={"X":None},
                                       learned_evidence_ids=["EV-01"])])
        ledger = load_ledger(self.book)
        self.assertEqual(ledger.characters["CHAR-SHEN"].relations,{"CHAR-AFU":"信任"})
        self.assertEqual(len(ledger.characters["CHAR-SHEN"].known_evidence_ids),8)
        ledger.chapter_plans[6]=ChapterPlan(6,"试探","问价",pov_id="CHAR-SHEN",cast_ids=["CHAR-AFU"])
        save_ledger(self.book,ledger)
        def packet():
            return assemble_chapter_prompt(self.book,6).read_text("utf8")
        text = packet()
        self.assertIn("信任",text)
        self.assertNotIn("不可泄露的怀疑",text)
        self.assertNotIn("暗袋钥匙",text)
        ledger.items["H"].visible_to=["CHAR-SHEN"]
        save_ledger(self.book,ledger)
        self.assertIn("暗袋钥匙",packet())

    def event(self,ident,start,end,place="码头",level="witnessed"):
        return dict(event_id=ident,start_minute=start,end_minute=end,participant_ids=["CHAR-AFU"],
                    location=place,relative_time="夜间",summary="见面",evidence_level=level)

    def test_previous_time_is_witness_only(self):
        from dataclasses import replace
        import json
        ledger = load_ledger(self.book)
        event = ledger.timeline[-1]
        for i, fields in enumerate([dict(accessibility="restricted"), dict(participant_ids=[]),
                                    dict(participant_ids=["CHAR-AFU"]), dict(evidence_level="reported"),
                                    dict(chapter=2), dict(chapter=4)]):
            ledger.timeline.append(replace(event, event_id=f"H{i}", location="隐蔽地点", **fields))
        event.summary = "不应透露的旁观者判断"
        save_ledger(self.book, ledger)
        path = assemble_chapter_prompt(self.book, 4)
        packet = path.read_text("utf8")
        self.assertIn("收表次日午后 · 白桦街旧址", packet)
        self.assertNotIn("隐蔽地点", packet)
        self.assertNotIn(event.summary, packet)
        self.assertEqual(json.loads(path.with_suffix(".context.json").read_text("utf8"))["timeline"],
                         ["TIME-SY-03"])

    def test_writer_cues_are_advisory(self):
        from novelforge.engine.editorial import scene_checks
        def check(body):
            return scene_checks("第四章 过手\n\n" + body, [], [], {}, [])
        self.assertEqual(check("他把账单留在桌上。"), [])
        issues = check("他没动。\n\n他把判断留在句尾。又把判断留在句尾。")
        self.assertEqual(len(issues), 1)
        self.assertIn("第2段「把判断留在句尾」", issues[0])

    def test_patch_budget_stays_in_narrow_range(self):
        from novelforge.engine.assembler import assemble_surgical_patch_prompt
        from novelforge.engine.linter import LintReport
        for n, expected in [(990, "净增加约 15"), (1020, "净压缩约 15"), (1000, "保持总汉字数")]:
            task = assemble_surgical_patch_prompt("文"*n, LintReport(False,n,1),
                                                  min_cjk=1000,max_cjk=1010)
            self.assertIn(expected, task)

    def test_time_collision_and_adjacency(self):
        initial = len(load_ledger(self.book).timeline)
        self.commit(timeline=[self.event("T1",20,40)])
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError,"T1.*T2"):
            self.commit(5,items=[dict(item_id="ITEM-WATCH",holder="阿福")],
                        timeline=[self.event("T2",39,50,"铺子")])
        self.assertEqual(before,self.path.read_bytes())
        self.assertFalse((self.book/"chapters/settled/ch_005.md").exists())
        self.commit(5,timeline=[self.event("T2",40,50,"铺子"),self.event("T3",25,30,"家","reported"),
                                self.event("T4",1,5,"家")])
        self.assertEqual(len(load_ledger(self.book).timeline),initial+4)

    def test_bad_updates(self):
        for data in [dict(characters=[dict(char_id="CHAR-AFU",relations={"UNKNOWN":"友好"})]),
                     dict(characters=[dict(char_id="CHAR-AFU",learned_evidence_ids=["missing"])]),
                     dict(items=[dict(item_id="ITEM-WATCH",visible_to=["UNKNOWN"])]),
                     dict(timeline=[self.event("T",20,20)]),
                     dict(timeline=[self.event("T",1,None)]),
                     dict(timeline=[self.event("T",20,30),self.event("U",22,24,"铺子")])]:
            with self.subTest(data=data),self.assertRaises(ValueError):
                self.commit(**data)

    def test_full_idle_chapters(self):
        ledger = load_ledger(self.book)
        def due(ch):
            return recommend_due_callbacks(self.book,ledger,ChapterPlan(ch,"测试","测试"),overdue_gap=3)
        self.assertFalse(due(6))
        self.assertTrue(due(7))

    def test_on_demand(self):
        from threading import Thread
        from urllib.request import urlopen
        from urllib.error import HTTPError
        from novelforge.server import create_studio_server
        import json
        server = create_studio_server(self.book.parent, port=0)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        def get(route):
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/projects/test"+route,timeout=5) as r:
                return json.load(r)
        self.assertNotIn("settled_manuscripts",get(""))
        self.assertEqual(get("/manuscript?ch=1")["text"],
                         (self.book/"chapters/settled/ch_001.md").read_text(encoding="utf8"))
        with self.assertRaises(HTTPError):
            get("/manuscript?ch=4")

    def test_knowledge_as_of_chapter_and_retraction(self):
        from novelforge.engine.continuity import known_before, knowledge_brief
        self.commit(4,characters=[dict(char_id="CHAR-AFU",learned_evidence_ids=["EV-07"])])
        self.commit(5,characters=[dict(char_id="CHAR-AFU",known_evidence_ids=[])])
        ledger=load_ledger(self.book)
        afu=ledger.characters["CHAR-AFU"]
        self.assertEqual([known_before(ledger,afu,n) for n in (4,5,6)],[set(),{"EV-07"},set()])
        plan=ChapterPlan(5,"验印","追问",pov_id="CHAR-SHEN",cast_ids=["CHAR-AFU"],evidence_refs=["EV-07"])
        brief="\n".join(knowledge_brief(ledger,plan))
        self.assertIn("阿福 · EV-07 · 证据见第3章 · 第4章获知",brief)
        self.assertIn("已知，获知章未记",brief)
        plan.ch=4
        self.assertNotIn("第4章获知","\n".join(knowledge_brief(ledger,plan)))

    def test_pawnshop_review_and_repair(self):
        from novelforge.engine.workflow import handle
        ledger=load_ledger(self.book)
        draft="第四章 印章\n阿福说：“差归差，账不能这么算。我不签。”\n他取出半枚印章。\n沈砚才掏出临摹图。"
        req=dict(ch=4,revision=ledger.revision,text=draft)
        version=handle(self.book,dict(req,op="save"))["version"]
        result=handle(self.book,dict(req,op="review",version=version))
        checks=result["checks"]
        self.assertTrue(any("第2段先提到" in x and "第3段" in x for x in checks),checks)
        self.assertTrue(any("对白复用" in x and "第2章" in x for x in checks),checks)
        repair=handle(self.book,dict(req,op="repair",version=version))["task"]
        for check in checks:
            self.assertIn(check,result["task"])
            self.assertIn(check,repair)

    def test_pawnshop_distinguishes_ticket_stamp_and_drawing(self):
        from novelforge.engine.portrait import draft_checks
        ledger=load_ledger(self.book)
        def check(draft):
            return draft_checks(self.book,ledger,ledger.chapter_plans[4],draft)
        prefix="他没看当票上的印章。\n"
        self.assertEqual(check(prefix+"沈砚遮住两道短杠。\n旧徒亮出硬木印章。"),[])
        self.assertEqual(check(prefix+"先看临摹图，再看半枚印章。"),[])
        self.assertIn("第2段先提到「硬木印章」",check(prefix+"旧徒拿出硬木印章。\n他翻到临摹图。")[0])

    def test_dialogue_and_order_limits(self):
        from novelforge.engine.editorial import scene_checks
        def check(draft):
            return scene_checks(draft,["甲某","乙某"],[(1,"甲某说：“你要看的是哪一本账？”")],
                                {"general":"别往院子后头的井里看。"},[["临摹图","印章"]])
        self.assertEqual(check("他掏出临摹图，才看见印章。\n“快走。”"),[])
        self.assertIn("疑似串词",check("临摹图和印章。\n乙某说：“你要看的，是哪一本账。”")[0])
        self.assertIn("文风范例",check("先看临摹图再看印章。\n“别往院子后头的井里看。”")[0])
        self.assertIn("未定位",check("他取出印章。")[0])

    def test_revision_preserves_moved_paragraphs_and_checks_speaker(self):
        from novelforge.engine.revisions import compare_revisions
        from novelforge.engine.ledger import load_style_profile
        ledger=load_ledger(self.book)
        def compare(a,b):
            return compare_revisions(a,b,ledger.chapter_plans[4],
                load_style_profile(self.book,ledger.active_style_profile),["阿福","沈砚"],[])
        before="第四章 印章\n不可名状。\n旧徒取出硬木印章。\n沈砚掏出临摹图。\n阿福说：“你要签哪一本账？”\n不可名状。"
        after="第四章 新章名\n沈砚说：“你要签哪一本账。”\n沈砚掏出临摹图。\n旧徒取出硬木印章。\n不可名状。"
        q=compare(before,after)
        self.assertEqual(q["retained"],3)
        self.assertEqual(q["added"],[])
        self.assertIn("台词换人",q["verify"][0])
        self.assertTrue(any("顺序待核" in s for s in q["removed"]))
        for group in ("removed","remaining"):
            self.assertEqual(sum("不可名状" in s for s in q[group]),1)
        self.assertEqual(compare(before+ "\n阿福说：“你要签哪一本账？”",after)["verify"],[])
        moved=compare(before,"新的段落。\n"+before.split("\n",1)[1])
        self.assertFalse(moved["added"] or moved["removed"])

    def test_preloaded_history(self):
        from scripts.long_run import exercise
        result = exercise(self.book.parent / "history",15,12)
        self.assertEqual(result["settled_in_run"],3)
