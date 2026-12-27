import json
import tempfile
import unittest
from pathlib import Path

from scripts.writer_trial import ROOT, blind, compare, prepare


class WriterTrial(unittest.TestCase):
    def test_isolated_pair(self):
        source = ROOT / "projects/shenyan_pawnshop/prompts/ch_004_create_prompt.md"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "trial"
            prepare(source, out)
            a = (out / "A.local.md").read_text("utf8")
            b = (out / "B.local.md").read_text("utf8")
            self.assertEqual(a, source.read_text("utf8"))
            self.assertEqual(b.replace("各场景篇幅依次约为550、850、1250个汉字，可按剧情需要调剂。\n", ""), a)
            with self.assertRaises(FileExistsError):
                prepare(source, out)
            for key, n in [("A", 2549), ("B", 2750)]:
                (out / f"{key}.draft.local.md").write_text("第四章 试验\n" + "文"*n + "。123", "utf8")
            with self.assertRaisesRegex(ValueError, "登录"):
                compare(out)
            session = out / "session.local.json"
            entries = {k: dict(signed_in=True, mode=k, fresh_chat=True, complete=True) for k in "AB"}
            session.write_text(json.dumps(entries), "utf8")
            with self.assertRaisesRegex(ValueError, "模式不同"):
                blind(out)
            entries["B"]["mode"] = "A"
            session.write_text(json.dumps(entries), "utf8")
            blind(out)
            with self.assertRaises(FileExistsError):
                blind(out)
            report = compare(out)
            self.assertEqual({v["label"] for v in report.values()}, {"X", "Y"})
            (out / "blind/X.local.md").write_text("被改动", "utf8")
            with self.assertRaisesRegex(ValueError, "盲审稿"):
                compare(out)
            self.assertEqual(report["A"]["distance"], 1)
            self.assertTrue(report["B"]["in_range"])
            (out / "B.local.md").write_text(a, "utf8")
            with self.assertRaisesRegex(ValueError, "提示已变动"):
                compare(out)

    def test_reject_invalid_budget_or_stale_context(self):
        source = ROOT / "projects/quota_less_city/prompts/ch_001_create_prompt.md"
        with tempfile.TemporaryDirectory() as tmp:
            packet = Path(tmp) / "test.md"
            packet.write_text(source.read_text("utf8"), "utf8")
            info = json.loads(source.with_suffix(".context.json").read_text("utf8"))
            for field, value in [("word_budget", 0), ("word_budget", 6000), ("summary", "已改剧情")]:
                beat = info["beats"][0]
                original = beat[field]
                beat[field] = value
                packet.with_suffix(".context.json").write_text(json.dumps(info), "utf8")
                with self.assertRaises(ValueError):
                    prepare(packet, Path(tmp) / "trial")
                beat[field] = original
