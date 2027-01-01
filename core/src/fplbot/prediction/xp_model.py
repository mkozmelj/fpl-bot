"""The Core xP model (spec 43, "The xP model"; ticket 20), in AIrsenal's style:

1. team goals: each side's expected goals per fixture (ticket 46's team ratings, given in the
   snapshot), and each club's usual expected goals for and against;
2. the Footballer's goal and assist rates: per-90 expected goals and assists, shrunk toward his
   previous season, which is shrunk toward the position prior scaled by his club's attack;
   scaled per fixture by how the fixture compares with his club's usual;
3. minutes (``minutes.py``);
4. point components with Poisson counts, scored with the season's own rules: appearance, goals,
   assists, clean sheet, goals conceded, saves, bonus, defensive contribution and cards.

A pure function of the snapshot, the overrides and the settings: no database, clock or network,
and the same input always gives the same table. Blank Gameweeks give 0 and double Gameweeks sum
their fixtures (``xp_table.assemble``).
"""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, fields

from fplbot.prediction.minutes import Minutes, MinutesModel
from fplbot.prediction.scoring import Position, ScoringRules
from fplbot.prediction.settings import DEFAULT_SETTINGS, XpSettings
from fplbot.prediction.snapshot import (
    FixtureIn,
    FootballerIn,
    GameweekStatsIn,
    Override,
    PriorIn,
    Snapshot,
)
from fplbot.prediction.xp_table import FixtureXp, PointComponents, XpTable, assemble


def core_xp(
    snapshot: Snapshot,
    overrides: Sequence[Override],
    settings: XpSettings = DEFAULT_SETTINGS,
) -> XpTable:
    gameweeks = horizon(snapshot, settings)
    goals = TeamGoals(snapshot.fixtures, settings)
    minutes = MinutesModel(snapshot, overrides, settings)
    totals = _season_totals(snapshot.stats, snapshot.next_gameweek)
    by_gameweek = upcoming_by_club(snapshot.fixtures, gameweeks)
    rows: list[FixtureXp] = []
    for footballer in snapshot.footballers:
        rates = _rates(
            footballer,
            totals.get(footballer.id),
            snapshot.priors.get(footballer.id),
            goals,
            settings,
        )
        for fixture in by_gameweek.get(footballer.club_id, ()):
            played = minutes.minutes(footballer, fixture)
            points = _points(
                footballer.position,
                rates,
                goals.fixture(fixture, footballer.club_id),
                played,
                snapshot.scoring,
                settings,
            )
            rows.append(
                FixtureXp(
                    footballer_id=footballer.id,
                    gameweek=fixture.gameweek,
                    fixture_id=fixture.id,
                    start_probability=played.start_probability,
                    xmins=played.xmins,
                    xp=points.total,
                    components=points,
                )
            )
    return assemble("core", gameweeks, (f.id for f in snapshot.footballers), rows, settings.decay)


def horizon(snapshot: Snapshot, settings: XpSettings) -> tuple[int, ...]:
    """The Gameweeks predicted: the next one and the ones after it, within the season."""
    last = min(snapshot.next_gameweek + settings.horizon - 1, snapshot.last_gameweek)
    return tuple(range(snapshot.next_gameweek, last + 1))


def upcoming_by_club(
    fixtures: Iterable[FixtureIn], gameweeks: Sequence[int]
) -> dict[int, list[FixtureIn]]:
    wanted = set(gameweeks)
    by_club: defaultdict[int, list[FixtureIn]] = defaultdict(list)
    for fixture in sorted(fixtures, key=lambda f: (f.gameweek, f.id)):
        if fixture.gameweek in wanted:
            by_club[fixture.home_club_id].append(fixture)
            by_club[fixture.away_club_id].append(fixture)
    return dict(by_club)


# --- Team goals ---


@dataclass(frozen=True)
class FixtureGoals:
    """One club's side of a fixture: goals expected for and against, and how they compare with
    the club's usual (1 = a typical match for this club)."""

    scored: float
    conceded: float
    attack_ratio: float
    defence_ratio: float


