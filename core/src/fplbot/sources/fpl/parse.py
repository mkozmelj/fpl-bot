"""Endpoint parsing: FPL's JSON to the types in ``data.py``. One public ``*_in`` function per
endpoint; each raises ``FplBadData`` on a body of the wrong shape and ignores fields it does not
need. Fields FPL leaves out are ``None``, never 0."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from fplbot.sources.fpl.client import FplBadData
from fplbot.sources.fpl.data import (
    STANDINGS_PAGE_SIZE,
    FplClub,
    FplEntry,
    FplFixture,
    FplFootballer,
    FplGameweek,
    FplH2hMatch,
    FplHistory,
    FplHistoryGameweek,
    FplLeague,
    FplLiveFootballer,
    FplPastSeason,
    FplPick,
    FplPicks,
    FplReference,
    FplStanding,
    FplStandings,
    LeagueKind,
    Position,
)


def reference_in(bootstrap: dict[str, Any]) -> FplReference:
    """The one parser of ``bootstrap-static``'s Gameweeks, clubs and Footballers."""
    return _parsed(_reference, bootstrap)


def entry_in(data: Any) -> FplEntry:
    """``entry/{id}/``."""
    return _parsed(_entry, data)


def fixtures_in(data: Any) -> tuple[FplFixture, ...]:
    """``fixtures/``."""
    return _parsed(_fixtures, data)


def history_in(data: Any) -> FplHistory:
    """``entry/{id}/history/``."""
    return _parsed(_history, data)


def picks_in(gameweek: int, data: Any) -> FplPicks:
    """``entry/{id}/event/{gw}/picks/``."""
    return _parsed(lambda d: _picks(gameweek, d), data)


def live_in(data: Any) -> tuple[FplLiveFootballer, ...]:
    """``event/{gw}/live/``."""
    return _parsed(_live, data)


def standings_in(page: int, data: Any) -> FplStandings:
    """``leagues-{kind}/{id}/standings/`` (page ``page``)."""
    return _parsed(lambda d: _standings(page, d), data)


def h2h_matches_in(data: Any) -> tuple[FplH2hMatch, ...]:
    """``leagues-h2h-matches/league/{id}/``."""
    return _parsed(_h2h_matches, data)


def history_past_in(data: Any) -> tuple[FplPastSeason, ...]:
    """``element-summary/{id}/``: only its ``history_past`` (earlier seasons' totals)."""
    return _parsed(_history_past, data)


def _parsed[T](parse: Callable[[Any], T], data: Any) -> T:
    try:
        return parse(data)
    except ValueError, KeyError, TypeError, AttributeError:
        raise FplBadData(200) from None


def _when(value: Any) -> datetime:
    return datetime.fromisoformat(str(value))


def _optional_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


# FPL's league_type: "x" is a private league; "s" a system one (Overall, countries, clubs...).
_PRIVATE = "x"


def _entry(data: dict[str, Any]) -> FplEntry:
    leagues: dict[str, list[dict[str, Any]]] = data.get("leagues") or {}
    mini_leagues = tuple(
        FplLeague(
            int(league["id"]), kind, str(league["name"]), _optional_int(league.get("entry_rank"))
        )
        for kind in LeagueKind
        for league in leagues.get(kind) or []
        if league.get("league_type") == _PRIVATE
    )
    rank = data.get("summary_overall_rank")
    return FplEntry(
        id=int(data["id"]),
        team_name=str(data["name"]),
        manager_first_name=str(data.get("player_first_name") or ""),
        manager_last_name=str(data.get("player_last_name") or ""),
        overall_rank=int(rank) if rank else None,
        mini_leagues=mini_leagues,
    )


# --- Reference data, history and picks -----------------------------------------------------

_POSITIONS: dict[int, Position] = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}


