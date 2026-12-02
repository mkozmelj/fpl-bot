"""The owner's ``/accuracy`` views (tickets 37 and 58), rendered as plain-text messages:
``price`` (the price predictor), ``xp``, ``captain`` and ``scout``. Without a view, or with an
unknown one, the four are listed. Only the owner is ever answered (``conversation.py``).
"""

import logging
from collections.abc import Sequence
from datetime import timedelta

from fplbot.advice.price_accuracy import price_accuracy
from fplbot.advice.xp_accuracy import PREDICTORS, GameweekResult, bar, score
from fplbot.clock import UK_ZONE, Clock
from fplbot.delivery import texts
from fplbot.delivery.accuracy_data import AccuracyReader, result
from fplbot.delivery.price_accuracy import render_accuracy
from fplbot.store.price_history import PriceHistoryStore
from fplbot.store.seasons import season_of

log = logging.getLogger(__name__)

MESSAGE_LIMIT = 4096  # Telegram's


class Accuracy:
    def __init__(
        self, *, clock: Clock, price_history: PriceHistoryStore, reader: AccuracyReader
    ) -> None:
        self._clock = clock
        self._price_history = price_history
        self._reader = reader

    async def replies(self, view: str) -> list[str]:
        """The messages answering ``/accuracy <view>``."""
        season = season_of(self._clock.now())
        match view.lower():
            case "price":
                blocks = [await self._price(season)]
            case "xp":
                blocks = await self._xp(season)
            case _:
                return [texts.ACCURACY_VIEWS]
        log.info("accuracy report shown")
        return _messages(blocks)

    async def _price(self, season: str) -> str:
        # The latest night whose 00:00 UK price update has happened.
        last_night = self._clock.now().astimezone(UK_ZONE).date() - timedelta(days=1)
        outcomes = await self._price_history.outcomes(season)
        return render_accuracy(price_accuracy(outcomes, last_night=last_night), season)

    async def _xp(self, season: str) -> list[str]:
        results = [result(f) for f in await self._reader.forecasts(season)]
        if not results:
            return [texts.XP_ACCURACY_EMPTY]
        footballers = sum(len(r.scored) for r in results)
        summary = [
            texts.xp_accuracy_season(len(results), footballers),
            *_scores(results),
            texts.xp_accuracy_bar(bar(results).met),
        ]
        blocks = [texts.xp_accuracy_header(season), "\n".join(summary)]
        for latest in reversed(results):
            title = texts.xp_accuracy_gameweek(latest.gameweek, len(latest.scored))
            blocks.append("\n".join([title, *_scores([latest])]))
        return blocks


def _scores(results: Sequence[GameweekResult]) -> list[str]:
    lines: list[str] = []
    for predictor in PREDICTORS:
        scored = score(results, predictor)
        lines.append(texts.xp_accuracy_line(predictor, scored.mae, scored.rank_correlation))
    return lines


def _messages(blocks: Sequence[str]) -> list[str]:
    """``blocks``, blank lines between them, in as few messages as Telegram's limit allows."""
    messages = [blocks[0]]
    for block in blocks[1:]:
        joined = f"{messages[-1]}\n\n{block}"
        if len(joined) <= MESSAGE_LIMIT:
            messages[-1] = joined
        else:
            messages.append(block)
    return messages