class TeamGoals:
    def __init__(self, fixtures: Iterable[FixtureIn], settings: XpSettings) -> None:
        fixtures = list(fixtures)
        known = [
            goals
            for f in fixtures
            for goals in (f.home_expected_goals, f.away_expected_goals)
            if goals is not None
        ]
        self.league = sum(known) / len(known) if known else settings.fallback_team_goals
        self._range = settings.club_factor_range
        scored: defaultdict[int, list[float]] = defaultdict(list)
        conceded: defaultdict[int, list[float]] = defaultdict(list)
        for f in fixtures:
            home, away = self._sides(f)
            scored[f.home_club_id].append(home)
            conceded[f.home_club_id].append(away)
            scored[f.away_club_id].append(away)
            conceded[f.away_club_id].append(home)
        self._scored = {club: sum(v) / len(v) for club, v in scored.items()}
        self._conceded = {club: sum(v) / len(v) for club, v in conceded.items()}

    def _sides(self, fixture: FixtureIn) -> tuple[float, float]:
        home = fixture.home_expected_goals
        away = fixture.away_expected_goals
        return (
            home if home is not None else self.league,
            away if away is not None else self.league,
        )

    def attack(self, club_id: int) -> float:
        """The club's usual goals against the league's, clamped (its prior multiplier)."""
        return self._clamp(self._scored.get(club_id, self.league) / self.league)

    def defence(self, club_id: int) -> float:
        """The club's usual goals conceded against the league's, clamped."""
        return self._clamp(self._conceded.get(club_id, self.league) / self.league)

    def fixture(self, fixture: FixtureIn, club_id: int) -> FixtureGoals:
        home, away = self._sides(fixture)
        scored, conceded = (home, away) if fixture.home_club_id == club_id else (away, home)
        usual_scored = self._scored.get(club_id, self.league)
        usual_conceded = self._conceded.get(club_id, self.league)
        return FixtureGoals(
            scored=scored,
            conceded=conceded,
            attack_ratio=scored / usual_scored if usual_scored > 0 else 1.0,
            defence_ratio=conceded / usual_conceded if usual_conceded > 0 else 1.0,
        )

    def _clamp(self, factor: float) -> float:
        low, high = self._range
        return min(high, max(low, factor))


# --- Per-90 rates, shrunk toward the prior ---

_STATS = (
    "expected_goals",
    "expected_assists",
    "saves",
    "bonus",
    "defensive_contribution",
    "yellow_cards",
    "red_cards",
)


@dataclass(frozen=True)
class Rates:
    """Per-90 rates when on the pitch in a typical match for the club."""

    expected_goals: float
    expected_assists: float
    saves: float
    bonus: float
    defensive_contribution: float
    yellow_cards: float
    red_cards: float


@dataclass
class _Total:
    amount: float = 0.0
    minutes: float = 0.0


def _value(row: GameweekStatsIn | PriorIn, stat: str) -> float | None:
    """A stat from a Gameweek row or a prior; expected goals and assists fall back to the real
    goals and assists where FPL has no expected figure."""
    match stat:
        case "expected_goals":
            value = row.expected_goals if row.expected_goals is not None else row.goals_scored
        case "expected_assists":
            value = row.expected_assists if row.expected_assists is not None else row.assists
        case _:
            value = getattr(row, stat)
    return None if value is None else float(value)


def _season_totals(
    stats: Iterable[GameweekStatsIn], next_gameweek: int
) -> dict[int, dict[str, _Total]]:
    """Per Footballer and stat, the amount and the minutes it was measured over."""
    totals: defaultdict[int, dict[str, _Total]] = defaultdict(
        lambda: {stat: _Total() for stat in _STATS}
    )
    for row in stats:
        if row.gameweek >= next_gameweek or row.minutes <= 0:
            continue
        for stat in _STATS:
            value = _value(row, stat)
            if value is not None:
                total = totals[row.footballer_id][stat]
                total.amount += value
                total.minutes += row.minutes
    return dict(totals)


