"""Table definitions. Every table has a ``season`` column (spec, Implementation Decisions).

Schema changes go through a new Alembic revision in ``fplbot/store/migrations/versions`` and must
be backward-compatible with the previous image (ADR 0003: expand, then contract).
"""

from datetime import date, datetime, time

from sqlalchemy import (
    REAL,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Member(Base):
    """An allow-listed private chat. ``id`` is the internal Member number: the only identifier
    that may appear in logs.

    ``status`` is ``joining`` until setup (team, Goal, timezone) is complete, then ``active``.
    Tables holding a Member's data reference ``members.id`` with ``ondelete="CASCADE"`` so that
    ``/leave`` (which deletes this row) hard-deletes them too.
    """

    __tablename__ = "members"

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), server_default="joining")
    # The linked FPL team. Only its ID and name are kept, never the manager's name.
    team_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    team_name: Mapped[str | None] = mapped_column(String(100))
    # "overall" or "league"; for "league" the chosen Mini-league ("classic" or "h2h").
    goal: Mapped[str | None] = mapped_column(String(16))
    league_id: Mapped[int | None] = mapped_column(BigInteger)
    league_kind: Mapped[str | None] = mapped_column(String(8))
    league_name: Mapped[str | None] = mapped_column(String(100))
    # IANA zone name, e.g. "Europe/London".
    timezone: Mapped[str | None] = mapped_column(String(64))
    # Price alert time in the Member's own timezone.
    alert_time: Mapped[time] = mapped_column(Time, server_default=text("'20:00'"))


class Invite(Base):
    """A single-use invite. Only the SHA-256 of the code is stored, never the code itself. Used
    invites are kept (not linked to the Member) so a code stays used after the Member leaves."""

    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Reference data (ticket 30): kept across seasons, keyed by (season, FPL id) ---
# Written from bootstrap-static and fixtures/ by ``store/reference.py``; never raw responses.


class Club(Base):
    __tablename__ = "clubs"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(50))
    short_name: Mapped[str] = mapped_column(String(8))


class Footballer(Base):
    __tablename__ = "footballers"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    web_name: Mapped[str] = mapped_column(String(50))
    first_name: Mapped[str] = mapped_column(String(100))
    second_name: Mapped[str] = mapped_column(String(100))
    club_id: Mapped[int] = mapped_column(Integer)
    position: Mapped[str] = mapped_column(String(3))  # GKP, DEF, MID or FWD
    now_cost: Mapped[int] = mapped_column(Integer)  # tenths of a million
    # FPL's stable Footballer code: the same across seasons, unlike ``id`` (ticket 45).
    code: Mapped[int | None] = mapped_column(Integer)


class Gameweek(Base):
    __tablename__ = "gameweeks"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished: Mapped[bool] = mapped_column(Boolean)
    data_checked: Mapped[bool] = mapped_column(Boolean)
    # FPL's most-captained Footballer, for the owner's captain report (ticket 58).
    most_captained: Mapped[int | None] = mapped_column(Integer)


class Fixture(Base):
    __tablename__ = "fixtures"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    gameweek: Mapped[int | None] = mapped_column(Integer)  # NULL while unscheduled
    kickoff: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    home_club_id: Mapped[int] = mapped_column(Integer)
    away_club_id: Mapped[int] = mapped_column(Integer)
    home_difficulty: Mapped[int | None] = mapped_column(Integer)
    away_difficulty: Mapped[int | None] = mapped_column(Integer)
    home_score: Mapped[int | None] = mapped_column(Integer)
    away_score: Mapped[int | None] = mapped_column(Integer)
    finished: Mapped[bool] = mapped_column(Boolean)


# --- A Member's season (ticket 30): deleted with the Member (``/leave``) ---


class MemberGameweek(Base):
    """One row of the Member's FPL history. Money in tenths of a million."""

    __tablename__ = "member_gameweeks"

    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    points: Mapped[int] = mapped_column(Integer)
    total_points: Mapped[int] = mapped_column(Integer)
    rank: Mapped[int | None] = mapped_column(Integer)
    overall_rank: Mapped[int | None] = mapped_column(Integer)
    bank: Mapped[int] = mapped_column(Integer)
    value: Mapped[int] = mapped_column(Integer)
    transfers: Mapped[int] = mapped_column(Integer)
    transfers_cost: Mapped[int] = mapped_column(Integer)
    points_on_bench: Mapped[int] = mapped_column(Integer)
    chip: Mapped[str | None] = mapped_column(String(16))


