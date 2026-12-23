"""Retrieval metrics: Hit@k and MRR, overall and per dialect."""

from collections import defaultdict

K_VALUES = (1, 3, 5)  # The agent gets the top 3.


def first_hit(retrieved: list[str], relevant: list[str]) -> int | None:
    for rank, source_id in enumerate(retrieved, start=1):
        if source_id in relevant:
            return rank
    return None


def summarize(ranks: list[int | None]) -> dict[str, float]:
    n = len(ranks)
    scores = {
        f"hit@{k}": sum(r is not None and r <= k for r in ranks) / n for k in K_VALUES
    }
    scores["mrr"] = sum(1 / r for r in ranks if r is not None) / n
    return scores


def summarize_by_dialect(
    dialects: list[str], ranks: list[int | None]
) -> dict[str, dict[str, float]]:
    groups = defaultdict(list)
    for dialect, rank in zip(dialects, ranks, strict=True):
        groups[dialect].append(rank)
    groups["all"] = list(ranks)
    return {group: summarize(group_ranks) for group, group_ranks in groups.items()}
