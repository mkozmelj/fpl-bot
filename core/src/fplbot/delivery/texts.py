"""Fixed message templates. All user-facing wording lives here."""

from collections.abc import Sequence
from datetime import datetime

GREETING = (
    "Welcome! I give FPL advice. I never ask for your FPL password, "
    "and you make every change yourself."
)

INVITE_USED = "That invite code has already been used. Ask the owner for a new one."
INVITE_EXPIRED = "That invite code has expired. Ask the owner for a new one."


def bot_full(member_cap: int) -> str:
    return f"Sorry, this bot is full ({member_cap} Members)."


def invite_link(bot_username: str, code: str, valid_hours: int) -> str:
    return (
        f"Invite link (single use, expires in {valid_hours} hours):\n"
        f"https://t.me/{bot_username}?start={code}"
    )


# Owner incident DMs: a fixed code and the job name only, never a stack trace or Member details.
_INCIDENT_HINTS = {
    "FPL-403": "FPL refused access (403). Not retried; the job waits for its next run.",
    "FPL-DOWN": "FPL kept failing (429/5xx) after 5 tries.",
    "FPL-UPDATING": "FPL says the game is being updated.",
    "FPL-HTTP": "FPL answered with an unexpected status.",
    "FPL-BAD-DATA": "FPL answered without the fields we need.",
    "JOB-ERROR": "Unexpected error; see the logs.",
    # football-data.co.uk (the odds job): failures are told after 2 days in a row.
    "ODDS-403": (
        "football-data.co.uk refused access (403). Not retried; the last team ratings stay in use."
    ),
    "ODDS-DOWN": (
        "football-data.co.uk kept failing (429/5xx) after 5 tries; the last team ratings stay "
        "in use."
    ),
    "ODDS-HTTP": (
        "football-data.co.uk answered with an unexpected status; the last team ratings stay in use."
    ),
    "ODDS-BAD-DATA": (
        "The football-data.co.uk CSV lacks the columns we need; the last team ratings stay in use."
    ),
}


def owner_alert(code: str, job: str) -> str:
    hint = _INCIDENT_HINTS.get(code, "")
    return f"{code}: the {job} job failed. {hint}".rstrip()


def owner_reminder(code: str, job: str, since: datetime) -> str:
    return f"{code}: the {job} job is still failing (since {since:%d %b %H:%M} UTC)."


def owner_recovered(code: str, job: str) -> str:
    return f"{code}: the {job} job has recovered."


# --- Nightly Member backup (ticket 39) ---


def member_backup_caption(taken_at: datetime, members: int) -> str:
    noun = "Member" if members == 1 else "Members"
    return (
        f"Member backup, {taken_at:%d %b %Y %H:%M} UTC: {members} {noun}. Encrypted with age; "
        "the restore drill is in docs/runbook-secrets.md."
    )


MEMBER_BACKUP_NO_KEY = (
    "Member backup skipped: BACKUP_AGE_PUBLIC_KEY is not set. Set it to an age public key to get "
    "a nightly encrypted backup here (docs/runbook-secrets.md)."
)


# --- Setup, settings and leaving (ticket 28; wording from the ticket 14 prototype) ---

ASK_TEAM_ID = (
    "Send me your FPL team ID.\n"
    "You can find it in the address bar on the FPL site, in the number after /entry/ "
    "(open the Points tab)."
)
NOT_A_TEAM_ID = "That doesn't look like a team ID. It's just digits, like 1234567."
TEAM_TAKEN = "That team is already linked to another Member. If that is a mistake, ask the owner."
FPL_UNREACHABLE = "I can't reach FPL right now. Try again in a few minutes."
CONFIRM_YES = "Yes, that's me"
CONFIRM_NO = "No, wrong team"
WRONG_TEAM = "No problem. Send the correct team ID."

ASK_GOAL = (
    "What should my advice aim for?\n"
    "• Overall rank (the default)\n"
    "• Mini-league: stay ahead of the Rivals in one league\n"
    "You can switch any time with /goal."
)
GOAL_OVERALL = "Overall rank"
GOAL_LEAGUE = "Mini-league"
ASK_LEAGUE = "Which mini-league?"
NO_MINI_LEAGUE = (
    "You're not in any private mini-league yet, so I've set your Goal to Overall rank. "
    "Switch with /goal once you join one."
)

TZ_OTHER = "Other…"
ASK_TZ_TEXT = "Type your city or timezone (for example Ljubljana or Europe/Berlin)."

FINISH_SETUP_FIRST = "Let's finish setting you up first."
STALE_BUTTON = "That button is out of date. Send /help to see what you can do."
NOT_UNDERSTOOD = "I didn't catch that. /help shows what I can do."
UNKNOWN_COMMAND = "I don't know that command. /help shows what I can do."
CANCELLED = "Okay, cancelled."
TIME_FORMAT = "Use 24-hour time, like /time 19:30."

ASK_LEAVE = (
    "This deletes everything I store about you: your team ID, Goal, Watch list, notes, "
    "timezone and chat ID. Your invite code cannot be reused. Continue?"
)
LEAVE_YES = "Delete my data"
LEAVE_NO = "Keep me"
LEAVE_KEPT = "Okay, nothing deleted."
LEFT = "Done. Everything I stored about you is deleted. To rejoin you need a new invite."

# (command, what it does) in /help order. Later tickets add their commands here.
COMMANDS: list[tuple[str, str]] = [
    ("/squad", "your Squad at the last deadline"),
    ("/captain", "captain and vice-captain for the next Gameweek"),
    ("/bench", "starting XI and bench order for the next Gameweek"),
    ("/why captain", "the captain advice with a short explanation"),
    ("/why bench", "the same for the bench"),
    ("/why gap", "the same for the Gap with the top 10k"),
    ("/note <text>", "team news you've seen, for your advice only"),
    ("/note", "show your notes"),
    ("/note clear", "remove your notes"),
    ("/league", "your league table"),
    ("/rivals", "where your Squad differs from your nearest Rivals"),
    ("/rivals all", ""),
    ("/gap", "where your Squad differs from the top 10k"),
    ("/gap captain", ""),
    ("/gap 100k", "the same against the top 100k"),
    ("/gap 100k captain", ""),
    ("/watch", "show your Watch list"),
    ("/watch add <name>", ""),
    ("/watch remove <name>", ""),
    ("/goal", "switch Goal"),
    ("/time HH:MM", "Price alert time"),
    ("/tz", "change timezone"),
    ("/settings", "show everything I know about you"),
    ("/leave", "delete your data and leave"),
]


