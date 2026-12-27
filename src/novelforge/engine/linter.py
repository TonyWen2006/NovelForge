"""0-Token deterministic prose linter and quantitative style fingerprinter.

Implements Phase 0 battle-tested rules:
- NF-LENGTH-01: Exact Unicode CJK (U+3400..U+9FFF) counting excluding chapter title line.
- NF-STYLE-01 / NF-AUDIT-01: AI cliché blacklist, era anachronism blacklist, English token leak check,
  paragraph density check, and hook-type rotation check before subjective review.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

CJK_RE = re.compile(r"[\u3400-\u9fff]")
ENGLISH_LEAK_RE = re.compile(r"\b[A-Za-z]{3,}(?:\s+[A-Za-z]{2,})*\b")
SENTENCE_SPLIT_RE = re.compile(r"[。！？!?…]+")
DIALOGUE_RE = re.compile(r"[“「『]([^”」』]*)[”」』]")
TITLE_LINE_RE = re.compile(r"^\s*(?:#+\s*)?(?:第[零一二三四五六七八九十百千万0-9]+章\b|Chapter\s+\d+)", re.IGNORECASE)

DEFAULT_AI_CLICHES: tuple[str, ...] = (
    "不可名状",
    "深邃的眸子",
    "嘴角勾起一抹弧度",
    "倒吸一口凉气",
    "恐怖如斯",
    "空气仿佛凝固",
    "一股莫名的情绪",
    "砂纸在摩擦",
    "砂纸摩擦",
    "细密的鸡皮疙瘩",
    "时间飞逝，转眼",
    "总而言之",
    "值得一提的是",
)

DEFAULT_PREMODERN_ERA_BLACKLIST: tuple[str, ...] = (
    "银行卡",
    "信用卡",
    "微信",
    "支付宝",
    "二维码",
    "电池没电",
    "智能手机",
    "电脑屏幕",
)

DEFAULT_ALLOWED_ENGLISH: frozenset[str] = frozenset({"ICU", "VIP", "DNA", "APP"})


@dataclass
class LintIssue:
    code: str
    severity: str  # "error" | "warning"
    message: str
    paragraph_index: int | None = None
    excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LintReport:
    passed: bool
    cjk_count: int
    paragraph_count: int
    hard_errors: list[LintIssue] = field(default_factory=list)
    warnings: list[LintIssue] = field(default_factory=list)
    fingerprint: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "cjk_count": self.cjk_count,
            "paragraph_count": self.paragraph_count,
            "hard_error_count": len(self.hard_errors),
            "warning_count": len(self.warnings),
            "hard_errors": [e.to_dict() for e in self.hard_errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "fingerprint": self.fingerprint,
        }


def split_body_paragraphs(text: str, exclude_title_line: bool = True) -> list[str]:
    """Split manuscript text into non-empty body paragraphs, optionally stripping a leading chapter header."""
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").split("\n")]
    non_empty = [ln for ln in lines if ln]
    if exclude_title_line and non_empty and TITLE_LINE_RE.match(non_empty[0]):
        non_empty = non_empty[1:]
    return non_empty


def count_cjk_chars(text: str, exclude_title_line: bool = True) -> int:
    """Count exact Unicode CJK characters (U+3400..U+9FFF) in body paragraphs."""
    paragraphs = split_body_paragraphs(text, exclude_title_line=exclude_title_line)
    body = "\n".join(paragraphs)
    return len(CJK_RE.findall(body))


def compute_style_fingerprint(text: str, exclude_title_line: bool = True) -> dict[str, Any]:
    """0-Token quantitative style scanner (inspired by novel-deconstruct & InkOS Style Engineer)."""
    paragraphs = split_body_paragraphs(text, exclude_title_line=exclude_title_line)
    if not paragraphs:
        return {
            "cjk_count": 0,
            "paragraph_count": 0,
            "avg_paragraph_cjk": 0.0,
            "short_paragraph_ratio": 0.0,
            "avg_sentence_cjk": 0.0,
            "dialogue_cjk_ratio": 0.0,
            "ellipsis_name_tags": 0,
        }

    para_cjk_lengths = [len(CJK_RE.findall(p)) for p in paragraphs]
    total_cjk = sum(para_cjk_lengths)
    short_paras = sum(1 for n in para_cjk_lengths if 0 < n <= 10)

    body = "\n".join(paragraphs)
    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(body) if CJK_RE.search(s)]
    sent_lengths = [len(CJK_RE.findall(s)) for s in sentences]

    dialogue_chunks = DIALOGUE_RE.findall(body)
    dialogue_cjk = sum(len(CJK_RE.findall(chunk)) for chunk in dialogue_chunks)
    ellipsis_name_tags = sum(1 for p in paragraphs if re.match(r"^[“「]?……+[”」]?[\u4e00-\u9fff]{1,6}[。.]?$", p))

    return {
        "cjk_count": total_cjk,
        "paragraph_count": len(paragraphs),
        "avg_paragraph_cjk": round(total_cjk / len(paragraphs), 2),
        "short_paragraph_ratio": round(short_paras / len(paragraphs), 3),
        "avg_sentence_cjk": round(sum(sent_lengths) / max(len(sent_lengths), 1), 2),
        "dialogue_cjk_ratio": round(dialogue_cjk / max(total_cjk, 1), 3),
        "ellipsis_name_tags": ellipsis_name_tags,
    }


def lint_chapter(
    text: str,
    min_cjk: int = 2400,
    max_cjk: int = 2850,
    banned_phrases: list[str] | None = None,
    era_blacklist: list[str] | None = None,
    check_english_leaks: bool = True,
    allowed_english: set[str] | None = None,
    max_paragraph_cjk: int = 180,
    current_hook_type: str | None = None,
    previous_hook_type: str | None = None,
) -> LintReport:
    """Run deterministic 0-token checks on a chapter draft or patched manuscript."""
    paragraphs = split_body_paragraphs(text, exclude_title_line=True)
    fingerprint = compute_style_fingerprint(text, exclude_title_line=True)
    cjk_count = fingerprint["cjk_count"]

    hard_errors: list[LintIssue] = []
    warnings: list[LintIssue] = []

    # 1. NF-LENGTH-01: CJK length bounds
    if cjk_count < min_cjk:
        hard_errors.append(
            LintIssue(
                code="NF-LENGTH-01",
                severity="error",
                message=f"正文汉字数不足：{cjk_count} < 下限 {min_cjk}（差 {min_cjk - cjk_count} 字）",
            )
        )
    elif cjk_count > max_cjk:
        hard_errors.append(
            LintIssue(
                code="NF-LENGTH-01",
                severity="error",
                message=f"正文汉字数超限：{cjk_count} > 上限 {max_cjk}（超 {cjk_count - max_cjk} 字）",
            )
        )

    active_banned = list(dict.fromkeys([*DEFAULT_AI_CLICHES, *(banned_phrases or [])]))
    active_era = list(dict.fromkeys(era_blacklist if era_blacklist is not None else []))
    whitelist_en = {w.upper() for w in (allowed_english or set())} | set(DEFAULT_ALLOWED_ENGLISH)

    # 2. Paragraph-by-paragraph scan
    for idx, para in enumerate(paragraphs, start=1):
        for phrase in active_banned:
            if phrase and phrase in para:
                hard_errors.append(
                    LintIssue(
                        code="NF-CLICHE-01",
                        severity="error",
                        message=f"命中禁用 AI 套话/陈词：'{phrase}'",
                        paragraph_index=idx,
                        excerpt=para[:80],
                    )
                )

        for era_word in active_era:
            if era_word and era_word in para:
                hard_errors.append(
                    LintIssue(
                        code="NF-ERA-01",
                        severity="error",
                        message=f"命中时代/世界观穿帮禁词：'{era_word}'",
                        paragraph_index=idx,
                        excerpt=para[:80],
                    )
                )

        if check_english_leaks:
            for match in ENGLISH_LEAK_RE.finditer(para):
                token = match.group(0).strip()
                if token.upper() not in whitelist_en:
                    hard_errors.append(
                        LintIssue(
                            code="NF-LANG-01",
                            severity="error",
                            message=f"检测到中英混杂 Token 泄漏：'{token}'",
                            paragraph_index=idx,
                            excerpt=para[:80],
                        )
                    )

        para_cjk = len(CJK_RE.findall(para))
        if para_cjk > max_paragraph_cjk:
            warnings.append(
                LintIssue(
                    code="NF-DENSE-01",
                    severity="warning",
                    message=f"单段过长（{para_cjk} 汉字 > {max_paragraph_cjk}），可能存在大段心理剖析或水字数",
                    paragraph_index=idx,
                    excerpt=para[:80],
                )
            )

    # 3. NF-STYLE-01: Consecutive chapter hook rotation check
    if current_hook_type and previous_hook_type and current_hook_type == previous_hook_type:
        warnings.append(
            LintIssue(
                code="NF-HOOK-01",
                severity="warning",
                message=f"连续两章使用了相同的章末钩子类型 '{current_hook_type}'，建议轮换钩子形式",
            )
        )

    return LintReport(
        passed=len(hard_errors) == 0,
        cjk_count=cjk_count,
        paragraph_count=len(paragraphs),
        hard_errors=hard_errors,
        warnings=warnings,
        fingerprint=fingerprint,
    )
