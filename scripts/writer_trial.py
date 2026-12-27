"""Create isolated A/B tasks from a saved NovelForge packet. No model calls or settlement."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import secrets

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from novelforge.engine.linter import count_cjk_chars


def digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def prepare(packet, out):
    original = packet.read_text("utf8")
    context = json.loads(packet.with_suffix(".context.json").read_text("utf8"))
    match = re.search(r"目标 (\d+)–(\d+) 汉字", original)
    if not match:
        raise ValueError("缺少正文目标范围")
    lo, hi = map(int, match.groups())
    beats = context["beats"]
    budgets = [b["word_budget"] for b in beats]
    if (not budgets or any(type(n) is not int or n <= 0 for n in budgets)
            or not lo <= sum(budgets) <= hi):
        raise ValueError("场景预算缺失或合计超出目标范围，先核对策划")
    lines = [f"{b['location'] or '承接前场'}。{b['summary']}" for b in beats]
    block = "\n".join(lines)
    if original.count(block) != 1:
        raise ValueError("分镜与创作包不一致")
    hint = "各场景篇幅依次约为" + "、".join(map(str, budgets)) + "个汉字，可按剧情需要调剂。"
    candidate = original.replace(block, hint + "\n" + block)
    tasks = {"A": original, "B": candidate}
    data = dict(revision=context["revision"], bounds=[lo, hi],
                prompts={k: digest(t) for k, t in tasks.items()})
    out.mkdir(parents=True, exist_ok=False)
    for key, task in tasks.items():
        (out / f"{key}.local.md").write_text(task, encoding="utf8")
    (out / "trial.local.json").write_text(json.dumps(data, indent=2), encoding="utf8")
    session = {k: dict(signed_in=False, mode="", fresh_chat=False, complete=False)
               for k in tasks}
    (out / "session.local.json").write_text(json.dumps(session, indent=2), encoding="utf8")
    return data


def checked_pair(out):
    session = json.loads((out / "session.local.json").read_text("utf8"))
    modes = set()
    for key in ("A", "B"):
        entry = session[key]
        mode = entry.get("mode")
        if (not isinstance(mode, str) or not mode.strip()
                or any(entry.get(field) is not True for field in ("signed_in", "fresh_chat", "complete"))):
            raise ValueError("须核实两份均已登录、模式明确、新对话且回复完整")
        modes.add(mode.strip())
    if len(modes) != 1:
        raise ValueError("网页模式不同，不能配对")
    data = json.loads((out / "trial.local.json").read_text("utf8"))
    lo, hi = data["bounds"]
    drafts = {}
    for key in ("A", "B"):
        if digest((out / f"{key}.local.md").read_text("utf8")) != data["prompts"][key]:
            raise ValueError("试验提示已变动，不能配对")
        drafts[key] = (out / f"{key}.draft.local.md").read_text("utf8")
        if not count_cjk_chars(drafts[key]):
            raise ValueError("未检测到正文")
    if drafts["A"].strip() == drafts["B"].strip():
        raise ValueError("稿件相同，核对是否重复粘贴")
    return drafts, lo, hi


def blind(out):
    drafts, _, _ = checked_pair(out)
    dest = out / "blind"
    dest.mkdir(exist_ok=False)
    order = secrets.choice(("AB", "BA"))
    for label, key in zip("XY", order):
        (dest / f"{label}.local.md").write_text(drafts[key], encoding="utf8")
    return "请独立审读 blind 目录的 X、Y 两稿并记录判断，再运行比较"


def compare(out):
    drafts, lo, hi = checked_pair(out)
    counts = {}
    for key, text in drafts.items():
        n = count_cjk_chars(text)
        counts[key] = dict(cjk=n, in_range=lo <= n <= hi, distance=max(0, lo-n, n-hi))
    if (out / "blind").exists():
        labels = {digest(text): key for key, text in drafts.items()}
        for label in "XY":
            text = (out / "blind" / f"{label}.local.md").read_text("utf8")
            key = labels.pop(digest(text), None)
            if key is None:
                raise ValueError("盲审稿与原稿不一致")
            counts[key]["label"] = label
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--blind", action="store_true")
    group.add_argument("--prepare", type=Path, metavar="PACKET")
    args = parser.parse_args()
    if args.prepare:
        result = prepare(args.prepare, args.directory)
    elif args.blind:
        result = blind(args.directory)
    else:
        result = compare(args.directory)
    print(json.dumps(result, indent=2))