def help_text() -> str:
    return "\n".join(f"{command}  {what}".rstrip() for command, what in COMMANDS)


def unknown_team(team_id: str) -> str:
    return f"I couldn't find an FPL team with ID {team_id}. Check the number and send it again."


def confirm_team(team_name: str, manager: str, overall_rank: int | None) -> str:
    rank = f"overall rank {overall_rank:,}" if overall_rank else "no overall rank yet"
    return f'Found "{team_name}", managed by {manager}, {rank}.\nIs that you?'


UNNAMED_MANAGER = "an unnamed manager"


def ask_tz(alert_time: str) -> str:
    return (
        f"Which timezone are you in? Your nightly Price alert goes out at {alert_time} your "
        "time (change it with /time)."
    )


def unknown_timezone(typed: str) -> str:
    return (
        f'I don\'t know "{typed}". Try a city (Ljubljana, Sydney…) '
        "or a zone name like Europe/Berlin."
    )


def goal_league(league_name: str) -> str:
    return f"Mini-league: {league_name}"


def team_with_id(team_name: str | None, team_id: int | None) -> str:
    return f"{team_name} (ID {team_id})"


TIMEZONE_NOT_SET = "not set"


def summary(team: str, goal: str, timezone: str, alert_time: str) -> str:
    return (
        f"Team: {team}\n"
        f"Goal: {goal}\n"
        f"Timezone: {timezone}\n"
        f"Price alert: {alert_time} your time, only on nights with something to report"
    )


def all_set(team_name: str, summary_text: str) -> str:
    return f"You're all set, {team_name}.\n\n{summary_text}\n\nCommands:\n{help_text()}"


def saved(summary_text: str) -> str:
    return f"Saved.\n\n{summary_text}"


def welcome_back(team_name: str) -> str:
    return f"Welcome back, {team_name}.\n\n{help_text()}"


def alert_time_set(alert_time: str, timezone: str) -> str:
    return f"Done. Price alerts at {alert_time} {timezone} time."


def alert_time_clamped(alert_time: str, timezone: str, send_uk: str, send_local: str) -> str:
    return (
        f"{alert_time_set(alert_time, timezone)}\n"
        "Price alerts only go out between 17:00 and 23:15 UK time, so yours will arrive at "
        f"{send_uk} UK ({send_local} your time)."
    )


# --- /squad (ticket 30) ---

NO_DEADLINE_YET = "The season hasn't started yet: there's no Squad from a deadline to show."


def squad(
    team_name: str,
    gameweek: int,
    lines: list[tuple[str, list[str]]],
    bench: list[str],
    hidden_note: str | None,
) -> str:
    """``lines``: (position, names) for the XI in position order; names carry (C)/(VC)."""
    xi = "\n".join(f"{position}  {', '.join(names)}" for position, names in lines)
    text = f"{team_name} · your Squad at the GW{gameweek} deadline\n{xi}\nBench: {', '.join(bench)}"
    return f"{text}\n\n{hidden_note}" if hidden_note else text


def captain(name: str) -> str:
    return f"{name} (C)"


def vice_captain(name: str) -> str:
    return f"{name} (VC)"


def picks_hidden(next_gameweek: int, local_deadline: str, last_gameweek: int) -> str:
    return (
        f"FPL hides GW{next_gameweek} picks until the deadline ({local_deadline} your time), so "
        f"changes you've made since GW{last_gameweek} don't show yet."
    )


def no_squad(gameweek: int, hidden_note: str | None) -> str:
    text = (
        f"I don't have your Squad from the GW{gameweek} deadline: FPL isn't showing those picks. "
        "Try /squad again later."
    )
    return f"{text}\n\n{hidden_note}" if hidden_note else text


# --- Advice: the shared header, and /captain (ticket 51) ---

ADVICE_SEASON_OVER = "There's no Gameweek left to advise on this season."
CAPTAIN_TITLE = "Captain"


def advice_header(title: str, gameweek: int, squad_gameweek: int, model: str) -> str:
    return (
        f"{title} · GW{gameweek} · based on your GW{squad_gameweek} Squad · xP model: "
        f"{model_name(model)}"
    )


def advice_free_hit(free_hit_gameweek: int, squad_gameweek: int) -> str:
    return (
        f"You played a Free Hit in GW{free_hit_gameweek}, so this uses the GW{squad_gameweek} "
        "Squad your team goes back to."
    )


def advice_no_squad(gameweek: int, free_hit_gameweek: int | None) -> str:
    if free_hit_gameweek is not None:
        return (
            f"You played a Free Hit in GW{free_hit_gameweek} and I don't have the Squad your "
            "team goes back to yet. Try again later."
        )
    return (
        f"I don't have your Squad from the GW{gameweek} deadline yet, so there's nothing to "
        "advise on. Try again later."
    )


def advice_no_xp(gameweek: int) -> str:
    return f"I don't have Expected points for GW{gameweek} yet. Try again later."


def captain_option(place: int, name: str, xp: float, *, captain: bool) -> str:
    mark = " (C)" if captain else ""
    return f"{place}. {name}{mark} · {xp:.1f} xP"


def captain_clear(name: str, ahead: float, runner_up: str) -> str:
    return f"Evidence: {name} has the highest xP, {ahead:.1f} ahead of {runner_up}."


def captain_too_close(names: Sequence[str], tie_band: float) -> str:
    listed = f"{', '.join(names[:-1])} and {names[-1]}"
    return f"Too close to call: {listed} are within {tie_band:g} xP."


def _captain_shares(shares: Sequence[tuple[str, int]]) -> str:
    return ", ".join(f"{name} {share}%" for name, share in shares)


def captain_elite_share(cohort: str, gameweek: int, shares: Sequence[tuple[str, int]]) -> str:
    """``shares``: (name, whole percent) of each tied option, the pick first."""
    return (
        f"Practice: tie broken by Elite captain share (top {cohort}, GW{gameweek}): "
        f"{_captain_shares(shares)}."
    )


