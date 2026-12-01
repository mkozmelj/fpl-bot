"""The Baseline (spec 43): FPL's ``ep_next`` rescaled, blended with a last-5 average, in the same
table shape as the Core model. Always computed; it is the fallback for advice and the reference
the Core model must beat. Needs only FPL fields: points, minutes, news and ``ep_next``.

Per fixture, before news and overrides:

    value = w * scale * ep_next / (FPL's chance of playing) / (fixtures next Gameweek)
            + (1 - w) * average points over the last 5 finished Gameweeks

(either term alone when the other is missing). ``ep_next`` already allows for FPL's news, so that
is divided out once and news is applied once for both terms, together with any Scout overrides:
the value is scaled by the final start probability over the Footballer's usual one, and by the
final minutes if started over his usual ones (capped at 1). Start probability and xMins come
from the same minutes model as the Core.
"""

from collections import Counter
from collections.abc import Sequence

from fplbot.prediction.minutes import Minutes, MinutesModel, availability
from fplbot.prediction.settings import DEFAULT_SETTINGS, XpSettings
from fplbot.prediction.snapshot import FootballerIn, Override, Snapshot
from fplbot.prediction.xp_model import horizon, upcoming_by_club
from fplbot.prediction.xp_table import FixtureXp, XpTable, assemble


def baseline_xp(
    snapshot: Snapshot,
    overrides: Sequence[Override],
    settings: XpSettings = DEFAULT_SETTINGS,
) -> XpTable:
    gameweeks = horizon(snapshot, settings)
    minutes = MinutesModel(snapshot, overrides, settings)
    by_club = upcoming_by_club(snapshot.fixtures, gameweeks)
    recent = _recent_average(snapshot, settings)
    rows: list[FixtureXp] = []
    for footballer in snapshot.footballers:
        fixtures = by_club.get(footballer.club_id, [])
        next_count = sum(1 for f in fixtures if f.gameweek == snapshot.next_gameweek)
        value = _value(footballer, recent.get(footballer.id), max(1, next_count), settings)
        for fixture in fixtures:
            played = minutes.minutes(footballer, fixture)
            rows.append(
                FixtureXp(
                    footballer_id=footballer.id,
                    gameweek=fixture.gameweek,
                    fixture_id=fixture.id,
                    start_probability=played.start_probability,
                    xmins=played.xmins,
                    xp=value * _change(played),
                    components=None,
                )
            )
    return assemble(
        "baseline", gameweeks, (f.id for f in snapshot.footballers), rows, settings.decay
    )


def _recent_average(snapshot: Snapshot, settings: XpSettings) -> dict[int, float]:
    """Average points over the last finished Gameweeks (up to 5); no row counts as 0."""
    first = max(1, snapshot.next_gameweek - settings.baseline_recent_gameweeks)
    window = range(first, snapshot.next_gameweek)
    if not window:
        return {}
    totals: Counter[int] = Counter()
    for row in snapshot.stats:
        if row.gameweek in window:
            totals[row.footballer_id] += row.total_points
    return {f.id: totals[f.id] / len(window) for f in snapshot.footballers}


def _value(
    footballer: FootballerIn, recent: float | None, next_fixtures: int, s: XpSettings
) -> float:
    chance = availability(footballer, 0, s)
    from_ep_next = (
        s.baseline_ep_next_scale * footballer.ep_next / chance / next_fixtures
        if footballer.ep_next is not None and chance > 0
        else None
    )
    if from_ep_next is None:
        return recent or 0.0
    if recent is None:
        return from_ep_next
    w = s.baseline_ep_next_weight
    return w * from_ep_next + (1 - w) * recent


def _change(played: Minutes) -> float:
    """How far news and overrides move him from his usual role."""
    usual = played.usual_start_probability
    start = played.start_probability / usual if usual > 0 else played.start_probability
    usual_minutes = played.usual_minutes_if_started
    minutes = min(1.0, played.minutes_if_started / usual_minutes) if usual_minutes > 0 else 1.0
    return start * minutes
