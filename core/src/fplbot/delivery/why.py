"""``/why captain|bench|gap`` (ticket 55): the matching advice, recomputed, with Claude's short
paragraph under the template. No argument means captain; ``gap`` is ``/gap``'s own view.

Claude is sent only what ``why_data.py`` puts in: Footballer names, numbers and tags. Whenever
there is no usable paragraph (no key, the Member's ``WHY_PER_DAY`` used up, the month's token
ceiling, an error or a slow answer, or a failed numbers guard) the reply is the template alone,
which carries the plain reasons, and nothing says why. A call that was made counts against the
day's cap whatever came of it.
"""

from collections.abc import Awaitable, Callable

from fplbot.clock import UK_ZONE, Clock
from fplbot.delivery import bench, captain, elite, texts, why_data
from fplbot.explain.claude import Claude
from fplbot.explain.why import narrate
from fplbot.store.members import MemberRecord
from fplbot.store.reference import ReferenceStore
from fplbot.store.seasons import season_of
from fplbot.store.usage import ClaudeUsageStore

# /why calls to Claude per Member per UK day.
WHY_PER_DAY = 5

# The templated advice and what to send Claude about it, or just a reply when there is no advice.
type _Explained = tuple[str, why_data.WhyData] | str


class Why:
    def __init__(
        self,
        *,
        clock: Clock,
        captain: captain.Captain,
        bench: bench.Bench,
        elite_gaps: elite.EliteGaps,
        claude: Claude,
        usage: ClaudeUsageStore,
        reference: ReferenceStore,
    ) -> None:
        self._clock = clock
        self._claude = claude
        self._usage = usage
        self._reference = reference
        self._captain = captain
        self._bench = bench
        self._elite_gaps = elite_gaps
        self._topics: dict[str, Callable[[MemberRecord], Awaitable[_Explained]]] = {
            "": self._explain_captain,
            "captain": self._explain_captain,
            "bench": self._explain_bench,
            "gap": self._explain_gap,
        }

    async def reply(self, member: MemberRecord, argument: str) -> str:
        explain = self._topics.get(argument.strip().lower())
        if explain is None:
            return texts.WHY_USAGE
        explained = await explain(member)
        if isinstance(explained, str):
            return explained
        template, data = explained
        paragraph = await self._paragraph(member, data)
        return template if paragraph is None else f"{template}\n\n{paragraph}"

    async def _paragraph(self, member: MemberRecord, data: why_data.WhyData) -> str | None:
        if not await self._claude.available():
            return None
        now = self._clock.now()
        season = season_of(now)
        today = now.astimezone(UK_ZONE).date()
        if not await self._usage.claim_why(member.number, season, today, WHY_PER_DAY):
            return None
        return await narrate(
            self._claude,
            data.data,
            names=data.names,
            other_names=await self._reference.all_footballer_names(season),
        )

    async def _explain_captain(self, member: MemberRecord) -> _Explained:
        view = await self._captain.advise(member)
        if isinstance(view, str):
            return view
        return captain.render(view), why_data.captain_data(view)

    async def _explain_bench(self, member: MemberRecord) -> _Explained:
        view = await self._bench.advise(member)
        if isinstance(view, str):
            return view
        return bench.render(view), why_data.bench_data(view)

    async def _explain_gap(self, member: MemberRecord) -> _Explained:
        view = await self._elite_gaps.advise(member)
        if isinstance(view, str):
            return view
        return elite.render(view), why_data.gap_data(view)