def captain_level_shares(cohort: str, gameweek: int, shares: Sequence[tuple[str, int]]) -> str:
    return (
        f"Evidence: Elite captain shares (top {cohort}, GW{gameweek}) don't separate them "
        f"({_captain_shares(shares)}), so the higher xP wins."
    )


def captain_no_elite(cohort: str, gameweek: int, stale_gameweek: int | None) -> str:
    if stale_gameweek is None:
        why = f"no Elite captain shares (top {cohort}) for GW{gameweek}"
    else:
        why = f"Elite captain shares (top {cohort}) are stale, from GW{stale_gameweek}"
    return f"Evidence: tie broken by xP, the higher wins: {why}."


def captain_vice(name: str, xp: float) -> str:
    return f"Vice-captain: {name} · {xp:.1f} xP"


def captain_vice_reason(floor: int, start: int) -> str:
    """``floor`` and ``start`` in whole percent."""
    return (
        "Evidence: the highest xP among the starters /bench picks in a different match with at "
        f"least an {floor}% chance to start ({start}%)."
    )


def captain_no_vice(floor: int) -> str:
    return (
        "Vice-captain: none of the starters /bench picks in a different match has at least an "
        f"{floor}% chance to start."
    )


# --- Advice: the Mini-league Goal's captain (ticket 52) ---


def captain_rival_share(count: int, gameweek: int, shares: Sequence[tuple[str, int]]) -> str:
    return (
        f"Practice: tie broken by Rival captain share ({_rivals(count)}, GW{gameweek}): "
        f"{_captain_shares(shares)}."
    )


def captain_level_rival_shares(count: int, gameweek: int, shares: Sequence[tuple[str, int]]) -> str:
    return (
        f"Evidence: Rival captain shares ({_rivals(count)}, GW{gameweek}) don't separate them "
        f"({_captain_shares(shares)}), so the higher xP wins."
    )


def captain_tie_by_xp(no_rival_picks_gameweek: int | None) -> str:
    if no_rival_picks_gameweek is None:
        return "Evidence: tie broken by xP, the higher wins."
    return (
        "Evidence: tie broken by xP, the higher wins: no Rival captain shares for "
        f"GW{no_rival_picks_gameweek}."
    )


def captain_passed_over(name: str, xp: float, top: str, top_xp: float) -> str:
    return f"Evidence: {name} has {xp:.1f} xP; {top} has the highest, {top_xp:.1f}."


def _rivals(count: int) -> str:
    return f"{count} Rival{'' if count == 1 else 's'}"


def _gameweeks_left(count: int) -> str:
    return f"{count} Gameweek{'' if count == 1 else 's'} left"


def _lead(points: int, team_name: str) -> str:
    if points == 0:
        return f"level with {team_name}"
    side = "ahead of" if points > 0 else "behind"
    return f"{abs(points)} pts {side} {team_name}"


def _contests(contests: Sequence[tuple[int, str]], gameweeks_left: int) -> str:
    leads = ", ".join(_lead(points, team) for points, team in contests)
    return f"({leads}, {_gameweeks_left(gameweeks_left)})"


def goal_risk_where(league: str, contests: Sequence[tuple[int, str]], gameweeks_left: int) -> str:
    """``contests``: (your lead, Rival's team name) against the Rival above, then below."""
    return f"{league} {_contests(contests, gameweeks_left)}"


def goal_risk_match(where: str, pick: str) -> str:
    return (
        f"Goal risk: you're ahead in {where}, so I match your Rivals' most common captain, {pick}."
    )


def goal_risk_no_match(where: str, most_common: Sequence[str], tie_band: float | None) -> str:
    """``tie_band``: None when none of ``most_common`` is in your Squad."""
    why = (
        "isn't in your Squad"
        if tie_band is None
        else f"isn't within {tie_band:g} xP of your best option"
    )
    return (
        f"Goal risk: you're ahead in {where}, but your Rivals' most common captain, "
        f"{' or '.join(most_common)}, {why}, so I don't give up xP to match them."
    )


def goal_risk_close(where: str) -> str:
    return (
        f"Goal risk: it's close in {where}, so the usual rules apply, with your Rivals' "
        "captains in place of the Elite's."
    )


def goal_risk_no_rival_captains(standing: str, where: str, gameweek: int) -> str:
    opening = "you're ahead" if standing == "ahead" else "it's close"
    return (
        f"Goal risk: {opening} in {where}, but I don't have your Rivals' GW{gameweek} "
        "captains, so xP decides."
    )


def goal_risk_differential(where: str, pick: str, leader: str, allowance: int) -> str:
    return (
        f"Goal risk: you're behind in {where}. {pick} is a variance choice: {leader} doesn't "
        f"have him and he is within {allowance}% of the highest xP. It is a way to catch up "
        "that gives up some expected points."
    )


def goal_risk_lacked_top(where: str, pick: str, leader: str) -> str:
    return (
        f"Goal risk: you're behind in {where}. {leader} doesn't have {pick}, who also has the "
        "highest xP, so there are no expected points to give up."
    )


def goal_risk_no_differential(where: str, leader: str, allowance: int) -> str:
    return (
        f"Goal risk: you're behind in {where}. No captain {leader} lacks is within "
        f"{allowance}% of the highest xP, so the top-xP pick stands."
    )


def goal_risk_no_rival_squad(where: str, leader: str, gameweek: int) -> str:
    return (
        f"Goal risk: you're behind in {where}. I don't have {leader}'s GW{gameweek} Squad, so "
        "the top-xP pick stands."
    )


def goal_risk_too_early(where: str, gameweeks: int) -> str:
    return (
        f"Goal risk: you're behind in {where}. With more than {gameweeks} Gameweeks left it's "
        "early for a variance choice, so the top-xP pick stands."
    )


def goal_risk_hopeless(
    league: str, contests: Sequence[tuple[int, str]], gameweeks_left: int
) -> str:
    return (
        f"Goal risk: honestly, you're too far behind to catch up in {league} "
        f"{_contests(contests, gameweeks_left)}. The top-xP pick stands. Consider switching "
        "your Goal to Overall rank with /goal."
    )