class MemberPick(Base):
    """One of the 15 picks of a Member's Squad at a Gameweek's deadline. ``slot`` 1-11 is the
    XI in formation order, 12-15 the bench in order. ``chip`` is the Chip played with this
    Squad, the same on all its rows (ticket 51)."""

    __tablename__ = "member_picks"

    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    slot: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    footballer_id: Mapped[int] = mapped_column(Integer)
    multiplier: Mapped[int] = mapped_column(Integer)
    is_captain: Mapped[bool] = mapped_column(Boolean)
    is_vice_captain: Mapped[bool] = mapped_column(Boolean)
    chip: Mapped[str | None] = mapped_column(String(16))


class WatchedFootballer(Base):
    """One Footballer on a Member's Watch list (ticket 29). ``footballer_id`` is FPL's element id,
    which FPL renumbers every season, so a row only counts in its own ``season``."""

    __tablename__ = "watch_list"
    __table_args__ = (UniqueConstraint("member_id", "season", "footballer_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    member_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("members.id", ondelete="CASCADE"), index=True
    )
    footballer_id: Mapped[int] = mapped_column(Integer)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MemberBackupMessage(Base):
    """A backup document the bot sent to the owner's chat (ticket 39). Unused since the nightly
    backup was turned off (16 Dec 2026); kept until a contract migration drops the table, so a
    rollback to an image that still sends backups works (ADR 0003)."""

    __tablename__ = "member_backups"

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    message_id: Mapped[int] = mapped_column(BigInteger)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OwnerNotice(Base):
    """A one-time owner DM that was sent (e.g. "storage past 70%"), so a restart does not
    repeat it. Removing the row lets the notice be sent again."""

    __tablename__ = "owner_notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    notice: Mapped[str] = mapped_column(String(32), unique=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- Claude usage counters (ticket 55): counts and token totals only ---


class ClaudeMonth(Base):
    """Claude tokens used in one UK calendar month (``month`` is "2026-11")."""

    __tablename__ = "claude_months"

    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    input_tokens: Mapped[int] = mapped_column(BigInteger)
    output_tokens: Mapped[int] = mapped_column(BigInteger)


class WhyCall(Base):
    """A Member's ``/why`` calls to Claude on one UK day, for the daily cap."""

    __tablename__ = "why_calls"

    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    calls: Mapped[int] = mapped_column(Integer)


# --- Member notes (ticket 57): Member data, written by ``store/notes.py`` ---


class MemberNote(Base):
    """One ``/note`` a Member sent to Claude for a Gameweek. ``body`` is NULL when it could not
    be read or was removed: the row still counts toward the Gameweek's limit."""

    __tablename__ = "member_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), index=True)
    gameweek: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    body: Mapped[str | None] = mapped_column(String(500))


class MemberNoteOverride(Base):
    """A note's overlay: the override Claude read in it for one Footballer, applied to its
    Member's advice only."""

    __tablename__ = "member_note_overrides"

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    note_id: Mapped[int] = mapped_column(
        ForeignKey("member_notes.id", ondelete="CASCADE"), index=True
    )
    footballer_id: Mapped[int] = mapped_column(Integer)
    start_probability_change: Mapped[float] = mapped_column(Float)
    minutes_change: Mapped[float] = mapped_column(Float)
    confidence: Mapped[str] = mapped_column(String(8))


# --- Job completion rows (ticket 31): one per idempotent job and period ---


class JobCompletion(Base):
    """An idempotent job finished for one period: a Gameweek (``gw11``) for ``picks``, ``elite``
    and ``gw_final``, or a night (``2026-11-23``) for ``price_archive``. Written through
    ``store/completions.py``; the startup catch-up runs whatever has no row yet."""

    __tablename__ = "job_completions"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    job: Mapped[str] = mapped_column(String(32), primary_key=True)
    period: Mapped[str] = mapped_column(String(16), primary_key=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- Followed leagues (ticket 32): the Mini-league tables kept for Members ---
# Read from public standings (Rivals' team names, ranks and points, never managers' names).
# Derived from FPL and recomputed. A Member's links go with them on /leave; a league no Member
# follows any more is deleted at the next recompute.

_FOLLOWED_LEAGUE_KEY = ["season", "kind", "league_id"]
_FOLLOWED_LEAGUE_REF = [f"followed_leagues.{column}" for column in _FOLLOWED_LEAGUE_KEY]


class FollowedLeague(Base):
    """A Mini-league at least one Member follows. ``complete`` is False for a Goal league above
    50 managers, of which only the top 10 and the 20 above and below each following Member are
    kept. ``gameweek`` is the last deadline's Gameweek when the table was read, and
    ``gameweek_finished`` whether that Gameweek was over then (the table is final for it)."""

    __tablename__ = "followed_leagues"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)  # "classic" or "h2h"
    league_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(100))
    complete: Mapped[bool] = mapped_column(Boolean)
    gameweek: Mapped[int | None] = mapped_column(Integer)
    gameweek_finished: Mapped[bool] = mapped_column(Boolean)
    refreshed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LeagueStanding(Base):
    """One row of a Followed league's table. ``position`` is FPL's order (unique when ranks
    tie); ``points`` the table's ranking figure (FPL points; league points in head-to-head)."""

    __tablename__ = "league_standings"
    __table_args__ = (
        ForeignKeyConstraint(_FOLLOWED_LEAGUE_KEY, _FOLLOWED_LEAGUE_REF, ondelete="CASCADE"),
    )

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    league_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    entry_id: Mapped[int] = mapped_column(BigInteger)
    team_name: Mapped[str] = mapped_column(String(100))
    rank: Mapped[int] = mapped_column(Integer)
    last_rank: Mapped[int | None] = mapped_column(Integer)
    points: Mapped[int] = mapped_column(Integer)


