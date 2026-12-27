"""Speech attribution, chronology, and prompt isolation."""
from pathlib import Path
import tempfile
import unittest

from scripts.audit_snapshot import clone
from novelforge.engine import voices
from novelforge.engine.assembler import assemble_chapter_prompt
from novelforge.engine.ledger import load_ledger
from novelforge.engine.portrait import review_brief
from novelforge.engine.workflow import handle


class Speech(unittest.TestCase):
    def test_action_and_explicit_tags(self):
        rows = ["“不收。”沈砚说，“走吧。”","阿福低声道：“东家，您先请。”",
                "“东家，”阿福把门关上，“外面有客。”","沈砚抬起头：“谁？”"]
        self.assertEqual(list(voices.turns(rows,["阿福","沈砚"])),[
            (1,"沈砚","不收。走吧。","明示"),(2,"阿福","东家，您先请。","明示"),
            (3,"阿福","东家，外面有客。","动作推定"),(4,"沈砚","谁？","动作推定")])

    def test_skip_ambiguous_or_reported(self):
        rows = ["“不是我。”","阿福转头看着沈砚：“哪里？”","他道：“别动。”",
                "沈砚抬头听到：“别走。”","阿福把纸展开，上面写着：“东家。”",
                "“不行。”沈砚说。“为何？”阿福问。","沈砚在等客人开口：“十块。”"]
        self.assertFalse(list(voices.turns(rows,["沈砚","阿福"])))
        self.assertFalse(voices.profiles([(1,"阿福说：“谁？”")],["阿福","阿福"]))

    def test_sparse_or_single_chapter_is_not_a_rule(self):
        lines = "阿福问：“您回去吗？”\n阿福问：“您再看看？”"
        for history in ([(1,lines+"\n"+lines)],[(1,lines),(2,"阿福问：“您呢？”")]):
            cards=voices.profiles(history,["阿福"])
            self.assertFalse(voices.writer_lines(cards,{"阿福"}))
        cards=voices.profiles([(1,lines),(2,lines)],["阿福"])
        self.assertIn("敬称","".join(voices.writer_lines(cards,{"阿福"})))
        self.assertFalse(voices.writer_lines(cards,{"沈砚"}))

    def test_window_excludes_future_and_old_chapters(self):
        with tempfile.TemporaryDirectory() as root:
            book=clone(Path(root),"test")
            ledger=load_ledger(book)
            ledger.settled_chapters=list(range(1,9))
            for n in range(2,7):
                (book/"chapters/settled"/f"ch_{n:03d}.md").write_text(str(n),encoding="utf8")
            self.assertEqual(voices.history_before(book,ledger,7),[(n,str(n)) for n in range(2,7)])

    def test_cast_routes_abstract_cues_without_raw_dialogue(self):
        from novelforge.engine.ledger import save_ledger
        with tempfile.TemporaryDirectory() as root:
            book=clone(Path(root),"test")
            ledger=load_ledger(book)
            ledger.chapter_plans[4].cast_ids=["CHAR-AFU"]
            save_ledger(book,ledger)
            text=assemble_chapter_prompt(book,4).read_text("utf8")
            voices_section=text.split("### 人物说话习惯")[1].split("###")[0]
            self.assertIn("阿福 · ",voices_section)
            self.assertIn("沈砚 · ",voices_section)
            self.assertNotIn("码头洋行",voices_section)
            self.assertNotIn("第3章",voices_section)

    def test_studio_editor_and_writer_use_different_material(self):
        with tempfile.TemporaryDirectory() as root:
            book=clone(Path(root),"test")
            ledger=load_ledger(book)
            snapshot=(book/"state/ledger.json").read_bytes()
            panel=handle(book,dict(ch=4,op="voices"))["voices"]
            self.assertIn("沈砚",panel)
            self.assertIn("阿福",panel)
            self.assertIn("东家",panel)
            self.assertIn("动作推定",panel)
            self.assertIn("第3章第",panel)
            plan=handle(book,dict(ch=4,op="planning"))["task"]
            self.assertIn("人物声线参考",plan)
            self.assertNotIn("第3章第24段",plan)
            prompt=assemble_chapter_prompt(book,4).read_text("utf8")
            section=prompt.split("### 人物说话习惯")[1].split("###")[0]
            self.assertIn("沈砚",section)
            self.assertNotIn("阿福",section)
            self.assertNotIn("「",section)
            brief=review_brief(book,ledger,ledger.chapter_plans[4],"沈砚说：“谁拿了那只表？”")
            self.assertIn("人物声线参考",brief)
            self.assertNotIn("阿福 · 3章",brief)
            self.assertEqual(snapshot,(book/"state/ledger.json").read_bytes())
            # A source correction must immediately remove its examples.
            (book/"chapters/settled/ch_003.md").write_text("第三章\n雨。",encoding="utf8")
            self.assertNotIn("第3章第",handle(book,dict(ch=4,op="voices"))["voices"])