def _rates(
    footballer: FootballerIn,
    totals: Mapping[str, _Total] | None,
    prior: PriorIn | None,
    goals: TeamGoals,
    s: XpSettings,
) -> Rates:
    position = footballer.position
    attack = goals.attack(footballer.club_id)
    defence = goals.defence(footballer.club_id)
    targets = {
        "expected_goals": s.prior_expected_goals[position] * attack,
        "expected_assists": s.prior_expected_assists[position] * attack,
        "saves": s.prior_saves[position] * defence,
        "bonus": s.prior_bonus[position],
        "defensive_contribution": s.prior_defensive_contribution[position],
        "yellow_cards": s.prior_yellow_cards[position],
        "red_cards": s.prior_red_cards[position],
    }
    rates: dict[str, float] = {}
    for stat, target in targets.items():
        previous = _value(prior, stat) if prior is not None and prior.minutes > 0 else None
        weight = s.prior_season_weight if previous is not None else 0.0
        prior_90s = prior.minutes / 90 if prior is not None else 0.0
        prior_rate = (weight * (previous or 0.0) + s.position_prior_90s * target) / (
            weight * prior_90s + s.position_prior_90s
        )
        own = totals[stat] if totals is not None else _Total()
        rates[stat] = (own.amount + s.shrinkage_90s * prior_rate) / (
            own.minutes / 90 + s.shrinkage_90s
        )
    return Rates(**rates)


# --- Point components ---


def _points(
    position: Position,
    rates: Rates,
    goals: FixtureGoals,
    minutes: Minutes,
    rules: ScoringRules,
    s: XpSettings,
) -> PointComponents:
    started = _played(
        position,
        rates,
        goals,
        minutes.start_probability,
        minutes.minutes_if_started,
        rules,
        s,
        started=True,
    )
    came_on = _played(
        position,
        rates,
        goals,
        minutes.substitute_probability,
        minutes.minutes_if_substitute,
        rules,
        s,
        started=False,
    )
    return PointComponents(
        *(getattr(started, f.name) + getattr(came_on, f.name) for f in fields(PointComponents))
    )


def _played(
    position: Position,
    rates: Rates,
    goals: FixtureGoals,
    p: float,
    minutes_played: float,
    rules: ScoringRules,
    s: XpSettings,
    *,
    started: bool,
) -> PointComponents:
    """The points of starting, or of coming off the bench, with probability ``p`` for
    ``minutes_played``. A substitute never reaches 60 minutes: no clean sheet, 1 point for
    playing."""
    if p <= 0 or minutes_played <= 0:
        return PointComponents(0, 0, 0, 0, 0, 0, 0, 0, 0)
    share = minutes_played / 90  # of a match
    low, high = s.sixty_minutes_ramp
    sixty = min(1.0, max(0.0, (minutes_played - low) / (high - low))) if started else 0.0
    conceded = goals.conceded * share
    threshold = (
        rules.defensive_contribution_threshold.get(position)
        if rules.defensive_contribution_threshold is not None
        else None
    )
    return PointComponents(
        appearance=p * (rules.playing + (rules.playing_60 - rules.playing) * sixty),
        goals=p * rules.goal[position] * rates.expected_goals * goals.attack_ratio * share,
        assists=p * rules.assist * rates.expected_assists * goals.attack_ratio * share,
        clean_sheet=p * sixty * rules.clean_sheet[position] * math.exp(-conceded),
        goals_conceded=p * rules.per_2_goals_conceded[position] * _expected_per(conceded, 2),
        saves=p * rules.per_3_saves * _expected_per(rates.saves * goals.defence_ratio * share, 3),
        bonus=p * rates.bonus * share,
        defensive_contribution=(
            p
            * rules.defensive_contribution_points
            * _at_least(rates.defensive_contribution * share, threshold)
            if threshold is not None
            else 0.0
        ),
        cards=p
        * (rules.yellow_card * rates.yellow_cards + rules.red_card * rates.red_cards)
        * share,
    )


def _poisson_pmf(mean: float) -> list[float]:
    """P(X = k) for k = 0.. until the tail is negligible."""
    if mean <= 0:
        return [1.0]
    last = int(mean + 10 * math.sqrt(mean) + 10)
    pmf = [math.exp(-mean)]
    for k in range(1, last + 1):
        pmf.append(pmf[-1] * mean / k)
    return pmf


def _expected_per(mean: float, n: int) -> float:
    """E[floor(X / n)] for X ~ Poisson(mean): one point per ``n`` saves or goals conceded."""
    return sum(p * (k // n) for k, p in enumerate(_poisson_pmf(mean)))


def _at_least(mean: float, threshold: int) -> float:
    """P(X >= threshold) for X ~ Poisson(mean)."""
    return max(0.0, 1.0 - sum(_poisson_pmf(mean)[:threshold]))