class MemberLeague(Base):
    """A Member follows a league. ``sort_order`` is FPL's order of the Member's Mini-leagues
    (the first stands in for the Goal league when the Goal is Overall rank)."""

    __tablename__ = "member_leagues"
    __table_args__ = (
        ForeignKeyConstraint(_FOLLOWED_LEAGUE_KEY, _FOLLOWED_LEAGUE_REF, ondelete="CASCADE"),
    )

    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    league_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    sort_order: Mapped[int] = mapped_column(Integer)


class H2hOpponent(Base):
    """A Member's opponent in one of their followed head-to-head leagues in one Gameweek.
    ``opponent_entry_id`` is NULL for a bye (FPL's "average" opponent)."""

    __tablename__ = "h2h_opponents"

    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    league_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    opponent_entry_id: Mapped[int | None] = mapped_column(BigInteger)
    opponent_team_name: Mapped[str | None] = mapped_column(String(100))


class RivalPick(Base):
    """One of the 15 picks of a Rival's Squad at a Gameweek's deadline (ticket 33), for the
    Rival gap. A Rival is any team in a Followed league's stored table, or a Member's
    head-to-head opponent, that is not a Member's own team (those are ``member_picks``). Kept
    for the season; a Rival's rows go when no Followed league holds them any more (pruned with
    the leagues, ``store/leagues.py``). Only the team ID is kept, never a manager's name."""

    __tablename__ = "rival_picks"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    entry_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    slot: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    footballer_id: Mapped[int] = mapped_column(Integer)
    multiplier: Mapped[int] = mapped_column(Integer)
    is_captain: Mapped[bool] = mapped_column(Boolean)
    is_vice_captain: Mapped[bool] = mapped_column(Boolean)


class RivalGameweek(Base):
    """A Rival's points in one final Gameweek, from ``entry/{id}/history/`` (ticket 52): what
    the Mini-league state measures the weekly points difference with. Kept for the nearest Rival
    above and below each Member whose Goal is Mini-league; pruned with the leagues like the
    Rival picks."""

    __tablename__ = "rival_gameweeks"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    entry_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    points: Mapped[int] = mapped_column(Integer)  # net of transfer hits


# --- Per-Gameweek Footballer stats (ticket 33): kept across seasons, not Member data ---


