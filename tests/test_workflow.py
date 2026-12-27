"""Exercise the local UI contract over HTTP, with no external model."""
import json
import re
import sys
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from novelforge.server import create_studio_server


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        server = create_studio_server(self.root,port=0)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}/api/projects"
        self.project = self.send("", name="试写",hero="徐初",trait="开锁匠",genre="悬疑")["id"]
        self.path = self.root/self.project
        self.url = "/"+self.project
        self.plan = dict(title="灯火",goal="找人",scenes="敲门\n验锁",pov="LEAD",hook_type="question",
                         hook="门是谁开的？",min=6,max=120)
        self.go("outline",**self.plan)
        self.text = "第一章 灯火\n徐初敲了三下门。门从里面开了。"
        self.go("save",text=self.text)
        self.req = dict(version=1,text=self.text)

    def send(self,route,**data):
        body = json.dumps(data).encode() if data else None
        req = Request(self.base+route,body,{"Content-Type":"application/json"})
        try:
            with urlopen(req, timeout=8) as res:
                return json.load(res)
        except HTTPError as e:
            with e:
                raise ValueError(json.load(e)["error"]) from e

    def go(self,op,ch=1,**data):
        rev = self.send(self.url)["ledger"]["revision"]
        return self.send(self.url+"/workflow",op=op,ch=ch,revision=rev,**data)

    def test_revision_read_only_and_legacy_diff(self):
        self.go("save",text="第一章 门外\n徐初敲了两下门。门从里面开了。\n不可名状。")
        path=self.path/"state/ledger.json"
        saved=path.read_bytes()
        args=dict(base=1,version=2)
        old=self.go("diff",**args)
        self.assertNotIn("quality",old)
        result=self.go("diff",**args,quality=True,keep="三下门\n钥匙")
        self.assertEqual(old["diff"],result["diff"])
        q=result["quality"]
        self.assertEqual(q["after_errors"],1)
        self.assertIn("不可名状",q["added"][0])
        self.assertIn("对照稿",q["verify"][0])
        self.assertIn("基准稿",q["verify"][1])
        with self.assertRaises(ValueError):
            self.go("diff",**args,quality=True,keep=["x"])
        self.assertEqual(path.read_bytes(),saved)
        self.assertEqual(self.go("versions")["versions"],[1,2])

    def test_cast_requires_registered_characters(self):
        for ids in ("LEAD",["unknown"],[{}]):
            with self.assertRaisesRegex(ValueError,"同场人物"):
                self.go("outline",ch=2,cast_ids=ids,**self.plan)
        self.go("outline",ch=2,cast_ids=["LEAD","LEAD"],**self.plan)
        self.assertEqual(self.send(self.url)["ledger"]["chapter_plans"]["2"]["cast_ids"],[])

    def test_bad_order_is_not_saved(self):
        for order in ["亮印","印章 → 旧印章","看图 → 亮印 → 收据","看图| → 亮印","看图|旧印 → 旧印章",123]:
            with self.assertRaises(ValueError):
                self.go("outline",ch=2,order=order,**self.plan)
        self.go("outline",ch=2,order="出示图样 → 亮印",**self.plan)
        self.assertEqual(self.send(self.url)["ledger"]["chapter_plans"]["2"]["order_checks"],
                         [["出示图样","亮印"]])

    def test_repair_uses_saved_body_and_bounds(self):
        for version,(size,hint) in enumerate([(2,"净增 4–118 字"),(125,"净删 5–119 字"),(100,"保持篇幅")],2):
            draft="第四章 标题\n"+"雨"*size+"，123。"
            self.go("save",text=draft)
            task=self.go("repair",version=version,text=draft,notes="先看图")["task"]
            self.assertIn(hint,task)
            self.assertIn("先看图",task)
            self.assertIn("验锁",task)
            self.assertTrue(task.endswith(draft))
        with self.assertRaises(ValueError):
            self.go("repair",version=1,text="未另存")

    def response(self):
        task = self.go("review",**self.req)
        obj = json.loads(re.search(r"\x60{3}json\n(.*?)\n\x60{3}",task["task"],re.S)[1])
        self.assertEqual(obj["review_id"],task["review_id"])
        self.assertFalse(obj["approved"])
        return dict(obj,approved=True,unchanged_reason="只有敲门动作，没有新增证据")

    @unittest.skipUnless(shutil.which("node"), "Optional Node runtime")
    def test_page_handlers(self):
        # Additional isolated server, starting with no books.
        server = create_studio_server(self.root/"blank",port=0)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        subprocess.run(["node",str(Path(__file__).with_name("workflow_ui.cjs")),
                        f"http://127.0.0.1:{server.server_port}"],check=True,timeout=20)

    def test_full_flow(self):
        self.assertIn("开锁匠",self.go("write")["task"])
        self.go("outline",ch=2,**dict(self.plan,title="进门"))
        new = self.text.replace("三下","两下")
        self.go("save",text=new)
        self.assertEqual(self.go("versions")["versions"],[1,2])
        self.assertEqual(self.go("read",version=1)["text"],self.text)
        self.assertIn("两下",self.go("diff",base=1,version=2)["diff"])
        self.req = dict(version=2,text=new)
        result = dict(self.response(),evidence=[dict(id="E1",source="徐初",level="witnessed",claim="门内有人")],
                      characters=[dict(char_id="LEAD",learned_evidence_ids=["E1"])],unchanged_reason="")
        info = dict(self.req,response="\x60\x60\x60json\n"+json.dumps(result)+"\n\x60\x60\x60")
        preview = self.go("preview",**info)
        self.assertFalse((self.path/"chapters/settled/ch_001.md").exists())
        self.assertEqual(preview["preview"]["changes"][0]["kind"],"knowledge")
        final = self.go("settle",**info,stamp=preview["stamp"],confirm=True)
        self.assertEqual(final["next"],2)
        self.assertIn("门内有人",self.go("write",ch=2)["task"])
        result=self.go("diff",version=2,base=1,final=True,quality=True)
        self.assertIn("两下",result["diff"])
        self.assertEqual(result["quality"]["after_errors"],0)
        self.assertEqual((self.path/"chapters/settled/ch_001.md").read_text("utf8"),new)
        with self.assertRaises(ValueError):
            self.go("settle",**info,stamp=preview["stamp"],confirm=True)

    def test_reject_unreviewed(self):
        obj = self.response()
        for bad in [dict(obj,approved=False),dict(obj,approved="true"),dict(obj,unchanged_reason=""),
                    dict(obj,review_id="old"),{},dict(obj,items=None)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.go("preview",**self.req,response=json.dumps(bad))
        with self.assertRaises(ValueError):
            self.go("settle",**self.req,response=json.dumps(obj),confirm=True)
        with self.assertRaises(ValueError):
            self.go("preview",text="改稿",version=1,response=json.dumps(obj))
        self.go("save",text=self.text)
        with self.assertRaises(ValueError):
            self.go("preview",version=2,text=self.text,response=json.dumps(obj))

    def test_stale_preview(self):
        obj = self.response()
        preview = self.go("preview",**self.req,response=json.dumps(obj))
        for approved,reply in [(False,obj),(True,dict(obj,notes=["修改回执"]))]:
            with self.assertRaises(ValueError):
                self.go("settle",**self.req,stamp=preview["stamp"],confirm=approved,response=json.dumps(reply))
        self.go("outline",ch=2,**self.plan)
        with self.assertRaises(ValueError):
            self.go("settle",**self.req,stamp=preview["stamp"],confirm=True,response=json.dumps(obj))
        self.assertEqual(self.send(self.url)["ledger"]["settled_chapters"],[])

    def test_gate_and_planning(self):
        self.assertIn("三种",self.go("planning")["task"])
        self.go("save",text="短")
        self.req = dict(version=2,text="短")
        with self.assertRaisesRegex(ValueError,"体检未通过"):
            self.go("preview",**self.req,response=json.dumps(self.response()))
