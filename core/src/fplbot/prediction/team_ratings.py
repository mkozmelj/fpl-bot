"""Team strength (ticket 46): attack and defence ratings per club, one global home advantage, and
the expected goals of every fixture. A pure function: no database, clock or network.

The model: in a fixture, the home club is expected to score
``base * exp(home_advantage / 2 + attack[home] - defence[away])`` and the away club
``base * exp(-home_advantage / 2 + attack[away] - defence[home])``. Ratings are logs, 0 for a
league-average club; a higher ``defence`` concedes less.

Each played match is evidence for both sides' goals. What a side "should have scored" is a
weighted mean of the signals the match has: the actual score, the goals the closing 1X2 (and
over/under 2.5) odds imply, the match xG of football-data.co.uk (from 2026/27) and FPL's xG
summed over the club's Footballers. Whatever is missing is left out of the mean, so an old file
without match xG falls back to results and odds. Older matches count less (exponential decay),
and every club is pulled toward average by a few pseudo-matches, so a club with little evidence
stays near the league mean. The fit is a fixed number of multiplicative (Poisson
maximum-likelihood) updates in a canonical order, so a fixed input gives exactly the same output.

Upcoming fixtures are rated from these strengths, never from the bookmakers' prices for them.
"""

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

# Draws and wins beyond this many goals a side are negligible for the odds conversion.
_MAX_GOALS = 12


@dataclass(frozen=True)
class RatingSettings:
    """Tunables (the backtest, ticket 48, tunes them; these defaults are untuned)."""

    # The league's goals per club per match before any evidence, and the home/away split.
    prior_home_goals: float = 1.5
    prior_away_goals: float = 1.2
    # Total goals assumed when the odds have no over/under 2.5 price.
    default_total_goals: float = 2.7
    # How much each signal counts in a side's target goals.
    goals_weight: float = 1.0
    odds_weight: float = 2.0
    match_xg_weight: float = 1.5
    fpl_xg_weight: float = 1.5
    # A match this many days old counts half as much as one played today.
    half_life_days: float = 120.0
    # Pseudo-matches pulling each club's ratings toward average, and the home advantage and
    # league mean toward their priors.
    club_prior_matches: float = 3.0
    home_prior_matches: float = 20.0
    base_prior_matches: float = 10.0
    iterations: int = 200


DEFAULT_RATING_SETTINGS = RatingSettings()


@dataclass(frozen=True)
class MatchEvidence:
    """One played match. ``None`` where a source has nothing (no score known, no odds, no xG).
    Pairs are (home, away); odds are decimal (home win, draw, away win) and (over, under) 2.5."""

    home_club_id: int
    away_club_id: int
    played_at: datetime
    goals: tuple[int, int] | None = None
    closing_odds: tuple[float, float, float] | None = None
    closing_over_under: tuple[float, float] | None = None
    match_xg: tuple[float, float] | None = None
    fpl_xg: tuple[float, float] | None = None


@dataclass(frozen=True)
class ScheduledFixture:
    fixture_id: int
    home_club_id: int
    away_club_id: int


@dataclass(frozen=True)
class FixtureGoals:
    """The goals each side of a fixture is expected to score."""

    fixture_id: int
    home_club_id: int
    away_club_id: int
    home_expected_goals: float
    away_expected_goals: float


@dataclass(frozen=True)
class TeamStrength:
    base: float
    home_advantage: float
    attack: dict[int, float]
    defence: dict[int, float]
    fixtures: tuple[FixtureGoals, ...]
    # How many played matches were used as evidence.
    matches: int = 0
    _by_id: dict[int, FixtureGoals] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_by_id", {f.fixture_id: f for f in self.fixtures})

    def fixture(self, fixture_id: int) -> FixtureGoals:
        return self._by_id[fixture_id]

    def expected_goals(self, home_club_id: int, away_club_id: int) -> tuple[float, float]:
        """(home, away) expected goals of a fixture between these clubs."""
        half = self.home_advantage / 2
        home = self.attack.get(home_club_id, 0.0) - self.defence.get(away_club_id, 0.0)
        away = self.attack.get(away_club_id, 0.0) - self.defence.get(home_club_id, 0.0)
        return self.base * math.exp(half + home), self.base * math.exp(-half + away)