class FootballerGameweekStats(Base):
    """A Footballer's totals over one finished Gameweek, from ``event/{gw}/live/`` (read once
    when the Gameweek is final; a launch backfill reads every earlier one): what the xP model
    learns from. The columns from ``defensive_contribution`` on (ticket 45) are NULL where FPL
    left them out; ``defensive_contribution`` is FPL's count of CBIT/CBIRT actions, not
    points."""

    __tablename__ = "footballer_gameweek_stats"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    total_points: Mapped[int] = mapped_column(SmallInteger)
    minutes: Mapped[int] = mapped_column(SmallInteger)
    starts: Mapped[int | None] = mapped_column(SmallInteger)
    goals_scored: Mapped[int | None] = mapped_column(SmallInteger)
    assists: Mapped[int | None] = mapped_column(SmallInteger)
    clean_sheets: Mapped[int | None] = mapped_column(SmallInteger)
    goals_conceded: Mapped[int | None] = mapped_column(SmallInteger)
    saves: Mapped[int | None] = mapped_column(SmallInteger)
    bonus: Mapped[int | None] = mapped_column(SmallInteger)
    bps: Mapped[int | None] = mapped_column(SmallInteger)
    expected_goals: Mapped[float | None] = mapped_column(Float)
    expected_assists: Mapped[float | None] = mapped_column(Float)
    expected_goals_conceded: Mapped[float | None] = mapped_column(Float)
    defensive_contribution: Mapped[int | None] = mapped_column(SmallInteger)
    yellow_cards: Mapped[int | None] = mapped_column(SmallInteger)
    red_cards: Mapped[int | None] = mapped_column(SmallInteger)
    own_goals: Mapped[int | None] = mapped_column(SmallInteger)
    penalties_missed: Mapped[int | None] = mapped_column(SmallInteger)
    penalties_saved: Mapped[int | None] = mapped_column(SmallInteger)


class FootballerPrior(Base):
    """A Footballer's totals over the season before ``season``, from ``element-summary/{id}``
    ``history_past`` (ticket 45): the xP model's early-season priors. Keyed by FPL's stable
    ``code``, since element IDs are renumbered each season. Read once a season for every
    Footballer; ``prior_season`` (e.g. ``"2025-26"``) is NULL, with every total, for a
    Footballer FPL has no previous-season row for (new to the Premier League), so a resumed
    read knows he was already asked about. Totals FPL leaves out are NULL, never 0."""

    __tablename__ = "footballer_priors"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    code: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    prior_season: Mapped[str | None] = mapped_column(String(7))
    total_points: Mapped[int | None] = mapped_column(SmallInteger)
    minutes: Mapped[int | None] = mapped_column(Integer)
    starts: Mapped[int | None] = mapped_column(SmallInteger)
    goals_scored: Mapped[int | None] = mapped_column(SmallInteger)
    assists: Mapped[int | None] = mapped_column(SmallInteger)
    clean_sheets: Mapped[int | None] = mapped_column(SmallInteger)
    goals_conceded: Mapped[int | None] = mapped_column(SmallInteger)
    saves: Mapped[int | None] = mapped_column(SmallInteger)
    bonus: Mapped[int | None] = mapped_column(SmallInteger)
    bps: Mapped[int | None] = mapped_column(SmallInteger)
    expected_goals: Mapped[float | None] = mapped_column(Float)
    expected_assists: Mapped[float | None] = mapped_column(Float)
    expected_goals_conceded: Mapped[float | None] = mapped_column(Float)
    defensive_contribution: Mapped[int | None] = mapped_column(SmallInteger)
    yellow_cards: Mapped[int | None] = mapped_column(SmallInteger)
    red_cards: Mapped[int | None] = mapped_column(SmallInteger)
    own_goals: Mapped[int | None] = mapped_column(SmallInteger)
    penalties_missed: Mapped[int | None] = mapped_column(SmallInteger)
    penalties_saved: Mapped[int | None] = mapped_column(SmallInteger)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- Elite ownership (ticket 34): aggregates only, kept across seasons, not Member data ---
# The sampler reads Elite managers' picks and keeps only these shares: never a sampled
# manager's ID or Squad. Footballer ids are season-scoped, so every read is per ``season``.

_ELITE_SAMPLE_KEY = ("season", "gameweek", "cohort")
_ELITE_SAMPLE_REF = tuple(f"elite_samples.{column}" for column in _ELITE_SAMPLE_KEY)


