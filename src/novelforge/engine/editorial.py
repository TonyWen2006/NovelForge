"""Grounded editorial questions, kept separate from publication gates."""
import json
import re
from collections import defaultdict
from itertools import combinations

from .linter import split_body_paragraphs
from .storage import guard, put
from .ledger import load_ledger

CHECKS = {
    "voice": ("人物声线", "遮住人名后，两人说话的目的和措辞还能分辨吗？若为模仿或暗号，请保留。"),
    "reaction": ("情绪反应", "同一动作是否每次都带来新后果？保留有递进的反复。"),
    "explain": ("重复解释", "遮住解释句，读者会损失新信息吗？若只是复述动作含义，可考虑删短。"),
    "bridge": ("转场堆叠", "相邻场景能否由人物的选择或未完成动作接续？确有时空切换时保留路标。"),
}
REACTION = re.compile(r"倒吸(?:了)?一口(?:凉|冷)气|深吸(?:了)?一口气|瞳孔(?:猛地|骤然|微微)?(?:一缩|收缩)|"
                      r"心头(?:猛地|微微)?一紧|手指(?:微微)?一颤|攥紧(?:了)?拳头|愣(?:了)?一下")
BRIDGE = re.compile(r"^(?:然而[，,]?)?(就在这时|与此同时|另一边|紧接着|下一刻|话音刚落|转眼间)")
EXPLAIN = re.compile(r"(?:^|[。！？])(?:这(?:也|就)?(?:足以)?说明|这意味着|显然[，,]|很明显[，,]|由此可见)")
ACTION = re.compile(r"发抖|颤抖|攥紧|咬紧|躲开|后退|避开|捂住|不敢|低下头|握紧|扭过头")
EMOTION = re.compile(r"害怕|恐惧|紧张|愤怒|心虚|慌乱|不安|害羞|悲伤")
WRITING_CUE = re.compile(r"(?:把|将)判断留在(?:句尾|问句里)|推动剧情发展|贴身第三人称|本章写法建议|按分镜推进")
QUOTED = re.compile(r"“[^”]*”|「[^」]*」|『[^』]*』")


def _excerpt(para, offset):
    return para[max(0,offset-16):offset+54]


def dialogue(paras, names):
    people = sorted({s for s in names if s and s not in {"他","她","我"}},key=lambda s:(-len(s),s))
    if not people:
        return
    actor = "(" + "|".join(map(re.escape,people)) + ")"
    tag = r"(?:冷冷|低声|小声|轻声|笑着|缓缓)?(?:说道|问道|答道|说|问|道|答|反问|回道|压低声音)"
    quote = r"[“「『]([^”」』]+)[”」』]"
    before = re.compile("^"+actor+"(?:"+tag+")?[：:]"+quote)
    after = re.compile("^"+quote+actor+tag+r"(?:[。！？，,]|$)")
    for i,p in enumerate(paras,1):
        if m := before.match(p):
            yield i,m[1],m[2]
        elif m := after.match(p):
            yield i,m[2],m[1]


def scene_checks(draft, names, history, exemplars, order_checks):
    return [message for _, message in scene_findings(draft,names,history,exemplars,order_checks)]


