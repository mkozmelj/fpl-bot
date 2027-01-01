# fplbot (core)

The Python bot: one asyncio process with Telegram long polling, Postgres via SQLAlchemy 2.0 async
(psycopg 3) and Alembic. Architecture and decisions: `.scratch/fpl-bot/issues/12-*.md`, the
Phase 1 spec `25-spec-phase-1.md` and `docs/adr/`. Vocabulary: `GLOSSARY.md`.

## Layout

```
core/
  pyproject.toml, uv.lock        uv project (Python 3.14, hashed lockfile)
  alembic.ini                    for the `alembic` CLI; URL comes from DATABASE_URL
  src/fplbot/
    __main__.py                  `python -m fplbot [migrate | backtest]` and the
                                 companion commands
    app.py                       composition root (FplBotApp): config + swappable edges
    config.py                    environment config
    clock.py                     Clock protocol (now, sleep) + SystemClock
    logs.py                      logging setup (no identifiers in logs)
    sources/                     FPL adapter: fpl/ (import from fplbot.sources.fpl):
                                 source.py FplSource -> client.py PoliteFplClient ->
                                 FplTransport; parse.py (endpoint JSON -> data.py types);
                                 polite.py (PoliteClient: one per host, own 1 req/s limit),
                                 football_data.py (football-data.co.uk season CSV),
                                 limiter.py (1 req/s, Priority), footballer_search.py,
                                 price_history.py, price_projections.py,
                                 live.py (httpx), fake.py (recorded fixtures)
    store/                       schema.py, migrations/ (Alembic), db.py and one module per
                                 kind of data (members.py, seasons.py, xp.py, scout.py,
                                 accuracy.py: deadline runs with what was scored, ...)
    prediction/                  the xP model, pure (no database, clock or network):
                                 snapshot.py (inputs, Scout overrides), xp_model.py (Core),
                                 scout.py (regex reading of FPL's news into overrides),
                                 baseline.py, minutes.py, scoring.py (season rules),
                                 team_ratings.py (team strength, per-fixture expected goals),
                                 match_evidence.py (what the ratings are fitted from),
                                 models.py (the model behind each name), metrics.py,
                                 settings.py (every tunable), xp_table.py (output)
    backtest/                    `python -m fplbot backtest` (owner tool, see below): files.py
                                 (cache, downloads), season.py (vaastav history, what was
                                 public before a deadline), ratings.py (team-ratings seam),
                                 walk.py (walk-forward), evaluate.py, advice_grid.py, tune.py,
                                 report.py, cli.py
    companion/                   `python -m fplbot squad | xp | chances | captain | rivals | elite`: the
                                 same advice from the command line, without Telegram or a
                                 database (see "Companion commands"): cli.py, world.py (FPL
                                 read into the model's input), squads.py, leagues.py,
                                 elite.py (kept sample), report.py (wording), files.py
    optimisation/                Phase 3, empty
    advice/                      pure decisions (Gaps, Rivals, Price alert, captain.py,
                                 chances.py: returns against expected goals and assists;
                                 bench.py, mini_league.py: the Mini-league state and captain;
                                 xp_accuracy.py, captain_report.py, scout_report.py: the
                                 owner's reports on the bot's own predictions;
                                 outlook.py: a Squad's Footballers in the advised Gameweek)
    explain/                     Claude, always optional: claude.py (what the bot calls: key,
                                 month's token ceiling, 20 s timeout, no retry, strict JSON),
                                 api.py (the boundary), live.py (the only module importing the
                                 Anthropic SDK), fake.py (tests), why.py (/why's prompt),
                                 scout.py (the Scout call: schema and reply checks),
                                 note.py (/note's use of it),
                                 guard.py (the numbers guard), schema.py (strict JSON check)
    delivery/                    telegram.py (PTB wiring), conversation.py (text in, replies out),
                                 member_flow/ (Members' commands: flow.py routes to join,
                                 settings, leave, watch, views), texts.py (all wording),
                                 rivals.py and elite.py (the Gaps), xp.py (reads stored xP),
                                 advice_basis.py (the Squad, xP table and header captain and
                                 bench advice share), captain.py (/captain), bench.py (/bench),
                                 mini_league.py (/captain for the Mini-league Goal),
                                 why.py (/why; why_data.py: all it may send Claude),
                                 notes.py (/note),
                                 accuracy.py (the owner's /accuracy views),
                                 rate_limit.py,
                                 reply_queue.py (/why and /note are answered beside the
                                 update queue; one chat's updates stay in order),
                                 owner_alerts.py (deduplicated owner incident DMs)
    jobs/                        runner.py (JobRunner: runs a job, reports outcome to the
                                 owner), scheduler.py (planner registry, no persisted
                                 store), post_deadline.py (picks job, deadline refreshes,
                                 startup catch-up), backfill.py (join backfill),
                                 followed_leagues.py (Followed-league recompute),
                                 gameweek_final.py (gw-final job),
                                 rival_picks.py (Rival gap data),
                                 rival_history.py (Rivals' weekly points), footballer_stats.py,
                                 odds.py (06:00 UK football-data.co.uk fetch, team strength),
                                 elite.py (Elite sampler: top 10k + 100k cohorts, samples)
                                 heartbeat.py, storage_check.py,
                                 price_alert.py, price_archive.py (price snapshots,
                                 Price-change archive, news log),
                                 priors.py (prior-season totals, once a season, lowest
                                 priority; store/priors.py),
                                 xp.py (the xP job: after gw_final, 06:30 UK, deadline -90),
                                 xp_snapshot.py (builds the model's input; runs are stored by
                                 store/xp.py and read by advice through delivery/xp.py),
                                 accuracy_bar.py (one owner DM when Core starts or stops
                                 beating ep_next on the season to date),
                                 scout.py (which overrides each run applies, the
                                 "scout" job asking Claude about unread news, the deadline
                                 run's shadow and its scoring after gw_final; store/scout.py.
                                 Claude-derived overrides count only once
                                 settings.CLAUDE_OVERRIDES_LIVE is turned on),
                                 member_xp.py (a Member's /note overlay, worked out when
                                 their advice is asked for; store/notes.py)
  tests/
    harness.py                   THE test seam (see below)
    conftest.py                  throwaway database + `bot` fixture
    fixtures/fpl/                synthetic FPL API fixtures, mirroring API paths
```