def goal_risk_head_to_head(league: str, gameweek: int, picks_gameweek: int, *, known: bool) -> str:
    start = f"Goal risk: {league} is head-to-head, so I don't measure a points lead"
    if known:
        return (
            f"{start}; your GW{gameweek} opponent's GW{picks_gameweek} captain takes the "
            "Elite's place."
        )
    return f"{start}, and I don't have your GW{gameweek} opponent's captain, so xP decides."


def goal_risk_no_standing(league: str, *, alone: bool) -> str:
    why = (
        f"there's no Rival beside you in {league}"
        if alone
        else f"I can't see your place in {league} yet"
    )
    return f"Goal risk: {why}, so this is the Overall rank advice."


# --- Advice: /bench (ticket 53) ---

BENCH_TITLE = "Bench"
BENCH_UNKNOWN_POSITION = (
    "I don't know every position in your Squad yet, so I can't pick an XI. Try again later."
)
BENCH_XI_REASON = "Evidence: no legal formation of your Squad has more xP."
BENCH_ORDER = "Bench, in order:"
BENCH_BOOST_ORDER = "Bench (Bench Boost: they all score, so they're listed by xP):"
SUB_GOALKEEPER = "Sub GKP:"
BENCH_ORDER_REASON = (
    "Evidence: outfield subs are ordered by P(needed) times xP if he plays. P(needed) comes from "
    "chances to start and legal formations."
)


def bench_xi(formation: str, xp: float) -> str:
    return f"XI ({formation}) · {xp:.1f} xP"


def bench_line_up(position: str, footballers: Sequence[tuple[str, float]]) -> str:
    """``footballers``: (name, xP)."""
    return f"{position}: {', '.join(f'{name} {xp:.1f}' for name, xp in footballers)}"


def bench_sub(place: str, name: str, xp_if_plays: float, needed: int) -> str:
    """``needed``: P(needed) in whole percent."""
    return f"{place} {name} · {xp_if_plays:.1f} xP if he plays · P(needed) {needed}%"


def bench_boosted_sub(place: str, name: str, xp: float) -> str:
    return f"{place} {name} · {xp:.1f} xP"


def bench_uncovered(name: str, start: int) -> str:
    return (
        f"Warning: {name} has a {start}% chance to start, and no sub who is likely to play can "
        "legally replace him."
    )


def bench_short(starters: Sequence[tuple[str, int]], covered: int) -> str:
    """``starters``: (name, chance to start in whole percent), at least two."""
    (first, chance), *others = starters
    listed = [f"{first} ({chance}% chance to start)", *(f"{n} ({c}%)" for n, c in others)]
    return (
        f"Warning: your subs who are likely to play can replace only {covered} of "
        f"{', '.join(listed[:-1])} and {listed[-1]}."
    )


# --- /why (ticket 55). A reply never says that, or why, there is no explanation. ---

WHY_USAGE = "Use /why captain, /why bench or /why gap. /why alone explains the captain."


# --- Member notes (ticket 57) ---

NOTE_NOT_AVAILABLE = "Notes aren't available on this bot."
NOTES_REMOVED = "Removed any note text you had stored."
NOTE_OVERTAKEN = (
    "That Gameweek's notes were cleared away while I was reading yours, so nothing from it is "
    "stored. Send it again if it still applies."
)
NOTE_NO_FOOTBALLER = (
    "I couldn't find a Footballer's name in that note. Name who it's about, as FPL spells him, "
    "and send it again."
)
NOTE_NOT_NOW = "I can't read notes right now. Try again later."
NOTE_TESTING = "Recorded for testing: notes don't change your advice yet."
NOTE_NO_CHANGE = "I read no change to anyone's minutes from it."


def note_too_long(length: int, limit: int) -> str:
    return f"That note is {length} characters; the limit is {limit}. Shorten it and send it again."


def notes_used_up(limit: int, gameweek: int) -> str:
    return f"You've used your {limit} notes for GW{gameweek}. You can add more after its deadline."


def note_unreadable(used: int, limit: int) -> str:
    return (
        "I couldn't read that note, so nothing from it is stored. "
        f"({used} of {limit} used this Gameweek.)"
    )


def note_added(gameweek: int, used: int, limit: int) -> str:
    return f"Noted for GW{gameweek} ({used} of {limit} used this Gameweek)."


def notes_header(gameweek: int) -> str:
    return f"Your notes for GW{gameweek}:"


def notes_none(gameweek: int, length_limit: int) -> str:
    return (
        f"You have no notes for GW{gameweek}. Send /note followed by team news that names a "
        f"Footballer (at most {length_limit} characters)."
    )


def notes_cleared(gameweek: int, used: int, limit: int) -> str:
    return (
        f"Removed your notes for GW{gameweek}. {used} of {limit} used this Gameweek: clearing "
        "doesn't give any back."
    )


def note_change(name: str, start_points: int, minutes: int, confidence: str) -> str:
    """What Claude read for one Footballer: percentage points on his chance to start, and
    minutes if he starts."""
    changes: list[str] = []
    if start_points:
        changes.append(f"chance to start {_change(start_points)} points")
    if minutes:
        changes.append(f"minutes if he starts {_change(minutes)}")
    return f"{name}: {', '.join(changes)} ({confidence} confidence)"


def _change(value: int) -> str:
    return f"{value:+d}".replace("-", "−")


def notes_more_changes(count: int) -> str:
    return f"and {count} more"


def notes_live(gameweek: int, local_deadline: str) -> str:
    return (
        "Your notes change your advice only (/captain, /bench, /gap, /rivals), until the "
        f"GW{gameweek} deadline ({local_deadline} your time)."
    )


def notes_in_advice(applied: bool | None) -> list[str]:
    """The line advice adds about the Member's own notes; none without any to apply."""
    if applied is None:
        return []
    if applied:
        return ["Includes your /note team news (your advice only)."]
    return ["I couldn't apply your /note team news just now, so this is without it."]


# --- Watch list (ticket 29; wording from the ticket 14 prototype) ---

WATCH_USAGE = "Use /watch, /watch add <name> or /watch remove <name>."
WATCH_EMPTY = "Your Watch list is empty. Try /watch add Salah"
WATCH_FULL = "Your Watch list is full (20). Remove someone first."


def price(tenths: int) -> str:
    """An FPL price in tenths of a million, as FPL shows it: 65 is "£6.5m"."""
    return f"£{tenths / 10:.1f}m"