def scene_findings(draft, names, history, exemplars, order_checks, *, limit=5):
    """Flag textual evidence for human review, never infer intent from first mentions."""
    paras = split_body_paragraphs(draft)
    flags = []
    leaks = set()
    for i, para in enumerate(paras, 1):
        for match in WRITING_CUE.finditer(para):
            phrase = match[0]
            if phrase not in leaks:
                leaks.add(phrase)
                flags.append((("cue", phrase), f"写法提示疑似入文 · 第{i}段「{phrase}」。核对是否误抄写作要求，若是人物在谈写作可保留。"))
    for trigger, action in order_checks:
        def first(options):
            terms = options.split("|")
            for i,p in enumerate(paras,1):
                hits = [(i,p.index(t),t) for t in terms if t in p]
                if hits:
                    return min(hits)
            return None
        a,b = first(trigger),first(action)
        if a and b and b<a:
            flags.append((("order",trigger,action), f"顺序待核 · 第{b[0]}段先提到「{b[2]}」，第{a[0]}段才提到「{a[2]}」。核对行动前是否已有依据，预告或倒叙可保留。"))
        elif not a or not b:
            missing = "、".join(x for x,pos in ((trigger,a),(action,b)) if not pos)
            flags.append((("missing",trigger,action,missing), f"顺序待核 · 未定位「{missing}」，请确认是否换词表达了「{trigger} → {action}」。"))

    def key(text):
        return re.sub(r"[\W_]+","",text)

    def sentences(text):
        for part in re.split(r"[。！？!?\n]+",text):
            k = key(part)
            if len(re.findall(r"[\u3400-\u9fff]",k)) >= 8:
                yield k

    def quotes(rows):
        speakers = {i:who for i,who,_ in dialogue(rows,names)}
        for i,p in enumerate(rows,1):
            for j,m in enumerate(QUOTED.finditer(p)):
                yield i,speakers.get(i,"") if not j else "",m[0][1:-1]

    old = {}
    for ch,text in reversed(history):
        for i,who,line in quotes(split_body_paragraphs(text)):
            for phrase in sentences(line):
                old.setdefault(phrase,(f"第{ch}章第{i}段",who))
    for scene,example in exemplars.items():
        for phrase in sentences(example):
            old.setdefault(phrase,(f"{scene} 文风范例",""))
    seen = set()
    for i,who,line in quotes(paras):
        normalized = key(line)
        for phrase,(source,previous) in old.items():
            if phrase in seen or phrase not in normalized:
                continue
            seen.add(phrase)
            label = "疑似串词" if who and previous and who!=previous else "对白复用"
            flags.append((("quote",phrase,who), f"{label} · 第{i}段{who}「{phrase[:42]}」与{source}{previous}重合，核对是否有意引用或回扣。"))
            if limit and len(seen)>=limit:
                return flags
    return flags


def voice_examples(draft, names, history):
    present = {who for _,who,_ in dialogue(split_body_paragraphs(draft),names)}
    result = {}
    for ch,text in reversed(history):
        for idx,who,line in dialogue(split_body_paragraphs(text),present):
            if who not in result:
                result[who] = f"{who}（第{ch}章第{idx}段）「{line[:64]}」"
        if len(result) >= min(4,len(present)):
            break
    if not result:
        return []
    return ["对照以下旧对白的称呼、句尾和回避方式。情境改变允许语气改变，不要求复读。",
            *list(result.values())[:4]]


