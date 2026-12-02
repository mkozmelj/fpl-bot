"""Composition root: builds the running bot from config plus swappable edges.

Production passes only a ``Config``. The test harness also injects a fake clock, a fake FPL
transport and a fake Telegram request layer, and feeds updates through ``feed``, so tests drive
exactly the code that runs in production.
"""

import asyncio
import logging
from importlib.metadata import version
from typing import Any, Self

from telegram import Update
from telegram.ext import Application
from telegram.request import BaseRequest

from fplbot.clock import UK_ZONE, Clock, SystemClock
from fplbot.config import Config
from fplbot.delivery import telegram, texts
from fplbot.delivery.accuracy import Accuracy
from fplbot.delivery.accuracy_data import AccuracyReader
from fplbot.delivery.advice_basis import AdviceBasisReader
from fplbot.delivery.bench import Bench
from fplbot.delivery.captain import Captain
from fplbot.delivery.conversation import Conversation
from fplbot.delivery.elite import EliteGaps
from fplbot.delivery.mini_league import MiniLeagueReader
from fplbot.delivery.notes import Notes
from fplbot.delivery.owner_alerts import OwnerAlerts
from fplbot.delivery.owner_chat import TelegramOwnerChat
from fplbot.delivery.reply_queue import ReplyQueue
from fplbot.delivery.rivals import RivalGaps
from fplbot.delivery.status import OwnerStatus
from fplbot.delivery.why import Why
from fplbot.delivery.xp import XpReader
from fplbot.explain.api import ClaudeApi
from fplbot.explain.claude import CALL_TIMEOUT_SECONDS, Claude
from fplbot.explain.live import AnthropicClaudeApi
from fplbot.jobs.accuracy_bar import AccuracyBar
from fplbot.jobs.backfill import JOB_NAME as BACKFILL_JOB
from fplbot.jobs.backfill import backfill_member
from fplbot.jobs.elite import ELITE_DESIGN, EliteDesign, EliteSampler
from fplbot.jobs.followed_leagues import FollowedLeagues
from fplbot.jobs.footballer_stats import FootballerStats
from fplbot.jobs.gameweek_final import GameweekFinal
from fplbot.jobs.heartbeat import Heartbeat, HttpxPinger, Pinger
from fplbot.jobs.member_backup import (
    MEMBER_BACKUP_AT,
    MEMBER_BACKUP_JOB,
    MemberBackup,
)
from fplbot.jobs.member_xp import NoteOverlay
from fplbot.jobs.odds import OddsJob
from fplbot.jobs.post_deadline import REFERENCE_JOB, PostDeadline
from fplbot.jobs.price_alert import PriceAlerts
from fplbot.jobs.price_archive import PriceArchive
from fplbot.jobs.priors import Priors
from fplbot.jobs.rival_history import RivalHistory
from fplbot.jobs.rival_picks import RivalPicks
from fplbot.jobs.runner import JobRunner
from fplbot.jobs.scheduler import Scheduler, daily
from fplbot.jobs.scout import SCOUT_JOB, LeftoverScout, Scout, ShadowScoring
from fplbot.jobs.storage_check import (
    STORAGE_CHECK_AT,
    STORAGE_CHECK_JOB,
    StorageCheck,
)
from fplbot.jobs.xp import JUST_FETCHED, XP_JOB, XpJob
from fplbot.jobs.xp_snapshot import SnapshotBuilder
from fplbot.prediction.settings import CLAUDE_OVERRIDES_LIVE, MODEL_IN_USE
from fplbot.prediction.xp_table import ModelName
from fplbot.sources.fake import (
    DEFAULT_FIXTURES_DIR,
    FakeFootballDataTransport,
    FakeFplTransport,
)
from fplbot.sources.football_data import FOOTBALL_DATA_POLITENESS, FootballDataSource
from fplbot.sources.fpl import FplSource, FplTransport, PoliteFplClient, Priority
from fplbot.sources.live import FOOTBALL_DATA, HttpxTransport
from fplbot.sources.polite import PoliteClient, Transport
from fplbot.store.completions import CompletionStore
from fplbot.store.db import create_engine
from fplbot.store.elite import EliteStore
from fplbot.store.footballer_stats import FootballerStatsStore
from fplbot.store.leagues import LeagueStore
from fplbot.store.members import MemberStore
from fplbot.store.migrate import schema_is_current
from fplbot.store.notes import NoteStore
from fplbot.store.owner_notices import OwnerNotices
from fplbot.store.price_history import PriceHistoryStore
from fplbot.store.priors import PriorStore
from fplbot.store.reference import ReferenceStore
from fplbot.store.rivals import RivalHistoryStore, RivalPicksStore
from fplbot.store.scout import ScoutStore
from fplbot.store.seasons import Seasons
from fplbot.store.squads import SquadStore
from fplbot.store.team_strength import TeamStrengthStore
from fplbot.store.usage import ClaudeUsageStore, DatabaseUsage
from fplbot.store.watch_list import WatchListStore
from fplbot.store.xp import XpStore

