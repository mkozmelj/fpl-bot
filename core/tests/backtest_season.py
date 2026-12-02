"""A tiny synthetic season in the formats the backtest downloads (vaastav's per-Gameweek history
and a football-data.co.uk season CSV), written into a backtest cache at test time. Made-up clubs
and Footballers; nothing here is real data, and no CSV is committed.

Four clubs play each other in a 10-Gameweek season. Clubs 1 and 2 meet twice in Gameweek 6 (a
double) and have no match in Gameweek 7 (a blank). Footballer 99 is a mid-season signing, first
listed in Gameweek 5. Element 90 is an Assistant Manager (2024/25's ``AM`` position), which the
backtest ignores.
"""

import csv
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

GAMEWEEKS = 10
CLUBS = {1: "Northbridge", 2: "Eastvale", 3: "Southmoor", 4: "Westfield"}
ROLES = ("GKP", "DEF", "DEF", "MID", "MID", "FWD")
ELEMENT_TYPE = {"GKP": 1, "DEF": 2, "MID": 3, "FWD": 4, "AM": 5}
VAASTAV_POSITION = {"GKP": "GK", "DEF": "DEF", "MID": "MID", "FWD": "FWD", "AM": "AM"}
SIGNING = 99  # joins club 3 in Gameweek 5
MANAGER = 90


@dataclass(frozen=True)
class Footballer:
    id: int
    club_id: int
    position: str
    quality: float  # mean points per match when he plays
    regular: bool  # starts nearly every match


@dataclass(frozen=True)
class Fixture:
    id: int
    gameweek: int
    home: int
    away: int
    kickoff: datetime


def footballers() -> list[Footballer]:
    squad = [
        Footballer(
            id=club * 10 + i,
            club_id=club,
            position=role,
            quality=1.5 + 0.6 * i + 0.4 * club,
            regular=i != 5,  # the forward rotates
        )
        for club in CLUBS
        for i, role in enumerate(ROLES)
    ]
    return [*squad, Footballer(SIGNING, 3, "MID", 4.0, True)]


def fixtures(season_start: datetime) -> list[Fixture]:
    pairings = (((1, 2), (3, 4)), ((1, 3), (2, 4)), ((1, 4), (2, 3)))
    out: list[Fixture] = []
    for gw in range(1, GAMEWEEKS + 1):
        saturday = season_start + timedelta(days=7 * (gw - 1))
        pairs: Sequence[tuple[int, int]] = pairings[(gw - 1) % 3]
        if gw % 2 == 0:
            pairs = [(away, home) for home, away in pairs]
        if gw == 7:
            pairs = [(3, 4)]
        for n, (home, away) in enumerate(pairs):
            out.append(Fixture(gw * 10 + n, gw, home, away, saturday + timedelta(hours=2 * n)))
        if gw == 6:
            out.append(Fixture(gw * 10 + 5, gw, 2, 1, saturday + timedelta(days=3)))
    return out


