"""Unit tests for heading-based chunking (no network)."""

from app.rag.chunking import MAX_CHARS, chunk_markdown, load_chunks

SAMPLE = """# Profil Test

Intro paragraph before any section (ignored).

## Compétences

Python, SQL.

## FAQ

### Quel poste ?

Data engineer.

### Télétravail ?

Hybride.
"""


def test_splits_on_h2_and_h3_with_parent_metadata() -> None:
    chunks = chunk_markdown(SAMPLE)
    assert [(c.section, c.parent) for c in chunks] == [
        ("Compétences", "Profil Test"),
        ("Quel poste ?", "FAQ"),
        ("Télétravail ?", "FAQ"),
    ]


def test_empty_grouping_heading_is_skipped() -> None:
    assert "FAQ" not in {c.section for c in chunk_markdown(SAMPLE)}


def test_chunk_text_starts_with_heading_path_and_keeps_body() -> None:
    chunk = chunk_markdown(SAMPLE)[1]
    assert chunk.text.startswith("FAQ > Quel poste ?\n\n")
    assert "Data engineer." in chunk.text


def test_oversized_section_is_split_under_limit() -> None:
    paragraphs = "\n\n".join(f"Paragraphe {i} " + "x" * 400 for i in range(10))
    giant = "x" * 4000  # single paragraph with no break: hard cut
    md = f"# T\n\n## Long\n\n{paragraphs}\n\n## Giant\n\n{giant}\n"
    chunks = chunk_markdown(md, max_chars=1500)
    long_parts = [c for c in chunks if c.section == "Long"]
    giant_parts = [c for c in chunks if c.section == "Giant"]
    assert len(long_parts) > 1 and len(giant_parts) > 1
    assert all(len(c.text) <= 1500 for c in chunks)
    assert all(c.parent == "T" for c in chunks)
    # No content lost from the hard-cut paragraph.
    assert sum(c.text.split("\n\n", 1)[1].count("x") for c in giant_parts) == 4000


def test_ids_are_unique_and_stable() -> None:
    first = [c.id for c in chunk_markdown(SAMPLE)]
    assert first == [c.id for c in chunk_markdown(SAMPLE)]
    assert len(set(first)) == len(first)
    assert first[0] == "profil-test-competences"


def test_real_profile_chunks() -> None:
    chunks = load_chunks()
    sections = {c.section for c in chunks}
    assert "Formation" in sections
    assert "Comment le contacter ?" in sections
    assert all(len(c.text) <= MAX_CHARS for c in chunks)
    assert len({c.id for c in chunks}) == len(chunks)
