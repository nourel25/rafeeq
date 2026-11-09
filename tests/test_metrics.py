import pytest

from rafeeq.rag.metrics import first_hit, summarize, summarize_by_dialect


def test_first_hit_is_the_rank_of_the_first_relevant_result() -> None:
    assert first_hit(["x", "a", "b"], ["b", "a"]) == 2


def test_first_hit_is_none_when_nothing_relevant_came_back() -> None:
    assert first_hit(["x", "y"], ["a"]) is None


def test_summarize_hit_rates_and_mrr() -> None:
    scores = summarize([1, 3, None, 10])
    assert scores["hit@1"] == 0.25
    assert scores["hit@5"] == 0.5
    assert scores["mrr"] == pytest.approx((1 + 1 / 3 + 0 + 1 / 10) / 4)


def test_summarize_by_dialect_adds_an_overall_group() -> None:
    results = summarize_by_dialect(["eg", "sa", "eg"], [1, None, 2])
    assert results["eg"]["mrr"] == pytest.approx(0.75)
    assert results["sa"]["mrr"] == 0
    assert results["all"]["hit@1"] == pytest.approx(1 / 3)