class EliteSample(Base):
    """One Elite cohort's sample at one Gameweek's deadline (``cohort`` "10k": the overall top
    10,000 by FPL's order when the cohort was read). ``margin_of_error`` is the worst-case
    (p = 0.5) 95% margin of a share for ``sample_size`` managers out of ``cohort_size``, as a
    share (0.02 is ±2%); ``target_size`` is the sample the design aimed for. ``cohort`` "100k"
    (ticket 35) is estimated from two strata, its ``margin_of_error`` combining both. ``partial``:
    the sampler stopped short of its target (published only past half of it); ``read_late``:
    the cohort's standings were read after the Gameweek's first kickoff."""

    __tablename__ = "elite_samples"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    cohort: Mapped[str] = mapped_column(String(8), primary_key=True)
    cohort_size: Mapped[int] = mapped_column(Integer)
    target_size: Mapped[int] = mapped_column(Integer)
    sample_size: Mapped[int] = mapped_column(Integer)
    margin_of_error: Mapped[float] = mapped_column(Float)
    sampled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    partial: Mapped[bool] = mapped_column(Boolean, server_default=false())
    read_late: Mapped[bool] = mapped_column(Boolean, server_default=false())


class EliteOwnership(Base):
    """A Footballer's shares in an Elite sample, 0 to 1: in the 15 (``ownership``), in the XI,
    captained; ``eo`` (effective ownership) is the mean multiplier (captain 2, triple captain
    3, bench 0 unless Bench Boost). Footballers nobody in the sample picked have no row."""

    __tablename__ = "elite_ownership"
    __table_args__ = (
        ForeignKeyConstraint(_ELITE_SAMPLE_KEY, _ELITE_SAMPLE_REF, ondelete="CASCADE"),
    )

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    cohort: Mapped[str] = mapped_column(String(8), primary_key=True)
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    ownership: Mapped[float] = mapped_column(Float)
    xi_share: Mapped[float] = mapped_column(Float)
    captain_share: Mapped[float] = mapped_column(Float)
    eo: Mapped[float] = mapped_column(Float)


class EliteChip(Base):
    """The share of an Elite sample that played ``chip`` (FPL's name: "wildcard", "freehit",
    "bboost", "3xc", ...) in the Gameweek. Chips nobody played have no row."""

    __tablename__ = "elite_chips"
    __table_args__ = (
        ForeignKeyConstraint(_ELITE_SAMPLE_KEY, _ELITE_SAMPLE_REF, ondelete="CASCADE"),
    )

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    cohort: Mapped[str] = mapped_column(String(8), primary_key=True)
    chip: Mapped[str] = mapped_column(String(16), primary_key=True)
    share: Mapped[float] = mapped_column(Float)


# --- Price history (ticket 37): kept across seasons, not Member data ---
# Footballer ids are FPL element ids, renumbered every season, so each row counts only in its
# own ``season``. Written by ``store/price_history.py``; never raw responses.


class PriceSnapshot(Base):
    """One Footballer's price-change state at one evening snapshot time (18:00, 20:00, 22:00,
    23:00 and 23:45 UK). ``taken_at`` is the planned snapshot time."""

    __tablename__ = "price_snapshots"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    price: Mapped[int] = mapped_column(SmallInteger)  # tenths of a million
    # FPL's progress towards a change, in tenths of a percent (-974 is -97.4%).
    percent: Mapped[int | None] = mapped_column(SmallInteger)
    hourly_rate: Mapped[int | None] = mapped_column(Integer)
    # Likelihood codes (-5..+5) for tonight's, tomorrow night's and the next night's update.
    likelihood_tonight: Mapped[int | None] = mapped_column(SmallInteger)
    likelihood_tomorrow: Mapped[int | None] = mapped_column(SmallInteger)
    likelihood_after: Mapped[int | None] = mapped_column(SmallInteger)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    calibrating: Mapped[bool | None] = mapped_column(Boolean)


class PriceChange(Base):
    """An actual Price change, from the nightly ``stats/price-changes/`` archive. ``night`` is
    the UK date before the 00:00 UK update that made it."""

    __tablename__ = "price_changes"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    night: Mapped[date] = mapped_column(Date, index=True)
    gameweek: Mapped[int | None] = mapped_column(Integer)
    club_id: Mapped[int | None] = mapped_column(Integer)
    cost_before: Mapped[int] = mapped_column(SmallInteger)
    cost_after: Mapped[int] = mapped_column(SmallInteger)


