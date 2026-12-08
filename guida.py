"""
Guida dell'app (Impostazioni → Guida): il testo sta in assets/guida.md, diviso in sezioni dai titoli "## ".
Qui solo la lettura del file; la vista con le sezioni apribili è GuideView in ui_court.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

SCORE_TABLES = "[[TABELLE_PUNTEGGI]]"  # Riga sostituita dalle tabelle di assets/rules.json
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass(frozen=True)
class GuideSection:
    """Una sezione della guida: titolo e testo Markdown, diviso in pezzi attorno alle tabelle dei punteggi."""
    title: str
    parts: tuple[str, ...]  # Testo Markdown oppure SCORE_TABLES, nell'ordine in cui vanno mostrati


def parse_guide(text: str) -> list[GuideSection]:
    """Sezioni del Markdown: ogni "## Titolo" apre una sezione; commenti HTML e testo prima del primo titolo ignorati."""
    sections: list[GuideSection] = []
    for chunk in re.split(r"^## ", _COMMENT.sub("", text), flags=re.MULTILINE)[1:]:
        title, _, body = chunk.partition("\n")
        pieces = [p.strip() for p in re.split(rf"^{re.escape(SCORE_TABLES)}\s*$", body, flags=re.MULTILINE)]
        parts: list[str] = []
        for i, piece in enumerate(pieces):
            if i:
                parts.append(SCORE_TABLES)
            if piece:
                parts.append(piece)
        sections.append(GuideSection(title.strip(), tuple(parts)))
    return sections


def load_guide(path: Path) -> list[GuideSection]:
    """Sezioni della guida dal file; lista vuota se il file manca o non si legge (la vista mostra un avviso)."""
    try:
        return parse_guide(path.read_text(encoding="utf-8"))
    except OSError:
        return []
