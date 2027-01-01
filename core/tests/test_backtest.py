"""The backtest (spec 43, ticket 48): `python -m fplbot backtest` on a tiny synthetic season in
its cache, with no network and no secrets, and the walk-forward's no-leakage guarantee.
"""

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from fplbot.__main__ import main
from fplbot.backtest import cli as backtest_cli
from fplbot.backtest.evaluate import Buckets, Score, buckets, picks, recorded_ep_next_check, score
from fplbot.backtest.season import HistoryRow, Season, SeasonView, load_season
from fplbot.backtest.walk import Forecast, walk_forward
from fplbot.prediction.snapshot import FixtureIn, GameweekStatsIn
from tests.backtest_season import write_season

SEASONS = ("2024-25", "2025-26")


def _no_ep_next_in_gameweek_4(row: dict[str, object]) -> None:
    """vaastav's 2025/26 history has ``xP`` 0.0 for every Footballer in most Gameweeks."""
    if str(row["GW"]) == "4" and str(row["kickoff_time"]).startswith("2025"):
        row["xP"] = "0.0"


@pytest.fixture(scope="module")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("backtest-cache")
    for n, season in enumerate(SEASONS):
        write_season(path, season, seed=n, alter_history=_no_ep_next_in_gameweek_4)
    return path


@pytest.fixture(scope="module")
def report(cache: Path, tmp_path_factory: pytest.TempPathFactory) -> str:
    out = tmp_path_factory.mktemp("report") / "report.md"
    with pytest.MonkeyPatch.context() as env:
        for name in ("TELEGRAM_BOT_TOKEN", "DATABASE_URL", "OWNER_TELEGRAM_ID"):
            env.delenv(name, raising=False)  # the run needs no secrets or config
        code = main(["backtest", "--cache-dir", str(cache), "--report", str(out), "--offline"])
    assert code == 0
    return out.read_text()


def test_report_states_the_bar_for_each_season(report: str) -> None:
    bar_lines = [line for line in report.splitlines() if line.startswith("- **20")]
    assert len(bar_lines) == 2
    assert bar_lines[0].startswith("- **2024/25 (tuning season): bar ")
    assert bar_lines[1].startswith("- **2025/26 (check season): bar ")
    for line in bar_lines:
        assert ("bar met**" in line) != ("bar not met**" in line)
    assert "beat `ep_next` on both MAE and rank correlation" in report


def test_report_says_the_fixture_list_is_the_final_one(report: str) -> None:
    assert "a deadline's forecast sees later postponements" in report


def test_deadlines_without_ep_next_are_left_out_of_the_scores(report: str) -> None:
    tuning, check = report.split("## 2024/25 (tuning season)")[1].split("## 2025/26")
    # A deadline reads the ``ep_next`` recorded for the Gameweek before: Gameweek 1 has none,
    # and Gameweek 5 follows the one the history failed to record.
    assert (
        "10 deadlines walked forward; 9 scored. Left out, as the history has no `ep_next` "
        "public before them: Gameweek 1." in tuning
    )
    assert (
        "10 deadlines walked forward; 8 scored. Left out, as the history has no `ep_next` "
        "public before them: Gameweeks 1, 5." in check
    )


def test_report_scores_every_predictor_at_the_next_gameweek_and_each_horizon(report: str) -> None:
    lines = report.splitlines()
    assert report.count("### Next Gameweek") == 2
    assert (
        "| Predictor | MAE | Rank correlation | Scored | MAE, 0-2 points | MAE, 3+ points |"
        in lines
    )
    predictors = ("Core", "Baseline", "Core and Baseline, 50/50", "`ep_next`", "Last-5 average")
    for predictor in predictors:
        assert sum(line.startswith(f"| {predictor} | ") for line in lines) == 2
        for horizon in (3, 8):
            assert sum(line.startswith(f"| {horizon} | {predictor} | ") for line in lines) == 2
        # 1 and 5 Gameweeks are also the Picks table's rows (5 is in both tables)
        assert sum(line.startswith(f"| 1 | {predictor} | ") for line in lines) == 2
        assert sum(line.startswith(f"| 5 | {predictor} | ") for line in lines) == 4


def test_report_scores_each_predictors_top_picks(report: str) -> None:
    assert report.count("### Picks") == 2
    assert (
        "| Gameweeks | Predictor | Top 30, mean points | Rank correlation, top 150 | Deadlines |"
        in report.splitlines()
    )
    assert "the Core model's top 30 outscored the Baseline's at " in report