Dependency direction: `delivery -> advice -> prediction/optimisation -> store -> sources`, with
`jobs` orchestrating all of them; `delivery` and `jobs` call `explain`, which uses only `store`.
Only `delivery` knows about chats.

## Companion commands

Advice for one team from the command line, for a person or for Claude in a Claude Project. They
need no Telegram, database, secrets or `.env`, only `fantasy.premierleague.com`,
`football-data.co.uk` and `raw.githubusercontent.com`; the first is required, the others improve
the model.

```sh
export FPL_TEAM_ID=1234567                  # or --team on each command
uv run python -m fplbot squad               # best XI, bench order, Chips left, news
uv run python -m fplbot captain --out Salah --in Saka   # with transfers made since the deadline
uv run python -m fplbot xp --position MID --max-price 7.5
uv run python -m fplbot xp Haaland Isak --model baseline   # second opinion; core is the default
uv run python -m fplbot chances --last 6    # goals and assists against xG and xA; or --season
uv run python -m fplbot rivals --league 501 --all
uv run python -m fplbot elite               # 1,000 of the top 10k: about 25 minutes, once a Gameweek
uv run python -m fplbot elite --sample 2000 # adds 1,000 to the Squads kept; 10000 reads every team
uv run python -m fplbot elite --cohort 1k   # 1k, 10k or 100k
```

- **Squads are as of the last deadline.** FPL hides later transfers, so pass each one with
  `--out` and `--in` (a name or FPL ID). After a Free Hit the Squad before it is used.
- **Models:** `core` (the default, the model in use) allows for opponents. It passed the
  corrected backtest, evidence moderate (`docs/runbook-secrets.md`, "Results so far").
  `--model baseline` is the second opinion: it ignores opponents, so its later Gameweeks differ
  only by blanks, doubles and news.
