"""Expected minutes, the model's main accuracy lever (spec 43, "Minutes").

expected minutes = start probability x expected minutes if started, where the start probability
comes from recent starts (shrunk toward last season's start rate), lineup stability at the club,
fixture congestion and FPL's news (``status`` and ``chance_of_playing_*``). Scout overrides plug
in here and nowhere else: they replace the start probability and/or minutes if started.

A spell out of the side that has ended (injury, suspension, not yet at the club) says nothing
about who the manager picks: its Gameweeks are left out of the start rate (``_absences``).
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from fplbot.prediction.settings import XpSettings
from fplbot.prediction.snapshot import (
    FixtureIn,
    FootballerIn,
    GameweekStatsIn,
    Override,
    PriorIn,
    Snapshot,
)


@dataclass(frozen=True)
class Minutes:
    """One Footballer's minutes in one fixture.

    ``usual_*`` describe his recent role before news and overrides (the Baseline scales its
    recent-points figure by how far the final values differ from them)."""

    usual_start_probability: float
    usual_minutes_if_started: float
    start_probability: float
    minutes_if_started: float
    # Coming off the bench: the chance of it (not given that he is a substitute: over the whole
    # fixture, so it and ``start_probability`` sum to at most 1) and the minutes it brings.
    substitute_probability: float = 0.0
    minutes_if_substitute: float = 0.0

    @property
    def xmins(self) -> float:
        return (
            self.start_probability * self.minutes_if_started
            + self.substitute_probability * self.minutes_if_substitute
        )


@dataclass(frozen=True)
class _Role:
    start_rate: float
    minutes_if_started: float
    substitute_rate: float  # of the matches he does not start, the share he comes on in
    minutes_if_substitute: float


class MinutesModel:
    """Built once per run from the snapshot; ``minutes`` is then cheap per fixture."""

    def __init__(
        self, snapshot: Snapshot, overrides: Sequence[Override], settings: XpSettings
    ) -> None:
        self._settings = settings
        self._next = snapshot.next_gameweek
        self._club_fixtures = _fixtures_per_club_and_gameweek(snapshot.fixtures, self._next)
        self._kickoffs = _kickoffs_by_club(snapshot.fixtures)
        stats = {
            (row.footballer_id, row.gameweek): row
            for row in snapshot.stats
            if row.gameweek < self._next
        }
        window = snapshot.recorded_gameweeks(settings.recent_gameweeks)
        self._absent = _absences(
            snapshot.footballers,
            stats,
            self._club_fixtures,
            sorted({gameweek for _, gameweek in stats}),
            settings.absence_gameweeks,
        )
        self._roles = {
            f.id: self._role(f, stats, window, snapshot.priors.get(f.id))
            for f in snapshot.footballers
        }
        self._stability = _lineup_stability(snapshot.footballers, stats, window)
        self._overrides: defaultdict[int, list[Override]] = defaultdict(list)
        for override in overrides:
            self._overrides[override.footballer_id].append(override)

    def minutes(self, footballer: FootballerIn, fixture: FixtureIn) -> Minutes:
        s = self._settings
        role = self._roles[footballer.id]
        stability = self._stability.get(footballer.club_id, 1.0)
        usual = role.start_rate * (1 - s.rotation_strength * (1 - stability))
        if self._congested(footballer.club_id, fixture):
            usual *= s.congestion_factor
        usual = min(1.0, usual)
        start = usual * availability(footballer, fixture.gameweek - self._next, s)
        minutes = role.minutes_if_started
        for override in self._overrides.get(footballer.id, ()):
            if override.gameweek is None or override.gameweek == fixture.gameweek:
                if override.availability is not None:
                    start = _probability(usual * override.availability)
                if override.start_probability is not None:
                    start = _probability(override.start_probability)
                if override.minutes_if_started is not None:
                    minutes = _minutes(override.minutes_if_started)
                if override.start_probability_change is not None:
                    start = _probability(start + override.start_probability_change)
                if override.minutes_change is not None:
                    minutes = _minutes(minutes + override.minutes_change)
        # Fit to play but not starting, he comes on at his usual rate. News and overrides that
        # lower his start probability count as doubt about his fitness, not about his place.
        fit = (
            min(1.0, start / usual)
            if usual > 0
            else availability(footballer, fixture.gameweek - self._next, s)
        )
        if minutes <= 0:  # overridden to no minutes
            fit = 0.0
        substitute = max(0.0, fit - start) * role.substitute_rate
        return Minutes(
            usual, role.minutes_if_started, start, minutes, substitute, role.minutes_if_substitute
        )

    def _role(
        self,
        footballer: FootballerIn,
        stats: Mapping[tuple[int, int], GameweekStatsIn],
        window: Sequence[int],
        prior: PriorIn | None,
    ) -> _Role:
        s = self._settings
        starts = matches = minutes = came_on = substitute_minutes = 0.0
        for k, gw in enumerate(window):
            row = stats.get((footballer.id, gw))
            played = self._club_fixtures.get((footballer.club_id, gw), 0)
            if row is not None:
                played = max(played, _starts(row), 1 if row.minutes > 0 else 0)
            if played == 0 or (footballer.id, gw) in self._absent:
                continue
            weight = s.recent_decay**k
            matches += weight * played
            if row is not None and _starts(row) > 0:
                starts += weight * _starts(row)
                minutes += weight * row.minutes
            elif row is not None and row.minutes > 0:
                came_on += weight
                substitute_minutes += weight * row.minutes
        prior_rate = _prior_start_rate(prior, s)
        start_rate = (starts + s.start_prior_matches * prior_rate) / (
            matches + s.start_prior_matches
        )
        usual_minutes = s.minutes_if_started[footballer.position]
        minutes_if_started = (minutes + s.minutes_prior_starts * usual_minutes) / (
            starts + s.minutes_prior_starts
        )
        substitute_rate = (
            came_on + s.substitute_prior_matches * s.substitute_rate[footballer.position]
        ) / (max(0.0, matches - starts) + s.substitute_prior_matches)
        minutes_if_substitute = (
            substitute_minutes + s.substitute_prior_appearances * s.minutes_if_substitute
        ) / (came_on + s.substitute_prior_appearances)
        return _Role(
            min(1.0, start_rate),
            min(90.0, minutes_if_started),
            min(1.0, substitute_rate),
            min(90.0, minutes_if_substitute),
        )

    def _congested(self, club_id: int, fixture: FixtureIn) -> bool:
        if fixture.kickoff is None:
            return False
        window = timedelta(hours=self._settings.congestion_hours)
        return any(
            fixture.kickoff - window <= kickoff < fixture.kickoff
            for kickoff in self._kickoffs.get(club_id, ())
        )


def _probability(value: float) -> float:
    return min(1.0, max(0.0, value))


def _minutes(value: float) -> float:
    return min(90.0, max(0.0, value))


def availability(footballer: FootballerIn, gameweeks_ahead: int, settings: XpSettings) -> float:
    """FPL's news as a chance of being available, ``gameweeks_ahead`` after the next Gameweek."""
    if footballer.status in settings.news_never_back:
        return 0.0
    chance = footballer.chance_of_playing_next_round
    if chance is None:
        chance = footballer.chance_of_playing_this_round
    now = (
        chance / 100
        if chance is not None
        else settings.news_default_chance.get(footballer.status, 1.0)
    )
    return min(1.0, max(0.0, now) + settings.news_recovery_per_gameweek * gameweeks_ahead)


