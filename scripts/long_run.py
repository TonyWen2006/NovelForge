"""Offline continuity regression with an isolated synthetic book."""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from novelforge.engine.assembler import assemble_chapter_prompt
from novelforge.engine.index import search_project
from novelforge.engine.ledger import init_project, load_ledger, save_ledger, settle_chapter, upsert_chapter_plan
from novelforge.schemas.state import BeatPlan, ChapterPlan


def preload_history(book, count):
    """Construct a large existing book, then exercise the real continuation path."""
    from novelforge.schemas.state import CharacterState, EvidenceClaim, ForeshadowingEntry, TimelineEvent
    ledger = load_ledger(book)
    known = []
    ledger.characters["A"] = CharacterState("A","甲","主角","谨慎",last_updated_ch=count)
    ledger.evidence["S"] = EvidenceClaim("S","旁人","reported","不可见秘密",1)
    ledger.foreshadowings["F1"] = ForeshadowingEntry("F1","谁签收了？",1,"核对",evidence_refs=["E1"])
    for ch in range(1,count+1):
        ledger.chapter_plans[ch] = ChapterPlan(ch,"交接","查明来历",pov_id="A",status="settled")
        ledger.settled_chapters.append(ch)
        ledger.timeline.append(TimelineEvent(f"T{ch}",ch,"上午","铺子","交接",
                                             participant_ids=["A"],start_minute=ch*60,end_minute=ch*60+5))
        eid = f"E{ch}"
        known.append(eid)
        ledger.evidence[eid] = EvidenceClaim(eid,"交接单","recorded","远期原始凭据" if ch==1 else f"记录第{ch}笔",ch)
        dest = book/"chapters/settled"/f"ch_{ch:03d}.md"
        dest.write_text(f"第{ch}章 交接\n\n"+("账"*2500)+f"\n\n凭证编号{ch}。",encoding="utf8")
    ledger.characters["A"].known_evidence_ids = known
    save_ledger(book, ledger)
    return known


def exercise(book, count, preload=0):
    if count < 12:
        raise ValueError("At least 12 chapters required")
    start = time.perf_counter()
    init_project(book, "跨章召回测试")
    if not 0 <= preload <= count - 2:
        raise ValueError("Leave at least two chapters for live continuation")
    known = preload_history(book,preload) if preload else []
    largest = 0
    for ch in range(preload+1, count + 1):
        beat = BeatPlan("B", 1, 2500, "hard_cut", "本章主场景", "核对记录",
                        foreshadowing_refs=["F1"] if ch in (1, count) else [])
        plan = ChapterPlan(ch, "交接", "查明来历", pov_id="A" if ch > 1 else "", beats=[beat])
        upsert_chapter_plan(book, plan)
        packet = assemble_chapter_prompt(book, ch)
        body = packet.read_text("utf8")
        ctx = json.loads(packet.with_suffix(".context.json").read_text("utf8"))
        largest = max(largest, len(body))
        if "不可见秘密" in body or len(ctx["evidence"]) > 8:
            raise AssertionError(f"Visibility or budget violation at chapter {ch}")
        if ch == count - 1 and "远期原始凭据" in body:
            raise AssertionError("Unbound early claim unexpectedly in recent window")
        if ch == count and ("远期原始凭据" not in body or ctx["thread_evidence"]["F1"] != ["E1"]):
            raise AssertionError("Lost early evidence")
        draft = book / "draft.md"
        draft.write_text(f"第{ch}章 交接\n\n" + ("值班人翻过一页，拿红笔在交接栏里画了个圈。" * 125)
                         + f"\n\n交割凭证编号{ch}。", encoding="utf8")
        known.append(f"E{ch}")
        evidence = [{"id": known[-1], "level":"recorded", "source":"交接单",
                     "claim":"远期原始凭据" if ch == 1 else f"记录第{ch}笔"}]
        if ch == 1:
            evidence.append({"id":"S", "level":"reported", "source":"旁人", "claim":"不可见秘密"})
        delta = {"characters":[{"char_id":"A", "name":"甲", "role":"主角", "core_trait":"谨慎",
                                "known_evidence_ids":known}], "evidence":evidence,
                 "foreshadowing_updates":[{"id":"F1","question":"谁签收了？","action":"plant",
                                            "evidence_refs":["E1"]}] if ch == 1 else []}
        if settle_chapter(book, ch, draft, delta)["index_warning"]:
            raise AssertionError("Index failure")
    if load_ledger(book).settled_chapters != list(range(1, count + 1)):
        raise AssertionError("Chapter sequence broken")
    if not search_project(book, "远期原始凭据", doc_type="evidence"):
        raise AssertionError("Early evidence missing from search")
    return {"chapters":count, "preloaded":preload, "settled_in_run":count-preload, "max_prompt_chars":largest, "seconds":round(time.perf_counter()-start, 2)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chapters", type=int, default=100)
    parser.add_argument("--preload", type=int, default=0)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(exercise(Path(tmp), args.chapters, args.preload)))
