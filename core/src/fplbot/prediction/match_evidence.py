"""What the team ratings (``team_ratings.py``) are fitted from: football-data.co.uk's played
matches joined to FPL's clubs, fixtures and per-Gameweek xG. Pure: the odds job and the backtest
give it what they have read.
"""

import logging
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from fplbot.prediction.team_ratings import MatchEvidence
from fplbot.sources.football_data import FootballDataMatch, club_id_of
from fplbot.store.reference import FixtureInfo

log = logging.getLogger(__name__)


def match_evidence(
    matches: Iterable[FootballDataMatch],
    clubs: Mapping[int, str],
    fixtures: Sequence[FixtureInfo],
    club_xg: Mapping[tuple[int, int], float],
) -> list[MatchEvidence]:
    """The played matches as evidence: each CSV match with its FPL xG (from the FPL fixture of
    the same home and away club, which meet once a season), plus FPL's finished fixtures the
    CSV doesn't have yet (FPL's score and xG only). Matches of clubs FPL doesn't know are
    skipped."""
    ids_by_name = {name: club for club, name in clubs.items()}
    fpl_xg = _fixture_xg(fixtures, club_xg)
    finished = {(f.home_club_id, f.away_club_id): f for f in fixtures if f.finished}
    evidence: list[MatchEvidence] = []
    seen: set[tuple[int, int]] = set()
    unknown = 0
    for match in matches:
        home, away = club_id_of(match.home, ids_by_name), club_id_of(match.away, ids_by_name)
        if home is None or away is None:
            unknown += 1
            continue
        fixture = finished.get((home, away))
        seen.add((home, away))
        evidence.append(
            MatchEvidence(
                home_club_id=home,
                away_club_id=away,
                played_at=match.kickoff,
                goals=match.goals,
                closing_odds=match.closing_odds,
                closing_over_under=match.closing_over_under,
                match_xg=match.match_xg,
                fpl_xg=fpl_xg.get(fixture.id) if fixture else None,
            )
        )
    if unknown:
        log.info("football-data: %d matches of clubs FPL doesn't know skipped", unknown)
    for pair, fixture in sorted(finished.items()):
        if pair in seen or fixture.kickoff is None:
            continue
        home_score, away_score = fixture.home_score, fixture.away_score
        score = None if home_score is None or away_score is None else (home_score, away_score)
        evidence.append(
            MatchEvidence(
                home_club_id=fixture.home_club_id,
                away_club_id=fixture.away_club_id,
                played_at=fixture.kickoff,
                goals=score,
                fpl_xg=fpl_xg.get(fixture.id),
            )
        )
    return evidence


def _fixture_xg(
    fixtures: Sequence[FixtureInfo], club_xg: Mapping[tuple[int, int], float]
) -> dict[int, tuple[float, float]]:
    """FPL xG per finished fixture, from per-Gameweek club sums. A club with two fixtures in a
    Gameweek (a double) can't be split between them, so those fixtures get none."""
    played = Counter(
        (f.gameweek, club)
        for f in fixtures
        if f.gameweek is not None
        for club in (f.home_club_id, f.away_club_id)
    )
    xg: dict[int, tuple[float, float]] = {}
    for f in fixtures:
        if not f.finished or f.gameweek is None:
            continue
        home, away = (f.gameweek, f.home_club_id), (f.gameweek, f.away_club_id)
        if played[home] == 1 and played[away] == 1 and home in club_xg and away in club_xg:
            xg[f.id] = (club_xg[home], club_xg[away])
    return xg