def write_season(
    cache: Path,
    season: str,
    *,
    seed: int = 1,
    alter_history: Callable[[dict[str, object]], None] | None = None,
    alter_results: Callable[[dict[str, object]], None] | None = None,
) -> None:
    """Write ``season`` (e.g. "2024-25") into ``cache``, plus the previous season's
    ``players_raw.csv`` for priors (with other IDs, matched by ``code``) unless it is there.
    ``alter_history`` may change each merged_gw row and ``alter_results`` each football-data
    row before they are written."""
    rng = random.Random(f"{season}-{seed}")  # noqa: S311 (synthetic data, not security)
    start_year = int(season[:4])
    season_start = datetime(start_year, 8, 16, 14, 0, tzinfo=UTC)
    vaastav = cache / "vaastav" / season
    schedule = fixtures(season_start)
    people = footballers()
    rows: list[dict[str, object]] = []
    scores: dict[int, list[int]] = {f.id: [0, 0] for f in schedule}
    for fixture in schedule:
        for f in people:
            if f.club_id not in (fixture.home, fixture.away):
                continue
            if f.id == SIGNING and fixture.gameweek < 5:
                continue
            plays = rng.random() < (0.95 if f.regular else 0.4)
            minutes = (90 if rng.random() < 0.8 else 70) if plays else 0
            goals = int(plays and rng.random() < 0.1 * f.quality / 2)
            if goals:
                scores[fixture.id][0 if f.club_id == fixture.home else 1] += 1
            points = round(f.quality + rng.gauss(0, 1.5)) + 4 * goals if plays else 0
            row: dict[str, object] = {
                "name": f"Footballer {f.id}",
                "position": VAASTAV_POSITION[f.position],
                "team": CLUBS[f.club_id],
                "xP": f"{max(0.0, f.quality + rng.gauss(0, 1.0)):.1f}",
                "assists": int(plays and rng.random() < 0.1),
                "bonus": int(points > 6),
                "element": f.id,
                "expected_assists": f"{0.1 * plays:.2f}",
                "expected_goals": f"{0.05 * f.quality * plays:.2f}",
                "fixture": fixture.id,
                "goals_scored": goals,
                "kickoff_time": fixture.kickoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "minutes": minutes,
                "red_cards": 0,
                "round": fixture.gameweek,
                "saves": 3 if plays and f.position == "GKP" else 0,
                "starts": int(minutes >= 70),
                "total_points": points,
                "was_home": f.club_id == fixture.home,
                "yellow_cards": int(plays and rng.random() < 0.1),
                "GW": fixture.gameweek,
            }
            if season >= "2025-26":
                row["defensive_contribution"] = 8 if plays and f.position == "DEF" else 2
            rows.append(row)
        if fixture.home == 1 or fixture.away == 1:
            manager = dict(rows[-1])
            manager.update(
                element=MANAGER, position="AM", name="Manager", team=CLUBS[1], total_points=3
            )
            rows.append(manager)
    for row in rows:
        if alter_history is not None:
            alter_history(row)
    _write(vaastav / "gws" / "merged_gw.csv", rows)
    _write(
        vaastav / "teams.csv",
        [
            {"code": 100 + i, "id": i, "name": name, "short_name": name[:3]}
            for i, name in CLUBS.items()
        ],
    )
    _write(
        vaastav / "fixtures.csv",
        [
            {
                "code": 5000 + f.id,
                "event": f.gameweek,
                "finished": True,
                "id": f.id,
                "kickoff_time": f.kickoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "team_a": f.away,
                "team_a_score": scores[f.id][1],
                "team_h": f.home,
                "team_h_score": scores[f.id][0],
                "stats": "[{'identifier': 'goals_scored', 'a': [], 'h': []}]",
            }
            for f in schedule
        ],
    )
    _write(vaastav / "players_raw.csv", _players_raw(people, id_offset=0, rng=rng))
    previous = cache / "vaastav" / f"{start_year - 1}-{str(start_year)[2:]}" / "players_raw.csv"
    if not previous.exists():  # the previous season's own file, when also written, wins
        prior_people = [p for p in people if p.id != SIGNING]
        _write(previous, _players_raw(prior_people, id_offset=300, rng=rng))
    results: list[dict[str, object]] = [
        {
            "Div": "E0",
            "Date": (f.kickoff + timedelta(hours=1)).strftime("%d/%m/%Y"),
            "Time": (f.kickoff + timedelta(hours=1)).strftime("%H:%M"),
            "HomeTeam": CLUBS[f.home],
            "AwayTeam": CLUBS[f.away],
            "FTHG": scores[f.id][0],
            "FTAG": scores[f.id][1],
            "PSCH": "2.10",
            "PSCD": "3.40",
            "PSCA": "3.60",
        }
        for f in schedule
    ]
    for row in results:
        if alter_results is not None:
            alter_results(row)
    _write(cache / "football-data" / f"{season[2:4]}{season[5:7]}" / "E0.csv", results, bom=True)


def _players_raw(
    people: Iterable[Footballer], *, id_offset: int, rng: random.Random
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = [
        {
            "code": 1000 + p.id,
            "element_type": ELEMENT_TYPE[p.position],
            "id": p.id + id_offset,
            "team": p.club_id,
            "status": "a",
            "minutes": 3000 if p.regular else 900,
            "starts": 34 if p.regular else 8,
            "goals_scored": rng.randint(0, 8),
            "assists": rng.randint(0, 6),
            "expected_goals": f"{rng.uniform(0, 8):.2f}",
            "expected_assists": f"{rng.uniform(0, 6):.2f}",
            "saves": 90 if p.position == "GKP" else 0,
            "bonus": rng.randint(0, 15),
            "yellow_cards": rng.randint(0, 6),
            "red_cards": 0,
        }
        for p in people
    ]
    rows.append({**rows[0], "code": 9090, "element_type": 5, "id": MANAGER + id_offset})
    return rows


def _write(path: Path, rows: list[dict[str, object]], *, bom: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8-sig" if bom else "utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