def test_top_picks_are_scored_whether_or_not_they_played() -> None:
    kickoff = datetime(2025, 8, 16, 14, tzinfo=UTC)
    ids = range(1, 41)
    season = Season(
        season="2025-26",
        last_gameweek=1,
        clubs={1: "Northbridge", 2: "Eastvale"},
        positions=dict.fromkeys(ids, "MID"),
        fixtures=(FixtureIn(1, 1, home_club_id=1, away_club_id=2, kickoff=kickoff),),
        history=tuple(
            HistoryRow(
                f,
                1,
                club_id=1,
                ep_next=None,
                # Footballers 1 to 10 didn't play; the rest scored their own number
                stats=GameweekStatsIn(f, 1, total_points=0 if f <= 10 else f, minutes=90),
            )
            for f in ids
        ),
        matches=(),
        priors={},
    )
    forecast = Forecast(
        gameweek=1,
        gameweeks=(1,),
        # One rates the 30 who scored highest, the other the 30 lowest-numbered
        points={
            "Core": {f: (float(f),) for f in ids},
            "Baseline": {f: (float(-f),) for f in ids},
        },
        start_probability={},
    )

    core = picks(season, [forecast], "Core", 1)
    baseline = picks(season, [forecast], "Baseline", 1)

    assert core is not None
    assert baseline is not None
    assert core.top_points == sum(range(11, 41)) / 30
    assert baseline.top_points == sum(range(11, 31)) / 30  # ten of its picks scored nothing
    assert core.per_deadline == (core.top_points,)
    assert picks(season, [forecast], "Core", 5) is None  # no complete 5-Gameweek window


def test_the_look_ahead_check_shows_an_ep_next_recorded_after_its_gameweek(
    tmp_path: Path,
) -> None:
    def record_after_the_gameweek(row: dict[str, object]) -> None:
        row["xP"] = f"{float(str(row['xP'])) + 2 * int(str(row['total_points'])):.1f}"

    write_season(tmp_path / "before", "2025-26")
    write_season(tmp_path / "after", "2025-26", alter_history=record_after_the_gameweek)

    before = recorded_ep_next_check(load_season(tmp_path / "before", "2025-26"))
    after = recorded_ep_next_check(load_season(tmp_path / "after", "2025-26"))

    assert before.rows == after.rows > 0
    assert before.same_gameweek is not None
    assert after.same_gameweek is not None
    assert after.next_gameweek is not None
    assert after.same_gameweek > before.same_gameweek
    assert after.same_gameweek > after.next_gameweek + 0.2


def test_report_shows_the_captain_and_bench_settings_around_their_defaults(report: str) -> None:
    section = report.split("## Captain and bench settings, 2024/25 (tuning season)")[1]
    section = section.split("\n## ")[0]
    for setting, default, neighbours in (
        ("tie_band", "0.30", ("0.20", "0.40")),
        ("vice_start_probability_floor", "0.85", ("0.80", "0.90")),
        ("blank_start_probability", "0.50", ("0.40", "0.60")),
        ("differential_allowance", "0.10", ("0.05", "0.15")),
        ("sigma_prior", "15.00", ("12.50", "17.50")),
    ):
        table = section.split(f"| `{setting}` |")[1].split("\n\n")[0]
        assert f"| **{default}** |" in table
        for value in neighbours:
            assert f"| {value} |" in table


def test_scores_count_only_footballers_who_appeared() -> None:
    kickoff = datetime(2025, 8, 16, 14, tzinfo=UTC)

    def played(footballer_id: int, points: int, minutes: int) -> HistoryRow:
        stats = GameweekStatsIn(footballer_id, 1, total_points=points, minutes=minutes)
        return HistoryRow(footballer_id, 1, club_id=1, ep_next=None, stats=stats)

    season = Season(
        season="2025-26",
        last_gameweek=1,
        clubs={1: "Northbridge", 2: "Eastvale"},
        positions={1: "MID", 2: "MID", 3: "MID", 4: "MID"},
        fixtures=(FixtureIn(1, 1, home_club_id=1, away_club_id=2, kickoff=kickoff),),
        history=(played(1, 2, 90), played(2, 6, 90), played(3, 0, 0), played(4, 5, 30)),
        matches=(),
        priors={},
    )
    forecast = Forecast(
        gameweek=1,
        gameweeks=(1,),
        points={"Core": {1: (1.0,), 2: (4.0,), 3: (5.0,), 4: (7.0,)}},
        start_probability={},
    )

    scored = score(season, [forecast], "Core", 1)

    # Footballer 3 never came on. Errors 1, 2 and 2; predicted ranks 1-2-3, actual 1-3-2.
    assert scored == Score(mae=5 / 3, rank_correlation=0.5, scored=3, deadlines=1)
    assert buckets(season, [forecast], "Core") == Buckets(
        low_mae=1.0, low_count=1, high_mae=2.0, high_count=2
    )
    assert score(season, [forecast], "Core", 3) is None  # no complete 3-Gameweek window