def _starts(row: GameweekStatsIn) -> int:
    if row.starts is not None:
        return row.starts
    return 1 if row.minutes >= 60 else 0


def _prior_start_rate(prior: PriorIn | None, settings: XpSettings) -> float:
    if prior is None:
        return settings.default_start_rate
    starts = prior.starts if prior.starts is not None else prior.minutes / 90
    return min(1.0, starts / settings.season_matches)


def _fixtures_per_club_and_gameweek(
    fixtures: Iterable[FixtureIn], next_gameweek: int
) -> dict[tuple[int, int], int]:
    count: Counter[tuple[int, int]] = Counter()
    for fixture in fixtures:
        if fixture.gameweek < next_gameweek:
            count[fixture.home_club_id, fixture.gameweek] += 1
            count[fixture.away_club_id, fixture.gameweek] += 1
    return dict(count)


def _kickoffs_by_club(fixtures: Iterable[FixtureIn]) -> dict[int, list[datetime]]:
    kickoffs: defaultdict[int, list[datetime]] = defaultdict(list)
    for fixture in fixtures:
        if fixture.kickoff is not None:
            kickoffs[fixture.home_club_id].append(fixture.kickoff)
            kickoffs[fixture.away_club_id].append(fixture.kickoff)
    return dict(kickoffs)


def _absences(
    footballers: Iterable[FootballerIn],
    stats: Mapping[tuple[int, int], GameweekStatsIn],
    club_fixtures: Mapping[tuple[int, int], int],
    recorded: Sequence[int],
    spell: int,
) -> set[tuple[int, int]]:
    """The (Footballer, Gameweek) pairs inside a finished spell out of the side: at least
    ``spell`` Gameweeks in a row in which his club played and he did not, followed by one in
    which he played. Such a spell is an injury, a suspension or time before he joined, not
    the manager's choice. Nor are the Gameweeks straight after it in which he only came off
    the bench: he is being eased back, up to his first start. A spell still running is kept:
    if he is injured FPL's news says so, and if he is not, he is simply not being picked."""
    absent: set[tuple[int, int]] = set()
    for footballer in footballers:
        run: list[int] = []
        easing = False
        for gw in recorded:  # oldest first
            row = stats.get((footballer.id, gw))
            if row is not None and row.minutes > 0:
                if len(run) >= spell:
                    absent.update((footballer.id, missed) for missed in run)
                    easing = _starts(row) == 0
                elif easing and _starts(row) > 0:
                    easing = False
                if easing:  # back, but only off the bench so far
                    absent.add((footballer.id, gw))
                run = []
            elif club_fixtures.get((footballer.club_id, gw), 0) > 0:
                run.append(gw)
    return absent


def _lineup_stability(
    footballers: Iterable[FootballerIn],
    stats: Mapping[tuple[int, int], GameweekStatsIn],
    window: Sequence[int],
) -> dict[int, float]:
    """Per club, the share of recent starts taken by its 11 most-used starters (1 = settled)."""
    by_club: defaultdict[int, list[int]] = defaultdict(list)
    for footballer in footballers:
        starts = sum(
            _starts(row) for gw in window if (row := stats.get((footballer.id, gw))) is not None
        )
        if starts:
            by_club[footballer.club_id].append(starts)
    return {
        club: sum(sorted(starts, reverse=True)[:11]) / sum(starts)
        for club, starts in by_club.items()
    }
