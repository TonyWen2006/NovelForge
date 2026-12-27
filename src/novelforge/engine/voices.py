"""Chapter-bounded speech observations. Only abstract cues go to prose models."""
from collections import Counter, defaultdict
from statistics import median
import re

from .editorial import dialogue, QUOTED
from .linter import CJK_RE, split_body_paragraphs


# Action beats are weaker evidence than explicit tags. Keep them out of
# speaker-change warnings, which still require editorial.dialogue().
LEAD = re.compile(r"^(?:[，、 ]|在|把|将|抬|凑|转|合上|压低|低声|伸手|咽|探头|站|一愣|愣了|"
                  r"走|快步|沉默|收回|靠在|摸出|掏出|拿起|拍了|腾出|点了|摇了|皱|笑|缓缓|问|说|道)")
OTHER = re.compile(r"他[说问答道]|她[说问答道]|转述|听见|听到|听说|想起|回忆|写着|写道|念出|"
                   r"纸上|刻着|传来|读到|看见|看到|指着字|心想|记得|模仿|学着|复述|引用")
FEATURES = (
    ("追问细节",r"(?:多少|几时|哪|什么时|谁|怎么|多远|几块|几次)[^。！？?]*[？?]","追问时，把问题落在时间、地点或经手人等具体细节上"),
    ("短句起头",r"^[^，。！？…]{1,5}[。！][^。！？]+","可以先用短句表态，再谈条件或做法"),
    ("交代先后",r"(?:先去|先回|再去|再看|等我|别把)","要人办事时，把先做什么、暂时别做什么交代清楚"),
    ("敬称",r"您","对需要客气的人，保留敬称带来的距离"),
    ("留有余地",r"未必|说不准|兴许|也许|不一定|不敢说|不见得","拿不准的事给自己留余地"),
    ("先否定",r"^(?:不|没|别|休想|算了)","遇到不合意的提议，可先回绝再交代理由"),
    ("停顿",r"……|\.{3}","话有顾忌时可收住，给对方接话的机会"),
)
VOCATIVE = re.compile(r"^(东家|掌柜的?|师傅|先生|老板|大人|小姐|少爷|师父|大哥|老爷|太太|姑娘)[，、！。？]")


def history_before(book, ledger, ch):
    paths = sorted(n for n in ledger.settled_chapters if n < ch)[-5:]
    return [(n,(book/"chapters/settled"/f"ch_{n:03d}.md").read_text("utf8")) for n in paths]


def turns(paras, names):
    """Extract one turn per paragraph. Never guess alternating speakers."""
    people = {n for n in names if n and n not in {"他","她","我"}}
    explicit = {i:(who,line) for i,who,line in dialogue(paras,people)}
    for i,p in enumerate(paras,1):
        quotes = list(QUOTED.finditer(p))
        if not quotes or len(quotes)>2:
            continue
        if len(quotes)==1 and i in explicit:
            who,line = explicit[i]
            kind = "明示"
        else:
            first = quotes[0]
            if len(quotes)==2 and first.start()==0 and quotes[1].end()==len(p):
                beat = p[first.end():quotes[1].start()]
                if not beat.endswith(("，","：",":")):
                    continue
            elif len(quotes)==1 and first.end()==len(p) and p[:first.start()].endswith(("：",":")):
                beat = p[:first.start()]
            else:
                continue
            actors = [n for n in people if n in beat]
            if len(actors)!=1 or not beat.startswith(actors[0]) or len(beat)>64:
                continue
            who = actors[0]
            rest = beat[len(who):]
            if not LEAD.match(rest) or OTHER.search(rest) or re.search(r"[。！？“”]",rest):
                continue
            if re.search(r"(?:听|等|让|看着|望着|转向|身边的|身后的|叫|喊来).{0,12}(?:说|喊|答|问|道|开口)",rest):
                continue
            line = "".join(q[0][1:-1] for q in quotes)
            kind = "明示" if i in explicit else "动作推定"
        if CJK_RE.search(line):
            yield i,who,line,kind


def profiles(history, names):
    unique = [n for n,count in Counter(names).items() if count==1]
    rows = defaultdict(list)
    for ch,text in history:
        for i,who,line,kind in turns(split_body_paragraphs(text),unique):
            rows[who].append((ch,i,line,kind))
    result = {}
    for who,samples in rows.items():
        chapters = sorted({r[0] for r in samples})
        stable = len(chapters)>=2 and len(samples)>=4
        cues,traits = [],[]
        evidence = defaultdict(int)
        for label,pattern,cue in FEATURES:
            hits = [r for r in samples if re.search(pattern,r[2])]
            if stable and len({r[0] for r in hits})>=2 and len(hits)*5>=len(samples):
                traits.append(f"{label} {len(hits)}/{len(samples)}")
                cues.append(cue)
                for chapter,index,_,_ in hits:
                    evidence[chapter,index]+=1
        questions = [r for r in samples if "？" in r[2] or "?" in r[2]]
        if stable and len({r[0] for r in questions})>=2 and len(questions)*3>=len(samples):
            traits.append(f"问句 {len(questions)}/{len(samples)}")
            for chapter,index,_,_ in questions:
                evidence[chapter,index]+=1
            if not cues:
                cues.append("遇到疑点时，可把判断留在问句里，让对方回应")
        calls = defaultdict(set)
        for ch,_,line,_ in samples:
            if m:=VOCATIVE.match(line):
                calls[m[1]].add(ch)
        if stable:
            traits.extend(f"曾称「{key}」" for key,ids in calls.items() if len(ids)>=2)
        length = median(len(CJK_RE.findall(r[2])) for r in samples)
        if stable and length<=10:
            cues.append("短答能解决的事，给对方留出追问的空当")
        refs = []
        for ch in reversed(chapters[-2:]):
            candidates = [r for r in samples if r[0]==ch]
            _,idx,line,kind = max(candidates,key=lambda r:(evidence[r[0],r[1]],r[3]=="明示",min(len(r[2]),36)))
            refs.append(f"第{ch}章第{idx}段 · {kind} · 「{line[:64]}{'…' if len(line)>64 else ''}」")
        result[who] = dict(count=len(samples),chapters=chapters,stable=stable,
                           explicit=sum(r[3]=="明示" for r in samples),median=length,
                           traits=traits,cues=cues[:3],refs=refs)
    return result


def writer_lines(cards, cast):
    return [name+" · "+"；".join(c["cues"]) for name,c in cards.items()
            if name in cast and c["stable"] and c["cues"]][:6]


def editor_lines(cards, *, examples=True, limit=None):
    lines = []
    for name,c in list(cards.items())[:limit]:
        traits = "、".join(c["traits"]) or "暂无稳定特征"
        lines.append(f"{name} · {len(c['chapters'])}章{c['count']}段（明示{c['explicit']}段，"
                     f"其余由动作推定）· 单段对白中位数{c['median']:g}字 · {traits}")
        if examples:
            lines.extend(c["refs"])
    if lines:
        lines.insert(0,"人物声线参考 · 动作归属需复核，旧事不能当成本章事实。")
        lines.append("遮住人名，结合对话对象核对谁在试探、谁在回避。幽默与情绪须有情境依据，别照搬旧句或强加口头禅。")
    return lines