log = logging.getLogger(__name__)

# Jobs that keep running while a new season waits for /rollover (ticket 40): they read no FPL.
_RUN_WHILE_NEW_SEASON_WAITS = frozenset({MEMBER_BACKUP_JOB, STORAGE_CHECK_JOB})
# How long a shutdown waits for replies on the way: a Claude call and the sending after it.
_REPLY_GRACE_SECONDS = CALL_TIMEOUT_SECONDS + 5


class FplBotApp:
    def __init__(
        self,
        config: Config,
        *,
        clock: Clock | None = None,
        fpl_transport: FplTransport | None = None,
        football_data_transport: Transport | None = None,
        telegram_request: BaseRequest | None = None,
        heartbeat_pinger: Pinger | None = None,
        elite_design: EliteDesign | None = ELITE_DESIGN,
        model_in_use: ModelName = MODEL_IN_USE,
        claude_overrides_live: bool = CLAUDE_OVERRIDES_LIVE,
        claude_api: ClaudeApi | None = None,
    ) -> None:
        self.clock: Clock = clock or SystemClock()
        self.started_at = self.clock.now()
        self.config = config
        # "v0.1.0 (0123abc)": the package version and the deployed commit (ticket 38).
        self.version = texts.deploy_version(version("fplbot"), config.deploy_sha)
        self.engine = create_engine(config.database_url)
        self.completions = CompletionStore(self.engine)
        self.usage = DatabaseUsage(self.engine, config.database_storage_limit_mb * 1024 * 1024)
        # The xP job's stored runs, and how advice reads them (ticket 49).
        self.xp_store = XpStore(self.engine)
        self.xp_reader = XpReader(self.xp_store, model_in_use)
        # Claude, always optional: without ANTHROPIC_API_KEY nothing is ever sent (ticket 55).
        # ``claude_api`` replaces the live adapter (tests); it too is used only with a key.
        if config.anthropic_api_key is None:
            claude_api = None
        elif claude_api is None:
            claude_api = AnthropicClaudeApi(config.anthropic_api_key)
        self._claude_api = claude_api
        self.claude_usage = ClaudeUsageStore(self.engine)
        # One-time owner DMs (a full database, the month's Claude ceiling).
        self.owner_notices = OwnerNotices(self.engine)

        async def tell_ceiling(tokens: int, ceiling: int) -> None:
            await self._send_to_owner(texts.claude_ceiling(tokens, ceiling))

        self.claude = Claude(
            claude_api,
            usage=self.claude_usage,
            notices=self.owner_notices,
            tell_owner=tell_ceiling,
            clock=self.clock,
            monthly_token_ceiling=config.claude_monthly_token_limit,
        )
        self.status = OwnerStatus(
            clock=self.clock,
            started_at=self.started_at,
            version=self.version,
            completions=self.completions,
            usage=self.usage,
            xp=self.xp_reader,
            xp_store=self.xp_store,
            next_xp_runs=lambda now: self.xp.next_runs(now),
            claude=self.claude,
            claude_usage=self.claude_usage,
            scout_runs=lambda season: self.scout_store.latest_run(season),
        )
        self.members = MemberStore(self.engine)

        async def new_season_seen(season: str, current: str) -> None:
            await self._send_to_owner(texts.new_season_checklist(season, current))

        # The current season, and a new one waiting for the owner's /rollover (ticket 40).
        self.seasons = Seasons(self.engine, self.clock, new_season_seen)
        self._live_transports: list[HttpxTransport] = []
        if fpl_transport is None:
            fpl_transport = self._fpl_transport_for(config)
        if football_data_transport is None:
            football_data_transport = self._football_data_transport_for(config)
        # Every FPL request in the process goes through this one client (one rate limit).
        self.fpl = FplSource(PoliteFplClient(fpl_transport, self.clock))
        # Every bootstrap-static passes the season guard: no new-season data under an old key.
        self.fpl.check_bootstrap_with(self.seasons.check_bootstrap)
        # Reference data (Gameweeks, Footballers, clubs, fixtures) and Members' history/picks.
        self.reference = ReferenceStore(self.engine, self.clock)
        self.squads = SquadStore(self.engine)
        self.leagues = LeagueStore(self.engine)
        # Price snapshots, Price changes, alert-time codes and the news log (ticket 37).
        self.price_history = PriceHistoryStore(self.engine)
        # Rival picks and per-Gameweek Footballer stats, for the Rival gap (ticket 33).
        self.rival_picks = RivalPicks(RivalPicksStore(self.engine))
        self.footballer_stats_store = FootballerStatsStore(self.engine)
        # Rivals' weekly points, for the Mini-league captain (ticket 52).
        self.rival_history_store = RivalHistoryStore(self.engine)
        self.rival_history = RivalHistory(
            members=self.members,
            leagues=self.leagues,
            reference=self.reference,
            store=self.rival_history_store,
        )
        # Elite ownership aggregates, for the Elite gap (ticket 34).
        self.elite_store = EliteStore(self.engine)
        # Team ratings and per-fixture expected goals, for the xP model (ticket 46).
        self.team_strength = TeamStrengthStore(self.engine)

        # Scout overrides and their shadow (ticket 54).
        self.scout_store = ScoutStore(self.engine)
        # What the owner's reports on the bot's own predictions score (ticket 58).
        self.accuracy_reader = AccuracyReader(xp=self.xp_store, stats=self.footballer_stats_store)

        # What captain and bench advice stand on (tickets 51-53).
        self.advice_basis = AdviceBasisReader(
            clock=self.clock, reference=self.reference, squads=self.squads, xp=self.xp_reader
        )

        def on_team_linked(member_number: int, team_id: int) -> None:
            job = backfill_member(
                member_number,
                team_id,
                reference=self.reference,
                squads=self.squads,
                clock=self.clock,
            )
            self.jobs.start(BACKFILL_JOB, job, Priority.ROUTINE)

        elite_gaps = EliteGaps(
            clock=self.clock,
            reference=self.reference,
            squads=self.squads,
            elite=self.elite_store,
            xp=self.xp_reader,
        )
        captain = Captain(
            basis=self.advice_basis,
            squads=self.squads,
            elite=self.elite_store,
            mini_league=MiniLeagueReader(
                reference=self.reference,
                leagues=self.leagues,
                picks=RivalPicksStore(self.engine),
                history=self.rival_history_store,
            ),
        )
        bench = Bench(basis=self.advice_basis)
        # Members' own team news (ticket 57); ``NoteOverlay`` below applies it to their advice.
        self.note_store = NoteStore(self.engine)
        notes = Notes(
            clock=self.clock,
            claude=self.claude,
            store=self.note_store,
            fpl=self.fpl.with_priority(Priority.INTERACTIVE),
            reference=self.reference,
            live=claude_overrides_live,
        )

        # Replies that wait for Claude are worked out beside the update queue.
        self.replies = ReplyQueue()
        builder = Application.builder().token(config.telegram_bot_token)
        if telegram_request is not None:
            builder = builder.request(telegram_request).get_updates_request(telegram_request)
        self.telegram = builder.build()
        telegram.install(
            self.telegram,
            Conversation(
                owner_id=config.owner_telegram_id,
                members=self.members,
                watch_list=WatchListStore(self.engine),
                fpl=self.fpl.with_priority(Priority.INTERACTIVE),
                clock=self.clock,
                reference=self.reference,
                squads=self.squads,
                leagues=self.leagues,
                rival_gaps=RivalGaps(
                    clock=self.clock,
                    reference=self.reference,
                    squads=self.squads,
                    leagues=self.leagues,
                    rivals=RivalPicksStore(self.engine),
                    xp=self.xp_reader,
                ),
                elite_gaps=elite_gaps,
                captain=captain,
                bench=bench,
                why=Why(
                    clock=self.clock,
                    captain=captain,
                    bench=bench,
                    elite_gaps=elite_gaps,
                    claude=self.claude,
                    usage=self.claude_usage,
                    reference=self.reference,
                ),
                notes=notes,
                on_team_linked=on_team_linked,
                accuracy=Accuracy(
                    clock=self.clock,
                    price_history=self.price_history,
                    reader=self.accuracy_reader,
                    reference=self.reference,
                    elite=self.elite_store,
                    scout=self.scout_store,
                    claude_overrides_live=claude_overrides_live,
                ),
                on_settings_changed=lambda: self.scheduler.rebuild(),
                on_goal_changed=lambda: self.followed_leagues.recompute_soon(),
                owner_status=self.status.report,
                seasons=self.seasons,
                send_replies=lambda chat_id, replies: telegram.send_replies(
                    self.telegram.bot, chat_id, replies
                ),
                on_rolled_over=self._season_started,
            ),
            self.replies,
        )

        owner_id = config.owner_telegram_id

        async def send_to_owner(text: str) -> None:
            await self.telegram.bot.send_message(owner_id, text)

        self._send_to_owner = send_to_owner

        # A failed xP run is told at once: it only runs a few times a day.
        self.owner_alerts = OwnerAlerts(send_to_owner, self.clock, told_at_once={XP_JOB})
        # While a new season waits for /rollover, only jobs that read no FPL data run.
        self.jobs = JobRunner(
            self.fpl,
            self.owner_alerts,
            paused=lambda job: (
                self.seasons.waiting is not None and job not in _RUN_WHILE_NEW_SEASON_WAITS
            ),
        )
        # Nightly job (ticket 39); ticket 31 schedules it, see jobs/member_backup.py.
        self.member_backup = MemberBackup(
            self.engine,
            config.backup_public_key,
            TelegramOwnerChat(self.telegram.bot, owner_id),
            self.clock,
        )

        async def send_to_member(chat_id: int, text: str) -> None:
            await self.telegram.bot.send_message(chat_id, text)

        # Nightly Price alerts: the scheduler runs ``planned_runs(night)`` (ticket 31).
        self.price_alerts = PriceAlerts(
            members=self.members,
            watch_list=WatchListStore(self.engine),
            squads=self.squads,
            owner_alerts=self.owner_alerts,
            clock=self.clock,
            send=send_to_member,
            price_history=self.price_history,
            completions=self.completions,
        )
        # Price snapshots, the nightly Price-change archive and the news log (ticket 37).
        self.price_archive = PriceArchive(
            history=self.price_history,
            completions=self.completions,
            reference=self.reference,
            clock=self.clock,
        )

        # Scheduled jobs: each feature adds a planner (see jobs/scheduler.py).
        self.scheduler = Scheduler(self.clock, self.jobs)
        self.post_deadline = PostDeadline(
            clock=self.clock,
            members=self.members,
            reference=self.reference,
            squads=self.squads,
            completions=self.completions,
            rival_picks=self.rival_picks,
            # The Elite sampler (ticket 34); ``None`` leaves it out (tests that don't need it).
            elite=None
            if elite_design is None
            else EliteSampler(
                design=elite_design,
                clock=self.clock,
                reference=self.reference,
                store=self.elite_store,
                completions=self.completions,
                jobs=self.jobs,
            ),
        )
        self.scheduler.add(self.post_deadline.plan)
        # Followed leagues (ticket 32): recomputed on join / Goal change and when a GW is final.
        self.followed_leagues = FollowedLeagues(
            clock=self.clock,
            members=self.members,
            reference=self.reference,
            leagues=self.leagues,
            jobs=self.jobs,
            rival_picks=self.rival_picks,
            rival_history=self.rival_history,
        )
        # Per-Gameweek Footballer stats: the gw-final job reads each Gameweek's, and a launch
        # backfill reads every earlier finished one (ticket 33).
        self.footballer_stats = FootballerStats(
            clock=self.clock,
            reference=self.reference,
            stats=self.footballer_stats_store,
            completions=self.completions,
        )
        self.scheduler.add(self.footballer_stats.plan)
        # Prior-season totals for the xP model: once a season, at the lowest priority (ticket
        # 45).
        self.priors_store = PriorStore(self.engine)
        self.priors = Priors(
            clock=self.clock, store=self.priors_store, completions=self.completions
        )
        self.scheduler.add(self.priors.plan)
        self.gameweek_final = GameweekFinal(
            clock=self.clock,
            members=self.members,
            reference=self.reference,
            squads=self.squads,
            completions=self.completions,
            followed_leagues=self.followed_leagues,
            footballer_stats=self.footballer_stats,
        )
        self.scheduler.add(self.gameweek_final.plan)
        self.scheduler.add(self.price_alerts.plan)
        # football-data.co.uk at 06:00 UK, then team strength (ticket 46). Its own client: a
        # different host, so its own rate limit.
        self.odds = OddsJob(
            clock=self.clock,
            football_data=FootballDataSource(
                PoliteClient(football_data_transport, self.clock, FOOTBALL_DATA_POLITENESS)
            ),
            reference=self.reference,
            stats=self.footballer_stats_store,
            team_strength=self.team_strength,
            completions=self.completions,
        )
        self.scheduler.add(self.odds.plan)
        # The xP job: after gw_final, each morning after the odds fetch, and at deadline -90.
        self.snapshots = SnapshotBuilder(
            reference=self.reference,
            stats=self.footballer_stats_store,
            priors=self.priors_store,
            team_strength=self.team_strength,
        )
        # Scout overrides applied by every xP run, and the shadow comparison (ticket 54).
        self.scout = Scout(self.scout_store, claude_live=claude_overrides_live)
        # Advice reads a Member's notes on top of the shared run (ticket 57).
        self.xp_reader.member_overlay = NoteOverlay(
            notes=self.note_store,
            scout=self.scout,
            snapshots=self.snapshots,
            fpl=self.fpl.with_priority(Priority.INTERACTIVE),
        )
        # Claude's reading of the news the regex can't, inside each deadline run (ticket 56).
        self.leftover_scout = LeftoverScout(
            clock=self.clock,
            claude=self.claude,
            scout=self.scout,
            store=self.scout_store,
            snapshots=self.snapshots,
            reference=self.reference,
            news=self.price_history,
            completions=self.completions,
        )

        async def run_scout(gameweek: int) -> bool:
            job = self.leftover_scout.job(gameweek, max_age=JUST_FETCHED)
            return await self.jobs.run(SCOUT_JOB, job, Priority.ROUTINE)

        self.xp = XpJob(
            clock=self.clock,
            snapshots=self.snapshots,
            store=self.xp_store,
            reference=self.reference,
            completions=self.completions,
            odds=self.odds,
            scout=self.scout,
            run_scout=run_scout,
            model_in_use=model_in_use,
        )
        self.scheduler.add(self.xp.plan)
        self.scheduler.add(
            ShadowScoring(
                clock=self.clock, store=self.scout_store, completions=self.completions
            ).plan
        )
        # One owner DM when the Core model starts or stops beating ep_next live (ticket 58).
        self.accuracy_bar = AccuracyBar(
            clock=self.clock,
            reader=self.accuracy_reader,
            completions=self.completions,
            send=send_to_owner,
            model_in_use=model_in_use,
        )
        self.scheduler.add(self.accuracy_bar.plan)
        self.scheduler.add(self.price_archive.plan)
        self.scheduler.add(
            daily(MEMBER_BACKUP_JOB, self.member_backup.run, MEMBER_BACKUP_AT, UK_ZONE)
        )
        # Daily Neon storage cost guard (ticket 38): one owner DM past 70%.
        self.storage_check = StorageCheck(self.usage, self.owner_notices, send_to_owner, self.clock)
        self.scheduler.add(
            daily(STORAGE_CHECK_JOB, self.storage_check.run, STORAGE_CHECK_AT, UK_ZONE)
        )

        # Liveness ping for the owner's monitor (ticket 38): only while the scheduler is alive.
        self._http_pinger: HttpxPinger | None = None
        if heartbeat_pinger is None and config.heartbeat_url is not None:
            heartbeat_pinger = self._http_pinger = HttpxPinger()
        self.heartbeat = Heartbeat(
            config.heartbeat_url,
            heartbeat_pinger,
            self.clock,
            healthy=lambda: self.scheduler.running,
        )

    def _season_started(self) -> None:
        """After ``/rollover``: plan the new season's jobs and read its reference data now."""
        self.scheduler.rebuild()
        self.jobs.start(REFERENCE_JOB, self.post_deadline.refresh_job(), Priority.ROUTINE)

    def _fpl_transport_for(self, config: Config) -> FplTransport:
        if config.fpl_source == "fake":
            return FakeFplTransport(config.fpl_fixtures_dir or DEFAULT_FIXTURES_DIR, self.clock)
        self._live_transports.append(live := HttpxTransport())
        return live

    def _football_data_transport_for(self, config: Config) -> Transport:
        if config.fpl_source == "fake":  # recorded sources only, for both
            return FakeFootballDataTransport(clock=self.clock)
        self._live_transports.append(live := HttpxTransport(FOOTBALL_DATA))
        return live

    async def __aenter__(self) -> Self:
        await self.telegram.initialize()
        try:
            await self.seasons.load()
        except Exception as error:  # e.g. a database behind this image: start() says so
            log.error("seasons not loaded: %s", type(error).__name__)
        return self

    def start_scheduling(self) -> None:
        """Start scheduled jobs (the startup refresh and catch-up, then the plan) and the
        heartbeat."""
        self.scheduler.start()
        self.heartbeat.start()

    async def __aexit__(self, *exc_info: object) -> None:
        await self.heartbeat.stop()
        await self.scheduler.stop()
        for task in list(self.jobs.running):
            task.cancel()
        await asyncio.gather(*self.jobs.running, return_exceptions=True)
        updater = self.telegram.updater
        if updater is not None and updater.running:
            await updater.stop()
        if self.telegram.running:
            await self.telegram.stop()
        await self.replies.close(_REPLY_GRACE_SECONDS)
        await self.telegram.shutdown()
        if self._claude_api is not None:
            await self._claude_api.aclose()
        await self.engine.dispose()
        for live in self._live_transports:
            await live.aclose()
        if self._http_pinger is not None:
            await self._http_pinger.aclose()

    async def feed(self, update_data: dict[str, Any]) -> None:
        """Process one Telegram update (Bot API JSON) as the update queue does: done when the
        next one may be taken. A reply that waits for Claude may still be on the way
        (``replies``)."""
        update = Update.de_json(update_data, self.telegram.bot)
        await self.telegram.process_update(update)

    async def start(self) -> None:
        """Production startup, in the order the smoke check relies on (ticket 23): the database
        is at the latest migration (Railway's pre-deploy ran it), the Telegram poll is up, the
        scheduler (and heartbeat) runs; then log ``ready sha=<commit>`` and DM the owner."""
        if not await schema_is_current(self.engine):
            log.error("startup aborted: the database is not at the latest migration")
            raise RuntimeError("the database is not at the latest migration")
        await self.seasons.load()
        await self.telegram.start()
        updater = self.telegram.updater
        if updater is None:
            raise RuntimeError("the Telegram application was built without an updater")
        await updater.start_polling(allowed_updates=[Update.MESSAGE, Update.CALLBACK_QUERY])
        self.start_scheduling()
        log.info("ready sha=%s", self.config.deploy_sha)
        try:
            await self._send_to_owner(texts.online(self.version))
        except Exception as error:  # Telegram hiccup: the bot is up anyway
            log.error("online DM failed: %s", type(error).__name__)

    async def serve(self, stop: asyncio.Event) -> None:
        """Start up, then long-poll Telegram until ``stop`` is set."""
        await self.start()
        await stop.wait()