class PricePrediction(Base):
    """FPL's likelihood codes for one Footballer at the night's first Price-alert time, kept to
    score the predictor against the actual change (``/accuracy``)."""

    __tablename__ = "price_predictions"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    night: Mapped[date] = mapped_column(Date, primary_key=True)
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    tonight: Mapped[int | None] = mapped_column(SmallInteger)
    tomorrow: Mapped[int | None] = mapped_column(SmallInteger)


class FootballerNews(Base):
    """A change of a Footballer's FPL status flag (a/d/i/s/u/n), news text or chance of
    playing (ticket 45: this and next round, a percentage, NULL when FPL gives none), logged
    only when it differs from the Footballer's previous row (the first read logs everyone
    once)."""

    __tablename__ = "footballer_news"
    __table_args__ = (Index("ix_footballer_news_latest", "season", "footballer_id", "observed_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    footballer_id: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(8))
    news: Mapped[str] = mapped_column(Text)
    chance_of_playing_this_round: Mapped[int | None] = mapped_column(SmallInteger)
    chance_of_playing_next_round: Mapped[int | None] = mapped_column(SmallInteger)


# --- Team strength (ticket 46): derived from football-data.co.uk, never raw CSV rows ---
# Written by ``store/team_strength.py``; the latest run of a season is the one in use.


class TeamStrengthRun(Base):
    """One daily rating run: the league's base goal rate, the global home advantage (log
    ratio of home to away goals) and how many played matches it used."""

    __tablename__ = "team_strength_runs"
    __table_args__ = (Index("ix_team_strength_runs_season", "season", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    base: Mapped[float] = mapped_column(Float)
    home_advantage: Mapped[float] = mapped_column(Float)
    matches: Mapped[int] = mapped_column(Integer)


class TeamRating(Base):
    """A club's attack and defence (logs, 0 = league average, higher is stronger) in a run."""

    __tablename__ = "team_ratings"

    run_id: Mapped[int] = mapped_column(
        ForeignKey("team_strength_runs.id", ondelete="CASCADE"), primary_key=True
    )
    club_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    season: Mapped[str] = mapped_column(String(7))
    attack: Mapped[float] = mapped_column(Float)
    defence: Mapped[float] = mapped_column(Float)


class FixtureExpectedGoals(Base):
    """The goals each side of an FPL fixture is expected to score, in a run."""

    __tablename__ = "fixture_expected_goals"

    run_id: Mapped[int] = mapped_column(
        ForeignKey("team_strength_runs.id", ondelete="CASCADE"), primary_key=True
    )
    fixture_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    season: Mapped[str] = mapped_column(String(7))
    home_expected_goals: Mapped[float] = mapped_column(Float)
    away_expected_goals: Mapped[float] = mapped_column(Float)


# --- Expected points (ticket 49): the xP job's runs, the bot's own predictions ---
# Written by ``store/xp.py``, pruned there. Footballer ids are FPL element ids, so every read is
# per ``season``. Single precision (REAL) is plenty for predictions and halves the rows.


class XpRun(Base):
    """One run of the xP job: both models' tables over the horizon ``gameweek`` (the next
    deadline's) to ``last_gameweek``. ``trigger`` is "morning", "final" (after ``gw_final``) or
    "deadline" (deadline -90 minutes). ``model_in_use`` is the model advice used when the run was
    stored. ``is_current`` marks the season's run in use."""

    __tablename__ = "xp_runs"
    __table_args__ = (
        Index("ix_xp_runs_season", "season", "id"),
        Index(
            "ix_xp_runs_current",
            "season",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    season: Mapped[str] = mapped_column(String(7))
    gameweek: Mapped[int] = mapped_column(SmallInteger)
    last_gameweek: Mapped[int] = mapped_column(SmallInteger)
    trigger: Mapped[str] = mapped_column(String(8))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    model_in_use: Mapped[str] = mapped_column(String(8))
    is_current: Mapped[bool] = mapped_column(Boolean)


class XpFootballer(Base):
    """A Footballer in a run, with or without a fixture in the horizon: each model's decayed
    horizon sum (for Phase 3), and, in a deadline run, FPL's ``ep_next`` for the run's
    Gameweek (for the accuracy report)."""

    __tablename__ = "xp_footballers"

    run_id: Mapped[int] = mapped_column(
        ForeignKey("xp_runs.id", ondelete="CASCADE"), primary_key=True
    )
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    season: Mapped[str] = mapped_column(String(7))
    core_decayed: Mapped[float] = mapped_column(REAL)
    baseline_decayed: Mapped[float] = mapped_column(REAL)
    ep_next: Mapped[float | None] = mapped_column(REAL)


class XpFixture(Base):
    """A Footballer's fixture in a run (blank Gameweeks have no row). Both models share start
    probability and xMins (one minutes model); the point components are the Core's."""

    __tablename__ = "xp_fixtures"

    run_id: Mapped[int] = mapped_column(
        ForeignKey("xp_runs.id", ondelete="CASCADE"), primary_key=True
    )
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    fixture_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    season: Mapped[str] = mapped_column(String(7))
    gameweek: Mapped[int] = mapped_column(SmallInteger)
    start_probability: Mapped[float] = mapped_column(REAL)
    xmins: Mapped[float] = mapped_column(REAL)
    core_xp: Mapped[float] = mapped_column(REAL)
    baseline_xp: Mapped[float] = mapped_column(REAL)
    appearance: Mapped[float] = mapped_column(REAL)
    goals: Mapped[float] = mapped_column(REAL)
    assists: Mapped[float] = mapped_column(REAL)
    clean_sheet: Mapped[float] = mapped_column(REAL)
    goals_conceded: Mapped[float] = mapped_column(REAL)
    saves: Mapped[float] = mapped_column(REAL)
    bonus: Mapped[float] = mapped_column(REAL)
    defensive_contribution: Mapped[float] = mapped_column(REAL)
    cards: Mapped[float] = mapped_column(REAL)


# --- Scout (ticket 54): team news as overrides, and the shadow comparison ---
# Written by ``store/scout.py``; about Footballers and the bot's own predictions.


class ScoutOverride(Base):
    """A Footballer's override for one Gameweek from one source ("regex" or "claude"): the
    fields of ``prediction.snapshot.Override``; NULL leaves the value alone."""

    __tablename__ = "scout_overrides"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    source: Mapped[str] = mapped_column(String(8), primary_key=True)
    availability: Mapped[float | None] = mapped_column(Float)
    start_probability: Mapped[float | None] = mapped_column(Float)
    minutes_if_started: Mapped[float | None] = mapped_column(Float)
    start_probability_change: Mapped[float | None] = mapped_column(Float)
    minutes_change: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[str | None] = mapped_column(String(8))


class ScoutRun(Base):
    """What the "scout" job (ticket 56) did for a Gameweek: how many changed news lines the
    regex could not read, how many Claude overrides came of them, and the UK day it called
    Claude (NULL if it didn't)."""

    __tablename__ = "scout_runs"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    leftovers: Mapped[int] = mapped_column(SmallInteger)
    overrides: Mapped[int] = mapped_column(SmallInteger)
    called_on: Mapped[date | None] = mapped_column(Date)


class ScoutShadow(Base):
    """A Footballer's Gameweek in the deadline run with no overrides, regex ones, and regex plus
    Claude ones; the actual minutes and points are filled in once the Gameweek is final."""

    __tablename__ = "scout_shadow"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    gameweek: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    footballer_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    model: Mapped[str] = mapped_column(String(8))
    xmins_none: Mapped[float] = mapped_column(REAL)
    xmins_regex: Mapped[float] = mapped_column(REAL)
    xmins_claude: Mapped[float] = mapped_column(REAL)
    xp_none: Mapped[float] = mapped_column(REAL)
    xp_regex: Mapped[float] = mapped_column(REAL)
    xp_claude: Mapped[float] = mapped_column(REAL)
    actual_minutes: Mapped[int | None] = mapped_column(SmallInteger)
    actual_points: Mapped[int | None] = mapped_column(SmallInteger)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Seasons (ticket 40): the current season, and a new one waiting for /rollover ---


class Season(Base):
    """An FPL season the bot has seen, such as ``"2026-27"``. ``started_at`` is when it became
    the current season: when the bot first read its ``bootstrap-static`` (the first season), or
    when the owner confirmed ``/rollover``. A row without ``started_at`` is a new season that FPL
    already shows, waiting for ``/rollover``. Read and written by ``store/seasons.py``."""

    __tablename__ = "seasons"

    season: Mapped[str] = mapped_column(String(7), primary_key=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