def watch_line(name: str, club: str, position: str, price_tenths: int) -> str:
    return f"{name} ({club}, {position}) {price(price_tenths)}"


def watch_list(lines: list[str]) -> str:
    listed = "\n".join(lines)
    return f"Your Watch list:\n{listed}\n\nI will tell you in the Price alert if any may rise."


def watch_choice(name: str, club: str, position: str) -> str:
    return f"{name} ({club}, {position})"


def watch_ambiguous(typed: str) -> str:
    return f'Several Footballers match "{typed}". Which one?'


def watch_too_many(count: int, typed: str) -> str:
    return f'{count} Footballers match "{typed}". Type more of the name.'


def watch_no_match(typed: str) -> str:
    return f'No Footballer matches "{typed}".'


def watch_already(name: str) -> str:
    return f"{name} is already on your Watch list."


def watch_added(name: str, club: str, position: str, price_tenths: int) -> str:
    return (
        f"Added {name} ({club}, {position}) at {price(price_tenths)}. "
        "I'll flag him in the Price alert if he may rise."
    )


def watch_not_there(typed: str) -> str:
    return f'"{typed}" isn\'t on your Watch list.'


def watch_removed(name: str) -> str:
    return f"Removed {name}."


def price_alert_header(gameweek: int) -> str:
    return f"Price alert · GW{gameweek} · tonight 00:00 UK"


PRICE_FALLS = "Likely to fall (you own)"
PRICE_RISES = "Likely to rise (Watch list)"
VERY_LIKELY = "Very likely"
LIKELY = "Likely"


def price_alert_line(
    name: str, position: str, club: str, price_tenths: int, new_price_tenths: int, likelihood: str
) -> str:
    return (
        f"• {name} {position} {club} {price(price_tenths)} → {price(new_price_tenths)} "
        f"· {likelihood}"
    )


def price_alert_tomorrow(mentions: list[tuple[str, bool]]) -> str:
    """``mentions``: (name, rise) pairs."""
    listed = ", ".join(f"{name} to {'rise' if rise else 'fall'}" for name, rise in mentions)
    return f"Tomorrow night (Very likely): {listed}."


PRICE_SAVING_FALLS = "If you were planning to sell anyway, doing it before 00:00 UK saves £0.1m."
PRICE_SAVING_RISES = (
    "If you were planning to buy anyway, doing it before 00:00 UK avoids paying £0.1m more."
)
PRICE_SAVING_BOTH = (
    "If you were planning to sell or buy anyway, doing it before 00:00 UK saves £0.1m a Footballer."
)
PRICE_STALE_SQUAD = "Based on your Squad at the last deadline. Ignore any you've already sold."


def price_alert_failed(code: str, job: str) -> str:
    return f"{owner_alert(code, job)} Tonight's Price alerts were not sent."


# --- /accuracy (tickets 37 and 58): owner only ---

ACCURACY_VIEWS = (
    "Accuracy views (owner only):\n"
    "/accuracy xp: xP against what was scored\n"
    "/accuracy captain: captain picks and their points\n"
    "/accuracy scout: Scout overrides against actual minutes\n"
    "/accuracy price: the price predictor"
)

XP_ACCURACY_EMPTY = (
    "xP accuracy: nothing scored yet. A Gameweek is scored once it is final, if its deadline "
    "-90 xP run was made."
)
_PREDICTOR_NAMES = {
    "core": "Core",
    "baseline": "Baseline",
    "ep_next": "ep_next",
    "last_5": "Last-5 average",
}


def xp_accuracy_header(season: str) -> str:
    return (
        f"xP accuracy · {season}\n"
        "Deadline -90 runs, Footballers who played. Each line: MAE (lower is better) · rank "
        "correlation (higher is better)."
    )


def xp_accuracy_season(gameweeks: int, footballers: int) -> str:
    return (
        f"Season to date · {_count(gameweeks, 'Gameweek')} · "
        f"{_count(footballers, 'Footballer-Gameweek')}"
    )


def xp_accuracy_gameweek(gameweek: int, footballers: int) -> str:
    return f"GW{gameweek} · {_count(footballers, 'Footballer')}"


def xp_accuracy_line(predictor: str, mae: float | None, rank_correlation: float | None) -> str:
    return f"{_PREDICTOR_NAMES[predictor]}  {_figure(mae)} · {_figure(rank_correlation)}"


def xp_accuracy_bar(beating: bool) -> str:
    return f"Core is {'' if beating else 'not '}beating ep_next on both."


CAPTAIN_REPORT_EMPTY = (
    "Captain report: nothing scored yet. A Gameweek is scored once it is final, if its "
    "deadline -90 xP run was made."
)
CAPTAIN_PICKS = ("Bot", "Top xP", "FPL most captained", "ep_next")


def captain_report_header(season: str, cohort: str) -> str:
    return (
        f"Captain report · {season}\n"
        "Each pick's points in the Gameweek, not doubled. Bot: its Overall rank pick from every "
        f"Footballer, ties broken by top {cohort} captain shares. xP is the deadline -90 run's, "
        "from the model then in use."
    )


def captain_report_season(gameweeks: int, totals: Sequence[int]) -> str:
    """``totals``: in the order of ``CAPTAIN_PICKS``; empty without a Gameweek to sum."""
    header = f"Season to date · {_count(gameweeks, 'Gameweek')}"
    if not totals:
        return f"{header} with all four picks"
    bot, top_xp, most_captained, ep_next = totals
    return (
        f"{header}\nBot {bot} · top xP {top_xp} · FPL most captained {most_captained} · "
        f"ep_next {ep_next}"
    )


def captain_report_gameweek(gameweek: int, model: str) -> str:
    return f"GW{gameweek} ({model_name(model)})"


def captain_report_pick(who: str, name: str, points: int) -> str:
    return f"{who}: {name} {points}"


def captain_report_unknown(who: str) -> str:
    return f"{who}: not published"


SCOUT_REPORT_SCORED = (
    "Final Gameweeks, the Footballers some override moved, against what they played and "
    "scored. MAE, lower is better."
)
SCOUT_REPORT_EMPTY = (
    "Nothing scored yet: a Gameweek's deadline -90 shadow is scored once it is final."
)
SCOUT_WAYS = ("No overrides", "Regex", "Regex + Claude")