def inspect_draft(text, names=()):
    paras = split_body_paragraphs(text)
    matches = []
    seen = set()
    def flag(code, hits, detail):
        if code in seen:
            return
        seen.add(code)
        title, question = CHECKS[code]
        matches.append(dict(code=code, title=title, detail=detail, question=question,
                            evidence=[dict(paragraph=i, quote=q) for i,q in hits]))
    attributed = {i:(who,line) for i,who,line in dialogue(paras,names)}
    voices = defaultdict(dict)
    windows = defaultdict(list)
    previous = ""
    for i,p in enumerate(paras,1):
        if i in attributed:
            who,line = attributed[i]
            opening = re.match(r"[\u3400-\u9fff]{4}", line)
            if opening:
                voices[who].setdefault(opening.group(), (i,_excerpt(p, p.index(line))))
        narration = QUOTED.sub(lambda m:" "*len(m.group()),p)
        for code, regex, distance in (("bridge",BRIDGE,8),("reaction",REACTION,12)):
            hit = regex.search(narration)
            if not hit or code in seen:
                continue
            token = hit.group().replace("了","") if code == "reaction" else ""
            window = windows[code,token]
            window.append((i,_excerpt(p,hit.start())))
            if len(window)>=3 and i-window[-3][0]<distance:
                flag(code,window[-3:],f"相近段落三次出现「{token}」" if token else "八段内三次用提示语转场")
        marker = EXPLAIN.search(narration)
        if marker and EMOTION.search(narration[marker.end():marker.end()+32]):
            before = narration[:marker.start()]
            if ACTION.search(before[-50:]) or ACTION.search(previous[-50:]):
                hits = [(i,_excerpt(p,marker.start()))]
                if not ACTION.search(before[-50:]):
                    hits.insert(0,(i-1,paras[i-2][-56:]))
                flag("explain",hits,"动作后紧接情绪判断")
        previous = narration
    for a,b in combinations(voices,2):
        shared = sorted(voices[a].keys() & voices[b].keys())
        if len(shared)>=2:
            flag("voice",sorted(voices[name][s] for s in shared[:2] for name in (a,b)),
                 f"{a}和{b}共用两组对白开头")
            break
    # Browser selection offsets count UTF-16 units, including non-BMP characters.
    if matches:
        offsets, cursor = {}, 0
        for i, para in enumerate(paras, 1):
            offsets[i] = text.index(para, cursor)
            cursor = offsets[i] + len(para)
        for entry in matches:
            for evidence in entry["evidence"]:
                start = text.index(evidence["quote"], offsets[evidence["paragraph"]])
                evidence["start"] = len(text[:start].encode("utf-16-le")) // 2
    return matches


def _path(book):
    return book / "styles" / "editorial.local.json"


def _read(book):
    path = _path(book)
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def preference(book, ledger):
    return _read(book).get(ledger.active_style_profile, {"version":0, "chapters":{}})


def compare(before, after, names):
    if not before.strip() or not after.strip():
        raise ValueError("请提供初稿和人工修改稿")
    remaining = {f["code"] for f in inspect_draft(after,names)}
    return [f for f in inspect_draft(before,names) if f["code"] not in remaining]


def confirm(book, payload):
    with guard(book):
        ledger = load_ledger(book)
        profile = ledger.active_style_profile
        all_prefs = _read(book)
        state = all_prefs.setdefault(profile, {"version":0, "chapters":{}})
        if profile != payload.get("profile") or state["version"] != payload.get("version"):
            raise ValueError("偏好记录已更新，请重新对比")
        ch = payload["ch"]
        if type(ch) is not int or ch not in ledger.chapter_plans:
            raise ValueError("请指定已有分镜的章号")
        codes = payload["codes"]
        if not isinstance(codes,list) or any(c not in CHECKS for c in codes):
            raise ValueError("未知偏好")
        if codes:
            options = compare(payload["before"],payload["after"],[c.name for c in ledger.characters.values()])
            if set(codes) - {f["code"] for f in options}:
                raise ValueError("仅能确认改稿后消失的提示")
            state["chapters"][str(ch)] = sorted(set(codes))
        else:
            state["chapters"].pop(str(ch),None)
        state["version"] += 1
        put(_path(book),all_prefs)
        return state["version"]


def review(book, ledger, plan, draft):
    signals = inspect_draft(draft, [c.name for c in ledger.characters.values()])
    records = preference(book,ledger)["chapters"]
    past = [records[str(n)] for n in ledger.settled_chapters if n < plan.ch and str(n) in records]
    lines = ["文学复核仅作提问，不自动判错。先找有意呼应、角色模仿和新增信息等反例。"]
    for signal in signals:
        code = signal["code"]
        count = sum(code in entry for entry in past)
        label = f"（作者在此前 {count} 个定稿章确认过此类修改）" if count>=2 else ""
        lines.append(f"{signal['title']}{label}｜{signal['detail']}。{signal['question']}")
        lines.extend(f"第{item['paragraph']}段「{item['quote']}」" for item in signal["evidence"])
    lines.append("另查潜台词、情绪递进和转场因果。只报告影响阅读且有原文支撑的问题，允许没有问题。")
    return lines
