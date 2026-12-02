"""The regex Scout (spec 43, "Scout overrides"; ticket 54): FPL's templated news text, read into
Scout overrides on a Footballer's availability. A pure function of the snapshot.

Each override is the share of his usual start probability a Gameweek leaves him, replacing the
model's own reading of FPL's status and chance of playing:

- ``<injury> - N% chance of playing``: N% in the next Gameweek. Later ones are left to the model.
- ``<injury> - Unknown return date``: out for the whole horizon.
- ``<injury> - Expected back D Mon``: out until the date; the first Gameweek back counts
  ``XpSettings.scout_first_back_availability``, later ones fully.
- ``Suspended until D Mon``: out until the date, fully available from then.
- A loan or departure (status ``u`` or ``n``): out for the whole horizon.

For a date, a Gameweek's value is the share of the club's matches in it on or after the date (UK),
so a double Gameweek can be half missed. Any other wording is returned as a leftover, untouched.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date

from fplbot.clock import UK_ZONE
from fplbot.prediction.settings import DEFAULT_SETTINGS, XpSettings
from fplbot.prediction.snapshot import FixtureIn, FootballerIn, Override, Snapshot
from fplbot.prediction.xp_model import horizon, upcoming_by_club

_DATE = r"(?P<day>\d{1,2}) (?P<month>[A-Z][a-z]{2})"
_CHANCE = re.compile(r".+ - (?P<percent>\d{1,3})% chance of playing")
_UNKNOWN_RETURN = re.compile(r".+ - Unknown return date")
_EXPECTED_BACK = re.compile(rf".+ - Expected back {_DATE}")
_SUSPENDED = re.compile(rf"Suspended until {_DATE}")
_GONE = re.compile(
    r"(?:has joined .+ (?:permanently|on loan(?: for the rest of the season)?)"
    r"|has departed the club\b.*"
    r"|has returned to (?!(?:full )?(?:training|fitness)\b).+?)\.?",
    re.IGNORECASE,
)
_GONE_STATUSES = frozenset({"u", "n"})  # left the club, or on loan
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Leftover:
    """News the regex could not read (ticket 56 asks Claude about these)."""

    footballer_id: int
    status: str
    news: str


@dataclass(frozen=True)
class ScoutReading:
    overrides: tuple[Override, ...]  # one per Footballer and Gameweek
    leftovers: tuple[Leftover, ...]


def read_news(snapshot: Snapshot, settings: XpSettings = DEFAULT_SETTINGS) -> ScoutReading:
    """Every Footballer's news in ``snapshot``, read for the Gameweeks it predicts."""
    gameweeks = horizon(snapshot, settings)
    by_club = upcoming_by_club(snapshot.fixtures, gameweeks)
    overrides: list[Override] = []
    leftovers: list[Leftover] = []
    for footballer in snapshot.footballers:
        news = footballer.news.strip()
        if not news or not gameweeks:
            continue
        fixtures = by_club.get(footballer.club_id, [])
        shares = _availability(footballer, news, snapshot.season, gameweeks, fixtures, settings)
        if shares is None:
            leftovers.append(Leftover(footballer.id, footballer.status, news))
            continue
        overrides.extend(
            Override(footballer.id, gameweek, availability=share)
            for gameweek, share in shares.items()
        )
    return ScoutReading(tuple(overrides), tuple(leftovers))


def _availability(
    footballer: FootballerIn,
    news: str,
    season: str,
    gameweeks: Sequence[int],
    fixtures: Sequence[FixtureIn],
    settings: XpSettings,
) -> dict[int, float] | None:
    """``{gameweek: availability}`` as ``news`` says; ``None`` if the wording is unknown."""
    if match := _CHANCE.fullmatch(news):
        return {gameweeks[0]: min(100, int(match["percent"])) / 100}
    gone = footballer.status in _GONE_STATUSES and _GONE.fullmatch(news)
    if gone or _UNKNOWN_RETURN.fullmatch(news):
        return dict.fromkeys(gameweeks, 0.0)
    if match := _SUSPENDED.fullmatch(news):
        first_back = 1.0
    elif match := _EXPECTED_BACK.fullmatch(news):
        first_back = settings.scout_first_back_availability
    else:
        return None
    back = _date_in(season, int(match["day"]), match["month"])
    return None if back is None else dict(_from(back, fixtures, first_back))


def _date_in(season: str, day: int, month: str) -> date | None:
    """``day month`` in ``season`` ("2026-27"): July on in its first year, else its second."""
    if month not in _MONTHS:
        return None
    number = _MONTHS.index(month) + 1
    first_year = int(season[:4])
    try:
        return date(first_year if number >= 7 else first_year + 1, number, day)
    except ValueError:
        return None


def _from(
    back: date, fixtures: Sequence[FixtureIn], first_back: float
) -> Iterator[tuple[int, float]]:
    """Per Gameweek with a dated match, the share of its matches on or after ``back``, times
    ``first_back`` in the first Gameweek that has one."""
    returned = False
    for gameweek in sorted({f.gameweek for f in fixtures}):
        days = [
            f.kickoff.astimezone(UK_ZONE).date()
            for f in fixtures
            if f.gameweek == gameweek and f.kickoff is not None
        ]
        if not days:
            continue
        share = sum(day >= back for day in days) / len(days)
        if share and not returned:
            returned = True
            share *= first_back
        yield gameweek, share