def _reference(data: dict[str, Any]) -> FplReference:
    club_names = {int(team["id"]): str(team["short_name"]) for team in data["teams"]}
    return FplReference(
        gameweeks=tuple(
            FplGameweek(
                id=int(event["id"]),
                deadline=_when(event["deadline_time"]),
                finished=bool(event.get("finished")),
                data_checked=bool(event.get("data_checked")),
                most_captained=None
                if event.get("most_captained") is None
                else int(event["most_captained"]),
            )
            for event in data["events"]
        ),
        clubs=tuple(
            FplClub(int(team["id"]), str(team["name"]), str(team["short_name"]))
            for team in data["teams"]
        ),
        footballers=tuple(
            FplFootballer(
                id=int(element["id"]),
                web_name=str(element["web_name"]),
                first_name=str(element.get("first_name") or ""),
                second_name=str(element.get("second_name") or ""),
                club_id=int(element["team"]),
                club=club_names.get(int(element["team"]), "?"),
                position=_POSITIONS[int(element["element_type"])],
                now_cost=int(element["now_cost"]),
                code=_optional_int(element.get("code")),
                status=str(element.get("status") or "a"),
                chance_of_playing_this_round=_optional_int(
                    element.get("chance_of_playing_this_round")
                ),
                chance_of_playing_next_round=_optional_int(
                    element.get("chance_of_playing_next_round")
                ),
                ep_next=_optional_float(element.get("ep_next")),
                penalties_order=_optional_int(element.get("penalties_order")),
                direct_freekicks_order=_optional_int(element.get("direct_freekicks_order")),
                corners_and_indirect_freekicks_order=_optional_int(
                    element.get("corners_and_indirect_freekicks_order")
                ),
                news=str(element.get("news") or ""),
                scout_news_link=str(element.get("scout_news_link") or "") or None,
            )
            for element in data["elements"]
        ),
    )


def _fixtures(data: list[dict[str, Any]]) -> tuple[FplFixture, ...]:
    return tuple(
        FplFixture(
            id=int(fixture["id"]),
            gameweek=_optional_int(fixture.get("event")),
            kickoff=_when(fixture["kickoff_time"]) if fixture.get("kickoff_time") else None,
            home_club_id=int(fixture["team_h"]),
            away_club_id=int(fixture["team_a"]),
            home_difficulty=_optional_int(fixture.get("team_h_difficulty")),
            away_difficulty=_optional_int(fixture.get("team_a_difficulty")),
            home_score=_optional_int(fixture.get("team_h_score")),
            away_score=_optional_int(fixture.get("team_a_score")),
            finished=bool(fixture.get("finished")),
        )
        for fixture in data
    )


def _history(data: dict[str, Any]) -> FplHistory:
    played: list[dict[str, Any]] = data.get("chips") or []
    chips = {int(chip["event"]): str(chip["name"]) for chip in played}
    return FplHistory(
        tuple(
            FplHistoryGameweek(
                gameweek=int(row["event"]),
                points=int(row["points"]),
                total_points=int(row["total_points"]),
                rank=_optional_int(row.get("rank")),
                overall_rank=_optional_int(row.get("overall_rank")),
                bank=int(row["bank"]),
                value=int(row["value"]),
                transfers=int(row["event_transfers"]),
                transfers_cost=int(row["event_transfers_cost"]),
                points_on_bench=int(row["points_on_bench"]),
                chip=chips.get(int(row["event"])),
            )
            for row in data["current"]
        )
    )


def _picks(gameweek: int, data: dict[str, Any]) -> FplPicks:
    chip = data.get("active_chip")
    return FplPicks(
        gameweek=gameweek,
        active_chip=str(chip) if chip else None,
        picks=tuple(
            FplPick(
                footballer_id=int(pick["element"]),
                slot=int(pick["position"]),
                multiplier=int(pick["multiplier"]),
                is_captain=bool(pick["is_captain"]),
                is_vice_captain=bool(pick["is_vice_captain"]),
            )
            for pick in data["picks"]
        ),
    )


# --- Mini-league standings and head-to-head matches (ticket 32) ----------------------------