class RecordingRatings:
    """A team-ratings fit that remembers what it was shown and rates nothing."""

    description = "recording"

    def __init__(self) -> None:
        self.seen: list[SeasonView] = []

    def rate(self, view: SeasonView) -> tuple[FixtureIn, ...]:
        self.seen.append(view)
        return view.fixtures


def test_no_data_after_a_deadline_reaches_that_gameweeks_forecast(tmp_path: Path) -> None:
    gameweek = 6  # a double Gameweek for clubs 1 and 2
    write_season(tmp_path / "real", "2025-26")
    real = load_season(tmp_path / "real", "2025-26")
    deadline = real.deadline(gameweek)

    def rewrite_the_future(row: dict[str, object]) -> None:
        gw = int(str(row["GW"]))
        if gw >= gameweek:  # outcomes from the deadline on
            row.update(
                total_points=15,
                minutes=1,
                starts=0,
                goals_scored=2,
                assists=2,
                expected_goals="1.90",
                expected_assists="1.10",
                bonus=3,
                saves=9,
                yellow_cards=1,
                defensive_contribution=20,
            )
        if gw >= gameweek:  # the history's xP for a Gameweek was recorded after its deadline
            row["xP"] = "12.5"

    def rewrite_late_results(row: dict[str, object]) -> None:
        kickoff = datetime.strptime(f"{row['Date']} {row['Time']}", "%d/%m/%Y %H:%M")
        if kickoff.replace(tzinfo=ZoneInfo("Europe/London")) >= deadline:
            row.update(FTHG=6, FTAG=5, PSCH="1.01")

    write_season(
        tmp_path / "rewritten",
        "2025-26",
        alter_history=rewrite_the_future,
        alter_results=rewrite_late_results,
    )
    rewritten = load_season(tmp_path / "rewritten", "2025-26")
    seen_real, seen_rewritten = RecordingRatings(), RecordingRatings()

    before = walk_forward(real, seen_real, gameweeks=[gameweek])
    after = walk_forward(rewritten, seen_rewritten, gameweeks=[gameweek])

    assert before == after
    assert seen_real.seen == seen_rewritten.seen
    # The same with ticket 46's team-strength fit, which the real run uses.
    assert walk_forward(real, gameweeks=[gameweek]) == walk_forward(rewritten, gameweeks=[gameweek])
    assert seen_real.seen[0].matches  # the fit saw results, all over by the deadline
    assert all(m.kickoff < deadline for m in seen_real.seen[0].matches)
    # The control: the next deadline sees the rewritten Gameweek, so the walk can tell.
    assert walk_forward(real, gameweeks=[gameweek + 1]) != walk_forward(
        rewritten, gameweeks=[gameweek + 1]
    )


def test_an_offline_run_names_the_files_the_cache_lacks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["backtest", "--cache-dir", str(tmp_path), "--offline"])

    assert code == 2
    missing = capsys.readouterr().err
    assert str(tmp_path / "vaastav" / "2024-25" / "gws" / "merged_gw.csv") in missing
    assert str(tmp_path / "vaastav" / "2023-24" / "players_raw.csv") in missing
    assert str(tmp_path / "football-data" / "2526" / "E0.csv") in missing
    assert not (tmp_path / "report.md").exists()


def test_a_run_downloads_only_what_the_cache_lacks(tmp_path: Path, cache: Path) -> None:
    fetched: list[str] = []

    def fetch(url: str) -> bytes:  # serves the synthetic seasons instead of the network
        fetched.append(url)
        if "football-data" in url:
            code = url.split("/")[-2]
            return (cache / "football-data" / code / "E0.csv").read_bytes()
        return (cache / "vaastav" / url.split("/data/")[1]).read_bytes()

    out = tmp_path / "cache"
    assert backtest_cli.main(["--cache-dir", str(out)], fetch=fetch) == 0
    assert len(fetched) == 11  # 4 vaastav files a season, 2023-24's players, 2 results files
    assert (
        "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data/"
        "2024-25/gws/merged_gw.csv"
    ) in fetched
    assert "https://football-data.co.uk/mmz4281/2526/E0.csv" in fetched
    assert (
        "bar met**" in (out / "report.md").read_text()
        or "bar not met**" in (out / "report.md").read_text()
    )

    fetched.clear()
    assert backtest_cli.main(["--cache-dir", str(out)], fetch=fetch) == 0
    assert fetched == []
