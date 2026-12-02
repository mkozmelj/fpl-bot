"""``/bench`` (ticket 53): the starting XI and bench order for the next Gameweek, on demand only.

``advise`` runs the pure ``advice/bench.py`` on the shared basis (``advice_basis.py``);
``render`` is the fixed template (no Claude call). Phase 2 assumes no Chip.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from fplbot.advice.bench import GOALKEEPER, OUTFIELD, BenchAdvice, BlankCover, Sub, bench_advice
from fplbot.advice.outlook import Chip, Outlook
from fplbot.delivery import texts
from fplbot.delivery.advice_basis import AdviceBasis, AdviceBasisReader
from fplbot.delivery.gap_lines import percent
from fplbot.store.members import MemberRecord


@dataclass(frozen=True)
class BenchView:
    basis: AdviceBasis
    advice: BenchAdvice


class Bench:
    def __init__(self, *, basis: AdviceBasisReader) -> None:
        self._basis = basis

    async def reply(self, member: MemberRecord) -> str:
        view = await self.advise(member)
        return view if isinstance(view, str) else render(view)

    async def advise(self, member: MemberRecord) -> BenchView | str:
        """The advice and what it rests on, or the reply to send when there is none."""
        basis = await self._basis.read(member)
        if isinstance(basis, str):
            return basis
        advice = bench_advice(basis.outlooks(), chip=Chip.NONE)
        return texts.BENCH_UNKNOWN_POSITION if advice is None else BenchView(basis, advice)


def render(view: BenchView) -> str:
    advice, names = view.advice, view.basis.names()
    lines = [*view.basis.header(texts.BENCH_TITLE), ""]
    lines.append(texts.bench_xi("-".join(map(str, advice.formation)), advice.xi_xp))
    for position in (GOALKEEPER, *OUTFIELD):
        footballers = [(names[f.footballer_id], f.xp) for f in advice.xi if f.position == position]
        lines.append(texts.bench_line_up(position, footballers))
    lines += [texts.BENCH_XI_REASON, ""]
    boosted = advice.chip == Chip.BENCH_BOOST
    lines.append(texts.BENCH_BOOST_ORDER if boosted else texts.BENCH_ORDER)
    lines.append(_sub(texts.SUB_GOALKEEPER, advice.sub_goalkeeper, names))
    lines += [_sub(f"{place}.", sub, names) for place, sub in enumerate(advice.subs, start=1)]
    if not boosted:
        lines.append(texts.BENCH_ORDER_REASON)
    if advice.warning is not None:
        lines += ["", *_warnings(advice.warning, names)]
    return "\n".join(lines)


def _sub(place: str, sub: Sub, names: Mapping[int, str]) -> str:
    name = names[sub.outlook.footballer_id]
    if sub.p_needed is None:
        return texts.bench_boosted_sub(place, name, sub.outlook.xp)
    return texts.bench_sub(place, name, sub.xp_if_plays, percent(sub.p_needed))


def _warnings(warning: BlankCover, names: Mapping[int, str]) -> list[str]:
    def chances(footballers: tuple[Outlook, ...]) -> list[tuple[str, int]]:
        return [(names[f.footballer_id], percent(f.start_probability)) for f in footballers]

    lines = [texts.bench_uncovered(name, start) for name, start in chances(warning.uncovered)]
    if warning.short:
        lines.append(texts.bench_short(chances(warning.short), warning.short_covered))
    return lines
