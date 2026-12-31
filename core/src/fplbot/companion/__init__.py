"""The companion commands: FPL advice for one Manager from the command line, for a person or for
Claude in a Claude Project. No Telegram, database or secrets.

    python -m fplbot squad | xp | captain | rivals | elite   (``--help`` on each)

``cli.py`` parses and prints; ``world.py`` reads FPL and runs the xP model; ``squads.py`` finds
the Squad to advise on; ``leagues.py`` and ``elite.py`` read who it is compared with;
``report.py`` words the answers; ``files.py`` keeps what need not be fetched twice. The decisions
themselves are the bot's own (``prediction/``, ``advice/``).
"""
