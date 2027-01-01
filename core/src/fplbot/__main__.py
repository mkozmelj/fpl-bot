"""Entry point.

python -m fplbot migrate   # alembic upgrade head (Railway pre-deploy, ADR 0003)
python -m fplbot           # run the bot (Telegram long polling)
python -m fplbot backtest  # score the xP model on past seasons (owner tool, no secrets)
python -m fplbot squad     # advice for one team, also xp, captain, rivals, elite (no secrets)
"""

import asyncio
import os
import signal
import sys

from fplbot import logs
from fplbot.app import FplBotApp
from fplbot.backtest import cli as backtest
from fplbot.companion import cli as companion
from fplbot.config import Config, ConfigError
from fplbot.store import migrate


async def _run(config: Config) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    async with FplBotApp(config) as app:
        await app.serve(stop)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    logs.configure()
    if args[:1] == ["backtest"]:  # an owner tool: no bot configuration or secrets
        return backtest.main(args[1:])
    if args and args[0] in companion.COMMANDS:  # no bot configuration, database or secrets
        return companion.main(args)
    try:
        config = Config.from_env(os.environ)
        if args == ["migrate"]:
            migrate.upgrade(config.database_url)
        elif not args:
            asyncio.run(_run(config))
        else:
            print(
                "usage: python -m fplbot "
                "[migrate | backtest | squad | xp | chances | captain | rivals | elite]",
                file=sys.stderr,
            )
            return 2
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
