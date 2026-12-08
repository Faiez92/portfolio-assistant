"""Split the candidate profile markdown into heading-based chunks.

Each ``##`` and ``###`` heading starts a new chunk. A chunk keeps its own
heading (``section``) and its enclosing heading (``parent``): the ``#``
document title for ``##`` sections, the enclosing ``##`` for ``###`` ones.
Chunks longer than ``max_chars`` are split on paragraph boundaries (and, as a
last resort, hard character cuts) so no chunk exceeds the limit.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PROFILE_PATH = Path("data/profil.md")
MAX_CHARS = 1500

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    section: str
    parent: str | None


def _slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "section"


def _split_long(body: str, budget: int) -> list[str]:
    """Split ``body`` into pieces of at most ``budget`` chars, preferring paragraph breaks."""
    if len(body) <= budget:
        return [body]
    pieces: list[str] = []
    current = ""
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if not para:
            continue
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= budget:
            current = candidate
            continue
        if current:
            pieces.append(current)
        # A single paragraph larger than the budget: hard cut it.
        while len(para) > budget:
            pieces.append(para[:budget])
            para = para[budget:]
        current = para
    if current:
        pieces.append(current)
    return pieces


def chunk_markdown(markdown: str, max_chars: int = MAX_CHARS) -> list[Chunk]:
    title: str | None = None
    h2: str | None = None
    sections: list[tuple[str, str | None, list[str]]] = []  # (heading, parent, body lines)

    for line in markdown.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            level, text = len(match.group(1)), match.group(2).strip()
            if level == 1:
                title = text
                continue
            if level == 2:
                h2 = text
                sections.append((text, title, []))
            else:
                sections.append((text, h2 or title, []))
            continue
        if sections:
            sections[-1][2].append(line)

    chunks: list[Chunk] = []
    seen_ids: set[str] = set()
    for heading, parent, lines in sections:
        body = "\n".join(lines).strip()
        if not body:
            continue  # e.g. a ## that only groups ### subsections
        header = f"{parent} > {heading}" if parent else heading
        budget = max_chars - len(header) - 2
        if budget <= 0:
            raise ValueError(f"Heading too long for max_chars={max_chars}: {header!r}")
        pieces = _split_long(body, budget)
        base_id = _slugify(header)
        for i, piece in enumerate(pieces):
            chunk_id = base_id if len(pieces) == 1 else f"{base_id}--part{i + 1}"
            n = 2
            while chunk_id in seen_ids:  # duplicate headings
                chunk_id = f"{base_id}--{n}"
                n += 1
            seen_ids.add(chunk_id)
            chunks.append(
                Chunk(id=chunk_id, text=f"{header}\n\n{piece}", section=heading, parent=parent)
            )
    return chunks


def load_chunks(path: str | Path = DEFAULT_PROFILE_PATH, max_chars: int = MAX_CHARS) -> list[Chunk]:
    return chunk_markdown(Path(path).read_text(encoding="utf-8"), max_chars=max_chars)
