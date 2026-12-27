"""Chapter-end state changes and explicit story-time constraints."""
from ..schemas.canon import EvidenceLevel
from ..schemas.state import TimelineEvent


def record(ledger, ch, kind, subject, field, before, after):
    if before != after:
        ledger.changes.append(dict(ch=ch, kind=kind, subject=subject, field=field,
                                   before=before, after=after))


def known_before(ledger, character, chapter):
    """Undo later additions and removals, keeping legacy knowledge as the baseline."""
    known = set(character.known_evidence_ids)
    for change in reversed(ledger.changes):
        if (change["kind"] == "knowledge" and change["subject"] == character.char_id
                and change["ch"] >= chapter):
            if change["before"]:
                known.add(change["field"])
            else:
                known.discard(change["field"])
    return {key for key in known if key in ledger.evidence and ledger.evidence[key].chapter < chapter}


def knowledge_brief(ledger, plan):
    """Editor-only chronology of the evidence explicitly bound to this chapter."""
    people = list(dict.fromkeys([plan.pov_id, *plan.cast_ids]))
    keys = [k for k in dict.fromkeys(plan.evidence_refs)
            if k in ledger.evidence and ledger.evidence[k].chapter < plan.ch]
    if not keys:
        return []
    lines = []
    for cid in people:
        person = ledger.characters.get(cid)
        if not person:
            continue
        known = known_before(ledger,person,plan.ch)
        acquired = {r["field"]:r["ch"] for r in ledger.changes if r["kind"]=="knowledge"
                    and r["subject"]==cid and r["after"] and r["ch"]<plan.ch}
        for key in keys:
            state = "未登记知情"
            if key in known:
                state = f"第{acquired[key]}章获知" if key in acquired else "已知，获知章未记"
            lines.append(f"{person.name} · {key} · 证据见第{ledger.evidence[key].chapter}章 · {state}")
    return (["章初知情核对。未登记不等于不知情，核对首次使用前的目击、转述或推断。"]+lines
            if lines else [])


def character_updates(ledger, ch, row, previous, cast):
    cid = row["char_id"]
    if previous and previous.last_updated_ch > ch:
        raise ValueError("不能用旧章覆盖后续人物状态")
    data = {**(previous.to_dict() if previous else {}), **row, "last_updated_ch":ch}
    relations = dict(previous.relations) if previous else {}
    updates = row.get("relations", {})
    if not isinstance(updates, dict):
        raise ValueError("relations 应为角色 ID 到关系的映射")
    for target, value in updates.items():
        if target not in cast or target == cid:
            raise ValueError(f"无效关系对象 {target}")
        if value is not None and (not isinstance(value,str) or not value.strip()):
            raise ValueError("关系应为非空文字，移除请用 null")
        record(ledger,ch,"relation",cid,target,relations.get(target),value)
        if value is None:
            relations.pop(target,None)
        else:
            relations[target] = value
    data["relations"] = relations
    old = previous.known_evidence_ids if previous else []
    if "learned_evidence_ids" in row and "known_evidence_ids" in row:
        raise ValueError("增量与完整知情列表不能同时提交")
    ids = row.get("learned_evidence_ids",row.get("known_evidence_ids",[]))
    if not isinstance(ids,list) or any(not isinstance(i,str) or not i for i in ids):
        raise ValueError("知情证据应为 ID 数组")
    known = list(dict.fromkeys(ids if "known_evidence_ids" in row else [*old,*ids]))
    data["known_evidence_ids"] = known
    for key in sorted(set(old)^set(known)):
        record(ledger,ch,"knowledge",cid,key,key in old,key in known)
    return data


def append_event(ledger, ch, row):
    people = row.get("participant_ids",[])
    if (not isinstance(people,list) or any(not isinstance(p,str) or p not in ledger.characters for p in people)
            or len(people) != len(set(people))):
        raise ValueError("现场人物 ID 未登记或重复")
    event = TimelineEvent.from_dict(dict(row,chapter=ch))
    if event.evidence_level not in {v.value for v in EvidenceLevel}:
        raise ValueError("未知时间线证据等级")
    start,end = event.start_minute,event.end_minute
    if start is not None or end is not None:
        if type(start) is not int or type(end) is not int or end <= start or not event.location.strip():
            raise ValueError("时间区间需有地点、整数起止分钟且结束晚于开始")
    for other in ledger.timeline:
        if other.event_id == event.event_id:
            raise ValueError("Duplicate timeline ID")
        if (not people or start is None or other.start_minute is None or other.end_minute is None
                or event.evidence_level not in {"witnessed","recorded"}
                or other.evidence_level not in {"witnessed","recorded"}
                or start >= other.end_minute or end <= other.start_minute
                or other.location.strip() == event.location.strip()):
            continue
        shared = set(people).intersection(other.participant_ids)
        if shared:
            raise ValueError(f"时间冲突：{', '.join(sorted(shared))} 同时在第{other.chapter}章"
                             f" {other.event_id}（{other.location}）和第{ch}章 {event.event_id}（{event.location}）")
    ledger.timeline.append(event)
