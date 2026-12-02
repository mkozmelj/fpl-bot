"""The owner's ``/accuracy`` views (tickets 37 and 58), rendered as plain-text messages:
``price`` (the price predictor), ``xp``, ``captain`` and ``scout``. Without a view, or with an
unknown one, the four are listed. Only the owner is ever answered (``conversation.py``).
"""

import logging
from collections.abc import Sequence
from datetime import timedelta
from typing import cast

from fplbot.advice.captain import elite_cohort
from fplbot.advice.captain_report import CaptainPicks, captain_picks
from fplbot.advice.outlook import FixtureOutlook, Outlook
from fplbot.advice.price_accuracy import price_accuracy
from fplbot.advice.scout_report import Group, scout_report
from fplbot.advice.xp_accuracy import PREDICTORS, GameweekResult, bar, result, score
from fplbot.clock import UK_ZONE, Clock
from fplbot.delivery import texts
from fplbot.delivery.price_accuracy import render_accuracy
from fplbot.delivery.xp import stored_xp
from fplbot.prediction.settings import CLAUDE_BAR_FOOTBALLER_GAMEWEEKS, CLAUDE_BAR_GAMEWEEKS
from fplbot.prediction.xp_table import ModelName
from fplbot.store.accuracy import AccuracyReader, DeadlineForecast
from fplbot.store.elite import EliteStore
from fplbot.store.price_history import PriceHistoryStore
from fplbot.store.reference import ReferenceStore
from fplbot.store.scout import ScoutStore
from fplbot.store.seasons import season_of

log = logging.getLogger(__name__)

MESSAGE_LIMIT = 4096  # Telegram's


class Accuracy:
    def __init__(
        self,
        *,
        clock: Clock,
        price_history: PriceHistoryStore,
        reader: AccuracyReader,
        reference: ReferenceStore,
        elite: EliteStore,
        scout: ScoutStore,
        claude_overrides_live: bool,
    ) -> None:
        self._scout_store = scout
        self._claude_live = claude_overrides_live
        self._clock = clock
        self._reference = reference
        self._elite = elite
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
            case "captain":
                blocks = await self._captain(season)
            case "scout":
                blocks = await self._scout(season)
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

    async def _captain(self, season: str) -> list[str]:
        forecasts = await self._reader.forecasts(season)
        if not forecasts:
            return [texts.CAPTAIN_REPORT_EMPTY]
        most_captained = await self._reference.most_captained(season)
        # No Member's rank: the cohort an unranked Manager is compared with.
        cohort = elite_cohort(None)
        picks: list[tuple[DeadlineForecast, CaptainPicks]] = []
        for forecast in forecasts:
            # What the deadline run's moment had: the previous deadline's sample.
            figures = await self._elite.figures(season, forecast.gameweek - 1, cohort)
            shares = (
                None if figures is None else {f: s.captain for f, s in figures.footballers.items()}
            )
            ep_next = {
                f.footballer_id: f.ep_next for f in forecast.footballers if f.ep_next is not None
            }
            chosen = captain_picks(
                _candidates(forecast), shares, ep_next, most_captained.get(forecast.gameweek)
            )
            picks.append((forecast, chosen))
        names = await self._reference.footballer_names(
            season, {f for _, chosen in picks for f in _in_order(chosen) if f is not None}
        )
        blocks = [texts.captain_report_header(season, cohort), _captain_totals(picks)]
        for forecast, chosen in reversed(picks):
            lines = [texts.captain_report_gameweek(forecast.gameweek, forecast.run.model_in_use)]
            for who, footballer in zip(texts.CAPTAIN_PICKS, _in_order(chosen), strict=True):
                if footballer is None:
                    lines.append(texts.captain_report_unknown(who))
                else:
                    name = names.get(footballer, f"#{footballer}")
                    lines.append(texts.captain_report_pick(who, name, forecast.points(footballer)))
            blocks.append("\n".join(lines))
        return blocks

    async def _scout(self, season: str) -> list[str]:
        report = scout_report(await self._scout_store.shadow(season))
        blocks = [texts.scout_report_header(season)]
        moved, claude = report.moved, report.claude
        if not moved.footballer_gameweeks:
            blocks = [f"{blocks[0]}\n{texts.SCOUT_REPORT_EMPTY}"]
        else:
            title = texts.scout_report_moved(
                moved.footballer_gameweeks,
                moved.gameweeks,
                report.moved_by_regex,
                claude.footballer_gameweeks,
            )
            blocks = [
                f"{blocks[0]}\n{texts.SCOUT_REPORT_SCORED}",
                "\n".join([title, *_ways(moved)]),
            ]
            if claude.footballer_gameweeks:
                title = texts.scout_report_claude(claude.footballer_gameweeks, claude.gameweeks)
                blocks.append("\n".join([title, *_ways(claude)]))
        bar = texts.claude_bar(
            report.claude_bar_met,
            claude.gameweeks,
            claude.footballer_gameweeks,
            claude.claude.minutes,
            claude.none.minutes,
            (CLAUDE_BAR_GAMEWEEKS, CLAUDE_BAR_FOOTBALLER_GAMEWEEKS),
        )
        blocks.append(f"{bar}\n{texts.claude_overrides(self._claude_live)}")
        return blocks


def _ways(group: Group) -> list[str]:
    ways = (group.none, group.regex, group.claude)
    return [
        texts.scout_report_line(way, errors.minutes, errors.xp)
        for way, errors in zip(texts.SCOUT_WAYS, ways, strict=True)
    ]


def _in_order(picks: CaptainPicks) -> tuple[int | None, ...]:
    """In the order of ``texts.CAPTAIN_PICKS``."""
    return (picks.bot, picks.top_xp, picks.most_captained, picks.ep_next)


def _captain_totals(picks: Sequence[tuple[DeadlineForecast, CaptainPicks]]) -> str:
    """Each pick's points summed over the Gameweeks that have all four."""
    complete = [
        [forecast.points(f) for f in _in_order(chosen) if f is not None]
        for forecast, chosen in picks
        if None not in _in_order(chosen)
    ]
    totals = [sum(column) for column in zip(*complete, strict=True)]
    return texts.captain_report_season(len(complete), totals)


def _candidates(forecast: DeadlineForecast) -> list[Outlook]:
    """Every Footballer of the run in its Gameweek, with the xP of the model then in use."""
    model = cast(ModelName, forecast.run.model_in_use)  # as the run stored it
    return [
        Outlook(
            footballer.footballer_id,
            position=None,
            starter=True,
            fixtures=tuple(
                FixtureOutlook(row.fixture_id, row.start_probability, stored_xp(row, model))
                for row in forecast.fixtures.get(footballer.footballer_id, ())
            ),
        )
        for footballer in forecast.footballers
    ]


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