def scout_report_header(season: str) -> str:
    return f"Scout shadow · {season}"


def scout_report_moved(
    footballer_gameweeks: int, gameweeks: int, by_regex: int, by_claude: int
) -> str:
    return (
        f"All overrides: {_count(footballer_gameweeks, 'Footballer-Gameweek')} over "
        f"{_count(gameweeks, 'Gameweek')} (moved by the regex: {by_regex}, by Claude: "
        f"{by_claude})"
    )


def scout_report_claude(footballer_gameweeks: int, gameweeks: int) -> str:
    return (
        f"Claude-affected: {_count(footballer_gameweeks, 'Footballer-Gameweek')} over "
        f"{_count(gameweeks, 'Gameweek')}"
    )


def scout_report_line(way: str, minutes: float | None, xp: float | None) -> str:
    return f"{way}: minutes {_figure(minutes, 1)} · xP {_figure(xp)}"


def claude_bar(
    met: bool,
    gameweeks: int,
    footballer_gameweeks: int,
    with_claude: float | None,
    without: float | None,
    needs: tuple[int, int],
) -> str:
    """``with_claude``, ``without``: minutes MAE over the Claude-affected Footballer-Gameweeks.
    ``needs``: the Gameweeks and Footballer-Gameweeks the bar asks for."""
    if met:
        return (
            f"Claude bar: MET. Over {gameweeks} Gameweeks and {footballer_gameweeks} affected "
            f"Footballer-Gameweeks its minutes MAE is {_figure(with_claude, 1)}, against "
            f"{_figure(without, 1)} with no overrides."
        )
    return (
        f"Claude bar: NOT met. It takes at least {needs[0]} Gameweeks (now "
        f"{gameweeks}), at least {needs[1]} affected Footballer-Gameweeks "
        f"(now {footballer_gameweeks}) and a lower minutes MAE than with no overrides "
        f"({_figure(with_claude, 1)} against {_figure(without, 1)})."
    )


def claude_overrides(live: bool) -> str:
    return f"Claude overrides are {'on' if live else 'off'}."


def accuracy_bar_changed(
    beating: bool,
    gameweek: int,
    mae: tuple[float | None, float | None],
    rank_correlation: tuple[float | None, float | None],
) -> str:
    """The owner's DM. ``mae``, ``rank_correlation``: (Core, ep_next), season to ``gameweek``."""
    change = "now beats ep_next" if beating else "no longer beats ep_next on both"
    return (
        f"Core {change} on the season to date (to GW{gameweek}): MAE {_figure(mae[0])} against "
        f"{_figure(mae[1])}, rank correlation {_figure(rank_correlation[0])} against "
        f"{_figure(rank_correlation[1])}. /accuracy xp has the detail."
    )


