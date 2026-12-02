"""How a forecast is measured against what happened (spec 43, "Metrics"): shared by the
backtest and the live ``/accuracy`` reports."""

import math
from collections.abc import Sequence
from typing import Protocol


class Measured(Protocol):
    """One predictor's figures over some Gameweeks; None where there was nothing to measure."""

    @property
    def mae(self) -> float | None: ...
    @property
    def rank_correlation(self) -> float | None: ...


def meets_bar(core: Measured | None, ep_next: Measured | None) -> bool:
    """The bar to ship (spec 43): the Core model has a lower MAE and a higher rank correlation
    than ``ep_next``."""
    if core is None or ep_next is None or core.mae is None or ep_next.mae is None:
        return False
    if core.rank_correlation is None or ep_next.rank_correlation is None:
        return False
    return core.mae < ep_next.mae and core.rank_correlation > ep_next.rank_correlation


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Spearman's rank correlation (ties get their average rank); None if either side has no
    spread or there are fewer than 3 values."""
    if len(xs) < 3:
        return None
    return _pearson(_ranks(xs), _ranks(ys))


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    if var_x == 0 or var_y == 0:
        return None
    return cov / math.sqrt(var_x * var_y)