- **Chances:** `chances` lists who has returned at least a goal or assist less than FPL's
  expected goals and assists (of at least 1.5), and who at least one more: the first to keep in
  sight, the second likely to cool. It takes `xp`'s `--position`, `--club` and `--max-price`.
- **Kept files:** finished Gameweeks, last season's totals and Elite samples go in
  `.fpl-companion/` (git-ignored, `--data-dir` to move it). `captain` breaks ties with a kept
  Elite sample of the last deadline.
- **Elite sample:** random ranks of the cohort, 1,000 by default (shares within about 3 points
  for the top 10k; 2,000 gives 2, the whole cohort leaves no sampling error). Each Squad read
  is kept with its FPL team ID (no names), and so are the standings pages, so a stopped run
  resumes and a larger `--sample` only reads the difference. `--refresh` starts again. FPL
  shows a Gameweek's picks only after its deadline, so every Gameweek needs a new sample. A
  team on a Free Hit is counted with the Squad before it. Never commit the kept Squads.
- **Politeness:** one request a second to FPL, as for the bot. Don't run several at once.

## Commands

`texts.COMMANDS` is the list `/help` shows. Members:

| Command | Answers with |
|---|---|
| `/squad`, `/league` | the Squad at the last deadline; the Goal league's table |
| `/captain` | top 3 captains and the vice-captain, adjusted for a Mini-league Goal |
| `/bench` | starting XI, bench order with P(needed), warning for an uncovered likely blank |
| `/rivals [all]`, `/gap [100k] [captain]` | the Rival gap and the Elite gap, weighted by next-Gameweek xP |
| `/why [captain\|bench\|gap]` | that advice plus Claude's paragraph (5 a day; else the advice alone) |
| `/note <text>`, `/note`, `/note clear` | record, list or remove a Member's own team news (needs the Claude key; `clear` always works) |
| `/watch`, `/goal`, `/time`, `/tz`, `/settings`, `/leave` | Watch list, settings and leaving |

Owner only: `/invite`, `/status`, `/rollover` and `/accuracy price|xp|captain|scout` (plain
`/accuracy` lists the four).

## Jobs

Failures reach the owner (`jobs/runner.py`, `delivery/owner_alerts.py`), and a re-run, such as
the catch-up after a restart, repeats no work already done. Times are UK.

| Job | When | Does |
|---|---|---|
| `reference` | startup, deadline -90 and -30 min | refreshes FPL reference data |
| `picks`, `elite` | from deadline +5 min | Members' and Rivals' locked Squads; Elite cohort samples |
| `gw-final` | once a Gameweek is final and checked | stats, histories, Followed leagues, Rivals' weekly points |
| `footballer-stats` | startup, while a final Gameweek has none | backfills per-Gameweek Footballer stats |
| `backfill`, `leagues` | on joining, and on a Goal change (`leagues`) | a new Member's data; Followed leagues |
| `priors` | once a season, lowest priority | previous-season totals for the xP model |
| `odds` | 06:00 | football-data.co.uk CSV, then team strength |
| `xp` | 06:30, after `gw-final`, deadline -90 min | runs both xP models and stores the tables |
| `scout` | inside the deadline -90 `xp` run | Claude reads the news lines the regex couldn't |
| `scout-shadow` | once a shadowed Gameweek is final | scores the three-way Scout shadow |
| `accuracy-bar` | once a Gameweek can be scored | DMs the owner when Core starts or stops beating `ep_next` |
| price alert | each Member's alert time | the nightly Price alert |
| `news-log`, `price-snapshot`, `price-refresh`, `price-archive` | through the day and just after 00:00 | news and price history |
| `storage-check` | 04:30 | database size warning |

Which model advice uses (`MODEL_IN_USE`) and whether Claude-derived overrides count
(`CLAUDE_OVERRIDES_LIVE`) are constants in `prediction/settings.py`. Both are changed only through
the checklists in `docs/runbook-secrets.md`.

## Running locally

The quickest path is the root `README.md`: copy `.env.example` to `.env` and start the
docker-compose Postgres (`docker compose up -d` from the repo root). The variables, by hand:

