"""Rebuildable SQLite FTS5 / BM25 local story memory and evidence search index.

Uses CJK character + bigram segmentation so pure-stdlib SQLite FTS5 achieves high-recall,
ranked Chinese search with exact chapter & paragraph provenance.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..schemas.state import ProjectLedger
from .linter import split_body_paragraphs

CJK_CHAR_RE = re.compile(r"[\u3400-\u9fff]")
WORD_OR_CJK_RE = re.compile(r"[\u3400-\u9fff]+|[A-Za-z0-9_]+")


@dataclass
class SearchHit:
    doc_type: str  # chapter_para | foreshadowing | evidence | canon_rule
    ref_id: str
    chapter: int
    title: str
    snippet: str
    score: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def segment_for_fts(text: str) -> str:
    """Segment mixed Chinese/ASCII text into CJK unigrams + bigrams + ASCII words for SQLite FTS5."""
    tokens: list[str] = []
    for match in WORD_OR_CJK_RE.finditer(text):
        chunk = match.group(0)
        if CJK_CHAR_RE.match(chunk[0]):
            if len(chunk) == 1:
                tokens.append(chunk)
            else:
                # Emit bigrams plus individual chars for high precision & recall
                for i in range(len(chunk) - 1):
                    tokens.append(chunk[i : i + 2])
                for ch in chunk:
                    tokens.append(ch)
        else:
            tokens.append(chunk.lower())
    return " ".join(tokens)


def segment_query_for_fts(query: str) -> str:
    """Convert a user Chinese/keyword search string into an FTS5 query expression."""
    terms: list[str] = []
    for match in WORD_OR_CJK_RE.finditer(query):
        chunk = match.group(0)
        if CJK_CHAR_RE.match(chunk[0]):
            if len(chunk) == 1:
                terms.append(f'"{chunk}"')
            else:
                for i in range(len(chunk) - 1):
                    terms.append(f'"{chunk[i : i + 2]}"')
        else:
            terms.append(f'"{chunk.lower()}"')
    return " AND ".join(terms) if terms else '""'


def get_index_db_path(project_dir: Path) -> Path:
    return project_dir / "state" / "search_index.sqlite3"


def rebuild_index(project_dir: Path, ledger: ProjectLedger) -> int:
    """Rebuild the local SQLite FTS5 projection from settled manuscripts and ledger records."""
    db_path = get_index_db_path(project_dir)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(str(db_path))
    try:
        with con:
            con.execute("DROP TABLE IF EXISTS memory_fts")
            con.execute(
                """
                CREATE VIRTUAL TABLE memory_fts USING fts5(
                    doc_type UNINDEXED,
                    ref_id UNINDEXED,
                    chapter UNINDEXED,
                    title,
                    raw_text UNINDEXED,
                    seg_tokens,
                    tokenize = 'unicode61'
                )
                """
            )

            rows: list[tuple[str, str, int, str, str, str]] = []

            # 1. Canon rules
            for rule in ledger.canon_rules.values():
                raw = f"{rule.title} ({rule.category}/{rule.stage}): {rule.summary}"
                rows.append(("canon_rule", rule.id, 0, segment_for_fts(rule.title), raw, segment_for_fts(raw)))

            # 2. Foreshadowings
            for f in ledger.foreshadowings.values():
                adv_text = "；".join(f"第{a.get('ch')}章:{a.get('new_information')}" for a in f.advances)
                raw = f"[{f.status}] {f.question} | 回收条件: {f.payoff_condition} | {adv_text}"
                rows.append(
                    ("foreshadowing", f.id, f.plant_ch, segment_for_fts(f.question), raw, segment_for_fts(raw))
                )

            # 3. Evidence claims
            for ev in ledger.evidence.values():
                raw = f"[{ev.level}] 来源:{ev.source} — {ev.claim}"
                rows.append(("evidence", ev.id, ev.chapter, segment_for_fts(ev.source), raw, segment_for_fts(raw)))

            # 4. Settled chapter paragraphs
            settled_dir = project_dir / "chapters" / "settled"
            if settled_dir.exists():
                for ch_file in sorted(settled_dir.glob("ch_*.md")):
                    m = re.search(r"ch_(\d+)", ch_file.stem)
                    ch_num = int(m.group(1)) if m else 0
                    text = ch_file.read_text(encoding="utf-8")
                    for idx, para in enumerate(split_body_paragraphs(text, exclude_title_line=True), start=1):
                        ref = f"CH{ch_num:03d}-P{idx:03d}"
                        rows.append(
                            (
                                "chapter_para",
                                ref,
                                ch_num,
                                f"第{ch_num}章 第{idx}段",
                                para,
                                segment_for_fts(para),
                            )
                        )

            con.executemany(
                "INSERT INTO memory_fts (doc_type, ref_id, chapter, title, raw_text, seg_tokens) VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            return len(rows)
    finally:
        con.close()


def search_project(
    project_dir: Path,
    query: str,
    doc_type: str | None = None,
    limit: int = 10,
) -> list[SearchHit]:
    """Query the local SQLite FTS5 index using BM25 ranking."""
    db_path = get_index_db_path(project_dir)
    if not db_path.exists():
        return []

    fts_expr = segment_query_for_fts(query)
    if fts_expr == '""':
        return []

    con = sqlite3.connect(str(db_path))
    try:
        sql = """
            SELECT doc_type, ref_id, chapter, raw_text, bm25(memory_fts) AS rank_score
            FROM memory_fts
            WHERE seg_tokens MATCH ?
        """
        params: list[Any] = [fts_expr]
        if doc_type:
            sql += " AND doc_type = ?"
            params.append(doc_type)
        sql += " ORDER BY rank_score ASC LIMIT ?"
        params.append(limit)

        cur = con.execute(sql, params)
        hits: list[SearchHit] = []
        for dtype, ref_id, ch, raw_text, rank_score in cur.fetchall():
            hits.append(
                SearchHit(
                    doc_type=str(dtype),
                    ref_id=str(ref_id),
                    chapter=int(ch),
                    title=f"{dtype}:{ref_id}",
                    snippet=str(raw_text)[:220],
                    score=round(float(-rank_score), 4),
                )
            )
        return hits
    finally:
        con.close()
