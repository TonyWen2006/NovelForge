"""Read-only comparison of two revisions under the same chapter plan and style."""
from collections import Counter, defaultdict
import re

from .editorial import dialogue, inspect_draft, scene_findings
from .linter import CJK_RE, lint_chapter, split_body_paragraphs


def _speakers(paragraphs, names):
    lines = defaultdict(list)
    for index, speaker, quote in dialogue(paragraphs,names):
        key = re.sub(r"[\W_]+","",quote)
        if len(CJK_RE.findall(key)) >= 6:
            lines[key].append((speaker,index,quote))
    return lines


def _findings(text, plan, style, names, history):
    report = lint_chapter(text, min_cjk=plan.target_min_cjk, max_cjk=plan.target_max_cjk,
                          banned_phrases=style.banned_phrases, era_blacklist=style.era_blacklist)
    findings = {}
    for error in report.hard_errors:
        # Match repeated hits by occurrence, not by paragraph offsets.
        detail = error.message
        if error.code == "NF-LENGTH-01":
            detail = "short" if report.cjk_count < plan.target_min_cjk else "long"
        label = f"第{error.paragraph_index}段 · " if error.paragraph_index else ""
        findings.setdefault((error.code,detail),[]).append(label+error.message)
    for key,msg in scene_findings(text,names,history,style.exemplars,plan.order_checks,limit=None):
        findings.setdefault(key,[]).append(msg)
    for issue in inspect_draft(text,names):
        label = "、".join(str(e["paragraph"]) for e in issue["evidence"])
        findings[("style",issue["code"],issue["detail"])] = [
            f'{issue["title"]} · 第{label}段 · {issue["detail"]}']
    return report,findings


def compare_revisions(before, after, plan, style, names, history, keep=""):
    if not isinstance(keep,str) or len(keep)>2000:
        raise ValueError("请填写不超过 2000 字符的保留短语")
    terms = list(dict.fromkeys(s.strip() for s in keep.splitlines() if s.strip()))
    if len(terms)>20 or any(len(s)>100 for s in terms):
        raise ValueError("最多 20 个保留短语，每个不超过 100 字符")
    a,b = (split_body_paragraphs(t) for t in (before,after))
    left,old = _findings(before,plan,style,names,history)
    right,new = _findings(after,plan,style,names,history)
    groups = {key:[] for key in ("added","remaining","removed","verify")}
    for key in dict.fromkeys([*old,*new]):
        prev,now = old.get(key,[]),new.get(key,[])
        shared = min(len(prev),len(now))
        groups["remaining"].extend(now[:shared])
        groups["added"].extend(now[shared:])
        groups["removed"].extend(prev[shared:])
    for term in terms:
        if not any(term in p for p in a):
            groups["verify"].append(f"基准稿未找到「{term}」，请核对输入。")
        elif not any(term in p for p in b):
            groups["verify"].append(f"对照稿未找到「{term}」，请核对是否换词或误删。")
    original,edited = _speakers(a,names),_speakers(b,names)
    for key,lines in original.items():
        if len(lines)!=1 or len(edited.get(key,[]))!=1:
            continue
        who,i,quote = lines[0]
        other,j,_ = edited[key][0]
        if who!=other:
            groups["verify"].append(f"台词换人 · 基准第{i}段{who} → 对照第{j}段{other} · 「{quote[:48]}」")
    retained = sum((Counter(a)&Counter(b)).values())
    return dict(before=left.fingerprint,after=right.fingerprint,
                before_errors=len(left.hard_errors),after_errors=len(right.hard_errors),
                retained=retained,**groups)
