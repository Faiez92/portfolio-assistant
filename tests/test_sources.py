from app.rag.sources import select_sources


def c(section: str, score: float) -> dict[str, object]:
    return {"section": section, "score": score, "text": ""}


def test_keeps_only_chunks_within_margin_of_top() -> None:
    chunks = [c("b", 0.70), c("a", 0.80), c("c", 0.751), c("d", 0.749)]
    assert [s["section"] for s in select_sources(chunks)] == ["a", "c"]


def test_boundary_is_inclusive() -> None:
    assert len(select_sources([c("a", 0.5), c("b", 0.45)])) == 2


def test_caps_at_three() -> None:
    chunks = [c(str(i), 0.9 - i * 0.001) for i in range(5)]
    assert [s["section"] for s in select_sources(chunks)] == ["0", "1", "2"]


def test_single_and_empty() -> None:
    assert select_sources([c("a", 0.3)]) == [c("a", 0.3)]
    assert select_sources([]) == []
