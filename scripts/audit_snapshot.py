"""Read-only with respect to real books. Prints observations, not a test pass count."""
import json, shutil, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime, timezone
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from novelforge.engine.ledger import load_ledger, settle_chapter, save_ledger
from novelforge.engine.assembler import assemble_chapter_prompt
from novelforge.engine.planner import select_branch_option
from novelforge.engine.patcher import PatchOp, apply_patch_file_transactional, rollback_last_patch
from novelforge.engine.linter import compute_style_fingerprint

def clone(base, name, src="shenyan_pawnshop"):
    return shutil.copytree(ROOT/"projects"/src, base/name, ignore=shutil.ignore_patterns("*.sqlite3*", "*.local.json"))

class Fake:
    config = SimpleNamespace(mode="mock")
    def __init__(self, review, delta, text):
        self.responses = {"planner_reviewer":review,"memory_extractor":delta,"prose_writer":text}
    def complete(self, role, prompt):
        return self.responses[role]

def run(base):
    p = clone(base,"a")
    for f in sorted((p/"chapters/settled").glob("*.md")):
        print(f.name, compute_style_fingerprint(f.read_text(encoding="utf8")))
    s = p/"chapters/settled/ch_003.md"
    try:
        settle_chapter(p,4,s,{"foreshadowing_updates":[{"id":"missing","action":"advance","new_information":"x"}]})
    except Exception as e:
        print("invalid delta",type(e).__name__,"file",(s.parent/"ch_004.md").exists(),"ledger",load_ledger(p).settled_chapters)
    p=clone(base,"b")
    def prompt():
        return assemble_chapter_prompt(p,4).read_text(encoding="utf8")
    before=prompt()
    select_branch_option(p,"DEC-CH004","B","AUDIT_BRANCH")
    try:
        print("branch B unchanged",prompt()==before)
    except RuntimeError:
        print("old plan blocked",load_ledger(p).chapter_plans[4].status)
    p = clone(base,"rule")
    l=load_ledger(p)
    l.canon_rules["RULE-PAWN-01"].summary="AUDIT_RULE"
    save_ledger(p,l)
    print("rule text visible","AUDIT_RULE" in prompt())
    p=clone(base,"c","quota_less_city")
    l=load_ledger(p)
    print("future in ledger",l.settled_chapters,[(x.id,x.status,x.plant_ch,x.partial_payoff_ch) for x in l.foreshadowings.values()])
    q=base/"draft.md"
    q.write_text("旧稿",encoding="utf8")
    with patch("novelforge.engine.patcher.datetime") as clock:
        clock.now.return_value=datetime(2026,1,1,tzinfo=timezone.utc)
        for a,b in [("旧稿","中稿"),("中稿","新稿")]:
            apply_patch_file_transactional(q,[PatchOp("p",a,b)])
        rollback_last_patch(q)
        rollback_last_patch(q)
        print("double rollback",q.read_text(encoding="utf8"))
    try:
        from novelforge.engine.pipeline import run_chapter_pipeline
    except ImportError:
        print("pipeline unavailable")
        return
    for i,(rev,ext) in enumerate([('{"approved":false,"patches":[]}',"{}"),("invalid","{}"),('{"approved":true,"patches":[]}',"invalid")]):
        p=clone(base,"pipe"+str(i))
        l=load_ledger(p)
        l.chapter_plans[4].autonomy_level=3
        save_ledger(p,l)
        text="第四章 测试\n"+s.read_text(encoding="utf8").split("\n",1)[1]
        result=run_chapter_pipeline(p,4,router=Fake(rev,ext,text))
        print("mock",rev,ext,result["outcomes"][0]["status"])
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))