```sh
cd core
uv sync
export TELEGRAM_BOT_TOKEN=...       # from BotFather
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/fplbot
export OWNER_TELEGRAM_ID=...        # your numeric Telegram user ID
export FPL_SOURCE=fake              # serve tests/fixtures/fpl instead of calling FPL
uv run python -m fplbot migrate     # alembic upgrade head
uv run python -m fplbot             # long-poll Telegram; Ctrl-C to stop
```

Optional: `FPL_FIXTURES_DIR` points the fake source at another fixture directory.
`ANTHROPIC_API_KEY` turns on Claude (`/why`'s paragraph and the Scout's reading of
news the regex can't; it calls the real, paid API) within
`CLAUDE_MONTHLY_TOKEN_LIMIT` tokens a month (default 2000000).
`HEARTBEAT_URL` turns on a ping every 5 minutes while the scheduler runs; `GIT_SHA` is the commit
in the `ready sha=<commit>` startup line and `/status`; `DATABASE_STORAGE_LIMIT_MB` (default 1024)
is the storage the owner is warned about at 70%.
The production image is the repo-root `Dockerfile` (`docker build --build-arg GIT_SHA=<commit>
-t fplbot .` from the repo root); it holds no tests or fixtures, so to try it with
`FPL_SOURCE=fake` mount them: `-v "$PWD/core/tests/fixtures/fpl:/fixtures:ro" -e
FPL_FIXTURES_DIR=/fixtures`. Railway builds the same `Dockerfile` from `main` after CI (ADR 0004);
`fplbot migrate` is its pre-deploy command, `fplbot` the start command. Deploys:
`docs/runbook-secrets.md`, "Deploys".
`FPL_SOURCE=live` (the default) calls the real FPL API through the polite client: at most 1
request a second, a generic browser User-Agent, backoff on 429/5xx, never a retry on 403.

## Backtest

```sh
cd core
uv run python -m fplbot backtest           # about a minute; report in .backtest-cache/report.md
uv run python -m fplbot backtest --tune    # adds the settings grid on 2024/25 (several minutes)
```

No secrets, database or bot configuration. The first run downloads vaastav's per-Gameweek history
(2024/25, 2025/26, and 2023/24's totals for priors) and the football-data.co.uk season CSVs into
`.backtest-cache/` (git-ignored; `--cache-dir` moves it, `--offline` never downloads). It walks
each season forward, so a Gameweek's forecast reads only what was public before its deadline
(except that the fixture list is the final one: the history has no other),
and scores the Core model, the Baseline, their 50/50 blend, `ep_next` and the last-5 average,
on everyone who appeared and on each predictor's top 30 picks. vaastav's `xP` for a Gameweek
was recorded after its deadline and moves with that Gameweek's points, so a deadline reads the
`ep_next` recorded for the Gameweek before (the report shows the check). The report opens with
a "bar met / bar not met" line per season for the Core switch-over PR. 2024/25 is the tuning
season, 2025/26 the untouched check: tune only on 2024/25. vaastav has no `ep_next` (`xP` 0.0)
for most 2025/26 Gameweeks; deadlines with none recorded the Gameweek before, and Gameweek 1,
are left out of every score and the report lists them. Never commit the cache or any CSV from it: CI fails on a tracked CSV (other than the
synthetic `tests/fixtures/football-data/` fixture). Tests (`tests/test_backtest.py`) write a tiny
synthetic season into a temporary cache and run the CLI offline.

## Tests, lint, types

```sh
cd core
export TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:54329/postgres  # admin URL
uv run pytest
uv run ruff format --check . && uv run ruff check .
uv run pyright
```

`TEST_DATABASE_URL` is an admin URL for a throwaway Postgres server. Each test session creates a
uniquely named database (`fplbot_test_<pid>_<random>`), migrates it with Alembic, empties every
table before each test, and drops the database at the end. No secrets are needed.

## The test seam

Every behaviour test goes through `tests/harness.py`, which runs the real `FplBotApp` (the real
python-telegram-bot `Application`, real Postgres) with three fakes swapped in at the edges:

| Fake | Replaces | Use in a test |
|---|---|---|
| `FakeClock` | `SystemClock` | `await bot.advance(timedelta(hours=49))` |
| `FakeTelegram` | PTB's HTTP request layer | `chat.replies`, `chat.last_reply`, `bot.telegram.calls` |
| `FakeFplTransport` | the live FPL HTTP transport | `bot.fpl.respond(path, FplResponse(403))`, `bot.fpl.requested_paths`, `bot.fpl.requests` (time, path, headers) |
| `FakeFootballDataTransport` | the live football-data.co.uk transport | `bot.football_data.respond("mmz4281/2627/E0.csv", ...)`, `bot.football_data.requests` |

```python
async def test_example(bot: BotHarness) -> None:
    await bot.owner.send("/invite")
    code = start_code_in(bot.owner.last_reply)
    friend = bot.private_chat(user_id=2001)
    await friend.send(f"/start {code}")
    assert friend.replies == ["Welcome! ..."]
```

The one approved exception (spec 43) is the xP model: `tests/test_xp_model.py` and
`tests/test_xp_baseline.py` call `core_xp` / `baseline_xp` directly with small hand-built
snapshots, with no bot or database; `tests/test_scout_news.py` does the same for the regex
Scout's `read_news`. Two more pure functions are checked directly because their rules can't be
worked through in chats: `tests/test_team_ratings.py` (`team_strength`, which the backtest needs
too) and `tests/test_bench_logic.py` (`bench_advice`: P(needed), the best XI and the warning
against brute force over many Squads; `/bench`'s scenarios stay in `tests/test_bench.py`). The
backtest is an owner tool outside the bot: its tests go
through its CLI and, for the no-leakage check, its pure `walk_forward`.

Helpers: `bot.owner`, `bot.private_chat(user_id)`, `bot.group_chat(chat_id, user_id)`,
`chat.send(text)` (feeds a Telegram update and waits for it to be handled), `chat.post(text)`
(feeds it and returns once the next update could be taken, while `/why` or `/note` may still
be waiting for Claude), `bot.advance(delta)`,
`bot.logs` (captured log lines), `await bot.database_text()` (every row as text, for "is X
stored?" checks). Assert only on what chats receive, log lines and externally meaningful rows.
Never on module calls, SQL or internal state.

Jobs and time: `bot.run_job(name, job, priority)` runs a job through the bot's `JobRunner`
(outcome reported to the owner as in production) and returns `True` on success;
`bot.start_job(...)` starts one in the background. A job is `async def job(fpl: FplSource)`.

The Elite sampler (ticket 34) is off in the `bot` fixture, so other tests' post-deadline runs make
no Elite requests. Use the `elite_bot` fixture to turn it on at test scale (`TEST_ELITE_DESIGN`:
the cohort is the first 40 managers of `leagues-classic/314/standings/`, the sample the first 20;
the "top 100k" (ticket 35) is the first 400, adding 10 managers from each of pages 1 and 2 of
ranks 41-400, so script `...?page_standings=2` and those 20 Squads too: `script_gw11` does).

All waiting in the bot goes through `Clock.sleep` (rate limit, backoff, scheduled waits), so it
runs in simulated time: `bot.advance(delta)` wakes every sleeper due within `delta` in order, and
`chat.send` / `bot.run_job` move time on by themselves whenever the work they wait for is asleep.
Never wait on a bare `asyncio.Event` or `asyncio.sleep` for time-based behaviour: the harness
cannot see it and reports "the bot did not settle".

Buttons: `chat.last_message.buttons` (labels), `await chat.press(label)` (taps it on the latest
message offering it; `on=message` taps an older, stale keyboard). Shortcuts:
`await bot.invited_friend(user_id)` (redeemed, setup not started) and
`await bot.active_member(user_id, team_id, timezone)` (set up through the real flow; the team
needs a fixture under `fixtures/fpl/entry/`). `await bot.restart()` starts a fresh process on
the same database and fakes, to test what survives in memory.

Scheduled jobs: `await bot.start_scheduling()` starts the bot's scheduler as production does at
startup (startup refresh and catch-up, then the plan); from then on `bot.advance(delta)` fires
due jobs in simulated time, and `bot.restart()` keeps scheduling on. It is off by default so tests
that script FPL answers are not disturbed by scheduled fetches. A feature adds its jobs by
registering a planner (`app.scheduler.add`, see `jobs/scheduler.py`). The price-history planner
reads `bootstrap-static` every hour of the day; a test counting another feature's FPL requests
starts with `bot.start_scheduling(price_history=False)`. The once-a-season prior-season read
(one `element-summary` per Footballer) is left out unless a test passes `priors=True`.
The xP job is left out the same way unless a test passes `xp=True`. `bot.model_in_use = "core"`
then `bot.restart()` switches the xP model advice uses; `bot.claude_overrides_live = True` and a
restart switches Claude-derived Scout overrides on.
Advice tests choose each Footballer's next-Gameweek xP through `tests/advice_world.py`
(`advised_member`).

`bot.claude` is the scriptable Claude (`explain/fake.py`): `respond(...)` takes reply texts,
`ClaudeReply`, `ClaudeApiError` or `Slow(seconds, text)`, and `requests` records what was
sent. The bot only calls it after `await bot.give_claude_key()`.

`FakeTelegram._result` answers Bot API methods; add a case when the bot starts calling a new
method whose result it reads.

## FPL fixtures

`tests/fixtures/fpl/` mirrors API paths: `bootstrap-static/` is served from
`bootstrap-static.json`, `entry/1001/event/11/picks/` from `entry/1001/event/11/picks.json`. A
path without a file answers 404. Script awkward answers per test with
`bot.fpl.respond("bootstrap-static/", FplResponse(503, b'"The game is being updated."'))`;
several responses are served in order and the last one repeats.

Recorded awkward answers live in `tests/fixtures/fpl-responses/` (status, headers, body):
`canned_fpl_response("503-updating" | "403-forbidden" | "429-retry-after" | "502-bad-gateway" |
"bootstrap-static-missing-fields")`. `fpl_fixture("bootstrap-static/")` gives the normal 200
answer for a path, to script "fails, then recovers".

The default fixtures match the harness clock (Thu 19 Nov 2026): `bootstrap-static.json` has
GW1-12 with GW10 the last deadline and GW11 the next (Sat 21 Nov 11:00 UTC), and `fixtures.json`
a few fixtures. Team 1001 has `history.json` (GW9-10) and picks for GW9 and GW10; team 1002 has
history for GW10 but no picks (FPL's 404, "hidden"); team 1003 has no history.

Linking a team starts the join backfill as a background job at routine priority, so a test that
needs the Member's Squad lets time pass first (`await bot.advance(timedelta(minutes=1))`).

Fixtures are small and synthetic (made-up clubs and Footballers). Never commit real FPL data.

`tests/fixtures/football-data/mmz4281/2627/E0.csv` is a synthetic season CSV for the odds job
(ticket 46), in football-data.co.uk's columns, with the fixture clubs plus one FPL doesn't know.
`*.csv` is git-ignored except under that directory: never commit a real football-data.co.uk
file. `FPL_SOURCE=fake` serves it in place of football-data.co.uk too.

## Migrations

Add a revision under `src/fplbot/store/migrations/versions/` (hand-written or
`DATABASE_URL=... uv run alembic revision --autogenerate -m "..."`), update `store/schema.py`, and
give every new table a `season` column. Migrations must be backward-compatible with the previous
image (ADR 0003): expand, then contract.

Every new table must also be listed in `store/seasons.py`, in `CLEARED_AT_ROLLOVER` (the owner's
`/rollover` deletes its rows of the season that ended) or `KEPT_AT_ROLLOVER` (rows stay under
their season key); `tests/test_season_rollover.py` fails until it is. The current season comes
from the `seasons` table (pinned from the first `bootstrap-static`, changed only by `/rollover`),
never from the calendar: read it with `season_of(now)`.

CI enforces this with `uv run python -m fplbot.store.migration_check`: an `upgrade()` that drops
or renames a table or column (Alembic ops or raw SQL) fails unless the module says
`contract_step = True`. Write that contract migration only once no deployed image reads the old
shape.