def _count(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _figure(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


# --- /accuracy price (ticket 37) ---

ACCURACY_EMPTY = (
    "Price predictor accuracy: nothing scored yet. A night's codes are scored once its 00:10 "
    "price-change archive is stored."
)
ACCURACY_HIT = "A hit: a + code rose, a - code fell, 0 stayed."
ACCURACY_TOTAL = "All"
ACCURACY_MANUAL = "Raise the alert threshold by hand if it persists; nothing changes by itself."


def accuracy_header(season: str) -> str:
    return f"Price predictor accuracy · {season}"


def accuracy_section(tomorrow: bool, nights: int) -> str:
    horizon = "Tomorrow night's code" if tomorrow else "Tonight's code"
    return f"{horizon} · last {nights} nights · season"


def accuracy_line(code: str, recent: str, season: str) -> str:
    return f"{code}  {recent} · {season}"


def accuracy_tally(hits: int, predictions: int, percent: int | None) -> str:
    return "no data" if percent is None else f"{hits}/{predictions} {percent}%"


def accuracy_floors_met(nights: int, minimum: int) -> str:
    return f"Floors (±4 70%, ±5 85%; last {nights} nights, {minimum}+ predictions a code): all met."


def accuracy_breach(tomorrow: bool, code: str, tally: str, floor: int) -> str:
    horizon = "tomorrow night's" if tomorrow else "tonight's"
    return f"Below floor: {horizon} {code} at {tally} (floor {floor}%)."


def settings_watch_list(names: list[str] | None, count: int) -> str:
    """The /settings line. ``names`` is ``None`` when FPL can't be reached for them."""
    if count == 0:
        return "Watch list: empty"
    if names is None:
        return f"Watch list: {count} Footballers"
    return "Watch list: " + ", ".join(names)


# --- /league (ticket 32; shape from leagueMessage in the Gap prototype) ---

LEAGUE_NONE = (
    "No league table to show yet. I follow your Mini-leagues of up to 50 managers, and your "
    "Goal league whatever its size. If you've just joined or changed /goal, try again in a "
    "few minutes."
)
LEAGUE_BIG = "Big league: showing the top 10 and the 20 managers directly above and below you."
LEAGUE_NOT_IN_TABLE = "You're not in this table yet: FPL adds new managers at its next update."
LEAGUE_LEADER_YOU = "Leader is you"
LEAGUE_SKIPPED_ROWS = "   …"


def league_header(name: str, gameweek: int | None, finished: bool) -> str:
    if gameweek is None:
        return f"{name} · before GW1"
    return f"{name} · after GW{gameweek}" if finished else f"{name} · GW{gameweek} in progress"


def league_row(rank: int, movement: int, team_name: str, points: int, you: bool) -> str:
    arrow = "▲" if movement > 0 else "▼" if movement < 0 else "–"
    moved = str(abs(movement)) if movement else " "
    line = f"{rank:>2} {arrow}{moved} {team_name:<20} {points}"
    return f"{line}  ← you" if you else line


def league_behind(points: int, team_name: str) -> str:
    return f"{points} pts behind {team_name}"


def league_ahead(points: int, team_name: str) -> str:
    return f"{points} pts ahead of {team_name}"


def league_leader(points: int) -> str:
    return f"Leader {points} pts clear of you" if points else "Level on points with the leader"


def league_h2h_opponent(gameweek: int, team_name: str | None) -> str:
    return f"GW{gameweek} opponent: {team_name}" if team_name else f"GW{gameweek}: a bye"


# --- /rivals: the Rival gap (ticket 33; shape from rivalMessage in the Gap prototype) ---

RIVALS_USAGE = "Use /rivals for your nearest Rivals, or /rivals all for the whole league."
RIVALS_NO_LEAGUE = (
    "No league to find your Rivals in yet. I use your Goal league, or with Overall rank your "
    "first Mini-league of up to 50 managers. If you've just joined or changed /goal, try again "
    "in a few minutes."
)
RIVALS_NOT_IN_TABLE = (
    "You're not in this league's table yet: FPL adds new managers at its next update. "
    "/rivals all compares you with everyone in it."
)
# Both Gap views, without next-Gameweek xP to weigh with.
GAP_NO_XP = (
    "I don't have Expected points for the next Gameweek yet, so I can't weigh the differences. "
    "Try again later."
)
RIVALS_YOU_BACK = "You back, they mostly don't"
RIVALS_THEY_BACK = "They back, you don't"
RIVALS_OPPONENT_YOU_BACK = "You back, they don't"
RIVALS_NOTHING_STANDS_OUT = "No single Footballer stands out against these Rivals."
RIVALS_OPPONENT_NOTHING_STANDS_OUT = "No single Footballer stands out against your opponent."
RIVALS_PICKS_AS_OF_LAST_DEADLINE = "Rival picks are also as of the last deadline."


def rivals_header(league: str, count: int, everyone: bool) -> str:
    rivals = "Rival" if count == 1 else "Rivals"
    who = f"all {count} {rivals}" if everyone else f"nearest {count} by rank"
    return f"Rival gap · {league} · {who}"


def rivals_weighted(model: str) -> str:
    return f"Edges weighted by xP ({model_name(model)})."


def rivals_opponent_header(league: str, gameweek: int, team_name: str | None) -> str:
    return f"Rival gap · {league} · GW{gameweek} opponent {team_name}"


def rivals_squad_as_of(gameweek: int, next_gameweek: int | None) -> str:
    if next_gameweek is None:
        return f"GW{gameweek} deadline has passed: Squads are locked."
    return (
        f"Squad as of the GW{gameweek} deadline. GW{next_gameweek} picks are hidden until its "
        "deadline."
    )


def rivals_no_squad(gameweek: int) -> str:
    return (
        f"I don't have your Squad from the GW{gameweek} deadline yet, so there's nothing to "
        "compare. Try /rivals again later."
    )


def rivals_no_picks(gameweek: int) -> str:
    return (
        f"I don't have your Rivals' Squads from the GW{gameweek} deadline yet. Try /rivals "
        "again later."
    )


def rivals_bye(gameweek: int) -> str:
    return (
        f"GW{gameweek}: a bye, so there's no opponent to compare with. /rivals all compares you "
        "with the whole league."
    )


def rivals_no_opponent(gameweek: int) -> str:
    return (
        f"I don't know your GW{gameweek} opponent yet. /rivals all compares you with the whole "
        "league."
    )


NOBODY = "nobody"  # no captain


def unknown_footballer(footballer_id: int) -> str:
    """A Footballer missing from stored reference data."""
    return f"Footballer {footballer_id}"


def rivals_line(
    name: str, you_start: bool, they_start: int, captain: tuple[bool, int] | None, edge: str
) -> str:
    """``they_start`` and the captain share in whole percent; ``captain`` (you captain him,
    they captain him) only when it matters."""
    start = "start" if you_start else "don't"
    line = f"  {name}: you {start} · they {they_start}%"
    if captain is not None:
        line += f" · captain you {'yes' if captain[0] else 'no'} / they {captain[1]}%"
    return f"{line} · {edge}"


def rivals_captain(name: str, same: int, count: int) -> str:
    rivals = "Rival captains" if count == 1 else "Rivals captain"
    return f"Captain: {name} · {same} of {count} {rivals} him too."


def rivals_opponent_captain(yours: str, theirs: str, same: bool) -> str:
    if same:
        return f"Captain: {yours} · your opponent captains him too."
    return f"Captain: you {yours}, they {theirs}."


# --- /gap: the Elite gap (ticket 34; shape from eliteMessage in the Gap prototype) ---


GAP_USAGE = (
    "Use /gap for your starting XI against the top 10k, or /gap captain for captains alone. "
    "Add 100k for the top 100k: /gap 100k, /gap 100k captain."
)
GAP_TEMPLATE = "No difference larger than the margin of error: you look like the template."


def gap_captain_line(name: str, you_captain: bool, they_captain: int, edge: str) -> str:
    """``they_captain`` in whole percent."""
    you = "captain him" if you_captain else "don't"
    return f"  {name}: you {you} · they {they_captain}% · {edge}"


def gap_not_ready(cohort: str, gameweek: int) -> str:
    return (
        f"Elite gap · top {cohort}\nNo Elite figures yet for GW{gameweek}.\nTry /rivals meanwhile."
    )


def gap_no_squad(gameweek: int) -> str:
    return (
        f"I don't have your Squad from the GW{gameweek} deadline yet, so there's nothing to "
        "compare. Try /gap again later."
    )


def gap_header(cohort: str, captain_only: bool = False) -> str:
    return f"Elite gap · top {cohort} · {'captain' if captain_only else 'starting XI'}"


def gap_sample(
    gameweek: int,
    sample_size: int,
    margin_of_error: float,
    *,
    partial: bool = False,
    read_late: bool = False,
) -> str:
    """``margin_of_error`` as a share (0.02 is ±2.0%)."""
    line = f"GW{gameweek} · sample {sample_size:,} · ±{margin_of_error * 100:.1f}%"
    line += " (partial sample)" if partial else ""
    return line + (" · read late" if read_late else "")


def gap_previous_figures(used: int, current: int) -> str:
    return f"⚠ Using GW{used} figures (GW{current} sample not finished)."


def gap_edge_explained(cohort: str, model: str) -> str:
    return (
        "Edge = points per GW you gain (+) or give up (−) against the average top "
        f"{cohort} manager, weighted by xP ({model_name(model)})."
    )


# --- Owner /status, startup and usage warnings (ticket 38) ---

STATUS_TITLE = "Status"
STATUS_COMPLETIONS = "Last completed:"
NEON_REACHABLE = "Neon: reachable"
NEON_UNREACHABLE = "Neon: unreachable"
COMPUTE_HOURS_UNREADABLE = (
    "Compute hours: not readable without a Neon API key; see the Neon console."
)


def deploy_version(version: str, sha: str) -> str:
    return f"v{version} ({sha[:7]})"


def duration(days: int, hours: int, minutes: int) -> str:
    """An uptime: "2 d 3 h", "3 h 5 min" or "5 min"."""
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min"


def status_uptime(uptime: str, version: str) -> str:
    return f"Up {uptime} · {version}"


def status_completion(job: str, period: str | None, at: datetime | None) -> str:
    if period is None or at is None:
        return f"• {job}: never"
    return f"• {job}: {period}, {at:%d %b %H:%M} UTC"


def status_completion_unknown(job: str) -> str:
    return f"• {job}: unknown"


_MODEL_NAMES = {"core": "Core", "baseline": "Baseline"}
_XP_TRIGGERS = {"morning": "morning", "final": "after GW final", "deadline": "deadline −90"}


def model_name(model: str) -> str:
    """The xP model as users read it: "Core" or "Baseline"."""
    return _MODEL_NAMES[model]


def status_xp(last: tuple[datetime, str, int] | None, model: str) -> str:
    """``last`` is the current xP run: (when, trigger, first Gameweek predicted)."""
    if last is None:
        run = "never run"
    else:
        at, trigger, gameweek = last
        run = f"last run {at:%d %b %H:%M} UTC ({_XP_TRIGGERS[trigger]}, from GW{gameweek})"
    return f"xP: {run} · model in use: {model_name(model)}"


def status_xp_unknown(model: str) -> str:
    return f"xP: last run unknown · model in use: {model_name(model)}"


def status_next_xp(runs: Sequence[tuple[str, datetime, int | None]]) -> str:
    """``runs``: (trigger, when, Gameweek of a deadline run), soonest first."""
    if not runs:
        return "Next xP runs: none scheduled"
    described = ", ".join(
        f"{at:%d %b %H:%M} UTC ({_XP_TRIGGERS[trigger]}"
        + (f", GW{gameweek})" if gameweek is not None else ")")
        for trigger, at, gameweek in runs
    )
    return f"Next xP runs: {described}, and after each GW is final"


def status_claude(configured: bool, why_calls: int, tokens: int, ceiling: int) -> str:
    state = "configured" if configured else "not configured"
    line = f"Claude: {state} · /why calls today: {why_calls} · tokens this month: {tokens:,}"
    line += f" of {ceiling:,}"
    return f"{line} (ceiling reached: off until next month)" if tokens >= ceiling else line


def status_claude_unknown(configured: bool) -> str:
    return f"Claude: {'configured' if configured else 'not configured'} · usage unknown"


STATUS_SCOUT_UNKNOWN = "Scout: unknown"


def status_scout_never(calls: int) -> str:
    return f"Scout: not run yet · calls today: {calls}"


def status_scout(gameweek: int, leftovers: int, overrides: int, calls: int) -> str:
    """``calls``: the Scout's calls to Claude today."""
    news = "news leftover" if leftovers == 1 else "news leftovers"
    claude = "Claude override" if overrides == 1 else "Claude overrides"
    return f"Scout (GW{gameweek}): {leftovers} {news} · {overrides} {claude} · calls today: {calls}"


def claude_ceiling(tokens: int, ceiling: int) -> str:
    return (
        f"Claude has used {tokens:,} tokens this month, reaching the ceiling of {ceiling:,} "
        "(CLAUDE_MONTHLY_TOKEN_LIMIT). It is off until next month, and /why sends the templated "
        "advice meanwhile."
    )


def database_size(size_mb: float, limit_mb: int, percent: int) -> str:
    return f"Database size: {size_mb:.1f} MB of {limit_mb} MB ({percent}%)"


def online(version: str) -> str:
    return f"online {version}"


# --- Season rollover (ticket 40) ---


def new_season_checklist(season: str, current: str) -> str:
    return (
        f"New FPL season detected: {season}. bootstrap-static shows its GW1. Price alerts, "
        "scheduled FPL jobs and advice commands are paused until you roll over.\n"
        "Checklist:\n"
        f"1. Check FPL's {season} data looks complete (Footballers, clubs, fixtures).\n"
        "2. Deploy any code changes the new season needs.\n"
        f"3. Send /rollover and confirm. Members (team ID, chat, timezone, alert time) and "
        f"{current} aggregates are kept; Rival picks, Followed leagues and Member and Rival "
        "history are cleared.\n"
        "4. Each Member is then asked once to reconfirm their Goal and league."
    )


NEW_SEASON_PAUSED = (
    "A new FPL season is being set up, so this is paused for now. I'll message you when it's ready."
)


def rollover_ask(season: str, current: str) -> str:
    return (
        f"Roll over to the {season} season?\n"
        f"Kept: Members (team ID, chat, timezone, alert time) and the {current} aggregates, "
        "under their season.\n"
        "Cleared: Rival picks, Followed leagues, and Member and Rival history.\n"
        "Then each Member is asked once to reconfirm their Goal and league."
    )


def rollover_confirm_button(season: str) -> str:
    return f"Roll over to {season}"


ROLLOVER_CANCEL_BUTTON = "Cancel"
ROLLOVER_CANCELLED = "Okay, no rollover. Send /rollover when you're ready."


def rollover_nothing_waiting(current: str) -> str:
    return f"No new season to roll over to: {current} is the current season."


def rolled_over(ended: str, started: str, members: int) -> str:
    noun = "Member" if members == 1 else "Members"
    return (
        f"Season {started} started. {ended} aggregates are kept under {ended}. "
        f"Asked {members} {noun} to reconfirm their Goal."
    )


def reconfirm_goal(season: str) -> str:
    return f"The {season} FPL season is set up. Is your Goal still right for it?\n\n{ASK_GOAL}"


def storage_warning(size_mb: float, limit_mb: int, percent: int) -> str:
    return (
        f"Neon storage is at {percent}% ({size_mb:.1f} MB of {limit_mb} MB). Check which tables "
        "grew before the next Gameweek (docs/runbook-secrets.md, Monthly Neon check)."
    )
