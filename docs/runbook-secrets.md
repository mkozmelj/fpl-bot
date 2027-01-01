# Runbook: secrets, backups, routine checks and model switches

Owner-only procedures for the production instance. Decisions behind them: tickets 16 and 23 and
the Phase 2 spec (`43-spec-phase-2.md`) in `.scratch/fpl-bot/issues/`, ADRs 0003 and 0004.
Nothing here needs a secret to be written down anywhere but Railway and the owner's password
manager.

## Where each secret lives

| Secret | Lives in | Used by |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Railway sealed variable | the bot |
| `DATABASE_URL` (Neon pooled URL) | Railway sealed variable | the bot, the pre-deploy migration |
| `OWNER_TELEGRAM_ID` | Railway sealed variable (not secret, kept with the others) | the bot |
| `ANTHROPIC_API_KEY` (optional; enables `/why` prose and Scout leftovers, Phase 2) | Railway sealed variable | the bot |
| `HEARTBEAT_URL` (optional, the uptime monitor's ping URL) | Railway sealed variable | the heartbeat |

GitHub holds **no** secret: Railway builds and deploys from the repo itself (ADR 0004), and CI
tests use a throwaway Postgres container. Local development uses a gitignored `.env` (see
`.env.example`).

## One-time repository setup (after the first push)

- Settings → Code security: enable **secret scanning** with **push protection**, **private
  vulnerability reporting**, Dependabot alerts and security updates.
- Settings → Branches: protect `main`; require a PR and these checks: `Lint and types`,
  `Migrations are expand-only`, `Tests`, `Image scan`, `Gitleaks`, `pip-audit`,
  `actionlint and zizmor`, `Analyze (python)`, `Analyze (actions)`; include administrators. No
  required commit signing.
- Settings → Actions → General: require actions to be pinned to a full-length commit SHA.
- Settings → Actions → General: workflow permissions **read-only** by default; do not allow Actions
  to create or approve PRs.
- Then set up Railway as in "Deploys" below.
- Locally: `uvx pre-commit install` for the gitleaks pre-commit hook.

## Rotating a secret

Rotate immediately if a secret may have leaked (gitleaks finding, push-protection alert, a log
line, a lost device), otherwise whenever convenient. After each rotation, check the bot logs a
fresh `ready sha=` line and answers `/status`.

### Telegram bot token

1. In Telegram, open @BotFather → `/mybots` → the bot → **API Token** → **Revoke current token**.
   The old token stops working at once, so the bot goes offline until step 2.
2. Railway → service → Variables: replace `TELEGRAM_BOT_TOKEN`, keep it sealed, deploy.
3. Check `/status` from the owner chat.

### Neon database password (`DATABASE_URL`)

1. Neon console → project → **Roles** → the bot's role → **Reset password**.
2. Copy the new **pooled** connection string (host contains `-pooler`).
3. Railway → Variables: replace `DATABASE_URL`, keep it sealed, deploy. The pre-deploy migration
   uses the same variable, so a wrong value aborts the deploy and the old container keeps running.
4. Check `/status` shows Neon reachable.

### Anthropic API key (optional)

Claude is off without it: `/why` sends the templated advice alone, news the regex can't read
changes nothing, `/note` answers that notes aren't available, and everything else works the same.

Set it up in this order, so a spend limit exists before any key does:

1. Anthropic Console: create a workspace for the bot only and **set its monthly spend limit** (a
   few dollars is plenty for a season). This is the hard cap; the bot's own limits are backstops.
2. Create an API key in that workspace. Copy it straight into Railway → service → Variables as
   `ANTHROPIC_API_KEY`, **seal** the variable (a sealed value can't be read back in Railway) and
   deploy. Never put it in a file in the repo, an issue, a PR or a chat.
3. Run the "First live check" below.

To rotate, create a new key in the same workspace, replace the variable, deploy, send `/why` to
see it works, then delete the old key in the Console. To turn Claude off, delete the variable and
deploy, then delete the key.

#### What limits spend

- **Console spend limit** (hard cap). Once reached, calls fail: the bot logs
  `claude call failed: <code>` and falls back as it does without a key.
- **In-app monthly ceiling:** `CLAUDE_MONTHLY_TOKEN_LIMIT`, input plus output tokens per calendar
  month (UK), default 2,000,000. It counts the usage the API reports with each answer (a call that
  times out reports none, so it isn't counted). The call that reaches the ceiling still completes;
  from then on Claude is off until the next month and the owner gets one DM. `/status` adds
  `(ceiling reached: off until next month)`. To turn it back on within the month, raise the
  variable and deploy.
- **Calls at once:** `/why` and `/note` are answered side by side. Near the ceiling a call is
  held back (the template is sent) while those awaiting an answer could reach it.
- **Per Member:** at most 5 `/why` calls per UK day and 3 `/note`s per Gameweek. The Scout makes
  at most one call a Gameweek, for everyone together.

Members are never told about spend or limits. Prompts and replies are never logged, only codes,
counts and token totals. `PRIVACY.md` lists what is sent.

#### First live check

The tests only ever use a fake Claude, so this is the first proof that the real API accepts the
bot's requests. Do it from your own Member chat, once an xP run exists (`/status`, `xP: last run`)
and your Squad is stored.

1. `/why captain`: the captain advice, with a short paragraph under it. `/status` shows
   `Claude: configured`, one more `/why` call today and a token total above 0. The advice alone
   means a fallback, and the logs say which: `claude call failed: <code>` (`http-401`: wrong key;
   another `http-` code: the request or an account limit; `timeout`, `connection`),
   `claude answer dropped: ...`, or `why answer dropped: ...` (the numbers guard; try
   `/why bench`, and report it if every answer is dropped).
2. `/note <a Footballer's FPL name> is a doubt for the next match`: the reply starts
   `Noted for GW…`, lists what Claude read and, while Claude overrides are off, says it is
   recorded for testing. `I couldn't read that note` means the call or its answer failed (check
   the logs). Then `/note clear`. This uses one of your 3 notes for the Gameweek.
3. After the next deadline -90 run: the logs show `scout for gameweek N: L leftovers, C claude
   overrides`, and `/status` shows `Scout (GWN): …`. With 0 leftovers Claude isn't called; with
   leftovers, check no `claude call failed` or `dropped` line comes just before it.

### Owner Telegram ID

Not secret, but it decides who may `/invite`. Change it only when the owner account changes:
Railway → Variables → `OWNER_TELEGRAM_ID`, deploy.

## Backups

There is no off-platform backup: the nightly encrypted Member backup to the owner chat was turned
off on 16 Dec 2026. Every table relies on Neon's own point-in-time restore window, and the
backfill job rebuilds the large tables (price snapshots, Elite aggregates). For a restore, create
a Neon branch from a point inside that window and point `DATABASE_URL` at it.

`BACKUP_AGE_PUBLIC_KEY` is no longer read; remove it from Railway's variables. The
`member_backups` table is unused and stays until a contract migration drops it (ADR 0003).
Backup messages already in the owner chat can be deleted by hand.

## First deploy of Phase 2

The deploy itself is as in "Deploys"; the pre-deploy migration adds the Phase 2 tables.
Afterwards:

- The bot reads every finished Gameweek's stats once more (new columns), and each Footballer's
  previous season once (about 700 requests at the lowest priority, so a quarter of an hour or
  more).
- After the next 06:00 UK fetch, the logs show `team strength rated from N matches for M
  fixtures` and `/status` lists `odds` as completed. An `ODDS-BAD-DATA` DM means
  football-data.co.uk changed the columns every row needs. Missing odds or match xG columns raise
  no error (that signal is just left out), so at a new season's first fetch compare the file's
  header with the names in `core/src/fplbot/sources/football_data.py`.
- After the next xP run, `/status` shows `xP: last run … · model in use: Core`, and `/captain`
  answers with `xP model: Core` in its header.
- Check FPL's newer news fields, which the tests can't (spec 43 asks for this before relying on
  them). On your machine, and without saving the answer into the repo:

  ```sh
  curl -s https://fantasy.premierleague.com/api/bootstrap-static/ |
    jq '.elements | {footballers: length,
      with_scout_risks_field: map(select(has("scout_risks"))) | length,
      with_news_link: map(.scout_news_link | select(. != null and . != "")) | length,
      news_link_samples: [.[].scout_news_link | select(. != null and . != "")][:3],
      scout_risks_samples: [.[].scout_risks | select(. != null and . != [])][:3]}'
  ```

  `scout_news_link` should be absent, empty or a web address: the bot reads it but shows it
  nowhere yet. The bot doesn't read `scout_risks` at all, because it was empty for every
  Footballer in the answer it was built against, so the shape of an entry is unverified. Once the
  samples show entries (suspension risk, loan ineligibility), open an issue with their shape
  before any code relies on it.

## Backtest

`python -m fplbot backtest` scores the Core xP model on 2024/25 and 2025/26 against FPL's own
expected points (`ep_next`). It runs on your machine and needs no secret, database or bot
configuration. Never run it in production or CI against real data.

```sh
cd core
uv sync
uv run python -m fplbot backtest           # about a minute
uv run python -m fplbot backtest --tune    # adds a settings grid on 2024/25 (several minutes)
```

The first run downloads the history (vaastav) and the season CSVs (football-data.co.uk) into
`core/.backtest-cache/`; later runs reuse them (`--offline` never downloads; delete the directory
to fetch afresh). The cache is git-ignored: never commit it or any file from it (if you move it
with `--cache-dir`, put it outside the repo). The report is `.backtest-cache/report.md`
(`--report FILE` moves it) and holds summary figures only.

Reading the report:

- **The two "bar met / bar not met" lines at the top** decide. The bar, on the next Gameweek only:
  Core has a **lower MAE** (average miss in points) **and a higher rank correlation** (1 means the
  Footballers are in exactly the right order) than `ep_next`, in **each** season separately.
- 2024/25 is the **tuning season**: judge changes to
  `core/src/fplbot/prediction/settings.py` on it. 2025/26 is the **check season**: don't tune on
  it, or it stops being a check.
- **`ep_next` is a week old.** The history's `ep_next` for a Gameweek was recorded after its
  deadline and moves with that Gameweek's points ("How this was measured" in the report shows
  the check), so each deadline reads the one recorded for the Gameweek before. That is staler
  than what FPL showed at the deadline, so the live `ep_next` and the live Baseline are likely
  to do somewhat better than in the report: `/accuracy xp` is the live check.
- **Left-out Gameweeks:** Gameweek 1, and those after a Gameweek the history has no `ep_next`
  for, mostly in 2025/26. See how many deadlines were scored before trusting a narrow result.
- The Baseline, the 50/50 blend, the last-5 average, the Picks table (the points of each
  predictor's top 30), the 3, 5 and 8 Gameweek horizons, the points buckets and the captain and
  bench tables are context, not part of the bar. The history has no FPL news per Gameweek, so
  the Core model and the Baseline see none beyond what a week-old `ep_next` carries.

### Results so far

1 January 2027, default settings, with the `ep_next` public before each deadline, after the
start-rate and substitute changes to expected minutes: **bar met in both seasons**, so Core became
the model in use. Next Gameweek:

| Season | Deadlines scored | Core MAE | `ep_next` MAE | Core rank correlation | `ep_next` rank correlation |
|---|---:|---:|---:|---:|---:|
| 2024/25 (tuning) | 34 of 38 | 1.790 | 2.189 | 0.382 | 0.285 |
| 2025/26 (check) | 10 of 38 | 1.867 | 2.260 | 0.361 | 0.262 |

The Baseline: MAE 2.096 and 2.202, rank correlation 0.315 and 0.289. The Core model's top 30
picks averaged 4.56 and 4.41 points in the next Gameweek against the Baseline's 4.12 and 3.95
(ahead at 24 of 34 and 7 of 10 deadlines), and 20.6 and 20.4 over five Gameweeks against 18.7 and
18.7. The evidence is moderate: `ep_next` is a week old, the history has no injury news, the check
season has only 10 deadlines, and nothing here is from 2026/27. Before the expected-minutes changes
the same day, Core's MAE was 1.864 and 1.933 and its rank correlation 0.371 and 0.363: bar met too.

2 December 2026, default settings: bar not met in either season. **These figures are
superseded:** they read each Gameweek's own `ep_next`, which the history recorded after the
deadline, so `ep_next` and the Baseline (half `ep_next`) were scored on a forecast that already
knew part of the result. Next Gameweek:

| Season | Deadlines scored | Core MAE | `ep_next` MAE | Core rank correlation | `ep_next` rank correlation |
|---|---:|---:|---:|---:|---:|
| 2024/25 (tuning) | 35 of 38 | 1.844 | 1.645 | 0.370 | 0.580 |
| 2025/26 (check) | 11 of 38 | 1.979 | 1.673 | 0.342 | 0.582 |

One look-ahead remains in these figures: the history has only the final fixture list, so a
deadline's forecast sees later postponements and the blank and double Gameweeks they made, which
nobody knew then. It can only flatter the bot's own forecasts, mostly over the longer horizons,
and the history has nothing better.

For comparison, the Baseline: MAE 1.812 and 1.908, rank correlation 0.483 and 0.469. Over the
summed 5 and 8 Gameweek windows Core had a lower MAE than `ep_next` in both seasons; that doesn't
count towards the bar.

## Core switch-over checklist

Which model advice uses is a constant in the code, not a Railway variable, so switching is a
reviewed PR. It is worth running after a change to the model or its settings.

- [ ] On an up-to-date branch from `main`, with the model change merged or in this branch, run
      `uv run python -m fplbot backtest` (from `core/`).
- [ ] The report says **bar met** for **both** 2024/25 and 2025/26. If either says "not met",
      stop: add the figures under "Results so far" and leave the setting alone.
- [ ] In `core/src/fplbot/prediction/settings.py`, set `MODEL_IN_USE` to `"core"` if it
      isn't already. The tests choose their own model, so they need no change.
- [ ] Add the result under "Results so far", open the PR and paste the whole report into its
      description.
- [ ] Merge once CI passes, and check the deploy as in "Deploys" (`ready sha=<commit>`).
- [ ] `/status` shows `model in use: Core`.
- [ ] `/captain` and `/bench` headers say `xP model: Core`, and `/gap` and `/rivals` say
      `weighted by xP (Core)`.
- [ ] After the next xP run, `/status` shows it as the last run and no `xp` incident DM arrived.
- [ ] Over the following Gameweeks, read `/accuracy xp`. The bot DMs you only when whether Core
      beats `ep_next` on the season to date changes, so a Core model that was already behind live
      sends nothing: look yourself.

To go back, revert the PR (to be quick, redeploy the previous deployment first). Every run stores
both models, so nothing needs recomputing.

## Claude overrides checklist

Claude's reading of team news (the Scout's leftovers and Members' `/note`s) changes no advice
until the shadow comparison shows it helps. The shadow gathers Claude figures only while
`ANTHROPIC_API_KEY` is set, and is counted per season.

- [ ] `/accuracy scout` shows **`Claude bar: MET.`**: at least 8 Gameweeks with scored
      Claude-affected rows, at least 30 such Footballer-Gameweeks, and a lower minutes MAE with
      Claude than with no overrides. Look at the Regex and xP figures there too. Notes are not in
      the shadow: the bar judges the shared leftovers only.
- [ ] In `core/src/fplbot/prediction/settings.py`, change `CLAUDE_OVERRIDES_LIVE` to `True`. The
      tests choose their own value, so they need no change.
- [ ] Open the PR with the `/accuracy scout` reply pasted into its description (it names no
      Member). Merge once CI passes and check the deploy.
- [ ] `/accuracy scout` ends with `Claude overrides are on.`
- [ ] After the next xP run (which applies them to everyone's advice), `/status` shows it as the
      last run.
- [ ] A new `/note` that changes someone's figures no longer says it is recorded for testing; it
      says it changes your advice until the deadline. `/note clear` it afterwards.

To turn them off, revert the PR; the next xP run leaves them out again. If the bar is never met,
the spec says to delete the Claude parsing path rather than keep it switched off.

## Monthly Neon check

The bot DMs the owner once when its database passes 70% of the storage limit (checked daily at
04:30 UK; `pg_database_size`, a little below what Neon bills). The limit is
`DATABASE_STORAGE_LIMIT_MB` (default 1024, Neon Free); set it if the plan changes. `/status` shows
the same size. Compute hours are readable only through the Neon API, which needs a key the bot
does not hold, so there is no automatic compute-hours DM: this monthly check covers it.

On the first weekend of each month, in the Neon console:

- **Storage** below 70% of the free 1 GB, and **compute hours** below 80% of the monthly 100.
  If either is close, check which tables grew (price snapshots, Rival picks) before the next
  Gameweek.
- **Restore window**: note the current point-in-time restore window; `PRIVACY.md` refers to it.
- The bot's role is the only role with access and the project has no unexpected branches.

Also glance at the Railway usage and its alert, and the Anthropic workspace spend once a key is set.

## `HEARTBEAT_URL`

The bot pings this URL (a plain `GET`) every 5 minutes while its event loop and scheduler are
healthy, starting when it logs `ready sha=`. The ping never touches the database and carries no
Member data. A failed ping is only logged (`heartbeat ping failed: <error type>`, never the URL);
the next one goes 5 minutes later. If the scheduler has died, the bot logs `heartbeat skipped`
and the monitor alerts.

1. In the owner's own monitoring service, create a check that expects a ping every 5 minutes with a
   grace period of about 10 minutes, and alerts the owner when pings stop.
2. Railway → Variables: set `HEARTBEAT_URL` to that check's ping URL (treat it as a secret, since
   anyone holding it can send fake pings), deploy.
3. Confirm the monitor shows pings within 10 minutes.

Unset `HEARTBEAT_URL` disables pings; forks normally leave it unset.

## Deploy version and the `ready sha=` line

At startup the bot checks the database is at the latest migration, starts the Telegram poll, the
scheduler and the heartbeat, then logs `ready sha=<commit>` and DMs the owner
`online v<version> (<short commit>)`. On Railway the commit comes from `RAILWAY_GIT_COMMIT_SHA`,
which Railway sets for deploys from GitHub; a local build can pass `--build-arg GIT_SHA=<commit>`;
otherwise it is `unknown`. If the database is behind, the bot logs `startup aborted: the database
is not at the latest migration` and exits without `ready`. `/status` shows the same version and
the uptime.

A database *ahead* of the image (a rollback after a migration) is accepted: migrations are
expand-only, so the previous image runs on the newer schema, and its `fplbot migrate` leaves that
database alone (`the database is ahead of this image (a rollback?): nothing to migrate`).

## Deploys

Railway deploys every push to `main` from the GitHub repo (ADR 0004); `main` only changes through
pull requests whose required checks passed, including `Image scan` (Trivy on the same
`Dockerfile`, failing on fixable HIGH/CRITICAL). For each commit Railway:

1. waits for the GitHub Actions runs on that commit ("Wait for CI"); a failed run skips the deploy;
2. builds the repo-root `Dockerfile`;
3. runs the pre-deploy command `fplbot migrate`; if it fails, the deploy stops and the running
   container is left alone;
4. starts the new container (start command: the image's `fplbot`) and stops the old one.

Check each deploy in Railway → the service → Deployments → the new deployment's logs: the Alembic
lines (or "nothing to migrate"), then `ready sha=<commit>`, and the owner's `online v…` DM. There is
no automatic rollback: if the bot misbehaves, open the previous deployment and **Redeploy** it, then
fix forward with a new PR.

### Migrations: Railway's pre-deploy command

Chosen path: Railway's **pre-deploy command** `fplbot migrate` (`alembic upgrade head`), run from
the image being deployed. No advisory-lock fallback is needed. Checked against Railway's docs on
24 Nov 2026:

- [Pre-deploy command](https://docs.railway.com/deployments/pre-deploy-command): runs between
  build and deploy "in a separate container", with the service's variables and private network,
  using what is "installed in the application image"; a non-zero exit means "the deployment will
  not proceed" (not retried). No time limit unless the Pre-deploy Timeout is set.
- [Deployment teardown](https://docs.railway.com/deployments/deployment-teardown): "Once the new
  deployment is active, the previous deployment is sent a SIGTERM", so after a failed migration
  the old container keeps running.

On the first deploy, confirm the deployment's logs show the Alembic lines before the bot starts.
If pre-deploy were ever skipped, the bot refuses to start against a database behind it (no
`ready` line) instead of running on an old schema.

### One-time Railway setup

Railway's config-as-code file is deprecated, so these settings live in Railway's UI.

1. Railway (project in **EU West**): **+ New → GitHub Repo → `mkozmelj/fpl-bot`** (install the
   Railway GitHub App on this repository only). Branch `main`.
2. Service → Settings:
   - Source: **Wait for CI** on.
   - Build: Dockerfile (Railway detects the repo-root `Dockerfile`).
   - Deploy: **Pre-deploy command** `fplbot migrate`, **Pre-deploy Timeout** 300 s (a hung
     migration then fails the deploy instead of holding it); start command empty (the image's
     `fplbot`); no healthcheck (no HTTP); restart policy On Failure; 1 replica.
   - Networking: no public domain (the bot only makes outgoing requests).
3. Variables: the ones in "Where each secret lives" (all sealed), plus
   `RAILWAY_DEPLOYMENT_OVERLAP_SECONDS=0`, so two bots never long-poll Telegram at once. Leave
   `FPL_SOURCE` unset (`live`) and don't set `GIT_SHA`.
4. Trigger the first deploy (Deployments → Deploy, or merge a PR) and check it as above.