def team_strength(
    clubs: Iterable[int],
    matches: Iterable[MatchEvidence],
    fixtures: Iterable[ScheduledFixture],
    as_of: datetime,
    settings: RatingSettings = DEFAULT_RATING_SETTINGS,
) -> TeamStrength:
    """Fit ratings for ``clubs`` from the ``matches`` played before ``as_of`` and rate every one
    of ``fixtures``. Matches involving another club, or with no signal at all, are ignored."""
    club_ids = sorted(set(clubs))
    known = set(club_ids)
    evidence = sorted(
        (
            m
            for m in matches
            if m.played_at < as_of and m.home_club_id in known and m.away_club_id in known
        ),
        key=_canonical,
    )
    sides = [side for m in evidence for side in _sides(m, as_of, settings)]
    fitted = TeamStrength(*_fit(club_ids, sides, settings), fixtures=())
    rated = tuple(
        FixtureGoals(
            f.fixture_id,
            f.home_club_id,
            f.away_club_id,
            *fitted.expected_goals(f.home_club_id, f.away_club_id),
        )
        for f in sorted(fixtures, key=lambda f: f.fixture_id)
    )
    return replace(fitted, fixtures=rated, matches=len(sides) // 2)


@dataclass(frozen=True)
class _Side:
    """One side of a played match: ``scorer`` was expected to score ``target`` against
    ``conceder``; the observation counts ``weight``."""

    match: MatchEvidence
    scorer: int
    conceder: int
    home: bool
    target: float
    weight: float


def _canonical(match: MatchEvidence) -> tuple[object, ...]:
    return (match.played_at, match.home_club_id, match.away_club_id, repr(match))


def _sides(match: MatchEvidence, as_of: datetime, settings: RatingSettings) -> list[_Side]:
    signals: list[tuple[float, float, float]] = []  # (weight, home goals, away goals)
    if match.goals is not None:
        home_goals, away_goals = match.goals
        signals.append((settings.goals_weight, float(home_goals), float(away_goals)))
    if match.closing_odds is not None and (implied := _odds_goals(match, settings)) is not None:
        signals.append((settings.odds_weight, *implied))
    if match.match_xg is not None:
        signals.append((settings.match_xg_weight, *match.match_xg))
    if match.fpl_xg is not None:
        signals.append((settings.fpl_xg_weight, *match.fpl_xg))
    total = sum(weight for weight, _, _ in signals)
    if total <= 0:
        return []
    home = sum(weight * goals for weight, goals, _ in signals) / total
    away = sum(weight * goals for weight, _, goals in signals) / total
    age_days = (as_of - match.played_at).total_seconds() / 86400
    weight = 0.5 ** (age_days / settings.half_life_days)
    return [
        _Side(match, match.home_club_id, match.away_club_id, True, home, weight),
        _Side(match, match.away_club_id, match.home_club_id, False, away, weight),
    ]


def _fit(
    clubs: Sequence[int], sides: Sequence[_Side], settings: RatingSettings
) -> tuple[float, float, dict[int, float], dict[int, float]]:
    """Multiplicative updates of ``base * home^(+-1) * attack[scorer] * concedes[conceder]``."""
    prior_base = math.sqrt(settings.prior_home_goals * settings.prior_away_goals)
    prior_home = math.sqrt(settings.prior_home_goals / settings.prior_away_goals)
    base, home = prior_base, prior_home
    attack = dict.fromkeys(clubs, 1.0)
    concedes = dict.fromkeys(clubs, 1.0)
    if not sides:
        return base, 2 * math.log(home), dict.fromkeys(clubs, 0.0), dict.fromkeys(clubs, 0.0)

    def rate(side: _Side) -> float:
        venue = home if side.home else 1 / home
        return base * venue * attack[side.scorer] * concedes[side.conceder]

    scored = {club: [s for s in sides if s.scorer == club] for club in clubs}
    conceded = {club: [s for s in sides if s.conceder == club] for club in clubs}
    club_prior = settings.club_prior_matches
    for _ in range(settings.iterations):
        for club in clubs:
            attack[club] *= _ratio(scored[club], rate, club_prior * base)
        for club in clubs:
            concedes[club] *= _ratio(conceded[club], rate, club_prior * base)
        home_ratio = _ratio([s for s in sides if s.home], rate, 0.0)
        away_ratio = _ratio([s for s in sides if not s.home], rate, 0.0)
        fitted = math.log(home * math.sqrt(home_ratio / away_ratio))
        evidence = sum(s.weight for s in sides) / 2
        home = math.exp(
            (evidence * fitted + settings.home_prior_matches * math.log(prior_home))
            / (evidence + settings.home_prior_matches)
        )
        observed = sum(s.weight * s.target for s in sides)
        expected = sum(s.weight * rate(s) for s in sides) / base
        prior = settings.base_prior_matches
        base = (observed + prior * prior_base) / (expected + prior)
        # Average club = 1 on both ratings: the league level lives in ``base`` only.
        for ratings in (attack, concedes):
            mean = math.exp(sum(math.log(v) for v in ratings.values()) / len(ratings))
            base *= mean
            for club in clubs:
                ratings[club] /= mean
    return (
        base,
        2 * math.log(home),
        {club: math.log(attack[club]) for club in clubs},
        {club: -math.log(concedes[club]) for club in clubs},
    )


def _ratio(sides: Sequence[_Side], rate: Callable[[_Side], float], prior: float) -> float:
    """Observed over expected goals of ``sides`` (with ``prior`` pseudo-goals on both)."""
    observed = sum(s.weight * s.target for s in sides) + prior
    expected = sum(s.weight * rate(s) for s in sides) + prior
    return observed / expected if expected > 0 else 1.0


def _odds_goals(match: MatchEvidence, settings: RatingSettings) -> tuple[float, float] | None:
    """The (home, away) Poisson goal rates that reproduce the closing odds: the over/under 2.5
    price fixes the total (the sum of two Poissons is Poisson), the 1X2 prices the split."""
    odds = match.closing_odds
    if odds is None or min(odds) <= 1.0:
        return None
    win, draw, lose = (1 / price for price in odds)
    margin = win + draw + lose
    supremacy = (win - lose) / margin  # P(home win) - P(away win), overround removed
    total = settings.default_total_goals
    if match.closing_over_under is not None and min(match.closing_over_under) > 1.0:
        over, under = (1 / price for price in match.closing_over_under)
        total = _bisect(lambda t: _p_over_2_5(t) - over / (over + under), 0.2, 8.0)
    share = _bisect(lambda s: _supremacy(s * total, (1 - s) * total) - supremacy, 0.01, 0.99)
    return share * total, (1 - share) * total


def _p_over_2_5(total: float) -> float:
    return 1 - math.exp(-total) * (1 + total + total * total / 2)


def _supremacy(home: float, away: float) -> float:
    home_pmf, away_pmf = _pmf(home), _pmf(away)
    away_below = 0.0  # P(away scores fewer than i)
    home_below = 0.0
    home_wins = away_wins = 0.0
    for goals in range(_MAX_GOALS + 1):
        home_wins += home_pmf[goals] * away_below
        away_wins += away_pmf[goals] * home_below
        away_below += away_pmf[goals]
        home_below += home_pmf[goals]
    return home_wins - away_wins


def _pmf(rate: float) -> list[float]:
    probabilities = [math.exp(-rate)]
    for goals in range(1, _MAX_GOALS + 1):
        probabilities.append(probabilities[-1] * rate / goals)
    return probabilities


def _bisect(
    increasing: Callable[[float], float], low: float, high: float, steps: int = 50
) -> float:
    """The root of an increasing function on [low, high] (clamped to the ends)."""
    for _ in range(steps):
        middle = (low + high) / 2
        if increasing(middle) < 0:
            low = middle
        else:
            high = middle
    return (low + high) / 2