def _standings(page: int, data: dict[str, Any]) -> FplStandings:
    table: dict[str, Any] = data["standings"]
    results: list[dict[str, Any]] = table["results"]
    first = (page - 1) * STANDINGS_PAGE_SIZE
    return FplStandings(
        league_name=str(data["league"]["name"]),
        page=page,
        has_next=bool(table.get("has_next")),
        rows=tuple(
            FplStanding(
                position=first + index + 1,
                entry_id=int(row["entry"]),
                team_name=str(row["entry_name"]),
                rank=int(row["rank"]),
                last_rank=int(row["last_rank"]) if row.get("last_rank") else None,
                points=int(row["total"]),
            )
            for index, row in enumerate(results)
        ),
    )


def _h2h_matches(data: dict[str, Any]) -> tuple[FplH2hMatch, ...]:
    results: list[dict[str, Any]] = data["results"]
    return tuple(
        FplH2hMatch(
            entry_1=_optional_int(match.get("entry_1_entry")),
            entry_1_name=str(match.get("entry_1_name") or ""),
            entry_2=_optional_int(match.get("entry_2_entry")),
            entry_2_name=str(match.get("entry_2_name") or ""),
        )
        for match in results
    )


# --- Per-Gameweek Footballer stats (ticket 33) ----------------------------------------------


def _live(data: dict[str, Any]) -> tuple[FplLiveFootballer, ...]:
    elements: list[dict[str, Any]] = data["elements"]
    footballers: list[FplLiveFootballer] = []
    for element in elements:
        stats: dict[str, Any] = element["stats"]
        footballers.append(
            FplLiveFootballer(
                footballer_id=int(element["id"]),
                total_points=int(stats["total_points"]),
                minutes=int(stats["minutes"]),
                starts=_optional_int(stats.get("starts")),
                goals_scored=_optional_int(stats.get("goals_scored")),
                assists=_optional_int(stats.get("assists")),
                clean_sheets=_optional_int(stats.get("clean_sheets")),
                goals_conceded=_optional_int(stats.get("goals_conceded")),
                saves=_optional_int(stats.get("saves")),
                bonus=_optional_int(stats.get("bonus")),
                bps=_optional_int(stats.get("bps")),
                expected_goals=_optional_float(stats.get("expected_goals")),
                expected_assists=_optional_float(stats.get("expected_assists")),
                expected_goals_conceded=_optional_float(stats.get("expected_goals_conceded")),
                defensive_contribution=_optional_int(stats.get("defensive_contribution")),
                yellow_cards=_optional_int(stats.get("yellow_cards")),
                red_cards=_optional_int(stats.get("red_cards")),
                own_goals=_optional_int(stats.get("own_goals")),
                penalties_missed=_optional_int(stats.get("penalties_missed")),
                penalties_saved=_optional_int(stats.get("penalties_saved")),
            )
        )
    return tuple(footballers)


# --- Prior-season totals (ticket 45) ---------------------------------------------------------


def _history_past(data: dict[str, Any]) -> tuple[FplPastSeason, ...]:
    rows: list[dict[str, Any]] = data.get("history_past") or []
    return tuple(
        FplPastSeason(
            season=str(row["season_name"]).replace("/", "-"),
            code=_optional_int(row.get("element_code")),
            total_points=_optional_int(row.get("total_points")),
            minutes=_optional_int(row.get("minutes")),
            starts=_optional_int(row.get("starts")),
            goals_scored=_optional_int(row.get("goals_scored")),
            assists=_optional_int(row.get("assists")),
            clean_sheets=_optional_int(row.get("clean_sheets")),
            goals_conceded=_optional_int(row.get("goals_conceded")),
            saves=_optional_int(row.get("saves")),
            bonus=_optional_int(row.get("bonus")),
            bps=_optional_int(row.get("bps")),
            expected_goals=_optional_float(row.get("expected_goals")),
            expected_assists=_optional_float(row.get("expected_assists")),
            expected_goals_conceded=_optional_float(row.get("expected_goals_conceded")),
            defensive_contribution=_optional_int(row.get("defensive_contribution")),
            yellow_cards=_optional_int(row.get("yellow_cards")),
            red_cards=_optional_int(row.get("red_cards")),
            own_goals=_optional_int(row.get("own_goals")),
            penalties_missed=_optional_int(row.get("penalties_missed")),
            penalties_saved=_optional_int(row.get("penalties_saved")),
        )
        for row in rows
    )
