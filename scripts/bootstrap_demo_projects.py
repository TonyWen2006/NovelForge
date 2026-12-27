"""Bootstrap the two real Phase 0 validated projects (`shenyan_pawnshop` & `quota_less_city`)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from novelforge.engine.assembler import assemble_chapter_prompt
from novelforge.engine.conflict import update_rule_with_soft_conflict_check
from novelforge.engine.importer import import_outline_migration, install_skill_targets
from novelforge.engine.ledger import init_project, settle_chapter, upsert_chapter_plan
from novelforge.engine.planner import save_branch_proposals
from novelforge.schemas.canon import CanonRule
from novelforge.schemas.state import BeatPlan, ChapterPlan


def bootstrap_all() -> None:
    projects_root = ROOT / "projects"
    if any((projects_root / name / "state/ledger.json").exists() for name in ("quota_less_city","shenyan_pawnshop")):
        raise FileExistsError("演示书已存在，请使用新的项目目录")
    projects_root.mkdir(parents=True, exist_ok=True)

    # 1. Import《无配额之城》from Phase 0 Round 3 B' migrated outline
    qlc_dir = projects_root / "quota_less_city"
    import_outline_migration(
        qlc_dir,
        ROOT / "phase0_results" / "round3" / "AB_原创大纲迁移测试.json",
        era_preset="modern",
    )
    assemble_chapter_prompt(qlc_dir, 1)

    # 2. Bootstrap《沈砚当铺》with Chapters 1-3 settled + Chapter 4 planned & ready
    sy_dir = projects_root / "shenyan_pawnshop"
    init_project(sy_dir, "沈砚当铺", genre="近现代架空港口诡异悬疑", era_preset="premodern")

    update_rule_with_soft_conflict_check(
        sy_dir,
        CanonRule(
            id="RULE-PAWN-01",
            title="恒昌当十点禁收规矩",
            category="规则",
            stage="early",
            summary="每晚十点后活物不收、旧钟表不收，违者易招惹旧街遗留异常。",
        ),
    )
    update_rule_with_soft_conflict_check(
        sy_dir,
        CanonRule(
            id="RULE-WATCH-02",
            title="停秒怀表听觉媒介假说",
            category="力量体系",
            stage="mid",
            certainty="hypothesis",
            summary="怀表每次停秒疑为某种异常存在的倾听窗口，尚未证实触发全貌。",
        ),
    )

    # Chapter 1-3 plans & settlement
    ch_files = [
        (
            1,
            "恒昌当",
            "收下诡异黄铜怀表并埋下白桦街19号已拆平悬念",
            "reversal",
            ROOT / "phase0_results" / "round1" / "沈砚当铺_第1章_定稿.md",
            {
                "characters": [
                    {
                        "char_id": "CHAR-SHEN",
                        "name": "沈砚",
                        "role": "主角",
                        "core_trait": "前法医，冷静克制、内心冷吐槽",
                        "goal": "凑齐房租并查清怀表与白桦街19号底细",
                        "location": "恒昌当",
                        "resources": ["黄铜怀表", "白桦街19号当票"],
                    },
                    {
                        "char_id": "CHAR-AFU",
                        "name": "阿福",
                        "role": "功能配角",
                        "core_trait": "守旧伙计，知晓老东家暗记与旧街掌故",
                        "goal": "守住老东家规矩，协助东家避祸",
                        "location": "恒昌当",
                    },
                ],
                "items": [
                    {
                        "item_id": "ITEM-WATCH",
                        "name": "黄铜怀表",
                        "holder": "沈砚",
                        "location": "恒昌当柜台底层上锁木抽屉",
                        "open_state": "closed",
                        "notes": "入库扣紧表盖并上锁，随后抽屉内传出疑似弹盖声",
                    }
                ],
                "evidence": [
                    {
                        "id": "EV-01",
                        "source": "当客女人声称",
                        "level": "reported",
                        "claim": "怀表为其亡夫遗物，每隔十分钟停一秒",
                    },
                    {
                        "id": "EV-02",
                        "source": "阿福口述",
                        "level": "reported",
                        "claim": "当票所填白桦街去年大火后已整条拆平",
                    },
                    {
                        "id": "EV-03",
                        "source": "沈砚亲眼查验表盖内侧",
                        "level": "witnessed",
                        "claim": "表盖内侧刻有小字：别回头。它在听。",
                    },
                ],
                "foreshadowing_updates": [
                    {
                        "id": "F-01",
                        "action": "plant",
                        "evidence_refs": ["EV-01", "EV-02"],
                        "question": "已烧毁拆平的白桦街19号为何出现在当票上？表盖刻字指代的“它”是谁？",
                        "payoff_condition": "核实林姓原户主去向、怀表甲字编号来源及当铺旧暗记真相",
                        "planned_payoff_ref": "VOL1-ARC1-CH06",
                    }
                ],
            },
        ),
        (
            2,
            "甲字四七一九",
            "查验开锁抽屉确认表盖弹开，走访老周记钟表铺核查暗记与新旧账册",
            "question",
            ROOT / "phase0_results" / "round2" / "沈砚当铺_第2章_定稿.md",
            {
                "items": [
                    {
                        "item_id": "ITEM-WATCH",
                        "name": "黄铜怀表",
                        "holder": "沈砚",
                        "location": "麻布包裹装入扣紧的铁皮茶叶盒（随身携带）",
                        "open_state": "closed",
                        "notes": "老周记认出甲字4719与三角维修暗记",
                    }
                ],
                "evidence": [
                    {
                        "id": "EV-04",
                        "source": "老周记新旧维修账册登记",
                        "level": "recorded",
                        "claim": "十余年前旧册与去年七月十四新册均登记甲字4719、林姓与白桦街19号（登记不等于本人到场）",
                    }
                ],
                "foreshadowing_updates": [
                    {
                        "id": "F-01",
                        "action": "advance",
                        "new_information": "老周记去年七月十四新册仍出现甲字4719与白桦街19号维修记录，晚于火灾时间",
                    }
                ],
            },
        ),
        (
            3,
            "迁居副册与缺口木牌",
            "核对火灾清场时间线与迁居副册，发现白桦街旧址木牌暗记并转赴南湾街",
            "new_opportunity",
            ROOT / "phase0_results" / "round2" / "沈砚当铺_第3章_定稿.md",
            {
                "characters": [
                    {
                        "char_id": "CHAR-SHEN",
                        "name": "沈砚",
                        "role": "主角",
                        "core_trait": "前法医，冷静克制、内心冷吐槽",
                        "goal": "前往南湾街旧货巷后排核查林伯庸暂转记录",
                        "known_evidence_ids": [f"EV-{i:02}" for i in range(1,9)],
                        "location": "前往南湾街途中",
                        "resources": ["铁皮茶盒（内封黄铜怀表）", "白桦街当票", "木牌暗记临摹小本子"],
                    },
                    {
                        "char_id": "CHAR-AFU",
                        "name": "阿福",
                        "role": "功能配角",
                        "core_trait": "守旧伙计，知晓老东家暗记",
                        "goal": "回恒昌当翻找老东家旧账与旧木箱核对右缺口方框暗记",
                        "location": "返回恒昌当途中",
                    },
                ],
                "evidence": [
                    {
                        "id": "EV-05",
                        "source": "迁居副册",
                        "level": "recorded",
                        "claim": "原户主林伯庸暂转南湾街旧货巷后排未办结，实际入住未确认",
                    },
                    {"id":"EV-06","source":"老刘","level":"reported","claim":"去年五月底有人签字领取物料，身份待核。"},
                    {"id":"EV-07","source":"沈砚现场观察","level":"witnessed","claim":"残木牌背面为左缺口方框，内有两道斜短杠。沈砚只手绘临摹，没拿木牌，门牌号码不完整。"},
                    {"id":"EV-08","source":"阿福回忆","level":"reported","claim":"旧收货暗记开口朝右，还需查验。"}
                ],
                "timeline": [
                    {
                        "event_id": "TIME-SY-03",
                        "relative_time": "收表次日午后",
                        "location": "白桦街旧址",
                        "summary": "沈砚临摹残木牌暗记，随后与阿福分头行动。",
                        "accessibility": "public",
                        "evidence_level": "witnessed",
                        "participant_ids": [
                            "CHAR-SHEN",
                            "CHAR-AFU"
                        ]
                    }
                ],
                "foreshadowing_updates": [
                    {
                        "id": "F-01",
                        "action": "advance",
                        "new_information": "迁居副册指向南湾街旧货巷后排林伯庸，旧址木牌左缺口方框与恒昌当旧收货暗记高度相似",
                    }
                ],
            },
        ),
    ]

    for ch_num, title, goal, htype, src_md, delta in ch_files:
        plan = ChapterPlan(
            pov_id="CHAR-SHEN",
            ch=ch_num,
            title=title,
            goal=goal,
            outline_ref="VOL1-ARC1",
            target_min_cjk=2500,
            target_max_cjk=2800,
            beats=[BeatPlan(f"CH{ch_num}-B1", 1, 2600, "hard_cut", "灰港市", goal, foreshadowing_refs=["F-01"])],
            detail_budget={"investigation": 55, "dialogue": 30, "atmosphere": 15},
            emotion={"start": -1, "peak": 2, "end": 0},
            hook={"type": htype, "text": goal},
        )
        upsert_chapter_plan(sy_dir, plan)
        settle_chapter(
            sy_dir,
            ch_num,
            src_md,
            delta=delta,
            referenced_rule_ids=["RULE-PAWN-01"] if ch_num == 1 else [],
            force=False,
        )

    # Plan Chapter 4 + Branch Proposals so it's immediately ready in CLI & Web Studio!
    save_branch_proposals(
        sy_dir,
        {
            "decision_id": "DEC-CH004",
            "target_chapter": 4,
            "decision_point": "沈砚持铁皮茶盒抵达南湾街旧货巷后排，寻找迁居副册上的林伯庸暂住处",
            "selected_option_id": "A",
            "options": [
                {
                    "option_id": "A",
                    "archetype": "稳健调查（双线暗记印证）",
                    "core_conflict": "旧货巷住户并非林伯庸本人，而是代收信件的修表旧徒，同时屋内发现半枚右缺口印章。",
                    "foreshadowing_impact": {"payoff": [], "advance": ["F-01"], "plant": ["F-02（舅舅生前与林伯庸的私下当约）"]},
                    "character_deltas": ["沈砚锁定当夜送表女人的真实身份线索"],
                    "estimated_span": "1-2 章",
                    "tone_pacing": "克制悬疑 / 证据拼图",
                },
                {
                    "option_id": "B",
                    "archetype": "危机升级（抢先灭迹）",
                    "core_conflict": "抵达时房间刚被翻动过，茶盒里的怀表隔着铁皮突然停秒。",
                    "foreshadowing_impact": {"payoff": [], "advance": ["F-01"], "plant": ["F-03（第三方追踪者）"]},
                    "character_deltas": ["沈砚被迫转移怀表藏匿点"],
                    "estimated_span": "2 章",
                    "tone_pacing": "高压迫感 / 现场勘验",
                },
                {
                    "option_id": "C",
                    "archetype": "人物深挖（阿福旧账揭秘）",
                    "core_conflict": "先切回恒昌当阿福翻出老东家封存底账，揭开左右缺口合并才是完整死当契。",
                    "foreshadowing_impact": {"payoff": [], "advance": ["F-01"], "plant": []},
                    "character_deltas": ["阿福坦白老东家留下的真正警告"],
                    "estimated_span": "1 章",
                    "tone_pacing": "双线交叉 / 设定深挖",
                },
                {
                    "option_id": "CUSTOM",
                    "archetype": "作者自定义",
                    "core_conflict": "作者自行输入",
                },
            ],
        },
    )

    plan4 = ChapterPlan(
        ch=4,
        title="旧货巷后排",
        pov_id="CHAR-SHEN",
        rule_refs=["RULE-PAWN-01"],
        evidence_refs=["EV-03","EV-04","EV-05","EV-07","EV-08"],
        scene_signature={"method":"拒签试探","result":"得到取件期限"},
        goal="阿福已分头回铺。沈砚要弄清谁认得当表女人，先问线索来源，别再花钱查册。",
        outline_ref="VOL1-ARC1",
        target_min_cjk=2550,
        target_max_cjk=2750,
        beats=[
            BeatPlan(
                "CH4-B1",
                1,
                550,
                "hard_cut",
                "南湾街旧货巷口",
                "直接从旧货巷潮湿铁棚下的门牌核对切入（不写走路过程），交代后排半地下杂物间环境与门锁新刮痕。",
            ),
            BeatPlan(
                "CH4-B2",
                2,
                850,
                "continuous_bridge",
                "后排三号门前",
                "代收信的修表旧徒催沈砚签收，沈砚要先验物。让对方对当票的反应引出疑问，不能凭水迹认人。",
                scene_type="dialogue",
                foreshadowing_refs=["F-01"],
            ),
            BeatPlan(
                "CH4-B3",
                3,
                1250,
                "hook_match_cut",
                "旧货巷杂物间窗边",
                "旧徒看见临摹图后才取出半枚右缺口印章。正视印面与纸上印迹左右相反，手绘图不能精确量距，来源待核。最后让对方说出取匣期限。",
                scene_type="thriller",
                foreshadowing_refs=["F-01"],
            ),
        ],
        order_checks=[["临摹图|两道短杠", "硬木印章|半枚印章"]],
        detail_budget={"investigation": 50, "dialogue": 35, "atmosphere": 15},
        emotion={"start": -1, "peak": 2, "end": -2},
        hook={"type": "deadline", "text": "旧徒声称今晚十点前有人会来取走林伯庸留下的最后一只木匣"},
    )
    from novelforge.engine.ledger import load_style_profile, save_style_profile
    style = load_style_profile(sy_dir, "default")
    style.exemplars["dialogue"] = "沈砚用买卖里的亏赚打趣，旧徒只想卸下代管责任。让两人争的是签字后谁担责，别照搬前章对白。"
    save_style_profile(sy_dir, style)
    upsert_chapter_plan(sy_dir, plan4)
    assemble_chapter_prompt(sy_dir, 4)

    # 3. Install workspace `.agents/skills/novelforge/SKILL.md`
    install_skill_targets(ROOT, [ROOT / ".agents" / "skills"])
    print("Bootstrapped projects & workspace skill successfully.")


if __name__ == "__main__":
    bootstrap_all()
