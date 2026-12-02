"""``/captain`` (ticket 51): captain and vice-captain for the next Gameweek, on demand only.

``advise`` gathers the shared basis (``advice_basis.py``) and the Elite captain shares and runs
the pure ``advice/captain.py``; ``render`` is the fixed template (no Claude call). Every Goal
gets the Overall rank advice for now (ticket 52 adds the Mini-league state).
"""

from collections.abc import Mapping
from dataclasses import dataclass

from fplbot.advice.captain import CaptainAdvice, TieBreak, captain_advice, elite_cohort
from fplbot.delivery import texts
from fplbot.delivery.advice_basis import AdviceBasis, AdviceBasisReader
from fplbot.delivery.gap_lines import percent
from fplbot.prediction.settings import DEFAULT_ADVICE_SETTINGS
from fplbot.store.elite import EliteStore
from fplbot.store.members import MemberRecord
from fplbot.store.squads import SquadStore


@dataclass(frozen=True)
class EliteCaptains:
    """The Elite captain shares that may break a tie: those of the last deadline's sample."""

    cohort: str
    gameweek: int  # the last deadline's
    shares: Mapping[int, float] | None  # None: no figures for that Gameweek
    stale_gameweek: int | None = None  # without them: older figures, left unused


@dataclass(frozen=True)
class CaptainView:
    basis: AdviceBasis
    advice: CaptainAdvice
    elite: EliteCaptains


class Captain:
    def __init__(self, *, basis: AdviceBasisReader, squads: SquadStore, elite: EliteStore) -> None:
        self._basis = basis
        self._squads = squads
        self._elite = elite

    async def reply(self, member: MemberRecord) -> str:
        view = await self.advise(member)
        return view if isinstance(view, str) else render(view)

    async def advise(self, member: MemberRecord) -> CaptainView | str:
        """The advice and what it rests on, or the reply to send when there is none."""
        basis = await self._basis.read(member)
        if isinstance(basis, str):
            return basis
        rank = await self._squads.overall_rank(member.number, basis.season)
        elite = await self._elite_captains(basis.season, elite_cohort(rank), basis.last.id)
        return CaptainView(basis, captain_advice(basis.outlooks(), elite.shares), elite)

    async def _elite_captains(self, season: str, cohort: str, gameweek: int) -> EliteCaptains:
        figures = await self._elite.figures(season, gameweek, cohort)
        if figures is not None:
            shares = {f: s.captain for f, s in figures.footballers.items()}
            return EliteCaptains(cohort, gameweek, shares)
        older = await self._elite.figures(season, gameweek - 1, cohort)
        return EliteCaptains(cohort, gameweek, None, None if older is None else older.gameweek)


def render(view: CaptainView) -> str:
    advice, names = view.advice, view.basis.names()
    lines = [*view.basis.header(texts.CAPTAIN_TITLE), ""]
    lines += [
        texts.captain_option(place, names[option.footballer_id], option.xp, captain=place == 1)
        for place, option in enumerate(advice.options, start=1)
    ]
    lines += _reason(view, names)
    lines.append("")
    vice = advice.vice
    floor = percent(DEFAULT_ADVICE_SETTINGS.vice_start_probability_floor)
    if vice is None:
        lines.append(texts.captain_no_vice(floor))
    else:
        lines.append(texts.captain_vice(names[vice.footballer_id], vice.xp))
        lines.append(texts.captain_vice_reason(floor, percent(vice.start_probability)))
    return "\n".join(lines)


def _reason(view: CaptainView, names: dict[int, str]) -> list[str]:
    """Why this captain, tagged Evidence (xP) or Practice (Elite share)."""
    advice, elite = view.advice, view.elite
    if advice.tie_break is None:
        runner_up = advice.options[1]
        return [
            texts.captain_clear(
                names[advice.captain.footballer_id],
                advice.captain.xp - runner_up.xp,
                names[runner_up.footballer_id],
            )
        ]
    tied = [names[c.footballer_id] for c in advice.tied]
    lines = [texts.captain_too_close(tied, DEFAULT_ADVICE_SETTINGS.tie_band)]
    if advice.tie_break == TieBreak.NO_SHARES or elite.shares is None:
        lines.append(texts.captain_no_elite(elite.cohort, elite.gameweek, elite.stale_gameweek))
        return lines
    shares = [
        (names[c.footballer_id], percent(elite.shares.get(c.footballer_id, 0.0)))
        for c in advice.tied
    ]
    template = (
        texts.captain_elite_share
        if advice.tie_break == TieBreak.SHARE
        else texts.captain_level_shares
    )
    lines.append(template(elite.cohort, elite.gameweek, shares))
    return lines
